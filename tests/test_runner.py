"""scripts/run.sh (and run.py behind it) with a stand-in for `claude`: no real
session is started. The stand-in behaves the way a session does as far as the
runner can see: it prints a stream-json line carrying its session id, and it
writes that id into the STATUS.md of the run in the folder it was started in."""

from __future__ import annotations

import json
import os
import shutil
import signal
import stat
import subprocess
import tempfile
import textwrap
import time
import unittest
from pathlib import Path

from _support import HOOK, RUNNER

RESUME = "/harness:harness-resume take-over"   # what a later session of the same run is sent

FAST = {"HARNESS_RETRY_WAIT": "0", "HARNESS_PAUSE": "0", "HARNESS_POLL_SECONDS": "1",
        "HARNESS_KILL_GRACE": "2"}


class RunnerCase(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="harness-run-")).resolve()   # a copy of the harness
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        (self.root / "scripts").mkdir()
        for name in ("run.sh", "run.py", "cost.py"):
            shutil.copy(RUNNER.with_name(name), self.root / "scripts" / name)
        (self.root / "hooks").mkdir()
        shutil.copy(HOOK, self.root / "hooks" / HOOK.name)
        self.work = self.root / "work"       # the folder the run is for: where the runner is started
        self.work.mkdir()
        self.logs = self.work / ".harness" / ".runs"
        (self.root / "tmp").mkdir()          # where a log waits until the run has records

    def stand_in(self, body: str, announce: bool = True) -> Path:
        """A fake `claude`. `$n` is the call number, `$SID` this session's id,
        `$P` the folder it was started in; `status <status>` writes a header
        carrying `$SID` there, `plan <item>...` writes a checklist."""
        path = self.root / "fake-claude"
        path.write_text(
            "#!/usr/bin/env bash\n"
            f'here="{self.root}"; P="$PWD"\n'
            'n=$(( $(cat "$here/count" 2>/dev/null || echo 0) + 1 )); echo $n > "$here/count"\n'
            'SID="sess-$n"\n'
            'printf \'%s\\t%s\\t%s\\t%s\\n\' "$n" "$2" "${CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS:-unset}" '
            '"${CLAUDE_CODE_SESSION_ID:-none}" >> "$here/calls.tsv"\n'
            + ('echo "{\\"type\\":\\"system\\",\\"subtype\\":\\"init\\",\\"session_id\\":\\"$SID\\"}"\n'
               if announce else "")
            + 'status() { mkdir -p "$P/.harness"; printf \'status: %s\\nsession: %s\\nphase: build\\n'
              'next: step\\n\' "$1" "${2:-$SID}" > "$P/.harness/STATUS.md"; }\n'
              'plan() { mkdir -p "$P/.harness"; { echo "## Checklist"; '
              'printf -- \'- %s\\n\' "$@"; } > "$P/.harness/PLAN.md"; }\n'
            + textwrap.dedent(body))
        path.chmod(path.stat().st_mode | stat.S_IEXEC)
        return path

    def environment(self, fake: Path | None, env: dict | None) -> dict:
        full = {**os.environ, **FAST, "CLAUDE_CODE_SESSION_ID": "parent", "CLAUDECODE": "1",
                "TMPDIR": str(self.root / "tmp"), **(env or {})}
        if fake:
            full["HARNESS_CLAUDE"] = str(fake)
        return full

    def run_runner(self, *args: str, fake: Path | None = None, env: dict | None = None, timeout=60,
                   cwd: Path | None = None):
        return subprocess.run(["bash", str(self.root / "scripts" / "run.sh"), *args],
                              capture_output=True, text=True, timeout=timeout, cwd=cwd or self.work,
                              env=self.environment(fake, env))

    def start_runner(self, *args: str, fake: Path, env: dict | None = None) -> subprocess.Popen:
        proc = subprocess.Popen(["bash", str(self.root / "scripts" / "run.sh"), *args],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                cwd=self.work, env=self.environment(fake, env))
        self.addCleanup(lambda: proc.poll() is None and proc.kill())
        return proc

    def project(self, header: str = "status: running\nsession: old\n", plan: str | None = None) -> Path:
        """An earlier run's records in the folder."""
        records = self.work / ".harness"
        records.mkdir(parents=True)
        (records / "STATUS.md").write_text(header)
        if plan is not None:
            (records / "PLAN.md").write_text(plan)
        return self.work

    def calls(self) -> list[list[str]]:
        path = self.root / "calls.tsv"
        return [line.split("\t") for line in path.read_text().splitlines()] if path.exists() else []

    def prompts(self) -> list[str]:
        return [call[1] for call in self.calls()]

    def wait_for(self, condition, seconds=15.0):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if condition():
                return
            time.sleep(0.05)
        self.fail("timed out waiting for the stand-in")

    @staticmethod
    def gone(pid: int) -> bool:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        return False


