#!/usr/bin/env python3
"""The two hooks that let a harness run go on without supervision.

A run lives in the folder its session was started in (the project folder), and
its records are in .harness/ there. A folder without .harness/STATUS.md has no
run: then both hooks say nothing and decide nothing, so the plugin can be
enabled everywhere. The only state they read is a small text header the
orchestrating session keeps at the top of .harness/STATUS.md:

    status: running | waiting | done
    session: <id of the session working on the project>
    phase: understand | discover | plan | build | verify | report
    next: <the very next thing to do, one line>

stop           A session whose project is `running` is sent back to work with
               its `next` line and the state of the checklist. It may stop
               when the project is `waiting` (paused from outside) or `done`,
               while background work is pending, or after stopping several
               times with nothing changing. A `done` project is held while
               its checklist (.harness/PLAN.md) still has an open item or
               tooling installed for it (`- [installed] ...` lines in
               .harness/TOOLING.md) has not been removed.

session-start  Tells a new, resumed or compacted session that it is working
               on the run of this folder and where to pick up, or that an
               unfinished run is here.

Standard library only. Any error lets the session stop: a broken hook must
never trap it. The files are written by hand by an agent, so they are read
forgivingly, and where a file is malformed the reading errs towards holding
the session: an open item seen where there is none can be corrected by the
session, a run that ends unnoticed cannot.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import sys
import tempfile
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]  # the plugin's own folder: read, never written
ROOT = Path(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())  # the project folder
SKILL = PLUGIN / "skills" / "harness"
PHASES = SKILL / "phases"
RESUME = "/harness:harness-resume"
PHASE_NAMES = ("understand", "discover", "plan", "build", "verify", "report")
HEADER_KEYS = ("status", "session", "phase", "next", "note")
OPEN, DONE, CLOSED = " ", "x", "-"  # `- [ ]` open, `- [x]` passed, `- [-]` closed without passing
SHOWN = 20  # entries listed in a message before "and N more"


def limit(name: str, default: int) -> int:
    """A positive whole number from the environment; anything else means the default."""
    raw = os.environ.get(name, "").strip()
    return int(raw) if raw.isascii() and raw.isdigit() and int(raw) > 0 else default


# Stops in a row with nothing changing: from STUCK_AT on, the session is told to
# change the plan instead of trying again; beyond IDLE_LIMIT it is let go.
STUCK_AT = limit("HARNESS_STUCK_STOPS", 3)
IDLE_LIMIT = limit("HARNESS_IDLE_STOPS", 10)


# ---------------------------------------------------------------- reading files

def read_text(path: Path, most: int = 8_000_000) -> str:
    """The start of a regular file as text, or '' (never a pipe, never an error)."""
    try:
        if not path.is_file():
            return ""
        with open(path, "rb") as stream:
            return stream.read(most).decode("utf-8-sig", errors="replace")
    except OSError:
        return ""


def split_lines(text: str) -> list[str]:
    return text.replace("\r\n", "\n").replace("\r", "\n").split("\n")


def without_comments(text: str) -> str:
    """The text with closed HTML comments removed (format examples live in them)."""
    parts, at = [], 0
    while True:
        start = text.find("<!--", at)
        end = text.find("-->", start + 4) if start != -1 else -1
        if end == -1:
            parts.append(text[at:])
            return "".join(parts)
        parts.append(text[at:start])
        at = end + 3


def outside_fences(lines: list[str]) -> tuple[list[tuple[int, str]], bool]:
    """(index, line) for the lines outside fenced code blocks, and whether a fence
    was still open at the end (then the file is malformed and the caller should
    not trust the fences)."""
    kept, fence = [], ""
    for index, line in enumerate(lines):
        marker = re.match(r"(`{3,}|~{3,})(.*)$", line.strip())
        if fence:
            if marker and marker.group(1)[0] == fence[0] and len(marker.group(1)) >= len(fence) \
                    and not marker.group(2).strip():
                fence = ""
            continue
        if marker and marker.group(1)[0] not in marker.group(2):  # not `inline code` on one line
            fence = marker.group(1)
            continue
        kept.append((index, line))
    return kept, bool(fence)


# ------------------------------------------------------------------- STATUS.md

def field(line: str) -> tuple[str, str] | None:
    """A `key: value` line of the header as (key, value), however it is decorated."""
    line = line.replace("​", "").replace("﻿", "").strip()
    line = re.sub(r"^(>\s*)+", "", line)
    line = re.sub(r"^[-*+]\s+", "", line)
    match = re.match(r"^([^:：]{1,40})[:：](.*)$", line)
    if not match:
        return None
    key = re.sub(r"[\s_-]+", " ", match.group(1).strip(" *_`\t")).lower()
    if not re.fullmatch(r"[a-z]+( [a-z]+){0,2}", key):
        return None
    key = {"session id": "session", "sessionid": "session"}.get(key, key)
    value = re.sub(r"^\*+\s*", "", match.group(2).strip())  # the rest of `**key:** value`
    if key in ("status", "session", "phase"):
        value = value.strip(" *_`\"'")
    if key in ("status", "session"):
        value = (value.split() or [""])[0].strip("*_`\"'.,;()|")
    if key == "status":
        value = value.lower()
    return key, value


def header(lines: list[str]) -> list[tuple[int, str, str]]:
    """(line index, key, value) for the fields of the header: the first block of
    `key: value` lines that has one of the known keys. Blank lines, a title,
    fence markers and `---` around it are tolerated; the first other line after
    it ends it, so the notes below are never taken for fields."""
    found: list[tuple[int, str, str]] = []
    skipped = 0
    for index, raw in enumerate(lines):
        line = raw.strip()
        if not line or line.startswith(("```", "~~~")) or re.fullmatch(r"-{3,}", line):
            continue
        parsed = field(raw)
        if found:
            if parsed is None:
                break
            if parsed[0] in HEADER_KEYS:
                found.append((index, *parsed))
            continue
        if parsed and parsed[0] in HEADER_KEYS:
            found.append((index, *parsed))
            continue
        skipped += 1  # a title or an introduction before the header
        if skipped > 10 or re.match(r"#{2,}", line):
            break
    return found


def read_status(project: Path) -> dict:
    """The header fields of STATUS.md, the first occurrence of each."""
    fields: dict = {}
    text = read_text(project / ".harness" / "STATUS.md", 262_144)
    for _index, key, value in header(split_lines(text)):
        fields.setdefault(key, value)
    return fields


def projects() -> list[tuple[Path, dict]]:
    """The run of this folder, if it has one: a list of one or none."""
    try:
        status = read_status(ROOT)
    except Exception:  # noqa: BLE001 - unreadable records are no run to hold a session for
        status = {}
    return [(ROOT, status)] if status else []


def write_whole(path: Path, data: bytes) -> bool:
    """Replace a file in one step, so a reader or a second writer never sees half of it."""
    try:
        handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    except OSError:
        try:  # the folder is read-only; the file itself may still be writable
            path.write_bytes(data)
            return True
        except OSError:
            return False
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(data)
        if path.exists():
            os.chmod(temporary, stat.S_IMODE(path.stat().st_mode))
            if not os.access(path, os.W_OK):
                raise PermissionError(path)  # a read-only file stays as its owner left it
        os.replace(temporary, path)
        return True
    except OSError:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        return False


def set_waiting(project: Path, note: str) -> bool:
    """Mark the project `waiting` in its header, leaving everything below the
    header exactly as it was. False when the file could not be rewritten."""
    try:
        target = (project / ".harness" / "STATUS.md").resolve()  # a symlink stays a symlink
        text = target.read_bytes().decode("utf-8", errors="surrogateescape")
        newline = "\r\n" if "\r\n" in text else "\n"
        lines = split_lines(text)
        fields = header(lines)
        at = next((index for index, key, _value in fields if key == "status"), None)
        if at is None:
            return False
        noted = next((index for index, key, _value in fields if key == "note"), None)
        lines[at] = "status: waiting"
        if noted is None:
            lines.insert(at + 1, f"note: {note}")
        else:
            lines[noted] = f"note: {note}"
        return write_whole(target, newline.join(lines).encode("utf-8", errors="surrogateescape"))
    except (OSError, ValueError):
        return False


# --------------------------------------------------------------------- PLAN.md

BOX = re.compile(r"^ ?(?:[-*+]|\d+[.)])\s*\[[ \t ]*([xX✓✔~-]?)[ \t ]*\](?!\()\s*(.*)$")
HEADING = re.compile(r"^\s{0,3}(#{1,6})\s*(.*?)[\s#]*$")
MARKS = {"": OPEN, "x": DONE, "✓": DONE, "✔": DONE, "-": CLOSED, "~": CLOSED}
CHECKLIST, CHANGES = ("checklist", "체크리스트"), ("changes", "변경")


def section(line: str) -> tuple[int, str] | None:
    """(level, title in lower case) when the line is a heading."""
    match = HEADING.match(line)
    if match:
        level, text = len(match.group(1)), match.group(2)
    else:
        bold = re.fullmatch(r"\s*\*\*(.+?)\*\*:?\s*", line)  # a bold line used as a heading
        if not bold:
            return None
        level, text = 2, bold.group(1)
    return level, re.sub(r"^[\d.)\s]+", "", text).strip(" :*_`").lower()


def items_of(lines: list[tuple[int, str]]) -> list[tuple[str, str, str]]:
    named = any((found := section(line)) and found[1].startswith(CHECKLIST) for _i, line in lines)
    inside, level, items = not named, 0, []
    for _index, line in lines:
        heading = section(line)
        if heading:
            if heading[1].startswith(CHECKLIST):
                inside, level = True, heading[0]
            elif named and inside and (heading[0] < level or heading[1].startswith(CHANGES)):
                inside = False
            continue
        match = BOX.match(re.sub(r"^(>\s*)+", "", line)) if inside else None
        if match:
            ident, _, title = match.group(2).strip().partition(" ")
            ident = ident.strip("*_`").rstrip(":.") or "?"
            items.append((MARKS[match.group(1).lower()], ident, title.strip()))
    return items


def checklist(project: Path) -> list[tuple[str, str, str]]:
    """The items of PLAN.md's checklist as (mark, id, title): the top-level
    checkboxes from the heading `## Checklist` down to `## Changes`. Without
    such a heading, every top-level checkbox in the file."""
    lines = split_lines(without_comments(read_text(project / ".harness" / "PLAN.md")))
    kept, unclosed = outside_fences(lines)
    items = [] if unclosed else items_of(kept)
    if not items:  # an unclosed fence, or a checklist pasted inside one: do not trust the fences
        items = items_of(list(enumerate(lines)))
    return items


def summary(project: Path) -> dict:
    """A project's state as other tools need it (the unattended runner uses this)."""
    items = checklist(project)
    return {
        **read_status(project),
        "items": [[mark, ident] for mark, ident, _title in items],
        "open": sum(mark == OPEN for mark, _i, _t in items),
        "done": sum(mark == DONE for mark, _i, _t in items),
        "closed": sum(mark == CLOSED for mark, _i, _t in items),
    }


