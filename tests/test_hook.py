"""The stop and session-start hooks, run the way Claude Code runs them."""

from __future__ import annotations

import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path

from _support import header, load_hook, make_project, run_hook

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

    def status(self, name="demo") -> dict:
        return load_hook().read_status(self.root / "projects" / name)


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
        (self.root / "projects" / "demo" / ".harness" / "STATUS.md").write_bytes(b"\xff\xfe\x00broken")
        code, out, _ = run_hook(self.root, "stop", STOP)
        self.assertIsNone(out)

    def test_no_projects_directory_is_fine(self):
        self.assertIsNone(self.stop())
        code, out, _ = run_hook(self.root, "session-start", {"session_id": "S1"})
        self.assertEqual(code, 0)
        self.assertIn("harness", out["hookSpecificOutput"]["additionalContext"])


class SessionStartHook(HookCase):
    def context(self, session="S1", **payload) -> str:
        code, out, err = run_hook(self.root, "session-start", {"session_id": session, **payload})
        self.assertEqual(code, 0, err)
        self.assertEqual(out["hookSpecificOutput"]["hookEventName"], "SessionStart")
        return out["hookSpecificOutput"]["additionalContext"]

    def test_a_bound_session_is_pointed_back_at_its_project(self):
        make_project(self.root, status=header(phase="build", nxt="S2 second thing"), plan=PLAN)
        phases = self.root / ".claude" / "skills" / "harness" / "phases"
        phases.mkdir(parents=True)
        (phases / "build.md").write_text("guide")
        text = self.context(source="compact")
        self.assertIn("This session is working on projects/demo", text)
        self.assertIn("checklist 1/3 ticked", text)
        self.assertIn(str(phases / "build.md"), text)
        self.assertIn(str(self.root / "projects" / "demo" / ".harness" / "STATUS.md"), text)

    def test_other_sessions_see_unfinished_projects_listed(self):
        make_project(self.root, "alpha", status=header(session="old", phase="plan"))
        make_project(self.root, "beta", status=header(status="done", session="old"))
        text = self.context(session="fresh")
        self.assertIn("Unfinished: projects/alpha", text)
        self.assertNotIn("projects/beta", text)
        self.assertNotIn("This session is working on", text)

    def test_leftover_tooling_is_reported_whatever_state_the_project_is_in(self):
        for state in ("done", "waiting", "running"):
            make_project(self.root, state, status=header(status=state, session="old"),
                         tooling="- [installed] plugin b@m (local) - remove: x\n")
        text = self.context(session="fresh")
        for state in ("done", "waiting", "running"):
            self.assertRegex(text, rf"projects/{state} (is done but|still has) tooling the harness installed")
        self.assertEqual(text.count("plugin b@m"), 3)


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
        empty = self.hook.summary(self.root / "projects" / "missing")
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


if __name__ == "__main__":
    unittest.main()
