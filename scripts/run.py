#!/usr/bin/env python3
"""Run a request through the harness unattended, and keep it going until done.

Start it in the folder the work is for. A run lives in the folder it was
started in: its records are in .harness/ there, and so are the logs.

    <harness>/scripts/run.sh "what to build or research"   start a run here (or go on
                                                           with the unfinished one the
                                                           request is about)
    <harness>/scripts/run.sh --resume                      continue the run of this folder
    <harness>/scripts/run.sh -- "-a request that starts with a dash"

Leave it running (in tmux, say) and come back later. Each round is one headless
Claude Code session. A session can end before the run is finished (a usage
limit, a crash, a network restart); the runner then waits and starts a new
session that resumes the run from its records. It stops when the run's status
is `done`.

The sessions load the harness from the folder this script is in (--plugin-dir),
so it does not have to be installed as a plugin, and they get the permission
rules of the harness's own .claude/settings.json: no sudo, no reading of a
.env. Nothing there holds back a push: that a run never pushes is a rule of
skills/harness/RULES.md.

Environment (whole numbers of seconds unless said otherwise):
  HARNESS_PERMISSION_MODE  permission mode of the sessions (default: auto). A
                           mode that prompts would stall an unattended run.
  HARNESS_RETRY_WAIT       wait after a session that ended almost at once or
                           changed nothing, doubling up to an hour while that
                           keeps happening (default: 600)
  HARNESS_MAX_SESSIONS     give up after this many sessions (default: 200)
  HARNESS_SESSION_TIMEOUT  end a session that runs longer than this; 0 = never
                           (default: 0, because a long experiment makes any
                           limit unsafe)
  HARNESS_CLAUDE           the claude executable: a path or a name on PATH
                           (default: claude)
  ANTHROPIC_API_KEY        when set, the sessions are billed to this API key
                           instead of your Claude subscription
  HARNESS_EFFORT           reasoning effort of the sessions and of the agents
                           they start: low, medium, high, xhigh or max
                           (default: high). `inherit` passes nothing, so your
                           own Claude Code setting applies.

Exit codes:
  0  the run is done
  1  the runner itself failed (the message says how)
  2  wrong usage, or a setup that can never work (no claude executable, ...)
  3  the run's records disappeared, or another runner is on this folder
  4  stalled: 5 sessions in a row ended `waiting` with nothing changed
  5  the session limit was reached
  129, 130, 143  interrupted (HUP, Ctrl+C, TERM); the running session is ended too

A file `.env` in the harness root (the folder that holds this script's
scripts/, not the folder the run is for) is read first: `NAME=value` lines, which
count as if they were in the environment (a variable that really is in the
environment wins). It is the place for an API key. If it holds a credential
it must be readable by you alone (`chmod 600 .env`); the runner refuses a
key file that other users of the machine can read.

Logs are in .harness/.runs/ of the folder: one .jsonl per session, one
runner-*.log per run. Until the first session has made .harness/, its log is
kept in the temporary directory, so that an empty folder is still empty when
the run prepares it. Each session's cost is printed when it ends, and at the
end what the run spent it on (scripts/cost.py prints the same for any session).
"""

from __future__ import annotations

import fcntl
import importlib.util
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.dont_write_bytecode = True  # importing the hook must not leave __pycache__ beside it

ROOT = Path(__file__).resolve().parent.parent  # the harness: read, never written
PROJECT = Path.cwd()                           # the folder the run is for
RECORDS = PROJECT / ".harness"
LOGS = RECORDS / ".runs"
HOOK = ROOT / "hooks" / "harness_hook.py"
COST = Path(__file__).resolve().with_name("cost.py")
SETTINGS = ROOT / ".claude" / "settings.json"  # the permission rules of a run's sessions
EFFORTS = ("low", "medium", "high", "xhigh", "max")
ENV_FILE = ROOT / ".env"
SECRET_NAME = re.compile(r"KEY|TOKEN|SECRET|PASSWORD|CREDENTIAL", re.I)
# A session started from inside another Claude Code session must not inherit
# that session's identity.
INHERITED = ("CLAUDECODE", "CLAUDE_CODE_SESSION_ID", "CLAUDE_CODE_ENTRYPOINT",
             "CLAUDE_CODE_CHILD_SESSION", "CLAUDE_CODE_SSE_PORT",
             "CLAUDE_CODE_MESSAGING_SOCKET", "CLAUDE_CODE_MESSAGING_TOKEN", "CLAUDE_PID")
SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
STALL_AFTER = 5       # sessions in a row that ended `waiting` with nothing changed
LONGEST_WAIT = 3600   # the retry wait doubles up to this
UNWALKED = {".git", ".venv", "__pycache__", ".runs", ".hook"}  # the last two: this runner's logs, the hook's count

hook = None           # the harness's own parser of STATUS.md and PLAN.md
_runlog = None        # the runner's own log file, opened once the run has records
_runlog_name = ""     # its name, fixed when the runner starts
_unlogged: list[str] = []  # what was said before there was a place to log it
_session = None       # the running session (a Popen), for die() and the signal handler
_kill_grace = 10


def records_exist() -> bool:
    return (RECORDS / "STATUS.md").is_file()


def open_runlog() -> None:
    """The runner's log is in the run's records, and they are not made by the
    runner: a folder that was empty stays empty until the run prepares it."""
    global _runlog
    if _runlog is not None or not _runlog_name or not records_exist():
        return
    try:
        LOGS.mkdir(parents=True, exist_ok=True)
        _runlog = open(LOGS / _runlog_name, "a")
        _runlog.write("".join(line + "\n" for line in _unlogged))
        _unlogged.clear()
    except OSError:
        _runlog = None


def say(message: str, error: bool = False) -> None:
    line = f"[harness-run {time.strftime('%m-%d %H:%M:%S')}] {message}"
    open_runlog()
    if _runlog:
        try:
            _runlog.write(line + "\n")
            _runlog.flush()
        except (OSError, ValueError):
            pass
    elif len(_unlogged) < 10_000:
        _unlogged.append(line)
    stream = sys.stderr if error else sys.stdout
    try:
        print(line, file=stream, flush=True)
    except (OSError, ValueError):
        # Whoever was reading went away. The run goes on; the log file has it.
        try:
            os.dup2(os.open(os.devnull, os.O_WRONLY), stream.fileno())
        except (OSError, ValueError):
            pass
    except RuntimeError:
        pass  # a signal arrived in the middle of another print


