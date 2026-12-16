"""Room-scoped assignments and autonomous discussion on the processing computer."""

import json
import threading
from uuid import uuid4

from . import chat
from .registry import now_iso
from .squad import models

CITATIONS = "引用所提供的编号资料时，在对应陈述后标明原编号〔资料N〕；文章有页码时注明页码。区分原文、笔记和推断，不编造出处。"

PLAN = """你是会议主持。根据议题、资料和发言挑选完成任务需要的最少人数，人数由问题需要决定。
优先选择候选成员，缺少专业视角时创建仅本场有效的角色。只返回 JSON 数组。
每项含 id（候选编号或空串）、name、task。task 写清专业职责、具体问题、应核对的证据和预期交付。
按讨论顺序排列，后续成员须回应此前的判断。"""


class Unavailable(ValueError):
    """This model cannot answer now; another one may."""


class Chair:
    purpose = "meeting"  # how its model calls are named on the costs page

    def __init__(
        self, config, db, pipeline, library, roster, room, turns, append, lock
    ):
        self.config, self.db, self.llm = config, db, pipeline.llm
        self.library, self.roster, self.room = library, roster, room
        self.turns, self.append, self.lock = turns, append, lock
        self.running = {}

    def generate(self, model, prompt, context, remote, effort="", **extra):
        if remote and not self.authorized():
            raise ValueError("电脑已关闭生成授权。")
        option = next((r for r in self.roster(remote) if r["key"] == model), None)
        if option is None:
            raise Unavailable("模型暂不可用，请检查电脑模型服务。")
        if not isinstance(effort, str) or (effort and effort not in option.get("efforts", [])):
            raise Unavailable("这个模型不支持所选的推理强度")
        result = self.llm.chat_text(
            prompt + "\n" + CITATIONS, context, purpose=self.purpose,
            eff=chat.resolve(self.config, model, effort=effort, choices=models.choices(self.config)),
            **extra,
        )
        if not result.raw.strip():
            raise Unavailable("模型返回了空内容。")
        return result

    def recommend(self, model, title, source, history, remote, effort=""):
        catalog = [{"id": r["key"], "name": r["name"], "duty": r["brief"]} for r in self.library()]
        context = f"议题：{title}\n资料：{source}\n发言：{history[-48000:]}\n候选成员：{json.dumps(catalog, ensure_ascii=False)}"
        prompt = PLAN
        if history.startswith("会前筹备"):
            prompt += '\n会前筹备：请针对用户最新意见回答人数及分工的理由，保留未要求改变的成员。返回 {"reply":"答复","plan":[原格式成员]}。'
        result = self.generate(model, prompt, context, remote, effort)
        raw = result.raw.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
        try:
            return json.loads(raw)
        except ValueError as exc:
            raise ValueError("主持未返回可识别的分工，请重试或更换主持模型。") from exc

    def assignments(self, plan, model, original):
        catalog = {r["key"]: r for r in self.library()}
        if not isinstance(plan, list) or not plan:
            raise ValueError("主持分工格式无效，请重新启动 AI 主持。")
        members = []
        for row in plan:
            if not isinstance(row, dict):
                raise ValueError("主持分工格式无效。")
            k = row.get("id")
            if not isinstance(k, (str, type(None))):
                raise ValueError("主持返回了无效的成员编号。")
            known = catalog.get(k)
            name = known["name"] if known else row.get("name")
            task = row.get("task")
            if (
                not isinstance(task, str)
                or not task.strip()
                or not isinstance(name, str)
                or not name.strip()
            ):
                raise ValueError("主持未完整填写角色和任务。")
            key = k if known else "guest-" + uuid4().hex
            if any(m["key"] == key for m in members):
                raise ValueError("主持重复安排了同一位成员。")
            duty = (
                (known["brief"] + "\n" + known.get("extra", "") + "\n")
                if known
                else ""
            ) + task[:3000]
            members.append(
                dict(
                    key=key,
                    name=name[:100],
                    duty=duty,
                    task=task.strip()[:3000],
                    model=original.get(key, {}).get("model", model),
                )
            )
        return members

    def start(self, rid, model, remote, *, confirmed=False):
        token = uuid4().hex
        self.running[rid] = token
        message = "已确认参会分工，开始讨论。" if confirmed else "正在根据议题选择成员并分配任务。"
        self.append(rid, "AI 主持", model, message, "chair")
        threading.Thread(
            target=self.run, args=(rid, model, remote, token, confirmed), daemon=True
        ).start()

    def run(self, rid, model, remote, token, confirmed):
        def active():
            return self.running.get(rid) == token

        def transcript(history):
            return "\n".join(t["speaker"] + "：" + t["text"] for t in history)

        def generate(key, prompt, effort=""):
            history = self.turns(rid)
            context = f"议题：{room['title']}\n资料：{room['source']}\n发言：{transcript(history)[-48000:]}"
            if managed:
                result = self.work.generate(rid, key, prompt, context, effort, remote=remote)
            else:
                result = self.generate(key, prompt, context, remote, effort)
            return result, history[-1]["id"]

        try:
            room = self.room(rid)
            managed = bool(json.loads(room.get("policy") or "{}"))
            effort = room["chair_effort"] if room["chair_model"] == model else ""
            members = room["members"]
            if not confirmed:
                plan = self.recommend(model, room["title"], room["source"], transcript(self.turns(rid)), remote, effort)
                members = self.assignments(plan, model, {r["key"]: r for r in members})
            with self.lock:
                if not active():
                    return
                self.db.execute(
                    "UPDATE meetings SET members=? WHERE id=?",
                    (json.dumps(members, ensure_ascii=False), rid),
                )
                self.append(
                    rid,
                    "AI 主持",
                    model,
                    "\n\n".join(m["name"] + "：" + m["duty"] for m in members),
                    "chair",
                )
            for m in members:
                if not active():
                    return
                result, _ = generate(
                    m["model"],
                    f"你是{m['name']}。本场任务：{m['duty']}。结合资料回应最新插话及之前成员的观点，说明依据、分歧与不确定性。",
                )
                with self.lock:
                    if not active():
                        return
                    self.append(rid, m["name"], result.model, result.raw.strip())
            if active() and managed:
                self.work.consider(rid, model, active, remote=remote)
            while active():
                result, through = generate(
                    model,
                    "你是 AI 主持。根据全部发言与最新插话，写明结论、依据和出处、分歧、证据缺口及对上级判断的影响，标明共用来源。",
                    effort,
                )
                with self.lock:
                    if not active():
                        return
                    if self.turns(rid)[-1]["id"] != through:
                        continue
                    with self.db.transaction() as conn:
                        stamp = now_iso()
                        conn.execute(
                            "INSERT INTO meeting_turns(room,speaker,model,text,created,kind) VALUES(?,?,?,?,?,'summary')",
                            (rid, "AI 主持", result.model, result.raw.strip(), stamp),
                        )
                        conn.execute(
                            "UPDATE meetings SET closed=1,ended=? WHERE id=?",
                            (stamp, rid),
                        )
                    if managed:
                        self.work.report(rid)
                    break
        except Exception as exc:
            with self.lock:
                if active():
                    self.append(
                        rid, "AI 主持", "", "主持已暂停：" + str(exc)[:600], "chair"
                    )
        finally:
            with self.lock:
                if active():
                    self.running.pop(rid)