class CarriesARunToDone(RunnerCase):
    def test_a_run_that_needs_several_sessions_is_carried_to_done(self):
        fake = self.stand_in("""
            case $n in
              1) exit 1 ;;
              2) status running; plan '[x] S1 one' '[ ] S2 two' ;;
              3) status waiting ;;
              4) status done; plan '[x] S1 one' '[x] S2 two' ;;
            esac
        """)
        result = self.run_runner("작은 데모 앱을 만들어줘", fake=fake)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.prompts(), ["/harness:harness 작은 데모 앱을 만들어줘"] * 2
                         + [RESUME] * 2)
        self.assertIn(f"done: {self.work} (2 items ticked)", result.stdout)
        logs = list(self.logs.glob("*.jsonl"))
        self.assertEqual(len(logs), 4, "sessions started in the same second must not share a log")
        self.assertEqual(len(list(self.logs.glob("runner-*.log"))), 1)
        self.assertFalse((self.root / "hooks" / "__pycache__").exists())
        self.assertEqual(list((self.root / "tmp").iterdir()), [], "a log was left in the temporary directory")
        # the harness itself is only read: everything of the run is in the folder it was started in
        self.assertEqual(sorted(p.name for p in self.root.iterdir()),
                         ["calls.tsv", "count", "fake-claude", "hooks", "scripts", "tmp", "work"])

    def test_an_empty_folder_is_not_written_to_before_the_run_prepares_it(self):
        # The run clones into an empty folder, or decides from what is there what
        # kind of start this is: a log folder made by the runner would be in its way.
        fake = self.stand_in("""
            ls -A "$P" > "$here/seen-$n"
            [ $n -ge 2 ] && status done
        """)
        result = self.run_runner("build it", fake=fake)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual((self.root / "seen-1").read_text(), "")
        self.assertEqual((self.root / "seen-2").read_text(), "")
        # and nothing is lost by it: both sessions' logs and what the runner said are in the records
        self.assertEqual(len(list(self.logs.glob("*.jsonl"))), 2)
        said = next(self.logs.glob("runner-*.log")).read_text()
        self.assertIn("session 1 start: /harness:harness build it", said)
        self.assertIn("no run was started yet", said)

    def test_the_sessions_load_the_harness_from_the_runners_folder_with_its_permission_rules(self):
        body = """
            printf '%s\\n' "$@" > "$here/args-$n"; pwd > "$here/cwd-$n"
            status done
        """
        result = self.run_runner("build it", fake=self.stand_in(body))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        args = (self.root / "args-1").read_text().split("\n")
        self.assertEqual(args[args.index("--plugin-dir") + 1], str(self.root))
        self.assertNotIn("--settings", args)            # this copy of the harness has none
        self.assertEqual((self.root / "cwd-1").read_text().strip(), str(self.work))
        (self.root / "count").unlink()
        shutil.rmtree(self.work / ".harness")
        (self.root / ".claude").mkdir()
        (self.root / ".claude" / "settings.json").write_text('{"permissions": {"deny": ["Bash(sudo *)"]}}')
        self.assertEqual(self.run_runner("build it", fake=self.stand_in(body)).returncode, 0)
        args = (self.root / "args-1").read_text().split("\n")
        self.assertEqual(args[args.index("--settings") + 1], str(self.root / ".claude" / "settings.json"))

    def test_what_the_sessions_cost_is_in_the_runners_log(self):
        # Two real runs cost $95 and $222, and nothing the owner reads said so.
        # A headless session reports its total so far in every `result` event.
        fake = self.stand_in("""
            cost() { echo "{\\"type\\":\\"result\\",\\"subtype\\":\\"success\\",\\"result\\":\\"ok\\",\\"total_cost_usd\\":$1}"; }
            case $n in
              1) status running; plan '[ ] S1 one'; cost 0.40; cost 1.5 ;;
              2) status running; cost '"a lot"' ;;
              3) status running; cost -3 ;;
              4) status running ;;
              5) status done; plan '[x] S1 one'; cost 2.25 ;;
            esac
        """)
        result = self.run_runner("build it", fake=fake)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        out = result.stdout
        self.assertRegex(out, r"session 1 ended after \d+s \(exit 0, \$1\.50\)")
        for number in (2, 3, 4):  # a cost that is not a sensible number, or none: nothing is claimed
            self.assertRegex(out, rf"session {number} ended after \d+s \(exit 0\)")
        self.assertRegex(out, r"session 5 ended after \d+s \(exit 0, \$2\.25\)")
        self.assertIn("cost reported by 2 of 5 session(s) of this runner: $3.75 (a session that was cut off", out)

    def test_sessions_run_at_high_effort_unless_told_otherwise(self):
        # Two runs at the owner's own `xhigh` setting cost $95 and $222, a fifth
        # of it thinking. `high` is where this model is meant to start.
        body = """
            printf '%s\\n' "$@" > "$here/args-$n"
            status done
        """
        def arguments(env):
            (self.root / "count").unlink(missing_ok=True)
            shutil.rmtree(self.work / ".harness", ignore_errors=True)
            result = self.run_runner("build it", fake=self.stand_in(body), env=env)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            return (self.root / "args-1").read_text().split("\n")
        args = arguments({})
        self.assertEqual(args[args.index("--effort") + 1], "high")
        args = arguments({"HARNESS_EFFORT": "XHigh"})
        self.assertEqual(args[args.index("--effort") + 1], "xhigh")
        self.assertNotIn("--effort", arguments({"HARNESS_EFFORT": "inherit"}))
        (self.root / "count").unlink()
        refused = self.run_runner("build it", fake=self.stand_in(body), env={"HARNESS_EFFORT": "extreme"})
        self.assertEqual(refused.returncode, 2)
        self.assertIn("HARNESS_EFFORT", refused.stderr)
        self.assertFalse((self.root / "count").exists(), "a session was started with a setting that cannot work")

    def test_a_finished_run_says_what_the_money_went_on(self):
        # The total alone does not say what to change. The breakdown comes from
        # the transcripts Claude Code keeps; without them the run still ends well.
        fake = self.stand_in("status done; plan '[x] S1 one'")
        plain = self.run_runner("build it", fake=fake, env={"CLAUDE_CONFIG_DIR": str(self.root / "nowhere")})
        self.assertEqual(plain.returncode, 0, plain.stdout + plain.stderr)
        self.assertNotIn("no transcript", plain.stdout)
        self.assertNotIn("cost breakdown", plain.stdout)

        (self.root / "count").unlink()
        shutil.rmtree(self.work / ".harness")
        kept = self.root / "config" / "projects" / "-some-folder"
        (kept / "sess-1" / "subagents").mkdir(parents=True)
        def call(ident, output, read):
            return json.dumps({"type": "assistant", "message": {
                "id": ident, "model": "claude-fable-5-2", "content": [],
                "usage": {"input_tokens": 0, "output_tokens": output, "cache_read_input_tokens": read}}})
        (kept / "sess-1.jsonl").write_text(call("m1", 1_000_000, 10_000_000) + "\n")
        (kept / "sess-1" / "subagents" / "agent-a.jsonl").write_text(call("m2", 500_000, 0) + "\n")
        (kept / "sess-1" / "subagents" / "agent-a.meta.json").write_text('{"agentType": "reviewer"}')
        result = self.run_runner("build it", fake=fake, env={"CLAUDE_CONFIG_DIR": str(self.root / "config")})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("$62.00 in 1 session(s): written $60.00", result.stdout)
        self.assertRegex(result.stdout, r"main +1 +1 +42\.00 +68%")
        self.assertRegex(result.stdout, r"reviewer +1 +1 +20\.00 +32%")

    def test_the_session_keeps_its_cache_for_an_hour_whatever_pays_for_it(self):
        # On an API key the prompt cache lasts five minutes by default, and a session
        # waits longer than that for its agents: measured on three real runs, the
        # conversation would have been written again 4 to 11 times.
        body = """
            echo "${CLAUDE_CODE_PROMPT_CACHE_TTL:-unset}" > "$here/ttl-$n"
            status done
        """
        result = self.run_runner("build it", fake=self.stand_in(body))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual((self.root / "ttl-1").read_text().strip(), "1h")
        (self.root / "count").unlink()
        shutil.rmtree(self.work / ".harness")
        result = self.run_runner("build it", fake=self.stand_in(body), env={"CLAUDE_CODE_PROMPT_CACHE_TTL": "5m"})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual((self.root / "ttl-1").read_text().strip(), "5m", "the owner's own setting was overridden")

    def test_an_api_key_in_dot_env_reaches_the_sessions_and_never_a_log(self):
        body = """
            echo "${ANTHROPIC_API_KEY:-unset}|${HARNESS_EFFORT:-unset}|${OTHER:-unset}" > "$here/seen-$n"
            printf '%s\\n' "$@" > "$here/args-$n"
            status done
        """
        env_file = self.root / ".env"
        env_file.write_text("# the key\nexport ANTHROPIC_API_KEY='sk-test-1234'\n\nHARNESS_EFFORT=medium # for this machine\n"
                            'OTHER="two words"\n')
        env_file.chmod(0o600)
        result = self.run_runner("build it", fake=self.stand_in(body))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual((self.root / "seen-1").read_text().strip(), "sk-test-1234|medium|two words")
        args = (self.root / "args-1").read_text().split("\n")
        self.assertEqual(args[args.index("--effort") + 1], "medium")     # the runner's own settings come from it too
        self.assertIn("ANTHROPIC_API_KEY, HARNESS_EFFORT, OTHER", result.stdout)
        self.assertIn("billed to that API key", result.stdout)
        logs = "".join(p.read_text() for p in self.logs.iterdir() if p.is_file())
        self.assertNotIn("sk-test-1234", result.stdout + result.stderr + logs)
        # what is really in the environment wins over the file
        (self.root / "count").unlink()
        shutil.rmtree(self.work / ".harness")
        result = self.run_runner("build it", fake=self.stand_in(body), env={"ANTHROPIC_API_KEY": "sk-from-env"})
        self.assertEqual((self.root / "seen-1").read_text().strip(), "sk-from-env|medium|two words")
        self.assertIn("already in the environment, which wins: ANTHROPIC_API_KEY", result.stdout)

    def test_a_key_file_that_others_can_read_is_refused(self):
        # A shared machine, a group-writable folder and umask 002: a .env written
        # the ordinary way is readable by everyone in the group.
        env_file = self.root / ".env"
        env_file.write_text("ANTHROPIC_API_KEY=sk-test-1234\n")
        fake = self.stand_in("status done")
        for mode in (0o644, 0o660, 0o604):
            env_file.chmod(mode)
            result = self.run_runner("build it", fake=fake)
            self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
            self.assertIn("chmod 600", result.stderr)
            self.assertIn("ANTHROPIC_API_KEY", result.stderr)
            self.assertNotIn("sk-test-1234", result.stdout + result.stderr)
            self.assertFalse((self.root / "count").exists(), "a session was started")
        # a file without a credential is nobody's secret
        env_file.write_text("HARNESS_EFFORT=low\n")
        env_file.chmod(0o644)
        self.assertEqual(self.run_runner("build it", fake=fake).returncode, 0)
        # a line that is not NAME=value is named by its number, not shown
        (self.root / "count").unlink()
        env_file.write_text("HARNESS_EFFORT=low\nsk-test-1234\n")
        result = self.run_runner("build it", fake=fake)
        self.assertEqual(result.returncode, 2)
        self.assertIn("line 2 is not of the form NAME=value", result.stderr)
        self.assertNotIn("sk-test-1234", result.stdout + result.stderr)

    def test_sessions_get_a_clean_identity_and_unlimited_background_wait(self):
        fake = self.stand_in("status done")
        self.assertEqual(self.run_runner("x", fake=fake).returncode, 0)
        _n, _prompt, wait, session = self.calls()[0]
        self.assertEqual((wait, session), ("0", "none"))

    def test_a_request_where_an_earlier_run_finished_is_sent_and_then_resumed(self):
        self.project("status: done\nsession: long-ago\n")
        fake = self.stand_in("""
            case $n in
              1) status running ;;
              *) status done ;;
            esac
        """)
        result = self.run_runner("add dark mode to old-app", fake=fake)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.prompts(), ["/harness:harness add dark mode to old-app", RESUME])

    def test_an_earlier_finished_run_is_not_taken_for_the_end_of_this_one(self):
        # The folder holds the records of a run that is done. A session that
        # dies before it has started the new one changes nothing there: the
        # old `done` is not this request's.
        self.project("status: done\nsession: long-ago\n", plan="## Checklist\n- [x] S1 old\n")
        fake = self.stand_in("""
            case $n in
              1) exit 1 ;;
              2) status running ;;
              *) status done ;;
            esac
        """)
        result = self.run_runner("add dark mode", fake=fake)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.prompts(), ["/harness:harness add dark mode"] * 2 + [RESUME])

    def test_without_a_session_id_only_a_run_the_session_took_is_adopted(self):
        self.project("status: running\nsession: theirs\n")
        fake = self.stand_in("""
            case $n in
              1) printf 'status: running\\nsession: theirs\\nnext: they go on\\n' > "$P/.harness/STATUS.md" ;;
              2) status running ;;
              *) status done ;;
            esac
        """, announce=False)
        result = self.run_runner("build mine", fake=fake)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.prompts(), ["/harness:harness build mine", "/harness:harness build mine", RESUME])

    def test_a_folder_reached_through_a_symlink_works(self):
        (self.root / "big-disk").mkdir()
        link = self.root / "link"
        link.symlink_to(self.root / "big-disk")
        fake = self.stand_in("""
            case $n in
              1) status running ;;
              *) status done ;;
            esac
        """)
        result = self.run_runner("build a widget", fake=fake, cwd=link)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.prompts(), ["/harness:harness build a widget", RESUME])
        self.assertTrue((self.root / "big-disk" / ".harness" / "STATUS.md").is_file())

    def test_vanished_records_end_the_run(self):
        self.project()
        fake = self.stand_in("""
            case $n in
              1) status running ;;
              2) rm -rf "$P/.harness" ;;
            esac
        """)
        result = self.run_runner("--resume", fake=fake)
        self.assertEqual(self.prompts(), [RESUME, RESUME])
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertIn(f"records of the run in {self.work} are gone", result.stderr)

    def test_finishing_in_the_last_allowed_session_is_success(self):
        self.project()
        result = self.run_runner("--resume", fake=self.stand_in("status done"),
                                 env={"HARNESS_MAX_SESSIONS": "1"})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(len(self.calls()), 1)


