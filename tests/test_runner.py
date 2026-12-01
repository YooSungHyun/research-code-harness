"""scripts/run.sh (and run.py behind it) with a stand-in for `claude`: no real
session is started. The stand-in behaves the way a session does as far as the
runner can see: it prints a stream-json line carrying its session id, and it
writes that id into the STATUS.md of the project it works on."""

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

FAST = {"HARNESS_RETRY_WAIT": "0", "HARNESS_PAUSE": "0", "HARNESS_POLL_SECONDS": "1",
        "HARNESS_KILL_GRACE": "2"}


class RunnerCase(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="harness-run-")).resolve()
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        (self.root / "scripts").mkdir()
        for name in ("run.sh", "run.py", "cost.py"):
            shutil.copy(RUNNER.with_name(name), self.root / "scripts" / name)
        (self.root / ".claude" / "hooks").mkdir(parents=True)
        shutil.copy(HOOK, self.root / ".claude" / "hooks" / HOOK.name)
        self.projects = self.root / "projects"
        self.projects.mkdir()

    def stand_in(self, body: str, announce: bool = True) -> Path:
        """A fake `claude`. `$n` is the call number, `$SID` this session's id,
        `$P` the projects folder; `status <project> <status>` writes a header
        carrying `$SID`, `plan <project> <item>...` writes a checklist."""
        path = self.root / "fake-claude"
        path.write_text(
            "#!/usr/bin/env bash\n"
            f'here="{self.root}"; P="$here/projects"\n'
            'n=$(( $(cat "$here/count" 2>/dev/null || echo 0) + 1 )); echo $n > "$here/count"\n'
            'SID="sess-$n"\n'
            'printf \'%s\\t%s\\t%s\\t%s\\n\' "$n" "$2" "${CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS:-unset}" '
            '"${CLAUDE_CODE_SESSION_ID:-none}" >> "$here/calls.tsv"\n'
            + ('echo "{\\"type\\":\\"system\\",\\"subtype\\":\\"init\\",\\"session_id\\":\\"$SID\\"}"\n'
               if announce else "")
            + 'status() { mkdir -p "$P/$1/.harness"; printf \'status: %s\\nsession: %s\\nphase: build\\n'
              'next: step\\n\' "$2" "${3:-$SID}" > "$P/$1/.harness/STATUS.md"; }\n'
              'plan() { local p="$1"; shift; mkdir -p "$P/$p/.harness"; { echo "## Checklist"; '
              'printf -- \'- %s\\n\' "$@"; } > "$P/$p/.harness/PLAN.md"; }\n'
            + textwrap.dedent(body))
        path.chmod(path.stat().st_mode | stat.S_IEXEC)
        return path

    def environment(self, fake: Path | None, env: dict | None) -> dict:
        full = {**os.environ, **FAST, "CLAUDE_CODE_SESSION_ID": "parent", "CLAUDECODE": "1",
                **(env or {})}
        if fake:
            full["HARNESS_CLAUDE"] = str(fake)
        return full

    def run_runner(self, *args: str, fake: Path | None = None, env: dict | None = None, timeout=60):
        return subprocess.run(["bash", str(self.root / "scripts" / "run.sh"), *args],
                              capture_output=True, text=True, timeout=timeout, cwd=self.root,
                              env=self.environment(fake, env))

    def start_runner(self, *args: str, fake: Path, env: dict | None = None) -> subprocess.Popen:
        proc = subprocess.Popen(["bash", str(self.root / "scripts" / "run.sh"), *args],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                cwd=self.root, env=self.environment(fake, env))
        self.addCleanup(lambda: proc.poll() is None and proc.kill())
        return proc

    def project(self, name: str = "demo-app", header: str = "status: running\nsession: old\n",
                plan: str | None = None) -> Path:
        records = self.projects / name / ".harness"
        records.mkdir(parents=True)
        (records / "STATUS.md").write_text(header)
        if plan is not None:
            (records / "PLAN.md").write_text(plan)
        return self.projects / name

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
              2) status demo-app running; plan demo-app '[x] S1 one' '[ ] S2 two' ;;
              3) status demo-app waiting ;;
              4) status demo-app done; plan demo-app '[x] S1 one' '[x] S2 two' ;;
            esac
        """)
        result = self.run_runner("작은 데모 앱을 만들어줘", fake=fake)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.prompts(), ["/harness 작은 데모 앱을 만들어줘"] * 2
                         + ["/harness-resume demo-app"] * 2)
        self.assertIn("done: projects/demo-app (2 items ticked)", result.stdout)
        logs = list((self.projects / ".runs").glob("*.jsonl"))
        self.assertEqual(len(logs), 4, "sessions started in the same second must not share a log")
        self.assertEqual(len(list((self.projects / ".runs").glob("runner-*.log"))), 1)
        self.assertFalse((self.root / ".claude" / "hooks" / "__pycache__").exists())

    def test_what_the_sessions_cost_is_in_the_runners_log(self):
        # Two real runs cost $95 and $222, and nothing the owner reads said so.
        # A headless session reports its total so far in every `result` event.
        fake = self.stand_in("""
            cost() { echo "{\\"type\\":\\"result\\",\\"subtype\\":\\"success\\",\\"result\\":\\"ok\\",\\"total_cost_usd\\":$1}"; }
            case $n in
              1) status demo-app running; plan demo-app '[ ] S1 one'; cost 0.40; cost 1.5 ;;
              2) status demo-app running; cost '"a lot"' ;;
              3) status demo-app running; cost -3 ;;
              4) status demo-app running ;;
              5) status demo-app done; plan demo-app '[x] S1 one'; cost 2.25 ;;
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
            status demo-app done
        """
        def arguments(env):
            (self.root / "count").unlink(missing_ok=True)
            shutil.rmtree(self.projects / "demo-app", ignore_errors=True)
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
        fake = self.stand_in("status demo-app done; plan demo-app '[x] S1 one'")
        plain = self.run_runner("build it", fake=fake, env={"CLAUDE_CONFIG_DIR": str(self.root / "nowhere")})
        self.assertEqual(plain.returncode, 0, plain.stdout + plain.stderr)
        self.assertNotIn("no transcript", plain.stdout)
        self.assertNotIn("cost breakdown", plain.stdout)

        (self.root / "count").unlink()
        shutil.rmtree(self.projects / "demo-app")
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
            status demo-app done
        """
        result = self.run_runner("build it", fake=self.stand_in(body))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual((self.root / "ttl-1").read_text().strip(), "1h")
        (self.root / "count").unlink()
        shutil.rmtree(self.projects / "demo-app")
        result = self.run_runner("build it", fake=self.stand_in(body), env={"CLAUDE_CODE_PROMPT_CACHE_TTL": "5m"})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual((self.root / "ttl-1").read_text().strip(), "5m", "the owner's own setting was overridden")

    def test_an_api_key_in_dot_env_reaches_the_sessions_and_never_a_log(self):
        body = """
            echo "${ANTHROPIC_API_KEY:-unset}|${HARNESS_EFFORT:-unset}|${OTHER:-unset}" > "$here/seen-$n"
            printf '%s\\n' "$@" > "$here/args-$n"
            status demo-app done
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
        logs = "".join(p.read_text() for p in (self.projects / ".runs").iterdir() if p.is_file())
        self.assertNotIn("sk-test-1234", result.stdout + result.stderr + logs)
        # what is really in the environment wins over the file
        (self.root / "count").unlink()
        shutil.rmtree(self.projects / "demo-app")
        result = self.run_runner("build it", fake=self.stand_in(body), env={"ANTHROPIC_API_KEY": "sk-from-env"})
        self.assertEqual((self.root / "seen-1").read_text().strip(), "sk-from-env|medium|two words")
        self.assertIn("already in the environment, which wins: ANTHROPIC_API_KEY", result.stdout)

    def test_a_key_file_that_others_can_read_is_refused(self):
        # A shared machine, a group-writable folder and umask 002: a .env written
        # the ordinary way is readable by everyone in the group.
        env_file = self.root / ".env"
        env_file.write_text("ANTHROPIC_API_KEY=sk-test-1234\n")
        fake = self.stand_in("status demo-app done")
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
        fake = self.stand_in("status demo-app done")
        self.assertEqual(self.run_runner("x", fake=fake).returncode, 0)
        _n, _prompt, wait, session = self.calls()[0]
        self.assertEqual((wait, session), ("0", "none"))

    def test_a_request_about_an_earlier_project_is_resumed_not_sent_again(self):
        self.project("old-app", "status: done\nsession: long-ago\n")
        fake = self.stand_in("""
            case $n in
              1) status old-app running ;;
              *) status old-app done ;;
            esac
        """)
        result = self.run_runner("add dark mode to old-app", fake=fake)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.prompts(), ["/harness add dark mode to old-app", "/harness-resume old-app"])

    def test_the_project_carrying_the_session_id_is_the_one_taken(self):
        fake = self.stand_in("""
            case $n in
              1) status aaa-prototype done someone-else; status zeta-real running ;;
              *) status zeta-real done ;;
            esac
        """)
        result = self.run_runner("build zeta", fake=fake)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.prompts(), ["/harness build zeta", "/harness-resume zeta-real"])
        self.assertIn("done: projects/zeta-real", result.stdout)
        self.assertNotIn("aaa-prototype", result.stdout)

    def test_without_a_session_id_only_a_project_the_session_took_is_adopted(self):
        self.project("someone-elses", "status: running\nsession: theirs\n")
        fake = self.stand_in("""
            printf 'status: running\\nsession: theirs\\nnext: they go on\\n' \\
              > "$P/someone-elses/.harness/STATUS.md"
            case $n in
              1) : ;;
              2) status mine running ;;
              *) status mine done ;;
            esac
        """, announce=False)
        result = self.run_runner("build mine", fake=fake)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.prompts(), ["/harness build mine", "/harness build mine",
                                          "/harness-resume mine"])

    def test_a_symlinked_project_folder_is_found(self):
        fake = self.stand_in("""
            case $n in
              1) mkdir -p "$here/big-disk/widget"; ln -s "$here/big-disk/widget" "$P/widget"
                 status widget running ;;
              *) status widget done ;;
            esac
        """)
        result = self.run_runner("build a widget", fake=fake)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.prompts(), ["/harness build a widget", "/harness-resume widget"])

    def test_a_renamed_project_is_followed_and_vanished_records_end_the_run(self):
        self.project("widget")
        fake = self.stand_in("""
            case $n in
              1) mv "$P/widget" "$P/widget-app"; status widget-app running ;;
              2) rm -rf "$P/widget-app" ;;
            esac
        """)
        result = self.run_runner("--resume", "widget", fake=fake)
        self.assertEqual(self.prompts(), ["/harness-resume widget", "/harness-resume widget-app"])
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertIn("records of projects/widget-app are gone", result.stderr)

    def test_finishing_in_the_last_allowed_session_is_success(self):
        self.project()
        result = self.run_runner("--resume", "demo-app", fake=self.stand_in("status demo-app done"),
                                 env={"HARNESS_MAX_SESSIONS": "1"})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(len(self.calls()), 1)


class ReadsTheStatus(RunnerCase):
    def test_done_is_read_from_the_header_only_and_however_it_is_spelt(self):
        self.project(header="Status: running\nsession: old\n\n## Notes\nstatus: done\n",
                     plan="## Checklist\n- [x] S1 a\n- [ ] S2 b\n")
        fake = self.stand_in("""
            printf 'Status : done \\r\\nsession: x\\r\\n' > "$P/demo-app/.harness/STATUS.md"
        """)
        result = self.run_runner("--resume", "demo-app", fake=fake)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(len(self.calls()), 1, "a `status: done` line in the notes was taken for the status, "
                                               "or the header's own `done` was not recognised")

    def test_resume_of_a_finished_project_starts_no_session(self):
        self.project(header="status: done\n")
        result = self.run_runner("--resume", "demo-app", fake=self.stand_in("exit 0"))
        self.assertEqual(result.returncode, 0)
        self.assertEqual(self.calls(), [])
        self.assertIn("no checklist", result.stdout)
        self.assertIn("No REPORT.md", result.stdout)

    def test_done_reports_the_checklist_as_it_is(self):
        project = self.project(header="status: done\n",
                               plan="## Checklist\n- [x] S1 a\n- [-] S2 b\n- [ ] V1 c\n")
        (project / ".harness" / "REPORT.md").write_text("report\n")
        result = self.run_runner("--resume", "demo-app", fake=self.stand_in("exit 0"))
        self.assertEqual(result.returncode, 0)
        self.assertIn("(1 items ticked, 1 closed without passing)", result.stdout)
        self.assertIn(str(project / ".harness" / "REPORT.md"), result.stdout)
        self.assertIn("1 checklist item(s) are still open", result.stderr)

    def test_a_session_that_never_exits_after_done_is_ended_and_reported(self):
        self.project()
        fake = self.stand_in("""
            status demo-app done; echo $$ > "$here/pid"; sleep 300
        """)
        started = time.monotonic()
        result = self.run_runner("--resume", "demo-app", fake=fake, env={"HARNESS_DONE_GRACE": "1"})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertLess(time.monotonic() - started, 30)
        self.assertIn("has not exited", result.stdout)
        self.assertTrue(self.gone(int((self.root / "pid").read_text())))

    def test_a_finished_session_that_only_waits_is_ended_soon_and_a_working_one_is_left_alone(self):
        # A real session set a wakeup for itself while it waited for a review; the
        # project was done and the session sat there for the whole ten minutes.
        self.project()
        waiting = self.stand_in("""
            status demo-app done; echo $$ > "$here/pid"; sleep 300
        """)
        started = time.monotonic()
        result = self.run_runner("--resume", "demo-app", fake=waiting, env={"HARNESS_DONE_IDLE": "2"})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertLess(time.monotonic() - started, 30)
        self.assertIn("is done and its session has written nothing", result.stdout)
        self.assertNotIn("has not exited", result.stdout)
        self.assertTrue(self.gone(int((self.root / "pid").read_text())))
        # done, but still at work (the hook holds a finished project that has tooling
        # to remove, for example): it writes to its log, and is not cut off
        (self.root / "count").unlink()
        (self.projects / "demo-app" / ".harness" / "STATUS.md").write_text("status: running\nsession: old\n")
        working = self.stand_in("""
            status demo-app done
            for i in 1 2 3 4 5 6 7 8 9 10 11 12; do echo "{\\"type\\":\\"system\\",\\"n\\":$i}"; sleep 0.5; done
            touch "$here/finished-by-itself"
        """)
        result = self.run_runner("--resume", "demo-app", fake=working, env={"HARNESS_DONE_IDLE": "3"})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue((self.root / "finished-by-itself").exists(), result.stdout)
        self.assertNotIn("ended here", result.stdout)

    def test_a_session_over_the_time_limit_is_ended_and_the_run_goes_on(self):
        self.project()
        fake = self.stand_in("""
            case $n in
              1) status demo-app running; sleep 300 ;;
              *) status demo-app done ;;
            esac
        """)
        result = self.run_runner("--resume", "demo-app", fake=fake, env={"HARNESS_SESSION_TIMEOUT": "1"})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(len(self.calls()), 2)
        self.assertIn("HARNESS_SESSION_TIMEOUT", result.stdout)


class WaitsAndGivesUp(RunnerCase):
    def test_failed_starts_of_a_waiting_project_are_retried_not_counted_as_stalls(self):
        self.project(header="status: waiting\nsession: old\nnote: stuck\n")
        fake = self.stand_in("""
            [ $n -le 6 ] && exit 1
            status demo-app done
        """)
        result = self.run_runner("--resume", "demo-app", fake=fake)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(len(self.calls()), 7)

    def test_it_gives_up_on_a_project_that_keeps_stalling(self):
        self.project(header="status: running\nsession: old\nphase: build\nnext: step\n")
        fake = self.stand_in("status demo-app waiting")
        result = self.run_runner("--resume", "demo-app", fake=fake, env={"HARNESS_QUICK_SECONDS": "0"})
        self.assertEqual(result.returncode, 4, result.stdout + result.stderr)
        self.assertEqual(len(self.calls()), 5)

    def test_a_waiting_project_that_still_changes_is_not_a_stall(self):
        self.project(plan="## Checklist\n- [ ] S1 a big item\n")
        fake = self.stand_in("""
            status demo-app waiting
            echo "tried approach $n" > "$P/demo-app/.harness/evidence-$n.txt"
            [ $n -ge 8 ] && status demo-app done
        """)
        result = self.run_runner("--resume", "demo-app", fake=fake, env={"HARNESS_QUICK_SECONDS": "0"})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(len(self.calls()), 8)

    def test_sessions_that_change_nothing_get_the_backoff_however_long_they_ran(self):
        self.project()
        result = self.run_runner("--resume", "demo-app", fake=self.stand_in("exit 0"),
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
        result = self.run_runner("--resume", "demo-app", fake=fake, env={"HARNESS_MAX_SESSIONS": "1"})
        self.assertEqual(result.returncode, 5)
        self.assertIn("usage limit reached, resets 3am", result.stdout)
        self.assertIn("projects/demo-app is running", result.stderr)

    def test_it_stops_after_the_session_limit(self):
        self.project()
        result = self.run_runner("--resume", "demo-app", fake=self.stand_in("exit 0"),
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
        self.project("widget")
        for args in ([""], ["   "], ["--resume=widget"], ["-x", "y"], ["--"], ["--resume"],
                     ["--resume", "widget", "extra"]):
            self.assert_refused(*args)

    def test_a_request_that_starts_with_a_dash_goes_after_two_dashes(self):
        result = self.run_runner("--", "-n -e", "$(touch pwned) `id`", fake=self.stand_in("status w done"))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.prompts(), ["/harness -n -e $(touch pwned) `id`"])
        self.assertFalse((self.root / "pwned").exists())

    def test_resume_takes_a_project_name_with_or_without_a_trailing_slash(self):
        self.project("widget")
        for name in ("nope", "widget/.", "../projects/widget", ".", "..", "", "widget/sub"):
            self.assert_refused("--resume", name)
        self.assertIn("no project named 'nope'",
                      self.run_runner("--resume", "nope", fake=self.stand_in("exit 0")).stderr)
        result = self.run_runner("--resume", "widget/", fake=self.stand_in("status widget done"))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.prompts(), ["/harness-resume widget"])

    def test_bad_environment_values_are_refused_before_any_session(self):
        self.project()
        bad = {"HARNESS_RETRY_WAIT": ["10m", "0.5", "-1", "abc", "600s"],
               "HARNESS_MAX_SESSIONS": ["0", "2.9", "1e1", "0x10", "inf", "5000000", "9" * 5000],
               "HARNESS_SESSION_TIMEOUT": ["1h"], "HARNESS_POLL_SECONDS": ["0"]}
        for name, values in bad.items():
            for value in values:
                self.assert_refused("--resume", "demo-app", env={name: value}, why=name)

    def test_a_missing_executable_is_refused_at_once(self):
        self.project()
        fake = self.stand_in("exit 0")
        for value in (str(self.root / "no-such-claude"), f"{fake} --verbose", str(self.root)):
            result = self.run_runner("--resume", "demo-app", env={"HARNESS_CLAUDE": value})
            self.assertEqual(result.returncode, 2, value)
            self.assertIn("cannot find the claude executable", result.stderr)
        self.assertEqual(self.calls(), [])

    def test_a_session_that_cannot_be_executed_ends_the_run(self):
        self.project()
        result = self.run_runner("--resume", "demo-app", fake=self.stand_in("exit 127"))
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertEqual(len(self.calls()), 1)


class StartedAndStoppedFromOutside(RunnerCase):
    def test_it_works_through_a_symlink_from_another_directory(self):
        elsewhere = self.root / "home" / "bin"
        elsewhere.mkdir(parents=True)
        (elsewhere / "harness-run").symlink_to(self.root / "scripts" / "run.sh")
        (elsewhere / "scripts").mkdir()  # a decoy for CDPATH
        fake = self.stand_in('status w done; pwd > "$here/cwd"')
        shutil.copy(fake, elsewhere / "my-claude")
        result = subprocess.run(
            ["sh", "harness-run", "build w"], capture_output=True, text=True, timeout=60, cwd=elsewhere,
            env={**self.environment(None, {"HARNESS_CLAUDE": "./my-claude", "CDPATH": str(elsewhere)})})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual((self.root / "cwd").read_text().strip(), str(self.root))
        self.assertTrue(list((self.projects / ".runs").glob("*.jsonl")))
        self.assertFalse((elsewhere / "projects").exists())
        self.assertFalse((self.root / "home" / "projects").exists())

    def test_sigterm_ends_the_session_and_what_it_started(self):
        self.project()
        fake = self.stand_in("""
            sleep 300 & echo "$$ $!" > "$here/pids"; wait
        """)
        runner = self.start_runner("--resume", "demo-app", fake=fake)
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
        runner = self.start_runner("--resume", "demo-app", fake=fake)
        self.wait_for((self.root / "started").exists)
        runner.send_signal(signal.SIGINT)
        runner.communicate(timeout=30)
        self.assertEqual(runner.returncode, 130)
        self.assertEqual(len(self.calls()), 1)

    def test_a_second_runner_on_the_same_project_is_refused(self):
        self.project()
        fake = self.stand_in("""
            touch "$here/started"; sleep 3; status demo-app done
        """)
        first = self.start_runner("--resume", "demo-app", fake=fake)
        self.wait_for((self.root / "started").exists)
        second = self.run_runner("--resume", "demo-app", fake=fake)
        self.assertEqual(second.returncode, 3, second.stdout + second.stderr)
        self.assertIn("another runner is already working on projects/demo-app", second.stderr)
        first.communicate(timeout=30)
        self.assertEqual(first.returncode, 0)
        self.assertEqual(len(self.calls()), 1, "the second runner started a session of its own")

    def test_a_reader_that_goes_away_does_not_stop_the_run(self):
        self.project()
        fake = self.stand_in("""
            sleep 1
            [ $n -ge 2 ] && status demo-app done
        """)
        runner = self.start_runner("--resume", "demo-app", fake=fake)
        runner.stdout.close()
        runner.stderr.close()
        self.assertEqual(runner.wait(timeout=30), 0)
        log = next((self.projects / ".runs").glob("runner-*.log")).read_text()
        self.assertIn("done: projects/demo-app", log)


if __name__ == "__main__":
    unittest.main()