def progress(project: Path) -> str:
    """One line on the checklist, or '' when there is none yet."""
    items = checklist(project)
    if not items:
        return ""
    still_open = [f"{ident} {title}".strip() for mark, ident, title in items if mark == OPEN]
    closed = sum(mark == CLOSED for mark, _i, _t in items)
    line = f"checklist {sum(mark == DONE for mark, _i, _t in items)}/{len(items)} ticked"
    if closed:
        line += f", {closed} closed without passing"
    return line + (f"; first open item: {still_open[0][:200]}" if still_open else "; nothing open")


# ------------------------------------------------------------------ TOOLING.md

def installed_tooling(project: Path) -> list[str]:
    """Things the harness installed for this project and has not removed yet."""
    lines = split_lines(without_comments(read_text(project / ".harness" / "TOOLING.md")))
    kept, unclosed = outside_fences(lines)
    found = []
    for _index, line in (list(enumerate(lines)) if unclosed else kept):
        text = line.strip()
        if text.startswith("~~"):  # a struck-through line is history
            continue
        text = re.sub(r"^(>\s*)+", "", text)
        text = re.sub(r"^([-*+]|\d+[.)])\s*", "", text)
        text = re.sub(r"^\[[ xX]\]\s*", "", text).lstrip("*_` ")
        match = re.match(r"\[\s*installed\s*\]\s*(.*)$", text, flags=re.IGNORECASE)
        if not match:
            continue
        rest = match.group(1).lstrip("*_` ")
        legend = rest.startswith(("=", "->", "→", ":")) or not rest.strip(". ")
        placeholder = re.search(r"<[A-Za-z][^<>]{0,40}>", rest)
        if legend or placeholder or "~~" in rest or "[removed]" in rest.lower():
            continue  # an explanation of the format, an example, or an entry already struck out
        found.append(f"[installed] {rest}")
    return found