def end_session() -> None:
    """Stop the running session and everything it started (its process group)."""
    proc = _session
    if proc is None or proc.returncode is not None:
        return

    def alive() -> bool:
        proc.poll()  # reap the leader, or it counts as a member for ever
        try:
            os.killpg(proc.pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        return True

    for signum, grace in ((signal.SIGTERM, _kill_grace), (signal.SIGKILL, 5)):
        try:
            os.killpg(proc.pid, signum)
        except (ProcessLookupError, PermissionError):
            pass
        deadline = time.monotonic() + grace
        while alive() and time.monotonic() < deadline:
            time.sleep(0.1)
        if not alive():
            break
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass


def die(code: int, message: str):
    end_session()
    say(message, error=True)
    sys.exit(code)


def on_signal(signum, _frame):
    for sig in SIGNALS:
        signal.signal(sig, signal.SIG_IGN)
    running = _session is not None and _session.returncode is None
    say(f"{signal.Signals(signum).name} received: stopping"
        + (", and ending the running session" if running else ""), error=True)
    end_session()
    sys.exit(128 + signum)


def usage_error(message: str):
    print(f"{message}\n\n{__doc__.split('Leave it running')[0].rstrip()}\n\n(--help shows everything)",
          file=sys.stderr)
    sys.exit(2)


def env_int(name: str, default: int, low: int = 0, high: int = 10_000_000) -> int:
    raw = os.environ.get(name, "")
    if raw == "":
        return default
    if not (raw.isascii() and raw.isdigit() and len(raw) <= 12) or not low <= int(raw) <= high:
        print(f"{name} must be a whole number from {low} to {high}, not {raw!r}", file=sys.stderr)
        sys.exit(2)
    return int(raw)


def read_env_file(path: Path) -> tuple[dict[str, str], str | None]:
    """The `NAME=value` lines of a .env file, and what is wrong with it, if
    anything. Values are never printed: a message names the line or the
    variable only."""
    try:
        if not path.is_file():
            return {}, None
        info = path.stat()
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        return {}, f"{path} cannot be read ({type(exc).__name__})"
    found: dict[str, str] = {}
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].lstrip()
        name, sep, value = line.partition("=")
        name, value = name.strip(), value.strip()
        if not sep or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
            return {}, f"{path} line {number} is not of the form NAME=value"
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        else:
            value = re.split(r"\s+#", value, maxsplit=1)[0]  # an unquoted value ends at ` # comment`
        found[name] = value
    secrets = sorted(name for name in found if SECRET_NAME.search(name))
    if secrets and info.st_mode & 0o077:
        return {}, (f"{path} holds a credential ({', '.join(secrets)}) and can be read by other users "
                    f"of this machine (mode {info.st_mode & 0o777:o}). Make it yours alone: chmod 600 {path}")
    if secrets and info.st_uid != os.getuid():
        return {}, f"{path} holds a credential ({', '.join(secrets)}) but belongs to another user"
    return found, None


def status_of(project: Path) -> str:
    return str(hook.summary(project).get("status", "")).strip().lower()


def all_projects() -> list[Path]:
    """The run of this folder, if it has records: a list of one or none."""
    return [PROJECT] if records_exist() else []


def session_line(project: Path) -> str:
    return str(hook.summary(project).get("session", "")).strip()


def touched(project: Path) -> float:
    try:
        return (project / ".harness" / "STATUS.md").stat().st_mtime
    except OSError:
        return 0.0


def session_id_of(log: Path) -> str | None:
    """The id of the session that wrote this stream-json log (it puts the same
    id into the `session:` line of the project it works on)."""
    try:
        with open(log, "rb") as stream:
            for number, line in enumerate(stream):
                if number > 500:
                    break
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                found = event.get("session_id") if isinstance(event, dict) else None
                if isinstance(found, str) and found.strip():
                    return found.strip()
    except OSError:
        pass
    return None


def project_of_session(session_id: str | None) -> Path | None:
    if not session_id:
        return None
    mine = [p for p in all_projects() if session_line(p) == session_id]
    # More than one (a side product of the session): the unfinished one, then the newest.
    return max(mine, key=lambda p: (status_of(p) != "done", touched(p))) if mine else None


def fingerprint(project: Path | None):
    """What a session would change if it did anything. STATUS.md itself is left
    out: taking a project over rewrites it even when nothing else happens."""
    if project is None:
        return None
    state = hook.summary(project)
    count, newest = 0, 0.0
    status_file = os.path.join(project, ".harness", "STATUS.md")
    for folder, folders, files in os.walk(project):
        folders[:] = [name for name in folders if name not in UNWALKED]
        for name in files:
            path = os.path.join(folder, name)
            if path == status_file:
                continue
            try:
                newest = max(newest, os.lstat(path).st_mtime)
            except OSError:
                continue
            count += 1
    return (json.dumps(state["items"]), state.get("phase"), state.get("next"), count, newest)


def lock_folder() -> bool:
    """One runner per folder. The lock is on the folder itself, so that nothing
    has to be written into it before the run starts. False when another runner
    holds it; where the folder cannot be locked at all, the run goes on."""
    try:
        fd = os.open(PROJECT, os.O_RDONLY)
    except OSError:
        return True
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(fd)
        return False
    except OSError:
        os.close(fd)
        return True
    return True  # held until this process ends: the descriptor is deliberately kept open