class ReadsTheStatus(RunnerCase):
    def test_done_is_read_from_the_header_only_and_however_it_is_spelt(self):
        self.project(header="Status: running\nsession: old\n\n## Notes\nstatus: done\n",
                     plan="## Checklist\n- [x] S1 a\n- [ ] S2 b\n")
        fake = self.stand_in("""
            printf 'Status : done \\r\\nsession: x\\r\\n' > "$P/.harness/STATUS.md"
        """)
        result = self.run_runner("--resume", fake=fake)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(len(self.calls()), 1, "a `status: done` line in the notes was taken for the status, "
                                               "or the header's own `done` was not recognised")

    def test_resume_of_a_finished_project_starts_no_session(self):
        self.project(header="status: done\n")
        result = self.run_runner("--resume", fake=self.stand_in("exit 0"))
        self.assertEqual(result.returncode, 0)
        self.assertEqual(self.calls(), [])
        self.assertIn("no checklist", result.stdout)
        self.assertIn("No REPORT.md", result.stdout)

    def test_done_reports_the_checklist_as_it_is(self):
        project = self.project(header="status: done\n",
                               plan="## Checklist\n- [x] S1 a\n- [-] S2 b\n- [ ] V1 c\n")
        (project / ".harness" / "REPORT.md").write_text("report\n")
        result = self.run_runner("--resume", fake=self.stand_in("exit 0"))
        self.assertEqual(result.returncode, 0)
        self.assertIn("(1 items ticked, 1 closed without passing)", result.stdout)
        self.assertIn(str(project / ".harness" / "REPORT.md"), result.stdout)
        self.assertIn("1 checklist item(s) are still open", result.stderr)

    def test_a_session_that_never_exits_after_done_is_ended_and_reported(self):
        self.project()
        fake = self.stand_in("""
            status done; echo $$ > "$here/pid"; sleep 300
        """)
        started = time.monotonic()
        result = self.run_runner("--resume", fake=fake, env={"HARNESS_DONE_GRACE": "1"})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertLess(time.monotonic() - started, 30)
        self.assertIn("has not exited", result.stdout)
        self.assertTrue(self.gone(int((self.root / "pid").read_text())))

    def test_a_finished_session_that_only_waits_is_ended_soon_and_a_working_one_is_left_alone(self):
        # A real session set a wakeup for itself while it waited for a review; the
        # project was done and the session sat there for the whole ten minutes.
        self.project()
        waiting = self.stand_in("""
            status done; echo $$ > "$here/pid"; sleep 300
        """)
        started = time.monotonic()
        result = self.run_runner("--resume", fake=waiting, env={"HARNESS_DONE_IDLE": "2"})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertLess(time.monotonic() - started, 30)
        self.assertIn("is done and its session has written nothing", result.stdout)
        self.assertNotIn("has not exited", result.stdout)
        self.assertTrue(self.gone(int((self.root / "pid").read_text())))
        # done, but still at work (the hook holds a finished project that has tooling
        # to remove, for example): it writes to its log, and is not cut off
        (self.root / "count").unlink()
        (self.work / ".harness" / "STATUS.md").write_text("status: running\nsession: old\n")
        working = self.stand_in("""
            status done
            for i in 1 2 3 4 5 6 7 8 9 10 11 12; do echo "{\\"type\\":\\"system\\",\\"n\\":$i}"; sleep 0.5; done
            touch "$here/finished-by-itself"
        """)
        result = self.run_runner("--resume", fake=working, env={"HARNESS_DONE_IDLE": "3"})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue((self.root / "finished-by-itself").exists(), result.stdout)
        self.assertNotIn("ended here", result.stdout)

    def test_a_session_over_the_time_limit_is_ended_and_the_run_goes_on(self):
        self.project()
        fake = self.stand_in("""
            case $n in
              1) status running; sleep 300 ;;
              *) status done ;;
            esac
        """)
        result = self.run_runner("--resume", fake=fake, env={"HARNESS_SESSION_TIMEOUT": "1"})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(len(self.calls()), 2)
        self.assertIn("HARNESS_SESSION_TIMEOUT", result.stdout)