# ----------------------------------------------------------- counting idle stops

# `.hook` is where the idle count below is kept and `.runs` where an unattended
# runner logs its sessions: both change at every stop, whatever the session did.
UNWALKED = {".git", ".venv", "node_modules", "__pycache__", ".pytest_cache", ".ruff_cache",
            ".mypy_cache", ".hook", ".runs"}


def fingerprint(project: Path) -> str:
    """Changes when the project changes: the content of the records, and the
    size and time of every other file. Writing a record again with the same
    content is not a change, and neither is one file with a clock far ahead."""
    digest = hashlib.sha1()
    records = os.path.join(project, ".harness")
    seen = 0
    for folder, folders, files in os.walk(project):
        folders[:] = sorted(name for name in folders if name not in UNWALKED)
        for name in sorted(files):
            path = os.path.join(folder, name)
            try:
                info = os.lstat(path)
            except OSError:
                continue
            seen += 1
            digest.update(os.path.relpath(path, project).encode("utf-8", "surrogateescape"))
            if folder == records and stat.S_ISREG(info.st_mode) and info.st_size <= 2_000_000:
                try:
                    with open(path, "rb") as stream:
                        digest.update(stream.read())
                    continue
                except OSError:
                    pass
            digest.update(f"|{info.st_size}|{info.st_mtime_ns}|".encode())
        if seen > 200_000:
            break  # a huge tree: what was seen is enough to notice ordinary work
    return digest.hexdigest()


