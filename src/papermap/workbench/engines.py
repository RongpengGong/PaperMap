"""Which outside agents the workbench can drive, and how to start them over ACP."""
from __future__ import annotations

import os
import shlex
import shutil
import sys
from pathlib import Path

ENGINES = {
    "dsh": {"label": "DeepSeek Harness", "exe": "dsh", "args": ["--profile", "acp"], "sandbox": "builtin",
            "install": "npm install -g @deepseek-ai/dsh"},
    "agy": {"label": "Antigravity", "exe": "agy", "args": ["acp", "--sandbox"], "sandbox": "builtin",
            "install": "https://antigravity.google"},
    "custom": {"label": "自定义 ACP 命令", "exe": None, "args": [], "sandbox": "unknown", "install": ""},
}


def _find(name: str) -> str | None:
    exe = name + (".exe" if os.name == "nt" else "")
    found = shutil.which(exe)
    if found:
        return found
    home = Path.home()
    for d in (home / ".local/bin", home / ".gemini/bin", Path("/opt/homebrew/bin"), Path("/usr/local/bin"),
              home / ".npm-global/bin"):
        p = d / exe
        if p.is_file() and os.access(p, os.X_OK):
            return str(p)
    return None


def custom_command(config) -> str:
    return str((config.raw.get("workbench") or {}).get("custom_command") or "").strip()


def argv(config, engine: str) -> list[str] | None:
    """The command line, or None when the engine is not installed / not set up."""
    spec = ENGINES.get(engine)
    if spec is None:
        return None
    if engine == "custom":
        cmd = custom_command(config)
        if not cmd:
            return None
        parts = shlex.split(cmd, posix=os.name != "nt")
        exe = _find(parts[0]) if not os.path.isabs(parts[0]) else parts[0]
        return [exe, *parts[1:]] if exe else None
    exe = _find(spec["exe"])
    return [exe, *spec["args"]] if exe else None


def available(config) -> list[dict]:
    out = []
    for key, spec in ENGINES.items():
        out.append({"id": key, "label": spec["label"], "ready": argv(config, key) is not None,
                    "sandbox": spec["sandbox"], "install": spec["install"],
                    "command": custom_command(config) if key == "custom" else ""})
    return out


def shim_dir(config) -> Path:
    """A folder with a `papermap` command for the agent's shell, pointing at this installation."""
    d = config.data_dir / "workbench" / "bin"
    d.mkdir(parents=True, exist_ok=True)
    frozen = getattr(sys, "frozen", False)
    if os.name == "nt":
        target = f'"{sys.executable}"' + ("" if frozen else " -m papermap")
        (d / "papermap.cmd").write_text(f"@echo off\r\n{target} %*\r\n", "utf-8")
    else:
        target = shlex.quote(sys.executable) + ("" if frozen else " -m papermap")
        script = d / "papermap"
        text = f"#!/bin/sh\nexec {target} \"$@\"\n"  # the library comes from $PAPERMAP_CONFIG
        if not script.exists() or script.read_text("utf-8") != text:
            script.write_text(text, "utf-8")
            script.chmod(0o755)
    return d


def environment(config, engine: str) -> dict[str, str]:
    env = dict(os.environ)
    env["PATH"] = str(shim_dir(config)) + os.pathsep + env.get("PATH", "")
    # Agents run from a GUI app get a minimal PATH; add the usual tool folders.
    for extra in ("/opt/homebrew/bin", "/usr/local/bin", str(Path.home() / ".local/bin")):
        if extra not in env["PATH"].split(os.pathsep) and Path(extra).is_dir():
            env["PATH"] += os.pathsep + extra
    if config.path:
        env["PAPERMAP_CONFIG"] = str(config.path)
    if engine == "dsh" and not env.get("DEEPSEEK_API_KEY"):
        eff = config.effective_llm()
        if eff.get("provider") == "deepseek" and eff.get("api_key"):
            env["DEEPSEEK_API_KEY"] = eff["api_key"]  # reuse the key the user gave PaperMap
    return env


def _values(option: dict) -> list[tuple[str, str]]:
    """(group, value) for every choice of a select option, flattening ACP option groups."""
    out = []
    for item in option.get("options") or []:
        if isinstance(item, dict) and "options" in item:
            out += [(str(item.get("group") or item.get("name") or ""), str(x.get("value"))) for x in item["options"]]
        elif isinstance(item, dict):
            out.append(("", str(item.get("value"))))
    return out


def defaults(engine: str, config_options: list, env: dict[str, str]) -> dict[str, str]:
    """Choices that make an engine work out of the box. DeepSeek Harness defaults to its official API
    route, which needs DEEPSEEK_API_KEY; without one, prefer a route the user signed in to."""
    if engine != "dsh" or env.get("DEEPSEEK_API_KEY"):
        return {}
    model = next((o for o in config_options or [] if o.get("id") == "model"), None)
    if not model:
        return {}
    current = str(model.get("currentValue") or "")
    vals = _values(model)
    if not any(v == current and g == "deepseek-official" for g, v in vals):
        return {}
    other = next((v for g, v in vals if g and g != "deepseek-official"), None)
    return {"model": other} if other else {}