def tail(log: Path, size: int) -> list[str]:
    """The non-empty lines in the last `size` bytes of a session's log."""
    with open(log, "rb") as stream:
        stream.seek(0, os.SEEK_END)
        stream.seek(max(0, stream.tell() - size))
        lines = [ln.strip() for ln in stream.read().decode("utf-8", "replace").splitlines()]
    return [ln for ln in lines if ln]


def last_result(lines: list[str]) -> dict | None:
    """The last `result` event among these log lines."""
    for line in reversed(lines):
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and event.get("type") == "result":
            return event
    return None


def why(log: Path) -> str:
    """The end of a session's log in one line: its result text, else its last lines."""
    try:
        lines = tail(log, 20000)
    except OSError as exc:
        return f"(log not readable: {exc})"
    event = last_result(lines)
    if event is not None:
        text = event.get("result") or event.get("error") or event.get("subtype") or ""
        return " ".join(str(text).split())[:500]
    return " | ".join(ln[:300] for ln in lines[-5:]) or "(the session wrote nothing)"


def cost_of(log: Path) -> float | None:
    """What a session says it cost in dollars (its last result event carries
    the total so far), or None when its log does not say."""
    try:
        event = last_result(tail(log, 1_000_000))
    except OSError:
        return None
    cost = event.get("total_cost_usd") if event else None
    if isinstance(cost, bool) or not isinstance(cost, (int, float)) or not 0 <= cost < 1e9:
        return None
    return float(cost)