class WaitsAndGivesUp(RunnerCase):
    def test_failed_starts_of_a_waiting_project_are_retried_not_counted_as_stalls(self):
        self.project(header="status: waiting\nsession: old\nnote: stuck\n")
        fake = self.stand_in("""
            [ $n -le 6 ] && exit 1
            status done
        """)
        result = self.run_runner("--resume", fake=fake)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(len(self.calls()), 7)

    def test_it_gives_up_on_a_project_that_keeps_stalling(self):
        self.project(header="status: running\nsession: old\nphase: build\nnext: step\n")
        fake = self.stand_in("status waiting")
        result = self.run_runner("--resume", fake=fake, env={"HARNESS_QUICK_SECONDS": "0"})
        self.assertEqual(result.returncode, 4, result.stdout + result.stderr)
        self.assertEqual(len(self.calls()), 5)

    def test_a_waiting_project_that_still_changes_is_not_a_stall(self):
        self.project(plan="## Checklist\n- [ ] S1 a big item\n")
        fake = self.stand_in("""
            status waiting
            echo "tried approach $n" > "$P/.harness/evidence-$n.txt"
            [ $n -ge 8 ] && status done
        """)
        result = self.run_runner("--resume", fake=fake, env={"HARNESS_QUICK_SECONDS": "0"})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(len(self.calls()), 8)

    def test_sessions_that_change_nothing_get_the_backoff_however_long_they_ran(self):
        self.project()
        result = self.run_runner("--resume", fake=self.stand_in("exit 0"),
                                 env={"HARNESS_QUICK_SECONDS": "0", "HARNESS_RETRY_WAIT": "1",
                                      "HARNESS_MAX_SESSIONS": "3"})
        self.assertEqual(result.returncode, 5, result.stdout + result.stderr)
        self.assertEqual(len(self.calls()), 3)
        self.assertIn("changed nothing", result.stdout)
        waits = [line.split("waiting ")[1].split("s ")[0] for line in result.stdout.splitlines()
                 if "] waiting " in line]
        self.assertEqual(waits, ["1", "2"], "the wait doubles, and none follows the last session")

    def test_a_failed_session_shows_its_reason(self):
        self.project()
        fake = self.stand_in("""
            echo '{"type":"result","subtype":"error","is_error":true,' \\
                 '"result":"usage limit reached, resets 3am"}'
            exit 1
        """)
        result = self.run_runner("--resume", fake=fake, env={"HARNESS_MAX_SESSIONS": "1"})
        self.assertEqual(result.returncode, 5)
        self.assertIn("usage limit reached, resets 3am", result.stdout)
        self.assertIn(f"the run in {self.work} is running", result.stderr)

    def test_it_stops_after_the_session_limit(self):
        self.project()
        result = self.run_runner("--resume", fake=self.stand_in("exit 0"),
                                 env={"HARNESS_MAX_SESSIONS": "3"})
        self.assertEqual(result.returncode, 5)
        self.assertEqual(len(self.calls()), 3)


