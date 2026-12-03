#!/usr/bin/env python3
"""Cross-platform installer for CoMind's bundled pi resources (skills + MCP bridges).

Idempotent and safe on both Linux/macOS and Windows:
- Installs each `skills/<name>/SKILL.md` directory via staging + swap (never loses existing skills).
- Registers `codex` and `agy` MCP bridges in `<PI_AGENT_DIR>/mcp.json` using atomic write,
  backing up corrupt `mcp.json` to `mcp.json.bak` instead of wiping user config, and
  repairing stale bridge script paths when an install moves.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

BRIDGES = {
    "codex": (
        "codex_bridge.py",
        "本机 Codex 桥接：把结构化 brief 交给更强的模型处理（长任务）",
    ),
    "agy": (
        "agy_bridge.py",
        "本机 Antigravity（agy / Gemini 系）桥接（长任务）",
    ),
}


def default_pi_agent_dir() -> Path:
    explicit = os.environ.get("PI_CODING_AGENT_DIR")
    if explicit:
        return Path(explicit)
    data_dir = os.environ.get("SMM_DATA_DIR")
    if data_dir:
        return Path(data_dir) / "pi-agent"
    if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        return Path(os.environ["LOCALAPPDATA"]) / "CoMind" / "pi-agent"
    return Path.home() / ".comind" / "pi-agent"


def default_app_dir() -> Path:
    if os.environ.get("SMM_APP_DIR"):
        return Path(os.environ["SMM_APP_DIR"])
    repo_root = Path(__file__).resolve().parent.parent
    if (repo_root / "skills").is_dir() or (repo_root / "mcp").is_dir():
        return repo_root
    return Path.home() / ".comind" / "app"


def _atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as f:
            tmp_path = Path(f.name)
            f.write(content)
        os.replace(tmp_path, path)
    except Exception:
        if tmp_path is not None:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
        raise


def _install_skill_dir(src: Path, dest: Path) -> None:
    parent = dest.parent
    parent.mkdir(parents=True, exist_ok=True)
    pid = os.getpid()
    staging = parent / f".{dest.name}.new.{pid}"
    backup = parent / f".{dest.name}.bak.{pid}"
    shutil.rmtree(staging, ignore_errors=True)
    shutil.rmtree(backup, ignore_errors=True)
    shutil.copytree(src, staging)
    moved_old = False
    try:
        if dest.exists():
            os.replace(dest, backup)
            moved_old = True
        os.replace(staging, dest)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        if moved_old and backup.exists() and not dest.exists():
            try:
                os.replace(backup, dest)
            except OSError:
                pass
        raise
    else:
        if moved_old:
            shutil.rmtree(backup, ignore_errors=True)


def install_resources(
    app_dir: Path,
    pi_agent_dir: Path | None = None,
    python_cmd: str | None = None,
) -> dict:
    app_dir = Path(app_dir)
    agent_dir = Path(pi_agent_dir) if pi_agent_dir is not None else default_pi_agent_dir()
    if not app_dir.is_dir():
        return {"ok": True, "skipped": True, "skills": [], "mcp": [], "warnings": [f"APP_DIR missing: {app_dir}"]}

    warnings: list[str] = []
    installed_skills: list[str] = []

    # 1. Install skills
    skills_root = app_dir / "skills"
    if skills_root.is_dir():
        for src in sorted(skills_root.iterdir()):
            if not src.is_dir() or not (src / "SKILL.md").is_file():
                continue
            dest = agent_dir / "skills" / src.name
            _install_skill_dir(src, dest)
            installed_skills.append(src.name)

    # 2. Register MCP bridges in mcp.json
    registered_mcp: list[str] = []
    mcp_dir = app_dir / "mcp"
    if mcp_dir.is_dir():
        mcp_json = agent_dir / "mcp.json"
        cfg: dict = {}
        skip_mcp = False
        if mcp_json.is_file():
            try:
                raw_cfg = json.loads(mcp_json.read_text(encoding="utf-8"))
                if not isinstance(raw_cfg, dict):
                    raise ValueError("mcp.json root must be a JSON object")
                cfg = raw_cfg
            except Exception as exc:
                bak = agent_dir / "mcp.json.bak"
                try:
                    shutil.copy2(mcp_json, bak)
                    warnings.append(f"mcp.json invalid ({exc}); backed up to {bak} and skipped modification")
                except OSError as copy_exc:
                    warnings.append(f"mcp.json invalid ({exc}); backup failed ({copy_exc}), skipped modification")
                skip_mcp = True

        if not skip_mcp:
            servers = cfg.get("mcpServers")
            if servers is None:
                servers = {}
                cfg["mcpServers"] = servers
            elif not isinstance(servers, dict):
                warnings.append("mcp.json 'mcpServers' is not an object; skipped modification")
                skip_mcp = True

        if not skip_mcp:
            default_cmd = python_cmd or (sys.executable if os.name == "nt" else "python3")
            for name, (script, desc) in BRIDGES.items():
                script_path = mcp_dir / script
                if not script_path.is_file():
                    continue
                existing = servers.get(name)
                if existing is not None and not isinstance(existing, dict):
                    warnings.append(f"mcp.json entry '{name}' is not an object; skipped")
                    continue
                entry = dict(existing) if isinstance(existing, dict) else {}
                cur_cmd = entry.get("command")
                if not isinstance(cur_cmd, str) or not cur_cmd.strip():
                    entry["command"] = default_cmd
                elif os.name == "nt" and cur_cmd.strip() == "python3":
                    entry["command"] = default_cmd

                cur_args = entry.get("args")
                needs_args_repair = (
                    not isinstance(cur_args, list)
                    or not cur_args
                    or not isinstance(cur_args[0], str)
                    or not Path(cur_args[0]).is_file()
                )
                if needs_args_repair:
                    entry["args"] = [str(script_path)]

                entry.setdefault("timeout", 1800)
                entry.setdefault("description", desc)
                servers[name] = entry
                registered_mcp.append(name)

            if registered_mcp:
                _atomic_write_text(mcp_json, json.dumps(cfg, ensure_ascii=False, indent=2) + "\n")

    return {
        "ok": True,
        "skipped": False,
        "skills": installed_skills,
        "mcp": registered_mcp,
        "warnings": warnings,
        "pi_agent_dir": str(agent_dir),
    }


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    app_dir = Path(args[0]) if args else default_app_dir()
    res = install_resources(app_dir)
    for w in res["warnings"]:
        print(f"[pi-resources] WARN: {w}", file=sys.stderr)
    if res.get("skipped"):
        return 0
    if res["skills"]:
        print(f"[pi-resources] Installed {len(res['skills'])} skill(s) -> {Path(res['pi_agent_dir']) / 'skills'}")
    if res["mcp"]:
        print("[pi-resources] MCP registered: " + ", ".join(res["mcp"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