def idle_count(session: str, project: Path) -> int | None:
    """How many stops in a row found the project unchanged. None when the count
    cannot be kept anywhere: then nothing may be held, because without a count
    a stuck session would be held for ever."""
    name = hashlib.sha1(session.encode("utf-8", "surrogateescape")).hexdigest()[:20] + ".json"
    marker = fingerprint(project)
    fallback = Path(tempfile.gettempdir()) / f"harness-sessions-{os.getuid()}"
    key = str(project)
    for folder in (project / ".harness" / ".hook", fallback):
        path = folder / name
        try:
            stored = json.loads(path.read_text()) if path.is_file() else {}
        except (OSError, ValueError):
            stored = {}
        if not isinstance(stored, dict):
            stored = {}
        previous = stored.get(key)
        previous = previous if isinstance(previous, dict) else {}
        earlier = previous.get("idle")
        earlier = earlier if isinstance(earlier, int) and not isinstance(earlier, bool) else 0
        count = earlier + 1 if previous.get("marker") == marker else 1
        stored[key] = {"marker": marker, "idle": count}
        try:
            folder.mkdir(parents=True, exist_ok=True)
            if write_whole(path, json.dumps(stored).encode()):
                return count
        except OSError:
            pass
    return None


# -------------------------------------------------------------------- messages

def guide(phase: str) -> Path:
    word = re.match(r"[^a-z]*([a-z]+)", str(phase).lower())
    name = word.group(1) if word else ""
    if name in PHASE_NAMES and (PHASES / f"{name}.md").is_file():
        return PHASES / f"{name}.md"
    return SKILL / "SKILL.md"


def listed(entries: list[str], joiner: str) -> str:
    shown = [entry[:300] for entry in entries[:SHOWN]]
    if len(entries) > SHOWN:
        shown.append(f"... and {len(entries) - SHOWN} more")
    return joiner.join(shown)


