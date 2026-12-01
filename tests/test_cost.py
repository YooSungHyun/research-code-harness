"""scripts/cost.py: where a run's money went, from the transcripts Claude Code
keeps. The transcripts here are written by hand in the shape of real ones."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from _support import ROOT

COST = ROOT / "scripts" / "cost.py"


def call(ident, model="claude-fable-5-2", output=0, read=0, write5=0, write1=0, fresh=0,
         thinking=0, tools=0):
    usage = {"input_tokens": fresh, "output_tokens": output, "cache_read_input_tokens": read,
             "cache_creation_input_tokens": write5 + write1,
             "cache_creation": {"ephemeral_5m_input_tokens": write5, "ephemeral_1h_input_tokens": write1},
             "output_tokens_details": {"thinking_tokens": thinking}}
    content = [{"type": "tool_use", "id": f"{ident}-t{n}", "name": "Bash", "input": {}} for n in range(tools)]
    return json.dumps({"type": "assistant", "message": {"id": ident, "model": model, "usage": usage,
                                                        "content": content}})


class CostCase(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="harness-cost-"))
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        self.kept = self.home / "projects" / "-data-some-harness"
        self.kept.mkdir(parents=True)

    def session(self, ident: str, lines: list[str], agents: dict | None = None) -> None:
        (self.kept / f"{ident}.jsonl").write_text("\n".join(lines) + "\n")
        for name, (kind, agent_lines) in (agents or {}).items():
            folder = self.kept / ident / "subagents"
            folder.mkdir(parents=True, exist_ok=True)
            (folder / f"{name}.jsonl").write_text("\n".join(agent_lines) + "\n")
            if kind:
                (folder / f"{name}.meta.json").write_text(json.dumps({"agentType": kind}))

    def run_cost(self, *args: str):
        return subprocess.run([sys.executable, "-B", str(COST), *args], capture_output=True, text=True,
                              timeout=60, env={**os.environ, "CLAUDE_CONFIG_DIR": str(self.home)})

    def test_each_kind_of_token_is_priced_and_the_actors_are_told_apart(self):
        self.session("s1", [
            call("m1", output=100_000, thinking=40_000, read=1_000_000, write1=100_000, tools=1),
            call("m2", output=50_000, read=2_000_000, write1=50_000, fresh=1_000, tools=2),
        ], agents={
            "agent-a": ("reviewer", [call("r1", output=200_000, thinking=100_000, read=500_000, write5=300_000, tools=1)]),
            "agent-b": ("reviewer", [call("r2", output=0, read=0, write5=100_000)]),
            "agent-c": (None, [call("g1", output=10_000)]),
        })
        result = self.run_cost("s1")
        self.assertEqual(result.returncode, 0, result.stderr)
        out = result.stdout
        # main: output 150k*40 + read 3M*0.20 + 1h write 150k*16 + input 1k*8, per million
        self.assertRegex(out, r"main +1 +2 +9\.01 +42% +6\.00 +1\.60 +2\.40 +0\.60 +2,051,000")
        # reviewers: output 200k*40 + read 500k*0.20 + 5m write 400k*10
        self.assertRegex(out, r"reviewer +2 +2 +12\.10 +56% +8\.00 +4\.00 +4\.00 +0\.10 +800,000")
        self.assertRegex(out, r"agent +1 +1 +0\.40 ")
        self.assertIn("$21.51 in 1 session(s): written $14.40 (of it thinking $5.60), "
                      "context written to the cache $6.40, context read back $0.70", out)
        self.assertIn("calls that carried exactly one tool call: 2 of 5", out)

    def test_a_call_repeated_in_the_transcript_counts_once_with_its_final_numbers(self):
        # A transcript has one line per block of an answer, the first with the
        # output count of that moment (a real run: 23k summed against 2.3M billed).
        self.session("s1", [call("m1", output=10, read=1000), call("m1", output=5_000, read=1000, tools=1),
                            call("m1", output=250_000, read=1000, tools=2)])
        out = self.run_cost("s1").stdout
        self.assertRegex(out, r"main +1 +1 +10\.00 ")
        self.assertIn("exactly one tool call: 0 of 1", out)  # the same tool call seen twice, and a second one

    def test_a_session_log_of_the_runner_names_the_session(self):
        self.session("abc-123", [call("m1", output=1_000_000)])
        log = self.home / "new-1.jsonl"
        log.write_text('not json\n{"type":"system","subtype":"init","session_id":"abc-123"}\n')
        out = self.run_cost(str(log)).stdout
        self.assertIn("$40.00 in 1 session(s)", out)

    def test_several_sessions_of_one_run_are_added_up(self):
        self.session("s1", [call("m1", output=1_000_000)])
        self.session("s2", [call("m2", output=500_000)])
        result = self.run_cost("s1", "s2", "s1", "gone")
        self.assertEqual(result.returncode, 0)
        self.assertIn("$60.00 in 2 session(s)", result.stdout)
        self.assertIn("no transcript found for session gone", result.stdout)

    def test_a_model_without_a_checked_price_gets_tokens_and_no_invented_dollars(self):
        self.session("s1", [call("m1", model="some-new-model", output=1234, read=5678, write5=10)])
        out = self.run_cost("s1").stdout
        self.assertIn("no price known here for some-new-model", out)
        self.assertRegex(out, r"main +1 +1 +1,234 +0 +10 +5,678 ")
        self.assertNotIn("$", out)

    def test_one_small_agent_on_another_model_does_not_take_the_dollars_away(self):
        # A real run: two page-fetching agents on a cheaper model, and the whole
        # breakdown fell back to bare token counts.
        self.session("s1", [call("m1", output=1_000_000)],
                     agents={"agent-w": ("web-fetch", [call("w1", model="claude-haiku-5-5", output=4000, read=7000, write5=38000)])})
        out = self.run_cost("s1").stdout
        self.assertIn("$40.00 in 1 session(s): written $40.00", out)
        self.assertRegex(out, r"main +1 +1 +40\.00 +100%")
        self.assertRegex(out, r"web-fetch\* +1 +1 +0\.00 +0%")
        self.assertIn("* not in the dollars above, no price known here for claude-haiku-5-5: 4,000 tokens "
                      "written, 38,000 put into the cache, 7,000 read back", out)

    def test_nothing_found_is_said_and_is_an_error(self):
        result = self.run_cost("nope")
        self.assertEqual(result.returncode, 1)
        self.assertIn("no transcript found for session nope", result.stdout)
        self.assertEqual(self.run_cost().returncode, 2)

    def test_lines_that_are_not_calls_are_ignored(self):
        self.session("s1", ["{broken", '"a string"', json.dumps({"type": "user", "message": {"content": "x"}}),
                            json.dumps({"type": "assistant", "message": {"id": "x", "model": "<synthetic>",
                                                                         "usage": {"output_tokens": 9}}}),
                            json.dumps({"type": "assistant", "message": "odd"}),
                            call("m1", output=1_000_000)])
        self.assertIn("$40.00 in 1 session(s)", self.run_cost("s1").stdout)


if __name__ == "__main__":
    unittest.main()
