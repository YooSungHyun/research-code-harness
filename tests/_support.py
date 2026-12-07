"""Shared helpers for the harness's own tests (standard library only)."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True  # keep __pycache__ out of hooks/

ROOT = Path(__file__).resolve().parent.parent
HOOK = ROOT / "hooks" / "harness_hook.py"
RUNNER = ROOT / "scripts" / "run.sh"
BROWSE = ROOT / "skills" / "harness-browser" / "scripts" / "browse.py"
SKILLS = ROOT / "skills"
AGENTS = ROOT / "agents"
PHASES = SKILLS / "harness" / "phases"
RULES = SKILLS / "harness" / "RULES.md"  # the rules of every run: what CLAUDE.md was before the plugin


def load_hook():
    spec = importlib.util.spec_from_file_location("harness_hook", HOOK)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_hook(root: Path, event: str, payload, env: dict | None = None):
    """Run the hook as Claude Code does. Returns (exit code, parsed stdout or None, stderr)."""
    data = payload if isinstance(payload, str) else json.dumps(payload)
    proc = subprocess.run(
        [sys.executable, "-B", str(HOOK), event],
        input=data, capture_output=True, text=True, timeout=60,
        env={**os.environ, "CLAUDE_PROJECT_DIR": str(root), **(env or {})},
    )
    out = proc.stdout.strip()
    return proc.returncode, (json.loads(out) if out else None), proc.stderr


def make_project(root: Path, status: str | None = None,
                 plan: str | None = None, tooling: str | None = None) -> Path:
    """The records of a run in `root`: a run lives in the folder it was started in."""
    project = root
    (project / ".harness").mkdir(parents=True, exist_ok=True)
    if status is not None:
        (project / ".harness" / "STATUS.md").write_text(status)
    if plan is not None:
        (project / ".harness" / "PLAN.md").write_text(plan)
    if tooling is not None:
        (project / ".harness" / "TOOLING.md").write_text(tooling)
    return project


def header(status="running", session="S1", phase="build", nxt="S1 do it") -> str:
    return f"status: {status}\nsession: {session}\nphase: {phase}\nnext: {nxt}\n"


def frontmatter(path: Path) -> dict:
    """The `key: value` pairs of a markdown file's frontmatter (flat keys only)."""
    lines = path.read_text().splitlines()
    assert lines and lines[0] == "---", f"{path}: no frontmatter"
    end = lines.index("---", 1)
    fields, key = {}, None
    for line in lines[1:end]:
        if line.startswith((" ", "\t", "-")) and key:
            fields[key] = (fields[key] + " " + line.strip()).strip()
            continue
        key, _, value = line.partition(":")
        key = key.strip()
        fields[key] = value.strip()
    return fields


def fenced_blocks(path: Path, language: str | None = None) -> list[str]:
    """Contents of the fenced code blocks in a markdown file."""
    blocks, current, lang = [], None, None
    for line in path.read_text().splitlines():
        stripped = line.strip()
        if stripped.startswith("```"):
            if current is None:
                current, lang = [], stripped[3:].strip()
            else:
                if language is None or lang == language:
                    blocks.append("\n".join(current))
                current = None
            continue
        if current is not None:
            current.append(line)
    return blocks