def describe(project: Path, status: dict) -> str:
    text = (
        f"the harness run in {project} - status {status.get('status') or '?'}, "
        f"phase {str(status.get('phase') or '?')[:80]}, "
        f"next: {str(status.get('next') or '(not recorded)')[:600]}"
    )
    done = progress(project)
    return f"{text} ({done})" if done else text


def judge(session: str, project: Path, status: dict, work_pending: bool) -> tuple[str, str] | None:
    """What one project means for a session that wants to stop: ("block", reason)
    sends it back to work, ("note", message) lets it go with a message, None
    means the project does not hold it."""
    state = status.get("status", "")
    if state == "waiting":
        return None
    items = checklist(project) if state == "done" else []
    unticked = [f"{ident} {title}".strip() for mark, ident, title in items if mark == OPEN]
    leftovers = installed_tooling(project) if state == "done" else []
    if state == "done" and not leftovers and not unticked:
        return None
    if work_pending:
        return None  # waiting for work that will wake the session up again
    name = f"the harness run in {project}"
    status_file = project / ".harness" / "STATUS.md"
    idle = idle_count(session, project)
    if idle is None:
        return ("note", f"[harness] {name} is not finished, but the hook has no "
                        "writable place to count idle stops, so it does not hold the session. "
                        f"Typing {RESUME} continues it.")
    if idle > IDLE_LIMIT:
        if state != "done":
            recorded = set_waiting(project, f"stopped {IDLE_LIMIT} times with nothing changing")
            return ("note", f"[harness] {name}: the session stopped {IDLE_LIMIT} times "
                            "with nothing changing, so it is no longer held"
                            + (" and the run is set to `waiting`. " if recorded else
                               f" (the status in {status_file} could not be rewritten). ")
                            + f"Typing {RESUME} continues it.")
        message = f"[harness] {name} is marked done, but "
        if unticked:
            message += f"{len(unticked)} checklist item(s) are still open: " + listed(unticked, "; ")
        if leftovers:
            message += (" and " if unticked else "") + (
                "tooling installed for it was NOT removed: " + listed(leftovers, "; "))
        return ("note", message)
    if unticked:
        return ("block", f"[harness] {name} is marked done, but its checklist "
                         f"({project / '.harness' / 'PLAN.md'}) still has open items:\n- "
                         + listed(unticked, "\n- ")
                         + "\nThe run is finished only when no item is open. Set `status: "
                         "running`, then do each open item and tick it. An item that cannot "
                         "pass in this run is not ticked and not deleted: close it as the plan "
                         "guide says (`- [-]` with a `closed:` line saying what was tried and "
                         "why), and the report lists it as still open.")
    if leftovers:
        return ("block", f"[harness] {name} is done, but tooling installed for it is "
                         "still present and must be removed before you stop:\n- "
                         + listed(leftovers, "\n- ")
                         + "\nRemove each one, confirm it is gone, and change its line in "
                         f"{project / '.harness' / 'TOOLING.md'} from `[installed]` to `[removed]`.")
    reason = (
        f"[harness] {describe(project, status)}\n"
        "The run is not finished, so do not stop. Continue from `next`. "
        f"Guide for this phase: {guide(status.get('phase', ''))} "
        f"(read it if it is not in your context); state: {status_file}.\n"
        "Nobody is there to ask: whatever is open, decide it, record the "
        "decision and its reason, and go on. The run ends only with "
        "`status: done`, after the report, with no checklist item open."
    )
    if state != "running":
        reason += (
            f"\nThe status line of {status_file} reads `{state[:40]}`. The hooks and the "
            "runner understand only `running`, `waiting` and `done`: write `status: running` "
            "while the work goes on."
        )
    if idle >= STUCK_AT:
        reason += (
            f"\nYou have now stopped {idle} times with nothing changing in the "
            "project. Do not try the same thing again and do not wait for anyone. "
            "If the current item cannot be done as written, change the plan: split "
            "it, replace it, route around the obstacle, or close it as not achieved "
            "(`- [-]`), noting why under \"Changes\" and in ISSUES.md, then take the "
            "next item. If nothing is left that can be done, write the report, "
            "which says plainly what was not achieved, and set `status: done`."
        )
    return ("block", reason)


