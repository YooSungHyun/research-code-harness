"""The browser driver against local pages, in a real headless Chromium.

Slow (each run starts a browser) and needs uv, Node and a Chromium for
Playwright; skipped when uv is missing or HARNESS_SKIP_BROWSER=1. The checks
of the scenario itself need no browser and are quick.

Most tests here are a counterexample that once passed: a page that is plainly
wrong, and a scenario that said it was fine.
"""

from __future__ import annotations

import http.server
import json
import os
import shutil
import signal
import socket
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from urllib.parse import urlsplit

from _support import BROWSE

ADD_FORM = """<!doctype html><meta charset="utf-8"><title>Focus</title>
<form id="f"><input id="new" autofocus><button>추가</button></form><input id="other"><ul id="list"></ul>
<script>
document.getElementById('f').addEventListener('submit', e => {
  e.preventDefault(); const box = document.getElementById('new'); if (!box.value.trim()) return;
  const li = document.createElement('li'); li.textContent = box.value; box.value = '';
  document.getElementById('list').appendChild(li); AFTER
});
</script>"""

PAGES = {
    "keeps-focus.html": ADD_FORM.replace("AFTER", ""),
    # After every addition the page moves the focus away, the way a list that
    # is drawn again with an open editor in it did in a real run.
    "steals-focus.html": ADD_FORM.replace("AFTER", "document.getElementById('other').focus();"),
    "index.html": """<!doctype html><meta charset="utf-8"><title>Todo</title>
<h1>할 일</h1><form id="f"><input id="new"><button>추가</button></form><ul id="list"></ul>
<p id="hidden" style="display:none">숨은 글자</p>
<script>
document.getElementById('f').addEventListener('submit', e => {
  e.preventDefault(); const v = document.getElementById('new').value.trim(); if (!v) return;
  const li = document.createElement('li'); li.textContent = v;
  document.getElementById('list').appendChild(li); document.getElementById('new').value = '';
});
</script>""",
    "broken.html": """<!doctype html><title>Broken</title><h1>page</h1>
<script>console.error('boom'); console.assert(1 === 2, 'sums are off'); null.f();</script>""",
    # What a person can see ("Seen ...") and cannot ("Ghost ...").
    "lab.html": """<!doctype html><meta charset="utf-8"><title>Lab</title>
<style>.sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0,0,0,0)}</style>
<h1>Lab</h1>
<span id="status">Saved</span>
<ul id="list"><li>Walk the dog</li><li style="display:none">Buy milk</li></ul>
<p style="display:none">Twice here</p><p>Twice here</p>
<div style="opacity:0">Ghost opacity</div>
<div style="position:absolute;left:-9999px">Ghost offscreen</div>
<div style="max-height:0;overflow:hidden"><p>Ghost collapsed</p></div>
<div style="text-indent:-9999px">Ghost indent</div>
<span class="sr">Ghost reader</span>
<div style="height:20px;overflow:hidden"><div style="margin-top:300px">Ghost clipped</div></div>
<div style="height:10px;overflow:hidden"><div style="position:absolute;margin-top:40px">Seen absolute</div></div>
<div style="height:10px;overflow:hidden"><div style="position:fixed;top:5px;right:5px">Seen fixed</div></div>
<div style="height:40px;overflow:auto"><p style="margin-top:300px">Seen scrollable</p></div>
<div style="width:60px;overflow:hidden;white-space:nowrap;text-overflow:ellipsis">Seen ellipsis long text</div>
<p><span style="display:contents">Seen contents</span></p>
<svg width="200" height="40"><text x="10" y="25">Seen svg label</text><text x="900" y="25">Ghost svg label</text></svg>
<ul id="rows"><li class="row">a</li><li class="row" style="display:none">b</li><li class="row" hidden>c</li></ul>
<button class="del">Delete</button> <button class="del">Delete</button>
<input type="file" id="up">
<input id="slow"><script>setTimeout(() => { document.getElementById('slow').value = 'ready'; }, 400);</script>
<div style="height:3000px"></div><p>Seen far below</p>""",
    "errors.html": """<!doctype html><meta charset="utf-8"><title>Errors</title>
<div style="display:none">Error: template for messages</div>
<div style="color:#c00">Error: the save failed</div>""",
    # After a click, something goes wrong `ms` later (from the query string).
    "late.html": """<!doctype html><meta charset="utf-8"><title>Late</title>
<button id="save">Save</button><div id="out"></div>
<script>
const ms = Number(new URLSearchParams(location.search).get('ms') || 300);
document.getElementById('save').onclick = () => setTimeout(() => {
  document.getElementById('out').textContent = 'Error: save failed'; console.error('save failed');
}, ms);
</script>""",
    "dialog.html": """<!doctype html><meta charset="utf-8"><title>Dialog</title>
<button id="del">Delete</button><button id="ask">Rename</button><div id="out">nothing yet</div>
<script>
const out = document.getElementById('out');
document.getElementById('del').onclick = () => { out.textContent = confirm('Delete it?') ? 'deleted' : 'kept'; };
document.getElementById('ask').onclick = () => { out.textContent = 'name: ' + prompt('New name?'); };
</script>""",
    "links.html": """<!doctype html><meta charset="utf-8"><title>Links</title>
<a id="to500" href="/status/500">broken page</a>
<a id="dead" href="http://127.0.0.1:DEADPORT/">dead server</a>
<a id="tab" target="_blank" href="/broken.html">new tab</a>
<a id="dl" href="/report.csv">download</a>""",
    "leave.html": """<!doctype html><meta charset="utf-8"><title>Leave</title>
<input id="i"><a id="next" href="/index.html">next</a>
<script>addEventListener('beforeunload', e => { e.preventDefault(); e.returnValue = 'unsaved'; });</script>""",
    "frozen.html": """<!doctype html><title>Frozen</title><h1>about to freeze</h1>
<script>setTimeout(() => { while (true) {} }, 300);</script>""",
}