class Run:
    def __init__(self, request: str | None, project: Path | None):
        global _kill_grace
        self.request, self.start = request, project
        self.project: Path | None = None
        self.spooled: list[Path] = []  # session logs still in the temporary directory
        self.sessions_before: dict[str, str] = {}
        self.done_since: float | None = None
        self.cost, self.costed, self.ran = 0.0, 0, 0  # dollars reported, by how many of the sessions run
        named = os.environ.get("HARNESS_CLAUDE") or "claude"
        found = shutil.which(named)  # looked up from where the runner was started
        if not found:
            print(f"cannot find the claude executable ({named!r}): HARNESS_CLAUDE takes a path "
                  "or a name on PATH, without arguments", file=sys.stderr)
            sys.exit(2)
        self.claude = os.path.abspath(found)
        self.mode = os.environ.get("HARNESS_PERMISSION_MODE") or "auto"
        self.retry_wait = env_int("HARNESS_RETRY_WAIT", 600, high=7 * 86400)
        self.max_sessions = env_int("HARNESS_MAX_SESSIONS", 200, low=1, high=100_000)
        self.session_timeout = env_int("HARNESS_SESSION_TIMEOUT", 0)
        # Thinking is a fifth of what a run costs and stays in every context
        # after it. `high` is where this model is meant to start; two real
        # runs at `xhigh` cost $95 and $222.
        self.effort = (os.environ.get("HARNESS_EFFORT") or "high").strip().lower()
        if self.effort not in EFFORTS + ("inherit",):
            print(f"HARNESS_EFFORT is {self.effort!r}: it takes one of {', '.join(EFFORTS)}, "
                  "or inherit", file=sys.stderr)
            sys.exit(2)
        self.session_ids: list[str] = []
        # The rest exist so that the tests do not have to wait for real.
        self.quick = env_int("HARNESS_QUICK_SECONDS", 120)  # shorter than this: a failed start
        self.poll = env_int("HARNESS_POLL_SECONDS", 30, low=1)
        self.done_grace = env_int("HARNESS_DONE_GRACE", 600)
        self.done_idle = env_int("HARNESS_DONE_IDLE", 120)   # done, and silent this long: only waiting
        self.pause = env_int("HARNESS_PAUSE", 5)
        _kill_grace = env_int("HARNESS_KILL_GRACE", 10)
        self.env = {k: v for k, v in os.environ.items() if k not in INHERITED}
        # Headless sessions otherwise stop background agents ten minutes after their last turn.
        self.env["CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS"] = "0"
        # A session waits for its agents and experiments for more than five minutes at a
        # time. With a five-minute prompt cache (the default on an API key; a subscription
        # has an hour) the whole conversation is then written to the cache again: in three
        # measured runs that would have made the session's cache writes 2 to 5 times dearer.
        self.env.setdefault("CLAUDE_CODE_PROMPT_CACHE_TTL", "1h")

    def adopt(self, project: Path) -> None:
        """The run of this folder has records carrying one of our sessions: from
        now on it is resumed, not started."""
        if self.project is None:
            say(f"the run: {project}")
        self.project = project

    def log_for(self, number: int) -> Path:
        """Where a session's output goes. In the run's records once it has any;
        until then in the temporary directory, so that the folder is not
        written to before the run has prepared it."""
        name = (f"{'resume' if self.project else 'new'}-{time.strftime('%Y%m%d-%H%M%S')}"
                f"-{os.getpid()}-{number}.jsonl")
        if records_exist():
            LOGS.mkdir(parents=True, exist_ok=True)
            return LOGS / name
        log = Path(tempfile.mkdtemp(prefix="harness-run-")) / name
        self.spooled.append(log)
        return log

    def keep(self, log: Path) -> Path:
        """Once the run has records, move there the logs that had to start in
        the temporary directory. Returns where `log` is now."""
        if not records_exist():
            return log
        for spooled in list(self.spooled):
            try:
                LOGS.mkdir(parents=True, exist_ok=True)
                kept = Path(shutil.move(str(spooled), str(LOGS / spooled.name)))
                os.rmdir(spooled.parent)
            except OSError:
                continue
            self.spooled.remove(spooled)
            if spooled == log:
                log = kept
        return log

    def session(self, number: int) -> tuple[int, float, Path, float]:
        """One headless session, in its own process group. Returns its exit
        code, how long it ran, its log, and when it started (wall clock)."""
        global _session
        # `take-over`: the session that had the run is gone, or this runner would not be here.
        prompt = "/harness:harness-resume take-over" if self.project else f"/harness:harness {self.request}"
        shown = " ".join(prompt.split())
        try:
            log = self.log_for(number)
            say(f"session {number} start: {shown[:200]}{'...' if len(shown) > 200 else ''} (log: {log})")
            since, started = time.time(), time.monotonic()
            command = [self.claude, "-p", prompt, "--plugin-dir", str(ROOT),
                       "--permission-mode", self.mode, "--output-format", "stream-json", "--verbose"]
            if SETTINGS.is_file():
                command += ["--settings", str(SETTINGS)]
            if self.effort != "inherit":
                command += ["--effort", self.effort]
            with open(log, "wb") as out:
                _session = subprocess.Popen(
                    command,
                    stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                    cwd=PROJECT, env=self.env, start_new_session=True)
        except OSError as exc:  # no log folder, not executable, argument list too long
            die(2, f"cannot start a session: {exc}")
        self.done_since = None
        while _session.returncode is None:
            try:
                _session.wait(timeout=self.poll)
            except subprocess.TimeoutExpired:
                try:
                    self.watch(log, started)
                except Exception as exc:  # noqa: BLE001 - a failed look must not end a session
                    say(f"(could not check on the session: {type(exc).__name__}: {exc})")
        elapsed = time.monotonic() - started
        kept = self.keep(log)
        if kept != log:
            say(f"session {number}: its log is now {kept}")
        log = kept
        cost = cost_of(log)
        self.ran += 1
        if cost is not None:
            self.cost, self.costed = self.cost + cost, self.costed + 1
        ident = session_id_of(log)
        if ident and ident not in self.session_ids:
            self.session_ids.append(ident)
        say(f"session {number} ended after {int(elapsed)}s (exit {_session.returncode}"
            f"{'' if cost is None else f', ${cost:.2f}'})")
        return _session.returncode, elapsed, log, since

    def watch(self, log: Path, started: float) -> None:
        """A look at the project while its session runs; may end the session."""
        now = time.monotonic()
        if self.project is None:
            found = project_of_session(session_id_of(log))
            if found:
                self.adopt(found)
        if self.project and status_of(self.project) == "done":
            self.done_since = self.done_since or now
            done_for = now - self.done_since
            try:
                quiet = time.time() - log.stat().st_mtime
            except OSError:
                quiet = 0.0
            if done_for >= self.done_idle and quiet >= self.done_idle:
                # A working session writes to its log all the time. One that is done and
                # silent is waiting for something that will not matter any more: a wakeup
                # it scheduled for itself, or a process it left behind.
                say(f"the run is done and its session has written nothing "
                    f"for {int(quiet)}s: it is only waiting (a timer it set, or a process it "
                    "left running), so it is ended here")
                end_session()
            elif done_for >= self.done_grace:
                say(f"the run has been done for {int(done_for)}s "
                    "but its session has not exited; ending the session")
                end_session()
        else:
            self.done_since = None
        if self.session_timeout and now - started >= self.session_timeout:
            say(f"the session ran longer than HARNESS_SESSION_TIMEOUT ({self.session_timeout}s); "
                "ending it")
            end_session()

    def locate(self, log: Path, since: float) -> None:
        """Did that session work on the run of this folder? It did if the records
        carry its id. Records that are there but carry another id are an earlier
        run, or one somebody else is working on: not ours until a session of
        ours has taken them over."""
        session_id = session_id_of(log)
        found = project_of_session(session_id)
        if found is None and self.project and records_exist():
            return  # the session did not get as far as taking the run over
        if found is None and session_id is None:
            # A log without a session id: the run this session started or took
            # over (its `session:` line is new), not one somebody else is working on.
            taken = [p for p in all_projects() if touched(p) >= since - 1
                     and self.sessions_before.get(p.name) != session_line(p)]
            found = taken[0] if taken else None
        if found:
            self.adopt(found)
        elif self.project:
            die(3, f"the records of the run in {self.project} are gone "
                   "(.harness/STATUS.md is missing)")

    def finished(self) -> int:
        state = hook.summary(self.project)
        counts = f"{state['done']} items ticked" if state["items"] else "no checklist"
        if state["closed"]:
            counts += f", {state['closed']} closed without passing"
        report = self.project / ".harness" / "REPORT.md"
        where = f"Report: {report}" if report.is_file() else "No REPORT.md was written."
        say(f"done: {self.project} ({counts}). {where}")
        if self.costed:
            rest = "" if self.costed == self.ran else " (a session that was cut off reports none; the lines below count all of them)"
            say(f"cost reported by {self.costed} of {self.ran} session(s) of this runner: ${self.cost:.2f}{rest}")
        for line in self.where_it_went():
            say(line)
        if state["open"]:
            say(f"but {state['open']} checklist item(s) are still open although the status "
                "says done", error=True)
        return 0

    def where_it_went(self) -> list[str]:
        """What the sessions of this runner spent their tokens on, from the
        transcripts Claude Code keeps. Extra information: never an error."""
        try:
            spec = importlib.util.spec_from_file_location("harness_cost", COST)
            cost = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(cost)
            lines = cost.report(self.session_ids) if self.session_ids else []
            return [line for line in lines if not line.startswith("no transcript")]
        except Exception as exc:  # noqa: BLE001 - the run is done; this is only a summary
            return [f"(no cost breakdown: {type(exc).__name__}: {exc})"]

    def loop(self) -> int:
        if self.start:
            self.adopt(self.start)
        wait, stalls = self.retry_wait, 0
        for number in range(1, self.max_sessions + 1):
            if self.project and status_of(self.project) == "done":
                return self.finished()
            before = fingerprint(self.project)
            self.sessions_before = {p.name: session_line(p) for p in all_projects()}
            code, elapsed, log, since = self.session(number)
            if code in (126, 127):
                die(2, f"the session could not be started (exit {code}): {why(log)}")
            self.locate(log, since)
            if self.project and status_of(self.project) == "done":
                return self.finished()
            if not self.project:
                say("no run was started yet; the request will be sent again")
            changed = self.project is not None and fingerprint(self.project) != before
            quick = elapsed < self.quick
            if changed:
                stalls = 0
            elif not quick and self.project and status_of(self.project) == "waiting":
                stalls += 1  # a failed start is not a stall: it never got to try
                if stalls >= STALL_AFTER:
                    say(f"the run in {self.project} ended `waiting` in {STALL_AFTER} sessions "
                        "in a row with nothing changed; giving up", error=True)
                    return 4
            if quick or not changed:
                say(f"the session {'ended almost at once' if quick else 'changed nothing'} "
                    f"(a usage limit or an error?): {why(log)}")
            if number == self.max_sessions:
                break  # no point in waiting after the last one
            if quick or not changed:
                say(f"waiting {wait}s before the next session")
                time.sleep(wait)
                wait = min(wait * 2, max(LONGEST_WAIT, self.retry_wait))
            else:
                wait = self.retry_wait
                time.sleep(self.pause)
        if self.project:
            state = f"the run in {self.project} is {status_of(self.project) or 'without a status'}"
        else:
            state = "no run was started"
        say(f"stopped after {self.max_sessions} sessions; {state}", error=True)
        return 5