def stop(payload: dict) -> dict | None:
    session = payload.get("session_id")
    if not isinstance(session, str) or not session.strip():
        return None
    session = session.strip()
    work_pending = any(isinstance(payload.get(key), list) and payload.get(key)
                       for key in ("background_tasks", "session_crons"))
    block, notes = None, []
    for project, status in projects():
        if status.get("session") != session:
            continue
        try:
            verdict = judge(session, project, status, work_pending)
        except Exception as exc:  # noqa: BLE001 - one broken project must not decide for the rest
            verdict = ("note", f"[harness] the harness run in {project} could not be checked "
                               f"({type(exc).__name__}: {exc}); it does not hold the session.")
        if verdict and verdict[0] == "block":
            block = block or verdict[1]
        elif verdict:
            notes.append(verdict[1])
    if block:
        return {"decision": "block", "reason": "\n".join([block, *notes])}
    return {"systemMessage": "\n".join(notes)} if notes else None


def session_start(payload: dict) -> dict | None:
    session = payload.get("session_id")
    lines = []
    for project, status in projects():
        try:
            state = status.get("status", "")
            if status.get("session") == session and state not in ("waiting", "done"):
                index = project / ".harness" / "INDEX.md"
                lookup = (
                    f" Where everything else is, is in {index}: search it (grep) and open "
                    "the one place it names, instead of reading the records and the code again."
                    if index.is_file() else ""
                )
                lines.append(
                    f"This session is working on {describe(project, status)}. Read "
                    f"{project / '.harness' / 'STATUS.md'} and {guide(status.get('phase', ''))} "
                    f"(and the rules of every run, {SKILL / 'RULES.md'}, if they are not in "
                    f"your context), then continue without asking the user.{lookup}"
                )
            elif state != "done":
                # For a session that only happens to be in this folder: the run is not its
                # work, and a run is costly, so it is taken up only when the user says so.
                lines.append(f"Unfinished: {describe(project, status)}. It is not this session's "
                             "work: do not continue it on your own, and answer what the user asks "
                             f"as usual. The user continues it, or sees where it stands, by typing "
                             f"{RESUME} (that skill runs only when typed).")
            leftovers = installed_tooling(project)
            if leftovers:
                # Whatever the state: an interrupted run must not leave a plugin behind unnoticed.
                has = "is done but" if state == "done" else "still has"
                lines.append(
                    f"The harness run in {project} {has} tooling the harness installed for it; it is "
                    "to be removed as soon as the work that needed it is over (the removal "
                    "command is on each line of its .harness/TOOLING.md): " + listed(leftovers, "; ")
                )
        except Exception as exc:  # noqa: BLE001 - one broken project must not hide the others
            lines.append(f"The harness run in {project} could not be read ({type(exc).__name__}).")
    if not lines:
        return None  # no run here, or a finished one: nothing to say
    return {
        "hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "additionalContext": "[harness] " + "\n".join(lines),
        }
    }


def main() -> int:
    event = (sys.argv[1] if len(sys.argv) > 1 else "").lower().replace("_", "-")
    try:
        raw = sys.stdin.buffer.read().decode("utf-8-sig", errors="replace").strip()
        # The first JSON value is the payload; anything after it is ignored.
        payload = json.JSONDecoder().raw_decode(raw)[0] if raw else {}
        if not isinstance(payload, dict):
            payload = {}
        if event == "stop":
            output = stop(payload)
        elif event in ("session-start", "sessionstart"):
            output = session_start(payload)
        else:
            output = None
        if output is not None:
            # Bytes, not text: the output must not depend on the locale, and a file
            # name that is not valid UTF-8 must not make the hook fail.
            data = json.dumps(output, ensure_ascii=False).encode("utf-8", "replace")
            sys.stdout.buffer.write(data + b"\n")
            sys.stdout.buffer.flush()
    except Exception as exc:  # noqa: BLE001 - never trap the session
        try:
            message = f"harness hook ({event}): {type(exc).__name__}: {exc}\n"
            sys.stderr.buffer.write(message.encode("utf-8", "replace"))
        except Exception:  # noqa: BLE001
            pass
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