class Site(http.server.BaseHTTPRequestHandler):
    dead_port = 0

    def log_message(self, *args):
        pass

    def answer(self, code: int, body: str = "", location: str | None = None, download: str | None = None):
        data = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", "text/csv" if download else "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        if location:
            self.send_header("Location", location)
        if download:
            self.send_header("Content-Disposition", f'attachment; filename="{download}"')
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = urlsplit(self.path).path
        if path.startswith("/status/"):
            code = int(path.rsplit("/", 1)[1])
            self.answer(code, f"<title>Error {code}</title><h1>Error {code}</h1>")
        elif path == "/dashboard":
            self.answer(302, location="/login?next=/dashboard")
        elif path == "/report.csv":
            self.answer(200, "a,b\n1,2\n", download="report.csv")
        elif path == "/login":
            self.answer(200, "<title>Sign in</title><h1>Please sign in</h1>")
        elif path.lstrip("/") in PAGES:
            self.answer(200, PAGES[path.lstrip("/")].replace("DEADPORT", str(self.dead_port)))
        else:
            self.answer(404, "<h1>Not Found</h1>")


def have_uv() -> bool:
    return bool(shutil.which("uv"))


class Driver(unittest.TestCase):
    """Runs the driver the way the skill tells an agent to: `uv run browse.py ...`."""

    def setUp(self):
        self.out = Path(tempfile.mkdtemp(prefix="harness-shots-"))
        self.addCleanup(shutil.rmtree, self.out, ignore_errors=True)
        self.ev = self.out / "ev"

    def argv(self, *args: str, steps=None, raw: str | bytes | None = None) -> list[str]:
        argv = ["uv", "run", "-q", str(BROWSE), "--out", str(self.ev), *args]
        if steps is not None or raw is not None:
            script = self.out / "scenario.json"
            if isinstance(raw, bytes):
                script.write_bytes(raw)
            else:
                script.write_text(raw if raw is not None else json.dumps(steps, ensure_ascii=False))
            argv += ["--script", str(script)]
        return argv

    def env(self, extra: dict | None = None) -> dict:
        return {**{k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}, **(extra or {})}

    def result(self):
        file = self.ev / "result.json"
        return json.loads(file.read_text()) if file.exists() else None

    def browse(self, *args: str, steps=None, raw=None, env=None, timeout=240):
        proc = subprocess.run(self.argv(*args, steps=steps, raw=raw), capture_output=True,
                              text=True, timeout=timeout, env=self.env(env))
        return proc, self.result()

    def pngs(self) -> set[str]:
        return {p.name for p in self.ev.glob("*.png")}