class RefusesWhatCannotWork(RunnerCase):
    def assert_refused(self, *args: str, env: dict | None = None, fake: Path | None = None, why: str = ""):
        result = self.run_runner(*args, fake=fake or self.stand_in("exit 0"), env=env)
        self.assertEqual(result.returncode, 2, f"{args} {env}: {result.stdout}{result.stderr}")
        self.assertEqual(self.calls(), [], f"{args} {env}: a session was started")
        self.assertIn(why, result.stderr)

    def test_no_arguments_prints_usage(self):
        self.assert_refused(why="scripts/run.sh")

    def test_help_is_not_a_request(self):
        for flag in ("-h", "--help"):
            result = self.run_runner(flag, fake=self.stand_in("exit 0"))
            self.assertEqual(result.returncode, 0)
            self.assertIn("HARNESS_MAX_SESSIONS", result.stdout)
        self.assertEqual(self.calls(), [])

    def test_blank_and_option_like_requests_are_usage_errors(self):
        self.project()
        for args in ([""], ["   "], ["--resume=widget"], ["-x", "y"], ["--"], ["--resume", "widget"],
                     ["--resume", "widget", "extra"]):
            self.assert_refused(*args)

    def test_a_request_that_starts_with_a_dash_goes_after_two_dashes(self):
        result = self.run_runner("--", "-n -e", "$(touch pwned) `id`", fake=self.stand_in("status done"))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.prompts(), ["/harness:harness -n -e $(touch pwned) `id`"])
        self.assertFalse((self.work / "pwned").exists() or (self.root / "pwned").exists())

    def test_resume_takes_no_name_and_needs_a_run_in_the_folder(self):
        # A run is resumed from the folder it was started in: there is nothing to name.
        self.assert_refused("--resume", why="no harness run in this folder")
        self.project()
        self.assert_refused("--resume", "widget", why="--resume takes no name")
        result = self.run_runner("--resume", fake=self.stand_in("status done"))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.prompts(), [RESUME])

    def test_bad_environment_values_are_refused_before_any_session(self):
        self.project()
        bad = {"HARNESS_RETRY_WAIT": ["10m", "0.5", "-1", "abc", "600s"],
               "HARNESS_MAX_SESSIONS": ["0", "2.9", "1e1", "0x10", "inf", "5000000", "9" * 5000],
               "HARNESS_SESSION_TIMEOUT": ["1h"], "HARNESS_POLL_SECONDS": ["0"]}
        for name, values in bad.items():
            for value in values:
                self.assert_refused("--resume", env={name: value}, why=name)

    def test_a_missing_executable_is_refused_at_once(self):
        self.project()
        fake = self.stand_in("exit 0")
        for value in (str(self.root / "no-such-claude"), f"{fake} --verbose", str(self.root)):
            result = self.run_runner("--resume", env={"HARNESS_CLAUDE": value})
            self.assertEqual(result.returncode, 2, value)
            self.assertIn("cannot find the claude executable", result.stderr)
        self.assertEqual(self.calls(), [])

    def test_a_session_that_cannot_be_executed_ends_the_run(self):
        self.project()
        result = self.run_runner("--resume", fake=self.stand_in("exit 127"))
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertEqual(len(self.calls()), 1)