def parse(argv: list[str]) -> tuple[str | None, Path | None]:
    """(request, None) for new work, (None, the folder) for --resume."""
    if not argv:
        usage_error("nothing to do: give a request, or --resume")
    first = argv[0]
    if first in ("-h", "--help"):
        print(__doc__.strip())
        sys.exit(0)
    if first == "--resume":
        if len(argv) != 1:
            usage_error("--resume takes no name: it continues the run of the folder it is started in "
                        f"(here: {PROJECT})")
        if not records_exist():
            print(f"no harness run in this folder ({PROJECT}): it has no .harness/STATUS.md. "
                  "Start the runner in the folder the run was started in.", file=sys.stderr)
            sys.exit(2)
        return None, PROJECT
    if first == "--":
        argv = argv[1:]
    elif first.startswith("-"):
        usage_error(f"unknown option {first!r} (a request that starts with a dash goes after `--`)")
    request = " ".join(argv)
    if not request.strip():
        usage_error("the request is empty")
    return request, None


def main() -> int:
    global hook, _runlog_name
    request, project = parse(sys.argv[1:])
    from_file, problem = read_env_file(ENV_FILE)
    if problem:
        print(problem, file=sys.stderr)
        return 2
    taken = [name for name in from_file if name not in os.environ]
    for name in taken:
        os.environ[name] = from_file[name]
    run = Run(request, project)
    if not lock_folder():
        print(f"another runner is already working in {PROJECT}", file=sys.stderr)
        return 3
    _runlog_name = f"runner-{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}.log"
    try:
        spec = importlib.util.spec_from_file_location("harness_hook", HOOK)
        hook = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(hook)
    except Exception as exc:  # noqa: BLE001 - whatever is wrong with it, nothing can run
        print(f"cannot load the harness's own parser {HOOK}: {type(exc).__name__}: {exc}",
              file=sys.stderr)
        return 2
    if from_file:  # names only: a value never goes into a log
        skipped = [name for name in from_file if name not in taken]
        say(f"from {ENV_FILE}: {', '.join(taken) or 'nothing new'}"
            + (f" (already in the environment, which wins: {', '.join(skipped)})" if skipped else ""))
    if os.environ.get("ANTHROPIC_API_KEY"):
        say("ANTHROPIC_API_KEY is set: the sessions are billed to that API key, not to the subscription")
    for sig in SIGNALS:
        signal.signal(sig, on_signal)
    try:
        return run.loop()
    except Exception as exc:  # noqa: BLE001 - say what happened instead of a bare traceback
        die(1, f"the runner failed: {type(exc).__name__}: {exc}")


if __name__ == "__main__":
    sys.exit(main())