@unittest.skipUnless(have_uv(), "uv not installed")
class Scenario(Driver):
    """What is refused before a browser is started: exit code 2, and a result that says why."""

    GOTO = {"action": "goto", "url": "http://127.0.0.1:9/"}

    def refused(self, *args, steps=None, raw=None, because: str = ""):
        proc, result = self.browse(*args, steps=steps, raw=raw, timeout=60)
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIsNotNone(result, "no result.json")
        self.assertFalse(result["ok"])
        self.assertIn(because, result["error"])
        self.assertEqual(result["steps_run"], 0)
        self.assertEqual(self.pngs(), set())
        self.assertIn("FAIL", proc.stdout)

    def test_a_step_that_could_not_mean_anything_is_refused(self):
        cases = [
            # an expectation that would hold on any page
            ({"action": "expect_no_text", "text": None}, '"text" must be a string'),
            ({"action": "expect_no_text", "text": 11}, '"text" must be a string'),
            ({"action": "expect_text", "text": ""}, '"text" must not be empty'),
            ({"action": "expect_text", "text": "   "}, '"text" must not be empty'),
            ({"action": "expect_url", "contains": ""}, '"contains" must not be empty'),
            ({"action": "expect_url"}, "exactly one of contains, path, equals"),
            ({"action": "expect_url", "contains": "/a", "path": "/a"}, "exactly one of"),
            ({"action": "expect_count", "selector": ".x", "count": False}, '"count" must be a whole number'),
            ({"action": "expect_count", "selector": ".x", "count": "3"}, '"count" must be a whole number'),
            ({"action": "expect_count", "selector": ".x", "count": -1}, '"count" must be a whole number'),
            # a misspelled key used to be ignored, which widened the check to the whole page
            ({"action": "expect_text", "selctor": "#list", "text": "x"}, 'unknown key "selctor" (did you mean "selector"?)'),
            ({"action": "expect_text", "text": "x", "not": True}, 'unknown key "not"'),
            ({"action": "click", "selector": "#a", "timeout": 5}, 'unknown key "timeout" (did you mean "timeout_ms"?)'),
            ({"action": "click", "selector": "#a", "ok": True, "error": "x"}, 'unknown key "ok"'),
            ({"action": "click", "selector": "#a", "index": [1]}, 'unknown key "index"'),
            # things that used to crash the driver, or hang it
            ({"action": "click"}, 'needs "selector"'),
            ({"action": "click", "selector": None}, '"selector" must be a string'),
            ({"action": "fill", "selector": "#a"}, 'needs "value"'),
            ({"action": "upload", "selector": "#a", "files": 3}, '"files" must be a file path'),
            ({"action": "wait", "ms": 1000000000}, '"ms" must be a whole number from 0 to 600000'),
            ({"action": "click", "selector": "#a", "timeout_ms": 0}, '"timeout_ms" must be a whole number from 1'),
            ({"action": "click", "selector": "#a", "timeout_ms": "500"}, '"timeout_ms" must be a whole number'),
            ({"action": "wait_for", "selector": "#a", "state": "gone"}, '"state" must be one of'),
            ({"action": "goto", "url": "http://x/", "wait_until": "idle"}, '"wait_until" must be one of'),
            ({"action": "Click", "selector": "#a"}, "unknown action 'Click' (did you mean \"click\"?)"),
            ({"selector": "#a"}, "unknown action None"),
            ("click", "must be an object"),
        ]
        for step, because in cases:
            with self.subTest(step=step):
                self.refused(steps=[self.GOTO, step], because=because)

    def test_a_scenario_that_is_not_a_list_of_steps_is_refused(self):
        for raw, because in [
            ("[]", "at least one step"),
            ('{"action": "goto", "url": "http://x/"}', "must be a JSON list"),
            ('{"steps": []}', "must be a JSON list"),
            ("null", "must be a JSON list"),
            ('[{"action": "goto", "url": "http://x/"},]', "not valid JSON"),
            ('[{"action": "goto", "url": "http://a/", "url": "http://b/"}]', 'the key "url" appears twice'),
            ('[{"action": "expect_no_text", "text": "Error"}]', "the first step must be a goto"),
            # a byte order mark is not a syntax error: the step behind it is what is wrong
            (b'\xef\xbb\xbf[{"action": "goto"}]', 'needs "url"'),
        ]:
            with self.subTest(raw=raw):
                self.refused(raw=raw, because=because)

    def test_unusable_arguments_are_refused(self):
        self.refused("--script", str(self.out / "missing.json"), because="cannot read the scenario")
        self.refused("--script", str(self.out), because="cannot read the scenario")
        self.refused(because="exactly one of --url or --script")
        self.refused("--url", "http://127.0.0.1:9/", "--script", "x.json", because="exactly one of")
        for viewport in ("1280", "axb", "1x2x3", "1280,800", "-1x-1", "0x0", "100000x100000"):
            with self.subTest(viewport=viewport):
                self.refused(f"--viewport={viewport}", steps=[self.GOTO], because="--viewport must look like")
        for flag in ("--timeout-ms=0", "--timeout-ms=-5", "--settle-ms=-1"):
            with self.subTest(flag=flag):
                self.refused(flag, steps=[self.GOTO], because=flag.split("=")[0])

    def test_a_screenshot_name_cannot_leave_the_evidence_folder(self):
        outside = self.out / "escaped.png"
        for name, because in [
            ("../escaped", "plain file name"), (str(self.out / "escaped"), "plain file name"),
            ("made/by/browse", "plain file name"), ("..\\escaped", "plain file name"),
            (".hidden", "plain file name"), ("", "must not be empty"), ("x" * 300, "at most 100"),
            ("final", "the driver uses itself"), ("Failure", "the driver uses itself"),
            ("popup-1", "the driver uses itself"),
        ]:
            with self.subTest(name=name):
                self.refused(steps=[self.GOTO, {"action": "screenshot", "name": name}], because=because)
                self.assertFalse(outside.exists())
        self.refused(steps=[self.GOTO, {"action": "screenshot", "name": "state"},
                            {"action": "screenshot", "name": "State"}], because="used twice")

    def test_the_evidence_folder_must_be_usable(self):
        (self.out / "a-file").write_text("x")
        for out in ("", str(self.out / "a-file")):
            proc = subprocess.run(["uv", "run", "-q", str(BROWSE), "--out", out, "--url", "http://127.0.0.1:9/"],
                                  capture_output=True, text=True, timeout=60, env=self.env(), cwd=self.out)
            self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertEqual({p.name for p in self.out.iterdir()}, {"a-file"})

    def test_help_lists_every_action(self):
        proc = subprocess.run(["uv", "run", "-q", str(BROWSE), "--help"], capture_output=True,
                              text=True, timeout=60, env=self.env())
        self.assertEqual(proc.returncode, 0)
        for action in ("goto", "click", "fill", "type", "press", "select", "check", "uncheck", "hover",
                       "upload", "on_dialog", "wait_for", "wait", "expect_text", "expect_no_text",
                       "expect_count", "expect_value", "expect_url", "eval", "screenshot"):
            self.assertRegex(proc.stdout, rf"(?m)^\s+{action}\s", action)