class StartedAndStoppedFromOutside(RunnerCase):
    def test_it_works_through_a_symlink_and_the_run_is_where_it_was_started(self):
        elsewhere = self.root / "home" / "bin"
        elsewhere.mkdir(parents=True)
        (elsewhere / "harness-run").symlink_to(self.root / "scripts" / "run.sh")
        (elsewhere / "scripts").mkdir()  # a decoy for CDPATH
        fake = self.stand_in('status done; pwd > "$here/cwd"')
        shutil.copy(fake, elsewhere / "my-claude")
        result = subprocess.run(
            ["sh", "harness-run", "build w"], capture_output=True, text=True, timeout=60, cwd=elsewhere,
            env={**self.environment(None, {"HARNESS_CLAUDE": "./my-claude", "CDPATH": str(elsewhere)})})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual((self.root / "cwd").read_text().strip(), str(elsewhere))
        self.assertTrue(list((elsewhere / ".harness" / ".runs").glob("*.jsonl")))
        # the harness's own folder, found through the link, is where nothing of the run is
        self.assertFalse((self.root / ".harness").exists())
        self.assertFalse((self.work / ".harness").exists())

    def test_sigterm_ends_the_session_and_what_it_started(self):
        self.project()
        fake = self.stand_in("""
            sleep 300 & echo "$$ $!" > "$here/pids"; wait
        """)
        runner = self.start_runner("--resume", fake=fake)
        self.wait_for((self.root / "pids").exists)
        self.wait_for(lambda: len((self.root / "pids").read_text().split()) == 2)
        session, child = (int(pid) for pid in (self.root / "pids").read_text().split())
        runner.send_signal(signal.SIGTERM)
        _out, err = runner.communicate(timeout=30)
        self.assertEqual(runner.returncode, 143, err)
        self.assertIn("SIGTERM", err)
        self.wait_for(lambda: self.gone(session) and self.gone(child), seconds=10)
        self.assertEqual(len(self.calls()), 1, "the runner went on after being told to stop")

    def test_ctrl_c_stops_the_runner_even_if_the_session_exits_by_itself(self):
        self.project()
        fake = self.stand_in("""
            touch "$here/started"; sleep 2
        """)
        runner = self.start_runner("--resume", fake=fake)
        self.wait_for((self.root / "started").exists)
        runner.send_signal(signal.SIGINT)
        runner.communicate(timeout=30)
        self.assertEqual(runner.returncode, 130)
        self.assertEqual(len(self.calls()), 1)

    def test_a_second_runner_on_the_same_project_is_refused(self):
        self.project()
        fake = self.stand_in("""
            touch "$here/started"; sleep 3; status done
        """)
        first = self.start_runner("--resume", fake=fake)
        self.wait_for((self.root / "started").exists)
        second = self.run_runner("--resume", fake=fake)
        self.assertEqual(second.returncode, 3, second.stdout + second.stderr)
        self.assertIn(f"another runner is already working in {self.work}", second.stderr)
        first.communicate(timeout=30)
        self.assertEqual(first.returncode, 0)
        self.assertEqual(len(self.calls()), 1, "the second runner started a session of its own")

    def test_a_reader_that_goes_away_does_not_stop_the_run(self):
        self.project()
        fake = self.stand_in("""
            sleep 1
            [ $n -ge 2 ] && status done
        """)
        runner = self.start_runner("--resume", fake=fake)
        runner.stdout.close()
        runner.stderr.close()
        self.assertEqual(runner.wait(timeout=30), 0)
        log = next(self.logs.glob("runner-*.log")).read_text()
        self.assertIn(f"done: {self.work}", log)


if __name__ == "__main__":
    unittest.main()
