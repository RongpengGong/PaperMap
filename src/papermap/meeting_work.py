"""Desktop meeting hierarchy, assignments, authorisation and recoverable records."""

import json
from contextlib import contextmanager
from uuid import uuid4

from .registry import now_iso


def encode(value):
    return json.dumps(value, ensure_ascii=False)


class MeetingWork:
    def __init__(self, db, chair, room, turns, append, library, lock):
        self.db, self.chair, self.room, self.turns = db, chair, room, turns
        self.append, self.library, self.lock = append, library, lock
        self.active_tasks = set()
        self.slots = {}

    def lineage(self, rid):
        rows = [self.room(rid)]
        while rows[-1]["parent_id"]:
            rows.append(self.room(rows[-1]["parent_id"]))
        return rows

    def tree(self, rid):
        return [
            r[0]
            for r in self.db.query(
                """WITH RECURSIVE tree(id) AS (
            SELECT id FROM meetings WHERE id=? UNION SELECT m.id FROM meetings m JOIN tree ON m.parent_id=tree.id
        ) SELECT id FROM tree""",
                (rid,),
            )
        ]

    def policy(self, raw):
        if not isinstance(raw, dict):
            raise ValueError("调度设置无效。")
        result = {}
        for key, default, limit in [
            ("depth", 2, 5),
            ("groups", 12, 1000),
            ("parallel", 2, 100),
            ("budget", 80, 10000),
        ]:
            v = raw.get(key, default)
            if type(v) is not int or not (0 if key == "depth" else 1) <= v <= limit:
                raise ValueError("授权深度、组数或调用额度无效。")
            result[key] = v
        return result

    def set_policy(self, rid, data):
        top = self.lineage(rid)[-1]
        self.db.execute(
            "UPDATE meetings SET policy=? WHERE id=?",
            (encode(self.policy(data)), top["id"]),
        )

    def branches(self, root_id):
        rows = self.db.query("""WITH RECURSIVE tree(id,title,parent_id,closed,depth,path) AS (
            SELECT id,title,parent_id,closed,0,printf('%016x',id) FROM meetings WHERE id=?
            UNION ALL SELECT m.id,m.title,m.parent_id,m.closed,t.depth+1,t.path||'/'||printf('%016x',m.id)
            FROM meetings m JOIN tree t ON t.id=m.parent_id WHERE m.deleted=''
            ) SELECT id,title,parent_id,closed,depth FROM tree WHERE depth>0 ORDER BY path""", (root_id,))
        return [dict(r) for r in rows]

    def view(self, rid):
        path = self.lineage(rid)
        top = path[-1]
        return dict(
            depth=len(path) - 1,
            root=top["id"],
            path=list(reversed(path[1:])),
            branches=self.branches(top["id"]),
            policy=self.policy(json.loads(top["policy"])),
            calls=top["calls"],
            tasks=[
                {**dict(r), "messages": json.loads(r["messages"])}
                for r in self.db.query(
                    "SELECT * FROM meeting_tasks WHERE room=? ORDER BY id", (rid,)
                )
            ],
        )

    def reserve(self, rid):
        with self.lock:
            top = self.lineage(rid)[-1]
            budget = self.policy(json.loads(top["policy"]))["budget"]
            if not self.db.execute(
                "UPDATE meetings SET calls=calls+1 WHERE id=? AND calls<?",
                (top["id"], budget),
            ).rowcount:
                raise ValueError("本场调用额度已用完，请查看进度并调整授权。")

    @contextmanager
    def slot(self, rid):
        with self.lock:
            top = self.lineage(rid)[-1]
            key = top["id"]
            count = self.slots.get(key, 0)
            if count >= self.policy(json.loads(top["policy"]))["parallel"]:
                raise ValueError("已达到同时运行的组数，请等待当前任务完成。")
            self.slots[key] = count + 1
        try:
            yield
        finally:
            with self.lock:
                self.slots[key] -= 1

    def generate(self, rid, model, prompt, context, effort="", remote=False, **extra):
        with self.slot(rid):
            self.reserve(rid)
            return self.chair.generate(model, prompt, context, remote, effort, **extra)

    def report(self, rid):
        with self.lock:
            room = self.room(rid)
            if not room["parent_id"]:
                return
            parent = self.room(room["parent_id"])
            history = self.turns(rid)
            summary = next(
                (t for t in reversed(history) if t["kind"] == "summary"), None
            )
            if not summary:
                return
            speaker = "子会议 · " + room["title"]
            text = f"子会议 #{rid} · 汇报 #{summary['id']}\n{summary['text']}"
            if not self.db.one(
                "SELECT 1 FROM meeting_turns WHERE room=? AND speaker=? AND text=?",
                (parent["id"], speaker, text),
            ):
                self.append(parent["id"], speaker, "", text)
                # Reopen an already concluded parent when late evidence arrives.
                if parent["closed"]:
                    self.db.execute(
                        "UPDATE meetings SET closed=0,ended='' WHERE id=?",
                        (parent["id"],),
                    )

    def member(self, room, key):
        selected = next((m for m in room["members"] if m["key"] == key), None)
        if not selected:
            raise ValueError("请选择参会成员。")
        return selected

    def child(self, rid, title, keys, automatic=False):
        with self.lock:
            path = self.lineage(rid)
            parent, top = path[0], path[-1]
            cfg = self.policy(json.loads(top["policy"]))
            if parent["closed"] or parent["owner"]:
                raise ValueError("请先在电脑端续开会议。")
            if len(path) > 5 or (automatic and len(path) > cfg["depth"]):
                raise ValueError("已达到授权深度，请由用户调整主会议授权。")
            if len(self.tree(top["id"])) - 1 >= cfg["groups"]:
                raise ValueError("已达到本场子会议数量上限。")
            if not isinstance(title, str) or not 0 < len(title.strip()) <= 500:
                raise ValueError("请输入子会议要解决的问题（最多 500 字）。")
            if not isinstance(keys, list) or not keys:
                raise ValueError("请选择子会议成员。")
            members = [self.member(parent, k) for k in dict.fromkeys(keys)]
            model = parent["chair_model"] or members[0]["model"]
            cid = self.db.execute(
                """INSERT INTO meetings(title,source,members,created,space,sync_id,chair_model,
                chair_effort,material_refs,parent_id,policy) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    title.strip(),
                    parent["source"],
                    encode(members),
                    now_iso(),
                    parent["space"],
                    uuid4().hex,
                    model,
                    parent["chair_effort"],
                    encode(parent["material_refs"]),
                    rid,
                    encode(cfg),
                ),
            ).lastrowid
            context = "\n".join(
                t["speaker"] + "：" + t["text"] for t in self.turns(rid)
            )[-10000:]
            self.append(
                cid,
                "上级交办",
                "",
                parent["title"] + "\n" + context + "\n任务：" + title,
            )
            self.append(
                rid,
                "会议分工",
                "",
                f"子会议 #{cid} · {title} · " + "、".join(m["name"] for m in members),
            )
            return cid

    def task(self, rid, member, message, task_id=None, official=False, remote=False):
        if not isinstance(message, str) or not 0 < len(message.strip()) <= 6000:
            raise ValueError("请输入任务或追问（最多 6000 字）。")
        with self.lock:
            room = self.room(rid)
            if room["closed"] or room["owner"]:
                raise ValueError("请先在电脑会议中继续讨论。")
            history = []
            if task_id:
                task = self.db.one(
                    "SELECT * FROM meeting_tasks WHERE id=? AND room=?", (task_id, rid)
                )
                if not task or task_id in self.active_tasks:
                    raise ValueError("任务不存在或正在处理。")
                member, official, history = (
                    task["member"],
                    task["official"],
                    json.loads(task["messages"]),
                )
            m = self.member(room, member)
            if not task_id:
                task_id = self.db.execute(
                    "INSERT INTO meeting_tasks(room,member,official,messages) VALUES(?,?,?,'[]')",
                    (rid, member, int(official)),
                ).lastrowid
            self.active_tasks.add(task_id)
            history.append({"who": "交办", "text": message})
            self.db.execute(
                "UPDATE meeting_tasks SET messages=? WHERE id=?",
                (encode(history), task_id),
            )
        try:
            transcript = "\n".join(t["text"] for t in self.turns(rid))[-12000:]
            result = self.generate(
                rid,
                m["model"],
                f"你是{m['name']}。按任务作答，报告依据、分歧及对上级判断的影响。",
                room["title"]
                + "\n"
                + room["source"]
                + "\n"
                + transcript
                + "\n"
                + encode(history)[-32000:],
                remote=remote,
            )
            with self.lock:
                if self.room(rid)["generation"] != room["generation"]:
                    raise ValueError("会议已暂停，请重新交办。")
                history.append({"who": m["name"], "text": result.raw.strip()})
                self.db.execute(
                    "UPDATE meeting_tasks SET messages=? WHERE id=?",
                    (encode(history), task_id),
                )
                if official:
                    self.submit(rid, task_id, len(history) - 1)
        finally:
            with self.lock:
                self.active_tasks.discard(task_id)
        return task_id

    def submit(self, rid, tid, index):
        with self.lock:
            task = self.db.one(
                "SELECT * FROM meeting_tasks WHERE room=? AND id=?", (rid, tid)
            )
            if not task:
                raise ValueError("任务不存在。")
            history = json.loads(task["messages"])
            if (
                type(index) is not int
                or not 0 <= index < len(history)
                or history[index]["who"] == "交办"
            ):
                raise ValueError("请选择要提交的回复。")
            answer = history[index]
            text = f"任务 #{tid} · 回复 {index + 1}\n" + answer["text"]
            if not self.db.one(
                "SELECT 1 FROM meeting_turns WHERE room=? AND text=?", (rid, text)
            ):
                self.append(rid, answer["who"], "", text)

    def consider(self, rid, model, active, remote=False):
        """Delegate at most once per discussion round and include the result before summarising."""
        room = self.room(rid)
        cfg = self.policy(json.loads(self.lineage(rid)[-1]["policy"]))
        members = [{"key": m["key"], "name": m["name"]} for m in room["members"]]
        context = encode(
            dict(
                topic=room["title"],
                members=members,
                depth=len(self.lineage(rid)) - 1,
                limit=cfg["depth"],
                history=[t["text"] for t in self.turns(rid)][-8:],
            )
        )[-48000:]
        result = self.generate(
            rid,
            model,
            "判断是否需要独立核查。只返回 JSON 对象，action 为 finish、task（单人）或 child（多人）。"
            "附 question（具体问题）、members（候选 key 数组）。已有充分证据则 finish，避免重复拆同一问题。",
            context, remote=remote,
        )
        raw = (
            result.raw.strip()
            .removeprefix("```json").removeprefix("```")
            .removesuffix("```")
            .strip()
        )
        choice = json.loads(raw)
        if not isinstance(choice, dict):
            raise ValueError("主持未返回可识别的调度决定。")
        self.dispatch(rid, model, choice, active, remote=remote)

    def dispatch(self, rid, model, choice, active, remote=False):
        """Carry out the chair's decision: one member's task, or a sub-meeting that reports back."""
        room = self.room(rid)
        cfg = self.policy(json.loads(self.lineage(rid)[-1]["policy"]))
        with self.lock:
            if not active() or choice.get("action") == "finish":
                return
            keys = choice.get("members")
            question = choice.get("question")
            if not isinstance(keys, list) or not keys or not isinstance(question, str):
                raise ValueError("主持未完整说明交办问题和人选。")
            if choice["action"] == "child" and len(self.lineage(rid)) > cfg["depth"]:
                self.append(
                    rid,
                    "队长申请",
                    "",
                    f"申请更深一层讨论：{question}\n建议成员："
                    + "、".join(self.member(room, k)["name"] for k in keys),
                )
                raise ValueError("请查看拆会申请并决定授权或接管。")
            if choice["action"] == "child":
                cid = self.child(rid, question, keys, True)
                token = uuid4().hex
                self.chair.running[cid] = token
            elif choice["action"] != "task":
                raise ValueError("调度指令无效。")
        if choice["action"] == "task":
            self.task(rid, keys[0], question, official=True, remote=remote)
        else:
            self.chair.run(cid, model, remote, token, True)
            if not self.room(cid)["closed"]:
                raise ValueError("子会议待处理，收到汇报后可继续。")

    def lifecycle(self, rid, action, keep=False):
        with self.lock, self.db.transaction() as conn:
            row = conn.execute("SELECT * FROM meetings WHERE id=?", (rid,)).fetchone()
            if not row:
                raise ValueError("会议不存在。")
            if action == "restore":
                if (
                    row["parent_id"]
                    and conn.execute(
                        "SELECT deleted FROM meetings WHERE id=?", (row["parent_id"],)
                    ).fetchone()[0]
                ):
                    raise ValueError("请先恢复上级会议。")
                if row["deleted"]:
                    conn.execute(
                        "UPDATE meetings SET deleted='' WHERE deleted=?",
                        (row["deleted"],),
                    )
                return
            if row["deleted"]:
                return
            ids = [rid] if keep and action == "delete" else self.tree(rid)
            if keep and action == "delete":
                conn.execute(
                    "UPDATE meetings SET parent_id=NULL WHERE parent_id=?", (rid,)
                )
            batch = uuid4().hex
            for key in ids:
                self.chair.running.pop(key, None)
                if action == "delete":
                    conn.execute(
                        "UPDATE meetings SET deleted=?,generation=generation+1 WHERE id=? AND deleted=''",
                        (batch, key),
                    )
                    conn.execute(
                        "UPDATE meeting_requests SET done=1,error='会议已删除' WHERE room=? AND done=0",
                        (key,),
                    )
                else:
                    conn.execute(
                        "UPDATE meetings SET generation=generation+1 WHERE id=?", (key,)
                    )

    def action(self, rid, action, data, remote=False):
        if action in ("delete", "restore", "pause"):
            self.lifecycle(rid, action, data.get("keep") is True)
            return {"ok": True}
        room = self.room(rid)
        if room["owner"]:
            raise ValueError("请从承办设备处理。")
        if action == "policy":
            self.set_policy(rid, data)
        elif action == "resume":
            self.db.execute("UPDATE meetings SET closed=0,ended='' WHERE id=?", (rid,))
        elif action == "member":
            item = next(
                (m for m in self.library() if m["key"] == data.get("member")), None
            )
            if not item:
                raise ValueError("请选择成员。")
            with self.lock:
                room = self.room(rid)
                if rid in self.chair.running:
                    raise ValueError("请先暂停主持再调整成员。")
                if not any(m["key"] == item["key"] for m in room["members"]):
                    members = room["members"] + [
                        dict(
                            key=item["key"],
                            name=item["name"],
                            duty=item["brief"],
                            model=room["chair_model"] or room["members"][0]["model"],
                        )
                    ]
                    self.db.execute(
                        "UPDATE meetings SET members=? WHERE id=?",
                        (encode(members), rid),
                    )
        elif action == "child":
            cid = self.child(rid, data.get("text"), data.get("members"))
            return {"ok": True, "url": f"/meetings/{cid}"}
        elif action == "task":
            self.task(rid, data.get("member"), data.get("text"), data.get("task"), remote=remote)
        elif action == "submit":
            self.submit(rid, data.get("task"), data.get("index"))
        elif action == "report":
            self.report(rid)
        else:
            raise ValueError("未知操作。")
        return {"ok": True}