@unittest.skipIf(os.environ.get("HARNESS_SKIP_BROWSER") == "1" or not have_uv(),
                 "browser tests disabled or uv not installed")
class Browse(Driver):
    @classmethod
    def setUpClass(cls):
        # A port that refuses connections for as long as the tests run: bound, never listening.
        cls.dead = socket.socket()
        cls.dead.bind(("127.0.0.1", 0))
        Site.dead_port = cls.dead.getsockname()[1]
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.dead.close()

    def goto(self, page: str) -> dict:
        return {"action": "goto", "url": f"{self.base}/{page}"}

    def passes(self, *args, steps, env=None):
        proc, result = self.browse(*args, steps=steps, env=env)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertTrue(result["ok"])
        self.assertEqual(result["steps_run"], result["steps_total"])
        self.assertIn("final.png", self.pngs())
        self.assertNotIn("failure.png", self.pngs())
        return result

    def fails(self, *args, steps=None, at: int | str | None = None, because: str = "", env=None):
        """The run fails for the reason given: at step `at`, as a whole when
        `at` is None, or at either when `at` is "any" (an error page is
        charged to whichever step is running when the browser reports it)."""
        proc, result = self.browse(*args, steps=steps, env=env)
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertFalse(result["ok"])
        if at == "any":
            reasons = [step.get("error", "") for step in result["steps"]] + [result.get("error", "")]
            self.assertIn(because, " | ".join(reasons))
        elif at is None:
            self.assertTrue(all(step["ok"] for step in result["steps"]), proc.stdout)
            self.assertIn(because, result["error"])
        else:
            self.assertEqual(result["steps_run"], at, proc.stdout)
            self.assertFalse(result["steps"][at - 1]["ok"])
            self.assertIn(because, result["steps"][at - 1]["error"])
        self.assertNotIn("final.png", self.pngs())
        self.assertIn("FAIL: evidence in", proc.stdout)
        return result

    # --- the plain cases -----------------------------------------------------

    def test_a_scenario_whose_expectations_hold_passes_with_evidence(self):
        result = self.passes(steps=[
            self.goto("index.html"),
            {"action": "fill", "selector": "#new", "value": "우유 사기"},
            {"action": "click", "selector": 'role=button[name="추가"]'},
            {"action": "expect_count", "selector": "#list li", "count": 1},
            {"action": "expect_text", "selector": "#list", "text": "우유 사기"},
            {"action": "expect_value", "selector": "#new", "value": ""},
            {"action": "screenshot", "name": "after-add", "note": "one item in the list"},
        ])
        for name in ("after-add.png", "final.png"):
            self.assertEqual((self.ev / name).read_bytes()[:4], b"\x89PNG", name)
        self.assertIn("우유 사기", (self.ev / "page.txt").read_text())
        self.assertEqual(result["title"], "Todo")

    def test_keys_go_to_whatever_has_the_focus_when_no_element_is_named(self):
        # A real run: a page moved the focus after every answer and the second of
        # two to-dos typed one after the other was lost; checks that named the
        # field at every step passed, because naming it puts the focus back.
        hands = [{"action": "click", "selector": "#new"},
                 {"action": "type", "text": "우유 사기"}, {"action": "press", "key": "Enter"},
                 {"action": "type", "text": "빵 사기"}, {"action": "press", "key": "Enter"},
                 {"action": "expect_count", "selector": "#list li", "count": 2, "note": "both were added"}]
        named = [{"action": "type", "selector": "#new", "text": "우유 사기"},
                 {"action": "press", "selector": "#new", "key": "Enter"},
                 {"action": "type", "selector": "#new", "text": "빵 사기"},
                 {"action": "press", "selector": "#new", "key": "Enter"},
                 {"action": "expect_count", "selector": "#list li", "count": 2}]
        result = self.passes(steps=[self.goto("keeps-focus.html"), *hands,
                                    {"action": "expect_text", "selector": "#list", "text": "빵 사기"},
                                    {"action": "eval", "expression": "document.activeElement.id", "equals": "new"}])
        self.passes(steps=[self.goto("steals-focus.html"), *named])  # what such a check cannot see
        self.fails(steps=[self.goto("steals-focus.html"), *hands], at=7, because="expected 2")

    def test_an_expectation_that_does_not_hold_fails_and_says_where(self):
        self.fails(steps=[
            self.goto("index.html"),
            {"action": "expect_text", "text": "없는 문구", "timeout_ms": 1500},
            {"action": "screenshot", "name": "never-reached"},
        ], at=2, because="no element contains it")
        self.assertEqual(self.pngs(), {"failure.png"})

    def test_console_errors_are_reported_and_fail_only_on_request(self):
        result = self.passes("--url", f"{self.base}/broken.html", steps=None)
        self.assertEqual(result["console_errors"], ["boom", "sums are off"])  # console.assert counts
        self.assertTrue(result["page_errors"])
        # ... and when they do fail the run, the last screenshot is not called final.png
        self.fails("--url", f"{self.base}/broken.html", "--fail-on-console-error", because="console errors")
        self.assertEqual(self.pngs(), {"failure.png"})

    # --- what counts as visible -----------------------------------------------

    def test_seen_and_unseen_text_are_told_apart(self):
        gone = [{"action": "expect_no_text", "text": f"Ghost {kind}", "hold_ms": 0}
                for kind in ("opacity", "offscreen", "collapsed", "indent", "reader", "clipped", "svg label")]
        seen = [{"action": "expect_text", "text": f"Seen {kind}"}
                for kind in ("absolute", "fixed", "scrollable", "ellipsis", "contents", "svg label", "far below")]
        result = self.passes(steps=[
            self.goto("lab.html"), *gone, *seen,
            # the selected element itself may be the one that holds the text
            {"action": "expect_text", "selector": "#status", "text": "Saved"},
            {"action": "expect_text", "selector": "#status", "text": "saved", "note": "case is ignored"},
            {"action": "expect_no_text", "selector": "#status", "text": "saved", "exact": True, "hold_ms": 0},
            {"action": "expect_no_text", "selector": "#list", "text": "Saved", "hold_ms": 0},
            # a hidden element earlier in the page does not hide a visible one later on
            {"action": "expect_text", "text": "Twice here"},
            {"action": "expect_count", "selector": ".row", "count": 1, "hold_ms": 0},
            {"action": "expect_count", "selector": ".row", "count": 3, "visible": False, "hold_ms": 0},
            {"action": "wait_for", "selector": ".row"},
            {"action": "wait_for", "selector": ".row >> nth=1", "state": "hidden"},
            {"action": "expect_value", "selector": "#slow", "value": "ready", "note": "set 400 ms after load"},
            {"action": "upload", "selector": "#up", "files": str(BROWSE)},
            {"action": "eval", "expression": "document.getElementById('up').files[0].name", "equals": "browse.py"},
            {"action": "eval", "expression": "document.querySelectorAll('.row').length", "equals": 3},
            {"action": "eval", "expression": "window.scrollTo(0, 99999)"},
            {"action": "expect_text", "text": "Lab", "note": "scrolled out of view is still on the page"},
            {"action": "click", "selector": ".del >> nth=0"},
            {"action": "goto", "url": f"{self.base}/status/404", "expect_status": 404},
            {"action": "expect_text", "text": "Error 404"},
        ])
        self.assertEqual(result["navigation_errors"], [])

    def test_text_hidden_inside_a_visible_container_is_not_seen(self):
        self.fails(steps=[
            self.goto("lab.html"),
            {"action": "expect_text", "selector": "#list", "text": "Walk the dog"},
            {"action": "expect_text", "selector": "#list", "text": "Buy milk", "timeout_ms": 1000},
        ], at=3, because="1 element(s) contain it, none of them visible")

    def test_absence_is_judged_over_every_match_not_the_first(self):
        self.fails(steps=[
            self.goto("errors.html"),
            {"action": "expect_no_text", "text": "Error", "timeout_ms": 1000},
        ], at=2, because="'Error' is visible in 1 element(s)")

    def test_a_count_of_hidden_elements_is_not_what_the_user_sees(self):
        self.fails(steps=[
            self.goto("lab.html"),
            {"action": "expect_count", "selector": ".row", "count": 3, "timeout_ms": 1000},
        ], at=2, because="expected 3 visible element(s) for '.row', found 1")

    def test_acting_on_one_of_several_matches_fails_with_a_hint(self):
        self.fails(steps=[
            self.goto("lab.html"),
            {"action": "click", "selector": ".del", "timeout_ms": 1500},
        ], at=2, because="add ` >> nth=0`")

    def test_a_file_that_does_not_exist_cannot_be_uploaded(self):
        self.fails(steps=[
            self.goto("lab.html"),
            {"action": "upload", "selector": "#up", "files": [str(BROWSE), str(self.out / "missing.pdf")]},
        ], at=2, because="no such file")

    def test_eval_can_assert_and_a_wrong_value_fails(self):
        result = self.fails(steps=[
            self.goto("lab.html"),
            {"action": "eval", "expression": "1"},
            {"action": "eval", "expression": "1", "equals": True},
        ], at=3, because="expected true, got 1")
        self.assertEqual(result["steps"][1]["detail"], "1")

    # --- pages that are broken --------------------------------------------------

    def test_an_http_error_page_fails(self):
        self.fails("--url", f"{self.base}/status/500", at=1, because="HTTP 500")
        self.assertEqual(self.pngs(), {"failure.png"})

    def test_a_click_that_lands_on_an_error_page_fails(self):
        steps = [self.goto("links.html"), {"action": "click", "selector": "#to500"},
                 {"action": "wait", "ms": 300}, {"action": "expect_no_text", "text": "Exception"}]
        result = self.fails(steps=steps, at="any", because="error page")
        self.assertIn("/status/500: HTTP 500", " ".join(result["navigation_errors"]))
        # ... unless the scenario is about that error page
        result = self.passes("--allow-error-pages", steps=steps)
        self.assertTrue(result["navigation_errors"])

    def test_a_click_that_leads_to_a_dead_server_fails(self):
        result = self.fails("--fail-on-console-error", steps=[
            self.goto("links.html"), {"action": "click", "selector": "#dead"},
            {"action": "wait", "ms": 500}, {"action": "expect_count", "selector": ".error", "count": 0},
        ], at="any", because="error page")
        self.assertIn("ERR_CONNECTION_REFUSED", " ".join(result["navigation_errors"]))

    def test_a_frozen_page_is_a_failure(self):
        started = time.monotonic()
        result = self.fails("--timeout-ms=1500", steps=[self.goto("frozen.html"), {"action": "wait", "ms": 800}],
                            because="final screenshot could not be taken")
        self.assertIn("capture_error", result)
        self.assertEqual(self.pngs(), set())
        self.assertLess(time.monotonic() - started, 60)

    def test_a_step_that_never_returns_ends_the_run_with_a_result(self):
        started = time.monotonic()
        self.fails(steps=[
            self.goto("index.html"),
            {"action": "eval", "expression": "new Promise(() => {})", "timeout_ms": 500},
            {"action": "screenshot", "name": "never-reached"},
        ], at=2, because="did not return within", env={"BROWSE_HANG_GRACE_S": "2"})
        self.assertLess(time.monotonic() - started, 40)

    def test_a_run_that_is_terminated_leaves_a_result(self):
        proc = subprocess.Popen(
            self.argv(steps=[self.goto("index.html"), {"action": "screenshot", "name": "ready"},
                             {"action": "wait", "ms": 120000}]),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=self.env(), start_new_session=True)
        try:
            deadline = time.monotonic() + 120
            while not (self.ev / "ready.png").exists() and time.monotonic() < deadline:
                time.sleep(0.2)
            self.assertTrue((self.ev / "ready.png").exists(), "the run never got to its second step")
            self.assertFalse(self.result()["ok"], "while it runs, the result must not read as a pass")
            os.killpg(proc.pid, signal.SIGTERM)
            output, _ = proc.communicate(timeout=60)
        finally:
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGKILL)
        self.assertNotEqual(proc.returncode, 0, output)
        result = self.result()
        self.assertFalse(result["ok"])
        self.assertIn("interrupted by SIGTERM", result["error"])
        self.assertEqual([step["ok"] for step in result["steps"]], [True, True, False])

    # --- errors that are easy to miss --------------------------------------------

    def test_an_error_that_shows_up_just_after_a_click_is_not_missed(self):
        self.fails(steps=[
            self.goto("late.html?ms=300"), {"action": "click", "selector": "#save"},
            {"action": "expect_no_text", "text": "Error", "timeout_ms": 2000},
        ], at=3, because="'Error' is visible")

    def test_an_error_after_the_last_step_is_seen(self):
        result = self.fails("--fail-on-console-error", steps=[
            self.goto("late.html?ms=600"), {"action": "click", "selector": "#save"},
        ], because="console errors")
        self.assertEqual(result["console_errors"], ["save failed"])
        self.assertIn("Error: save failed", (self.ev / "page.txt").read_text())

    def test_another_tab_is_watched_too(self):
        result = self.fails("--fail-on-console-error", steps=[
            self.goto("links.html"), {"action": "click", "selector": "#tab"}, {"action": "wait", "ms": 500},
        ], because="console errors")
        self.assertIn("[popup 1] boom", result["console_errors"])
        self.assertTrue(result["popups"][0]["url"].endswith("/broken.html"))
        self.assertIn("popup-1.png", self.pngs())

    def test_dialogs_are_recorded_and_can_be_accepted(self):
        result = self.passes(steps=[
            self.goto("dialog.html"),
            {"action": "click", "selector": "#del"},
            {"action": "expect_text", "selector": "#out", "text": "kept", "note": "dismissed unless told otherwise"},
            {"action": "on_dialog", "accept": True},
            {"action": "click", "selector": "#del"},
            {"action": "expect_text", "selector": "#out", "text": "deleted"},
            {"action": "on_dialog", "accept": True, "text": "새 이름"},
            {"action": "click", "selector": "#ask"},
            {"action": "expect_text", "selector": "#out", "text": "name: 새 이름"},
        ])
        self.assertEqual([(d["type"], d["answer"]) for d in result["dialogs"]],
                         [("confirm", "dismissed"), ("confirm", "accepted"), ("prompt", "accepted")])
        self.assertEqual(result["dialogs"][0]["message"], "Delete it?")

    def test_leaving_a_page_is_allowed_until_the_scenario_says_stay(self):
        leave = [self.goto("leave.html"), {"action": "fill", "selector": "#i", "value": "x"},
                 {"action": "click", "selector": "#next"}]
        result = self.passes(steps=[*leave, {"action": "expect_url", "path": "/index.html"}])
        self.assertEqual([(d["type"], d["answer"]) for d in result["dialogs"]], [("beforeunload", "accepted")])
        result = self.passes(steps=[{"action": "goto", "url": f"{self.base}/leave.html"},
                                    {"action": "on_dialog", "accept": False}, *leave[1:],
                                    {"action": "wait", "ms": 300}, {"action": "expect_url", "path": "/leave.html"}])
        self.assertEqual([(d["type"], d["answer"]) for d in result["dialogs"]], [("beforeunload", "dismissed")])

    def test_a_download_is_recorded_and_is_not_a_failed_request(self):
        result = self.passes(steps=[self.goto("links.html"), {"action": "click", "selector": "#dl"},
                                    {"action": "wait", "ms": 300}])
        self.assertEqual([d["file"] for d in result["downloads"]], ["report.csv"])
        self.assertEqual(result["failed_requests"], [])

    def test_expect_url_can_tell_a_page_from_a_redirect_that_mentions_it(self):
        result = self.fails(steps=[
            {"action": "goto", "url": f"{self.base}/dashboard"},
            {"action": "expect_url", "contains": "/dashboard", "note": "true of the login page as well"},
            {"action": "expect_url", "path": "/login"},
            {"action": "expect_url", "equals": f"{self.base}/login?next=/dashboard"},
            {"action": "expect_url", "path": "/dashboard", "timeout_ms": 1000},
        ], at=5, because="expected path '/dashboard'")
        self.assertIn("/login?next=/dashboard", result["steps"][4]["error"])

    # --- evidence ---------------------------------------------------------------

    def test_evidence_of_an_earlier_run_does_not_survive_a_later_one(self):
        self.passes(steps=[self.goto("index.html"), {"action": "screenshot", "name": "state"}])
        self.assertEqual(self.pngs(), {"state.png", "final.png"})
        (self.ev / "notes.md").write_text("written by a reviewer")
        (self.ev / "other.png").write_bytes(b"\x89PNG not ours")

        self.fails(steps=[self.goto("index.html"),
                          {"action": "expect_text", "text": "없는 문구", "timeout_ms": 500}], at=2)
        self.assertEqual(self.pngs(), {"failure.png", "other.png"})

        proc, result = self.browse(raw="[")  # a run that cannot even start
        self.assertEqual(proc.returncode, 2)
        self.assertFalse(result["ok"])
        self.assertEqual(self.pngs(), {"other.png"})

        # ... and neither does a mistyped command line leave an old pass standing
        self.passes(steps=[self.goto("index.html")])
        proc, result = self.browse("--fail-on-console-eror", steps=[self.goto("index.html")])
        self.assertEqual(proc.returncode, 2)
        self.assertIn("unrecognized arguments", proc.stderr)
        self.assertEqual((result["ok"], result["error"]), (False, "the run did not finish"))
        self.assertEqual(self.pngs(), {"other.png"})
        self.assertFalse((self.ev / "page.txt").exists())
        self.assertEqual((self.ev / "notes.md").read_text(), "written by a reviewer")


if __name__ == "__main__":
    unittest.main()
