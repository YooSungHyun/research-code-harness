"""The stop and session-start hooks, run the way Claude Code runs them."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from _support import HOOK, PHASES, RULES, header, load_hook, make_project, run_hook

PLAN = """# Plan

## Checklist

- [x] S1 first thing
  - cases: C1
  - done: 2026-11-27 ok
- [ ] S2 second thing
  - check: `true`
- [ ] V1 run everything

## Changes
- 2026-11-27 added S2: needed
"""
STOP = {"session_id": "S1", "hook_event_name": "Stop", "stop_hook_active": False,
        "background_tasks": [], "session_crons": []}


class HookCase(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="harness-hook-"))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)

    def stop(self, **payload):
        code, out, err = run_hook(self.root, "stop", {**STOP, **payload})
        self.assertEqual(code, 0, err)
        return out

    def status(self) -> dict:
        return load_hook().read_status(self.root)


class StopHook(HookCase):
    def test_a_session_with_no_project_may_stop(self):
        self.assertIsNone(self.stop())
        make_project(self.root, status=header(session="someone-else"))
        self.assertIsNone(self.stop())

    def test_a_running_project_sends_its_session_back_to_work(self):
        make_project(self.root, status=header(nxt="S2 second thing"), plan=PLAN)
        out = self.stop()
        self.assertEqual(out["decision"], "block")
        self.assertIn("next: S2 second thing", out["reason"])
        self.assertIn("checklist 1/3 ticked; first open item: S2 second thing", out["reason"])
        self.assertIn("Nobody is there to ask", out["reason"])
        self.assertNotIn("waiting", out["reason"])

    def test_waiting_and_finished_projects_let_the_session_stop(self):
        project = make_project(self.root, status=header(status="waiting"))
        self.assertIsNone(self.stop())
        (project / ".harness" / "STATUS.md").write_text(header(status="done"))
        self.assertIsNone(self.stop())

    def test_pending_background_work_lets_the_session_stop_for_now(self):
        make_project(self.root, status=header())
        self.assertIsNone(self.stop(background_tasks=[{"id": "agent-1"}]))
        self.assertIsNone(self.stop(session_crons=[{"id": "wake"}]))
        self.assertEqual(self.stop()["decision"], "block")

    def test_done_is_refused_while_the_checklist_has_open_items(self):
        make_project(self.root, status=header(status="done"), plan=PLAN)
        out = self.stop()
        self.assertEqual(out["decision"], "block")
        self.assertIn("S2 second thing", out["reason"])
        self.assertIn("V1 run everything", out["reason"])
        self.assertNotIn("S1 first thing", out["reason"])

    def test_an_item_closed_without_passing_does_not_hold_the_run_but_is_counted(self):
        plan = PLAN.replace("- [ ] S2", "- [x] S2").replace("- [ ] V1", "- [-] V1")
        project = make_project(self.root, status=header(status="done"), plan=plan)
        self.assertIsNone(self.stop())
        (project / ".harness" / "STATUS.md").write_text(header())
        reason = self.stop()["reason"]
        self.assertIn("checklist 2/3 ticked, 1 closed without passing; nothing open", reason)

    def test_done_with_an_open_item_points_to_closing_not_to_deleting(self):
        make_project(self.root, status=header(status="done"), plan=PLAN)
        reason = self.stop()["reason"]
        self.assertIn("`- [-]`", reason)
        self.assertNotIn("remove an item", reason)

    def test_done_is_refused_while_installed_tooling_remains(self):
        tooling = ("## Installed by the harness\n"
                   "- [removed] plugin a@m (local) - removed 2026-11-27\n"
                   "- [installed] plugin b@m (local) - remove: claude plugin uninstall b@m -s local\n")
        project = make_project(self.root, status=header(status="done"), tooling=tooling,
                               plan=PLAN.replace("- [ ]", "- [x]"))
        out = self.stop()
        self.assertEqual(out["decision"], "block")
        self.assertIn("plugin b@m", out["reason"])
        self.assertNotIn("plugin a@m", out["reason"])
        (project / ".harness" / "TOOLING.md").write_text(tooling.replace("[installed]", "[removed]"))
        self.assertIsNone(self.stop())

    def test_repeated_stops_escalate_then_release_without_trapping(self):
        make_project(self.root, status=header())
        reasons = []
        for _ in range(10):
            out = self.stop()
            self.assertEqual(out["decision"], "block")
            reasons.append(out["reason"])
        self.assertNotIn("times with nothing changing", reasons[1])
        self.assertIn("stopped 3 times with nothing changing", reasons[2])
        self.assertIn("change the plan", reasons[2])
        released = self.stop()
        self.assertNotIn("decision", released)
        self.assertIn("waiting", released["systemMessage"])
        self.assertEqual(self.status()["status"], "waiting")
        self.assertIsNone(self.stop())

    def test_any_change_in_the_records_counts_as_progress(self):
        project = make_project(self.root, status=header())
        for _ in range(5):
            self.stop()
        time.sleep(0.02)
        (project / ".harness" / "ISSUES.md").write_text("## something happened\n")
        out = self.stop()
        self.assertNotIn("times with nothing changing", out["reason"])

    def test_limits_can_be_set_from_the_environment(self):
        make_project(self.root, status=header())
        env = {"HARNESS_STUCK_STOPS": "1", "HARNESS_IDLE_STOPS": "2"}
        first = run_hook(self.root, "stop", STOP, env)[1]
        self.assertIn("stopped 1 times", first["reason"])
        run_hook(self.root, "stop", STOP, env)
        self.assertIn("systemMessage", run_hook(self.root, "stop", STOP, env)[1])

    def test_broken_input_or_state_never_blocks(self):
        make_project(self.root, status=header())
        for payload in ("not json", "", "[]", "null", '{"session_id": null}'):
            code, out, _ = run_hook(self.root, "stop", payload)
            self.assertNotEqual((out or {}).get("decision"), "block", payload)
            self.assertIn(code, (0, 1), payload)
        (self.root / ".harness" / "STATUS.md").write_bytes(b"\xff\xfe\x00broken")
        code, out, _ = run_hook(self.root, "stop", STOP)
        self.assertIsNone(out)

    def test_a_folder_without_a_run_hears_nothing_from_the_plugin(self):
        # The plugin may be enabled in every project of its user: where no run
        # was started, neither hook says or decides anything.
        (self.root / "src").mkdir()
        (self.root / "src" / "app.py").write_text("x = 1\n")
        for event in ("stop", "session-start"):
            code, out, err = run_hook(self.root, event, {**STOP, "session_id": "S1"})
            self.assertEqual((code, out, err), (0, None, ""), event)
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ["src"], "the hook wrote into the folder")

    def test_only_the_run_of_the_sessions_own_folder_counts(self):
        # One folder holds one run. A run in a folder above or below the one the
        # session was started in is another session's, whatever its header says.
        inner = self.root / "packages" / "inner"
        make_project(inner, status=header())
        self.assertIsNone(self.stop())                      # started above it
        self.assertEqual(run_hook(inner, "stop", STOP)[1]["decision"], "block")
        make_project(self.root, status=header(status="done"))
        self.assertEqual(run_hook(inner / ".harness", "stop", STOP)[1], None)   # started below it


class SessionStartHook(HookCase):
    def context(self, session="S1", **payload) -> str:
        code, out, err = run_hook(self.root, "session-start", {"session_id": session, **payload})
        self.assertEqual(code, 0, err)
        self.assertEqual(out["hookSpecificOutput"]["hookEventName"], "SessionStart")
        return out["hookSpecificOutput"]["additionalContext"]

    def test_a_bound_session_is_pointed_back_at_its_project(self):
        make_project(self.root, status=header(phase="build", nxt="S2 second thing"), plan=PLAN)
        text = self.context(source="compact")
        self.assertIn(f"This session is working on the harness run in {self.root}", text)
        self.assertIn("checklist 1/3 ticked", text)
        # the guide and the rules are the plugin's own files, wherever it is installed
        self.assertIn(str(PHASES / "build.md"), text)
        self.assertIn(str(RULES), text)
        self.assertIn(str(self.root / ".harness" / "STATUS.md"), text)

    def test_after_a_compaction_the_session_is_sent_to_the_index_not_to_every_file(self):
        # What a compaction drops is found again through the project's table of
        # contents; without one, the hook does not point at a file that is not there.
        project = make_project(self.root, status=header(phase="build", nxt="S2 second thing"), plan=PLAN)
        self.assertNotIn("INDEX.md", self.context(source="compact"))
        index = project / ".harness" / "INDEX.md"
        index.write_text("server.py:63 do_POST - where a to-do is added\n")
        text = self.context(source="compact")
        self.assertIn(str(index), text)
        self.assertIn("search it (grep)", text)
        self.assertNotIn("INDEX.md", self.context(session="someone-else"))

    def test_another_session_is_told_of_an_unfinished_run_and_not_of_a_finished_one(self):
        make_project(self.root, status=header(session="old", phase="plan"))
        text = self.context(session="fresh")
        self.assertIn(f"Unfinished: the harness run in {self.root}", text)
        self.assertIn("/harness:harness-resume", text)
        self.assertNotIn("This session is working on", text)
        # a run is costly: a session that only happens to be in the folder leaves it alone
        self.assertIn("do not continue it on your own", text)
        self.assertIn("runs only when typed", text)
        make_project(self.root, status=header(status="done", session="old"))
        self.assertEqual(run_hook(self.root, "session-start", {"session_id": "fresh"})[:2], (0, None))

    def test_leftover_tooling_is_reported_whatever_state_the_project_is_in(self):
        for state in ("done", "waiting", "running"):
            folder = self.root / state
            make_project(folder, status=header(status=state, session="old"),
                         tooling="- [installed] plugin b@m (local) - remove: x\n")
            code, out, err = run_hook(folder, "session-start", {"session_id": "fresh"})
            self.assertEqual(code, 0, err)
            text = out["hookSpecificOutput"]["additionalContext"]
            self.assertRegex(text, r"(is done but|still has) tooling the harness installed")
            self.assertEqual(text.count("plugin b@m"), 1)


class NeverSilentNeverTrapped(HookCase):
    """Counterexamples from an independent audit: states in which the run ended
    unnoticed, the hook kept failing, or a session could be held for ever."""

    def stops(self, count: int, before=None, env=None) -> list[str]:
        kinds = []
        for number in range(1, count + 1):
            if before:
                before(number)
            code, out, err = run_hook(self.root, "stop", STOP, env)
            self.assertEqual(code, 0, err)
            if out is None:
                kinds.append("allow")
            elif out.get("decision") == "block":
                kinds.append("stuck" if "times with nothing changing" in out["reason"] else "block")
            else:
                kinds.append("released")
        return kinds

    def test_writing_the_same_records_again_is_not_progress(self):
        project = make_project(self.root, status=header())
        rewrite = lambda _n: (project / ".harness" / "STATUS.md").write_text(header())
        kinds = self.stops(12, before=rewrite)
        self.assertEqual(kinds[:2] + kinds[2:10], ["block"] * 2 + ["stuck"] * 8)
        self.assertEqual(kinds[10], "released")

    def test_a_file_dated_in_the_future_does_not_hide_real_work(self):
        project = make_project(self.root, status=header(), plan="## Checklist\n")
        future = project / ".harness" / "from-an-archive.txt"
        future.write_text("x")
        os.utime(future, (time.time() + 10 ** 8, time.time() + 10 ** 8))
        edit = lambda n: (project / ".harness" / "PLAN.md").write_text(f"## Checklist\n- [ ] S{n} x\n")
        self.assertEqual(self.stops(12, before=edit), ["block"] * 12)

    def test_work_on_the_code_counts_even_when_no_record_changes(self):
        project = make_project(self.root, status=header())
        edit = lambda n: (project / "app.py").write_text(f"x = {n}\n")
        self.assertEqual(self.stops(12, before=edit), ["block"] * 12)

    def test_a_damaged_counter_file_does_not_disable_the_hook(self):
        make_project(self.root, status=header())
        self.stops(1)
        counter = next((self.root / ".harness" / ".hook").glob("*.json"))
        key = str(self.root)
        for content in ("[]", "null", "5", '"x"', "garbage{", json.dumps({key: {"marker": 1, "idle": None}}),
                        json.dumps({key: "x"})):
            counter.write_text(content)
            self.assertEqual(self.stops(3), ["block", "block", "stuck"], content)

    def test_the_count_moves_elsewhere_when_its_folder_cannot_be_used(self):
        make_project(self.root, status=header())
        (self.root / ".harness" / ".hook").write_text("a file where the folder should be")
        # outside the project folder, as a real temporary directory is: a count kept
        # inside it would itself be a change at every stop
        spare = Path(tempfile.mkdtemp(prefix="harness-hook-tmp-"))
        self.addCleanup(shutil.rmtree, spare, ignore_errors=True)
        kinds = self.stops(12, env={"TMPDIR": str(spare)})
        self.assertEqual(kinds[2], "stuck")
        self.assertEqual(kinds[10], "released")   # still counted, so still never trapped
        self.assertEqual(self.status()["status"], "waiting")

    def test_without_any_place_to_count_the_session_is_not_held(self):
        make_project(self.root, status=header())
        os.environ["CLAUDE_PROJECT_DIR"] = str(self.root)
        self.addCleanup(os.environ.pop, "CLAUDE_PROJECT_DIR", None)
        hook = load_hook()
        hook.write_whole = lambda *_args: False
        out = hook.stop(dict(STOP))
        self.assertNotIn("decision", out)
        self.assertIn("does not hold the session", out["systemMessage"])

    def test_waiting_is_written_into_the_header_and_nothing_else_is_touched(self):
        body = ("\n## Decisions\nNote: the user wants PostgreSQL, not SQLite\n"
                "Status: S1-S4 verified, S5 failing on CI only\n  note: keep port 8000 free\n\n"
                "```\nstatus: running | waiting | done\n```\n")
        project = make_project(self.root, status=header() + body)
        self.assertEqual(self.stops(11)[-1], "released")
        text = (project / ".harness" / "STATUS.md").read_text()
        self.assertTrue(text.startswith("status: waiting\nnote: stopped 10 times with nothing changing\n"
                                        "session: S1\n"))
        self.assertTrue(text.endswith(body), "the notes below the header were changed")

    def test_line_endings_and_a_symlinked_status_file_survive(self):
        project = make_project(self.root)
        real = self.root / "elsewhere.md"
        real.write_bytes(header().replace("\n", "\r\n").encode() + b"\r\nbody \xff\r\n")
        (project / ".harness" / "STATUS.md").symlink_to(real)
        self.assertEqual(self.stops(11)[-1], "released")
        self.assertTrue((project / ".harness" / "STATUS.md").is_symlink())
        data = real.read_bytes()
        self.assertTrue(data.startswith(b"status: waiting\r\nnote: "))
        self.assertTrue(data.endswith(b"\r\nbody \xff\r\n"))
        self.assertNotIn(b"waiting\nnote", data)

    def test_a_read_only_status_file_releases_with_a_message_instead_of_failing(self):
        project = make_project(self.root, status=header())
        status_file = project / ".harness" / "STATUS.md"
        status_file.chmod(0o444)
        self.addCleanup(status_file.chmod, 0o644)
        kinds = self.stops(12)
        self.assertEqual(kinds[10:], ["released", "released"])
        code, out, _ = run_hook(self.root, "stop", STOP)
        self.assertIn("could not be rewritten", out["systemMessage"])
        self.assertEqual(self.status()["status"], "running")

    def test_hooks_running_at_the_same_moment_leave_the_status_file_whole(self):
        notes = "\n## Notes\n" + "".join(f"- decision {i}: worth keeping\n" for i in range(40))
        expected = header().replace("status: running\n", "status: waiting\nnote: stopped 10 times "
                                    "with nothing changing\n") + notes
        env = {**os.environ, "CLAUDE_PROJECT_DIR": str(self.root)}
        for trial in range(6):
            project = make_project(self.root / f"p{trial}", status=header(session=f"T{trial}") + notes)
            env = {**os.environ, "CLAUDE_PROJECT_DIR": str(project)}
            payload = json.dumps({**STOP, "session_id": f"T{trial}"})
            for _ in range(10):
                run_hook(project, "stop", payload)
            procs = [subprocess.Popen([sys.executable, "-B", str(HOOK), "stop"], stdin=subprocess.PIPE,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, env=env)
                     for _ in range(8)]
            for proc in procs:
                proc.stdin.write(payload.encode())
                proc.stdin.close()
            for proc in procs:
                self.assertEqual(proc.wait(timeout=60), 0, proc.stderr.read())
                proc.stderr.close()
            text = (project / ".harness" / "STATUS.md").read_text()
            self.assertEqual(text, expected.replace("session: S1", f"session: T{trial}"))

    def test_the_count_and_a_runners_logs_are_not_taken_for_work(self):
        # Both are kept inside the records now that a run has no folder above
        # it. If they counted as changes, no stop would ever be an idle one.
        project = make_project(self.root, status=header())
        logs = project / ".harness" / ".runs"
        logs.mkdir()
        grow = lambda n: (logs / "session.jsonl").write_text("line\n" * n)
        kinds = self.stops(12, before=grow)
        self.assertEqual(kinds[2], "stuck")
        self.assertEqual(kinds[10], "released")

    def test_a_status_value_the_hook_does_not_know_holds_the_session_and_says_so(self):
        for value in ("진행중", "in progress", "active", "blocked"):
            make_project(self.root, status=header(status=value))
            out = self.stop()
            self.assertEqual(out["decision"], "block", value)
            self.assertIn("write `status: running`", out["reason"])
        text = run_hook(self.root, "session-start", {"session_id": "S1"})[1]
        self.assertIn("This session is working on the harness run in",
                      text["hookSpecificOutput"]["additionalContext"])

    def test_a_long_phase_line_in_korean_does_not_break_the_hook(self):
        phases = PHASES
        sentence = "구현 단계 진행 중이며 현재 로그인 화면과 회원 가입 화면을 만들고 있고 " * 4
        make_project(self.root, status=header(phase=sentence))
        self.assertEqual(self.stop()["decision"], "block")
        make_project(self.root, status=header(phase="x" * 400))
        self.assertEqual(self.stop()["decision"], "block")
        code, out, err = run_hook(self.root, "session-start", {"session_id": "S1"})
        self.assertEqual(code, 0, err)
        for written in ("Build (S3 of 7)", "`build`", "BUILD", "build/verify"):
            make_project(self.root, status=header(phase=written))
            self.assertIn(str(phases / "build.md"), self.stop()["reason"], written)
        make_project(self.root, status=header(phase="../../../../etc/hostname"))
        self.assertIn("SKILL.md", self.stop()["reason"])

    def test_output_does_not_depend_on_the_locale_or_on_file_names(self):
        make_project(self.root, status=header(nxt="로그인 화면 만들기"))
        ascii_only = {"LC_ALL": "C", "LANG": "C", "PYTHONUTF8": "0", "PYTHONCOERCECLOCALE": "0",
                      "PYTHONIOENCODING": "ascii"}
        code, out, err = run_hook(self.root, "stop", STOP, ascii_only)
        self.assertEqual(code, 0, err)
        self.assertIn("로그인 화면 만들기", out["reason"])
        odd = os.fsdecode(b"proj-\xc7\xd2\xc0\xcf")   # a folder name that is not UTF-8
        folder = make_project(self.root / odd, status=header())
        for event, payload in (("stop", STOP), ("session-start", {"session_id": "S1"})):
            code, out, err = run_hook(folder, event, payload, ascii_only)
            self.assertEqual(code, 0, err)
            self.assertIsNotNone(out)

    def test_limits_from_the_environment_that_make_no_sense_are_ignored(self):
        make_project(self.root, status=header())
        for value in ("abc", "", "0", "-5", "3.5", "1e3"):
            code, out, err = run_hook(self.root, "stop", STOP,
                                      {"HARNESS_IDLE_STOPS": value, "HARNESS_STUCK_STOPS": value})
            self.assertEqual(code, 0, f"{value!r}: {err}")
            self.assertEqual(out["decision"], "block", value)

    def test_a_pipe_where_a_record_should_be_does_not_hang_the_hook(self):
        project = make_project(self.root, status=header(), plan="## Checklist\n- [ ] S1 x\n")
        blocked = make_project(self.root / "other")
        os.mkfifo(blocked / ".harness" / "STATUS.md")
        (project / ".harness" / "PLAN.md").unlink()
        os.mkfifo(project / ".harness" / "PLAN.md")
        for folder in (self.root, blocked):   # a pipe for the checklist; a pipe for the status
            for event in ("stop", "session-start"):
                proc = subprocess.run([sys.executable, "-B", str(HOOK), event], input=json.dumps(STOP),
                                      capture_output=True, text=True, timeout=20,
                                      env={**os.environ, "CLAUDE_PROJECT_DIR": str(folder)})
                self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_payloads_and_event_names_slightly_off_still_work(self):
        make_project(self.root, status=header())
        for payload in ("\ufeff" + json.dumps(STOP), json.dumps(STOP) + "\n\ntrailing",
                        json.dumps(STOP) + "\n" + json.dumps({"session_id": "other"})):
            code, out, err = run_hook(self.root, "stop", payload)
            self.assertEqual((code, out["decision"]), (0, "block"), err)
        self.assertEqual(run_hook(self.root, "Stop", STOP)[1]["decision"], "block")
        self.assertIn("hookSpecificOutput", run_hook(self.root, "session_start", STOP)[1])
        self.assertEqual(run_hook(self.root, "subagent-stop", STOP)[:2], (0, None))
        for odd in ({"background_tasks": "none"}, {"background_tasks": {"count": 0}},
                    {"session_crons": "x"}):
            self.assertEqual(self.stop(**odd)["decision"], "block", odd)

    def test_long_lists_are_cut_in_messages(self):
        plan = "## Checklist\n" + "".join(f"- [ ] S{n} item\n" for n in range(500))
        make_project(self.root, status=header(status="done"), plan=plan)
        reason = self.stop()["reason"]
        self.assertIn("and 480 more", reason)
        self.assertLess(len(reason), 5000)


class Parsing(unittest.TestCase):
    """What the hook reads from files an agent wrote by hand."""

    @classmethod
    def setUpClass(cls):
        cls.hook = load_hook()

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="harness-hook-"))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)

    def test_status_header_tolerates_a_title_and_stops_at_the_body(self):
        project = make_project(self.root, status="# Status\n\n" + header() + "\n## Notes\n- note: x\nstatus: done\n")
        self.assertEqual(self.hook.read_status(project),
                         {"status": "running", "session": "S1", "phase": "build", "next": "S1 do it"})

    def test_next_may_contain_colons(self):
        project = make_project(self.root, status=header(nxt="S3: run `a: b` then c"))
        self.assertEqual(self.hook.read_status(project)["next"], "S3: run `a: b` then c")

    def test_checklist_reads_only_top_level_items_of_its_section(self):
        project = make_project(self.root, plan=PLAN)
        self.assertEqual(self.hook.checklist(project),
                         [("x", "S1", "first thing"), (" ", "S2", "second thing"),
                          (" ", "V1", "run everything")])

    def test_summary_gives_other_tools_the_state_in_one_call(self):
        plan = PLAN.replace("- [ ] V1", "- [-] V1")
        project = make_project(self.root, status=header(status="waiting"), plan=plan)
        summary = self.hook.summary(project)
        self.assertEqual(summary["status"], "waiting")
        self.assertEqual(summary["items"], [["x", "S1"], [" ", "S2"], ["-", "V1"]])
        self.assertEqual((summary["open"], summary["done"], summary["closed"]), (1, 1, 1))
        empty = self.hook.summary(self.root / "missing")
        self.assertEqual((empty["items"], empty["open"]), ([], 0))
        self.assertNotIn("status", empty)

    def test_checklist_ignores_examples_in_fences_and_other_sections(self):
        plan = ("## Design\n```\n- [ ] S9 example\n```\n- [ ] not in the checklist\n\n"
                "## Checklist\n```markdown\n- [ ] S8 fenced example\n```\n- [X] S1 done\n\n"
                "## Changes\n- [ ] S7 not an item\n")
        project = make_project(self.root, plan=plan)
        self.assertEqual(self.hook.checklist(project), [("x", "S1", "done")])

    def test_tooling_examples_in_comments_and_fences_are_not_entries(self):
        tooling = ("<!-- - [installed] example -->\n<!--\n- [installed] multi-line example\n-->\n"
                   "```\n- [installed] fenced\n```\n- [installed] plugin real@m (local)\n")
        project = make_project(self.root, tooling=tooling)
        self.assertEqual(self.hook.installed_tooling(project), ["[installed] plugin real@m (local)"])

    def test_the_header_is_read_however_it_is_decorated(self):
        rest = "session: S1\nphase: build\nnext: do S3\n"
        variants = {
            "capitalised": "Status: Running\n" + rest,
            "upper case": "STATUS: RUNNING\n" + rest.upper().replace("S1", "S1"),
            "bold keys": "**status**: running\n**session**: S1\n",
            "bold with colon": "**status:** running\n**session:** S1\n",
            "in a fence": "```\nstatus: running\n" + rest + "```\n",
            "front matter": "---\nstatus: running\n" + rest + "---\n\nbody\n",
            "byte order mark": "\ufeffstatus: running\n" + rest,
            "quoted": 'status: "running"\nsession: "S1"\n',
            "backticks": "status: `running`\nsession: `S1`\n",
            "bullets": "- status: running\n- session: S1\n",
            "blockquote": "> status: running\n> session: S1\n",
            "blank line inside": "status: running\n\n" + rest,
            "another key in between": "status: running\nlast update: today\n" + rest,
            "introduction first": "This file tracks the run.\n\nstatus: running\n" + rest,
            "comment after the value": "status: running  # still going\n" + rest,
            "full stop": "status: running.\n" + rest,
            "template left in": "status: running | waiting | done\n" + rest,
            "full-width colon": "status： running\nsession： S1\n",
            "zero-width space": "\u200bstatus: running\n" + rest,
            "session_id as key": "status: running\nsession_id: S1\n",
            "a remark after the id": "status: running\nsession: S1 (taken over at 14:00)\n",
            "form feed in next": "status: running\nnext: a\fb\nsession: S1\n",
            "old mac line ends": "status: running\rsession: S1\r",
        }
        for name, text in variants.items():
            project = make_project(self.root, status=text)
            fields = self.hook.read_status(project)
            self.assertEqual((fields.get("status"), fields.get("session", "").upper()),
                             ("running", "S1"), name)

    def test_the_first_occurrence_wins_and_the_body_is_not_the_header(self):
        project = make_project(self.root, status="status: waiting\nstatus: running\nsession: S1\n")
        self.assertEqual(self.hook.read_status(project)["status"], "waiting")
        project = make_project(self.root, status="# Log\n\n## Monday\n- status: done for S1\n")
        self.assertEqual(self.hook.read_status(project), {})
        project = make_project(self.root, status=header() + "\nDecided: sqlite.\nstatus: done\n")
        self.assertEqual(self.hook.read_status(project)["status"], "running")

    def test_checklist_items_are_found_however_the_list_is_written(self):
        variants = {
            "star bullets": "## Checklist\n* [x] S1 a\n* [ ] S2 b\n",
            "plus bullets": "## Checklist\n+ [x] S1 a\n+ [ ] S2 b\n",
            "numbered": "## Checklist\n1. [x] S1 a\n2. [ ] S2 b\n",
            "no space after the dash": "## Checklist\n-[x] S1 a\n-[ ] S2 b\n",
            "no space after the box": "## Checklist\n- [x]S1 a\n- [ ]S2 b\n",
            "empty box": "## Checklist\n- [x] S1 a\n- [] S2 b\n",
            "spaces and tabs": "## Checklist\n-  [x]  S1 a\n- [ ]\tS2 b\n",
            "one leading space": "## Checklist\n - [x] S1 a\n - [ ] S2 b\n",
            "no-break space in the box": "## Checklist\n- [x] S1 a\n- [\u00a0] S2 b\n",
            "padded and unicode ticks": "## Checklist\n- [ x ] S1 a\n- [ ] S2 b\n- [✓] S3 c\n",
            "decorated ids": "## Checklist\n- [x] **S1** a\n- [ ] S2: b\n",
            "third-level heading": "### Checklist\n- [x] S1 a\n- [ ] S2 b\n",
            "first-level heading": "# Checklist\n- [x] S1 a\n- [ ] S2 b\n",
            "no space in the heading": "##Checklist\n- [x] S1 a\n- [ ] S2 b\n",
            "colon": "## Checklist:\n- [x] S1 a\n- [ ] S2 b\n",
            "suffix": "## Checklist (v2)\n- [x] S1 a\n- [ ] S2 b\n",
            "numbered heading": "## 5. Checklist\n- [x] S1 a\n- [ ] S2 b\n",
            "closed heading": "## Checklist ##\n- [x] S1 a\n- [ ] S2 b\n",
            "korean heading": "## 체크리스트\n- [x] S1 a\n- [ ] S2 b\n",
            "bold line as heading": "**Checklist**\n- [x] S1 a\n- [ ] S2 b\n",
            "no heading at all": "# Plan\n- [x] S1 a\n- [ ] S2 b\n",
            "sub-heading of the same level": "## Checklist\n- [x] S1 a\n## Verification\n- [ ] S2 b\n",
            "byte order mark": "\ufeff## Checklist\n- [x] S1 a\n- [ ] S2 b\n",
            "windows line ends": "## Checklist\r\n- [x] S1 a\r\n- [ ] S2 b\r\n",
            "blockquoted": "## Checklist\n> - [x] S1 a\n> - [ ] S2 b\n",
            "fence never closed above": "## Design\n```\nexample\n\n## Checklist\n- [x] S1 a\n- [ ] S2 b\n",
            "the whole list in a fence": "## Checklist\n```markdown\n- [x] S1 a\n- [ ] S2 b\n```\n",
            "inline code at a line start": "```x``` is code\n## Checklist\n- [x] S1 a\n- [ ] S2 b\n",
        }
        for name, plan in variants.items():
            project = make_project(self.root, plan=plan)
            marks = {ident: mark for mark, ident, _title in self.hook.checklist(project)}
            self.assertEqual((marks.get("S1"), marks.get("S2")), ("x", " "), name)

    def test_what_is_not_an_item_is_not_counted(self):
        plan = ("## Checklist\n<!-- - [ ] ID title -->\n- [x] S1 a\n  - check: `true`\n"
                "  - [ ] a note to self under S1\n- [link](http://example.com) to the spec\n"
                "- [x](http://example.com)\n```\n- [ ] S9 example\n```\n- [-] V1 closed\n"
                "- [~] V2 closed too\n\n## Changes\n- [ ] S7 not an item\n\n# Appendix\n- [ ] no\n")
        project = make_project(self.root, plan=plan)
        self.assertEqual(self.hook.checklist(project),
                         [("x", "S1", "a"), ("-", "V1", "closed"), ("-", "V2", "closed too")])

    def test_installed_tooling_is_found_however_the_line_is_written(self):
        real = ["- [installed] plugin a@m", "* [installed] plugin a@m", "+ [installed] plugin a@m",
                "-[installed] plugin a@m", "-  [installed] plugin a@m", "- [ installed ] plugin a@m",
                "- [Installed] plugin a@m", "- **[installed]** plugin a@m", "- `[installed]` plugin a@m",
                "1. [installed] plugin a@m", "[installed] plugin a@m", "- [x] [installed] plugin a@m",
                "> - [installed] plugin a@m", "  - [installed] plugin a@m"]
        for line in real:
            project = make_project(self.root, tooling=f"## Installed by the harness\n{line}\n")
            self.assertEqual(len(self.hook.installed_tooling(project)), 1, line)

    def test_explanations_examples_and_history_are_not_installed_tooling(self):
        not_real = ["- [installed] = still present, must be removed",
                    "- [installed] -> [removed] when done",
                    "- [installed]->[removed] plugin a@m 2026-11-27",
                    "- [installed] plugin <name>@<marketplace> (local) - remove: ...",
                    "    - [installed] plugin <name>",
                    "- [installed] `<what>` - remove: `<cmd>`",
                    "- [installed] ~~plugin a@m~~ -> removed 2026-11-27",
                    "~~- [installed] plugin a@m~~",
                    "- [installed] ...",
                    "- [removed] plugin a@m (local) - removed 2026-11-27",
                    "The `[installed]` lines are removed at the end."]
        for line in not_real:
            project = make_project(self.root, tooling=f"## Installed by the harness\n{line}\n")
            self.assertEqual(self.hook.installed_tooling(project), [], line)
        project = make_project(self.root, tooling="```\n- [installed] plugin <name>\n")   # fence left open
        self.assertEqual(self.hook.installed_tooling(project), [])
        project = make_project(self.root, tooling="```\nexample\n- [installed] plugin real@m\n")
        self.assertEqual(len(self.hook.installed_tooling(project)), 1)   # malformed: err towards holding

    def test_pathological_files_are_read_in_reasonable_time(self):
        project = make_project(self.root, status=header(status="done"),
                               tooling="<!-- note\n" * 30000,
                               plan="## Checklist\n" + "```\nx\n" * 20000 + "- [x] S1 a\n")
        started = time.monotonic()
        self.assertEqual(self.hook.installed_tooling(project), [])
        self.hook.checklist(project)
        self.assertLess(time.monotonic() - started, 5)


if __name__ == "__main__":
    unittest.main()
