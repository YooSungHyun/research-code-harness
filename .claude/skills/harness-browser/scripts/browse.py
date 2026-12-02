# /// script
# requires-python = ">=3.10"
# dependencies = ["playwright>=1.49"]
# ///
"""Drive a real headless Chromium through a scenario and keep the evidence.

    uv run browse.py --out DIR --url http://127.0.0.1:8000/
    uv run browse.py --out DIR --script scenario.json

A scenario is a JSON list of steps, each {"action": ..., ...}. The first step
is a goto. Keys in [brackets] are optional. A key that is not listed for its
action is an error, so a misspelled key is never silently ignored.

    goto            url [wait_until=load|domcontentloaded|networkidle|commit]
                    [expect_status]  an HTTP status of 400 or more fails the
                                     step unless it is the status expected
    click           selector
    fill            selector, value
    type            text [selector]          real keystrokes
    press           key [selector]           both: without a selector, to
                                             whatever has the focus now
    select          selector, value
    check           selector
    uncheck         selector
    hover           selector
    upload          selector, files
    on_dialog       accept [text]            how alert/confirm/prompt are
                                             answered from here on (until
                                             then they are dismissed, and a
                                             "leave this page?" is accepted)
    wait_for        selector [state=visible|hidden|attached|detached]
    wait            ms
    expect_text     text [selector] [exact]  an element with this text is
                                             visible (inside `selector`)
    expect_no_text  text [selector] [exact] [hold_ms=500]
                                             no such element is visible, and
                                             it stays that way for hold_ms
    expect_count    selector, count [visible=true] [hold_ms=500]
                                             that many visible elements
                                             (visible=false: in the document)
    expect_value    selector, value          the value of a form field
    expect_url      one of: contains (a substring of the whole URL, query
                    included), path (the path, exactly), equals (the URL)
    eval            expression [equals]      the value goes into the report;
                                             with `equals` it is checked too
    screenshot      name [full_page=true]    written as <name>.png

Every step also takes `timeout_ms` and a free-text `note`. A step that has
not returned some seconds after its timeout (a frozen page, a promise that
never settles) ends the run as failed.

Selectors are Playwright selectors: CSS, `text=Save`, `role=button[name="Save"]`.
A step that acts on an element needs a selector that matches exactly one;
add ` >> nth=0` to take the first of several. Text is matched as Playwright's
get_by_text does: a case-insensitive substring unless `exact` is true.

"Visible" means the text is rendered, not transparent, and neither clipped
away nor moved off the page. It cannot tell whether something is painted on a
canvas, drawn by CSS (::before), inside an iframe or a closed shadow root,
typed into a form field (use expect_value), covered by an overlay, or the
same colour as its background. Those show only in the screenshots.

Written to DIR, after the driver's own files from an earlier run are removed:
`result.json` (every step, console errors, uncaught page errors, failed
requests, navigation errors, dialogs, popups, downloads), one PNG per
screenshot step, `final.png` or `failure.png`, `popup-N.png` for other tabs,
and `page.txt` with the text of the page at the end.

Exit code: 0 every step and expectation held; 1 something failed, or the
browser could not be run; 2 the scenario or the arguments are not usable and
nothing was run. `result.json` says `"ok": false` and why in both cases.
"""

from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

import playwright
from playwright.sync_api import Error, sync_playwright

# Seconds a step may run beyond its own timeout before it counts as hung.
GRACE = float(os.environ.get("BROWSE_HANG_GRACE_S", "20"))
TEN_MINUTES = 600_000
STATES = ("visible", "hidden", "attached", "detached")
WAIT_UNTIL = ("load", "domcontentloaded", "networkidle", "commit")
ACTIONS = {  # action: (required keys, optional keys)
    "goto": (("url",), ("wait_until", "expect_status")),
    "click": (("selector",), ()),
    "fill": (("selector", "value"), ()),
    "type": (("text",), ("selector",)),
    "press": (("key",), ("selector",)),
    "select": (("selector", "value"), ()),
    "check": (("selector",), ()),
    "uncheck": (("selector",), ()),
    "hover": (("selector",), ()),
    "upload": (("selector", "files"), ()),
    "on_dialog": (("accept",), ("text",)),
    "wait_for": (("selector",), ("state",)),
    "wait": (("ms",), ()),
    "expect_text": (("text",), ("selector", "exact")),
    "expect_no_text": (("text",), ("selector", "exact", "hold_ms")),
    "expect_count": (("selector", "count"), ("visible", "hold_ms")),
    "expect_value": (("selector", "value"), ()),
    "expect_url": ((), ("contains", "path", "equals")),
    "eval": (("expression",), ("equals",)),
    "screenshot": (("name",), ("full_page",)),
}
EVERY_STEP = ("timeout_ms", "note")
RANGES = {"timeout_ms": (1, TEN_MINUTES), "ms": (0, TEN_MINUTES), "hold_ms": (0, 60_000),
          "count": (0, 1_000_000), "expect_status": (100, 599)}
HELD = ("expect_no_text", "expect_count")  # these must hold for a while, see settle()
ONE_ELEMENT = {  # actions that are a single call on the one element the selector names
    "click": lambda el, step, t: el.click(timeout=t),
    "fill": lambda el, step, t: el.fill(step["value"], timeout=t),
    "type": lambda el, step, t: el.press_sequentially(step["text"], timeout=t),
    "select": lambda el, step, t: el.select_option(step["value"], timeout=t),
    "check": lambda el, step, t: el.check(timeout=t),
    "uncheck": lambda el, step, t: el.uncheck(timeout=t),
    "hover": lambda el, step, t: el.hover(timeout=t),
}
# First lines of the errors Playwright raises when the page navigates under a probe.
NAVIGATED = ("context was destroyed", "because of a navigation", "Frame was detached", "Cannot find context")

# Is this element (asText: the text inside it) something a person can see?
# Playwright's own "visible" only asks for a box, which transparent, clipped
# and off-page text all have.
VISIBLE_JS = """(el, asText) => {
  if (!el.isConnected) return false;
  const up = n => n.parentElement || (n.getRootNode() instanceof ShadowRoot ? n.getRootNode().host : null);
  let boxed = el;  // display:contents has no box of its own to ask about
  while (getComputedStyle(boxed).display === 'contents' && up(boxed)) boxed = up(boxed);
  if (boxed.checkVisibility && !boxed.checkVisibility({
        checkOpacity: true, checkVisibilityCSS: true,
        opacityProperty: true, visibilityProperty: true})) return false;
  let rects = [];
  if (asText) {  // where the text itself is drawn, which text-indent can move out of its box
    const range = document.createRange();
    range.selectNodeContents(el);
    rects = [...range.getClientRects()];
  }
  if (!rects.length) rects = [...el.getClientRects()];
  const big = b => b.r - b.l >= 2 && b.b - b.t >= 2;
  let boxes = rects.map(r => ({l: r.left, t: r.top, r: r.right, b: r.bottom})).filter(big);
  const cut = v => v === 'hidden' || v === 'clip';
  const clip = (a, s) => {
    // On <html> and <body> overflow belongs to the viewport; display:contents
    // and inline boxes do not clip at all (an inline <svg> does: it is replaced).
    if (a === document.documentElement || a === document.body || s.display === 'contents') return;
    if (s.display === 'inline' && !(a instanceof SVGSVGElement)) return;
    const c = a.getBoundingClientRect(), x = cut(s.overflowX), y = cut(s.overflowY);
    boxes = boxes.map(b => ({
      l: x ? Math.max(b.l, c.left) : b.l, r: x ? Math.min(b.r, c.right) : b.r,
      t: y ? Math.max(b.t, c.top) : b.t, b: y ? Math.min(b.b, c.bottom) : b.b})).filter(big);
  };
  const own = getComputedStyle(el);
  if (asText) clip(el, own);
  // Only the containing-block chain clips: an absolute box ignores static
  // ancestors, a fixed box ignores them all.
  let position = own.position;
  for (let a = up(el); a && boxes.length && position !== 'fixed'; a = up(a)) {
    const s = getComputedStyle(a);
    if (position === 'absolute' && s.position === 'static') continue;
    clip(a, s);
    position = s.position;
  }
  return boxes.some(b => b.r + scrollX > 0 && b.b + scrollY > 0);  // not left or above the page
}"""
COUNT_VISIBLE_JS = f"(els, asText) => els.filter(el => ({VISIBLE_JS})(el, asText)).length"


class Unusable(Exception):
    """The scenario or the arguments cannot be run as given."""


def use_working_node() -> None:
    """Playwright ships its own Node binary. On machines where that binary
    cannot start (a missing system library such as libatomic), use the Node
    that is on PATH instead."""
    if os.environ.get("PLAYWRIGHT_NODEJS_PATH"):
        return
    bundled = Path(playwright.__file__).parent / "driver" / "node"
    try:
        works = (
            subprocess.run(
                [str(bundled), "--version"], capture_output=True, timeout=20, check=False
            ).returncode
            == 0
        )
    except (OSError, subprocess.TimeoutExpired):
        works = False
    if works:
        return
    system_node = shutil.which("node")
    if not system_node:
        sys.exit(
            "[browse] Playwright's bundled Node.js cannot start on this machine and "
            "no `node` is on PATH. Install Node.js, or the missing system library "
            "(run the bundled binary to see which: " + str(bundled) + ")."
        )
    os.environ["PLAYWRIGHT_NODEJS_PATH"] = system_node


def launch(pw, headed: bool):
    try:
        return pw.chromium.launch(headless=not headed)
    except Error as exc:
        if "Executable doesn't exist" not in str(exc):
            raise
        print("[browse] installing Chromium for Playwright (first run)...", file=sys.stderr)
        subprocess.run([sys.executable, "-m", "playwright", "install", "chromium"], check=True)
        return pw.chromium.launch(headless=not headed)


# --- the scenario, checked before anything runs ------------------------------


def name_problem(name: str) -> str | None:
    """A screenshot name becomes a file in the evidence directory and nowhere else."""
    if "/" in name or "\\" in name or name.startswith("."):
        return "must be a plain file name, not a path"
    if any(ord(c) < 32 or ord(c) == 127 for c in name) or len(name) > 100:
        return "must be at most 100 printable characters"
    if name.lower() in ("final", "failure") or name.lower().startswith("popup-"):
        return "is a name the driver uses itself (final, failure, popup-N)"
    return None


def key_problem(action: str, key: str, value) -> str | None:
    """What is wrong with the value of this key, or None."""
    if key in ("exact", "visible", "full_page", "accept"):
        return None if isinstance(value, bool) else "must be true or false"
    if key in RANGES:
        low, high = RANGES[key]
        whole = isinstance(value, int) and not isinstance(value, bool)  # true is not 1 here
        return None if whole and low <= value <= high else f"must be a whole number from {low} to {high}"
    if key == "equals" and action == "eval":
        return None
    if key == "files":
        items = value if isinstance(value, list) else [value]
        ok = bool(items) and all(isinstance(i, str) and i.strip() for i in items)
        return None if ok else "must be a file path or a list of file paths"
    if not isinstance(value, str):
        return "must be a string"
    if key in ("value", "note") or (key == "text" and action == "on_dialog"):
        return None
    if not value.strip():
        return "must not be empty"
    if key == "state" and value not in STATES:
        return "must be one of " + ", ".join(STATES)
    if key == "wait_until" and value not in WAIT_UNTIL:
        return "must be one of " + ", ".join(WAIT_UNTIL)
    return name_problem(value) if key == "name" else None


def did_you_mean(word, known) -> str:
    close = difflib.get_close_matches(str(word), known, n=1)
    return f' (did you mean "{close[0]}"?)' if close else ""


def problems_in(steps) -> list[str]:
    """Everything that makes the scenario unusable. An empty list means run it."""
    if not isinstance(steps, list) or not steps:
        return ["the scenario must be a JSON list with at least one step"]
    found: list[str] = []
    names: set[str] = set()
    for index, step in enumerate(steps, 1):
        if not isinstance(step, dict):
            found.append(f'step {index}: must be an object like {{"action": "click", ...}}')
            continue
        action = step.get("action")
        if not isinstance(action, str) or action not in ACTIONS:
            found.append(f"step {index}: unknown action {action!r}" + did_you_mean(action, ACTIONS))
            continue
        required, optional = ACTIONS[action]
        known = required + optional + EVERY_STEP
        where = f"step {index} ({action})"
        found += [f'{where}: needs "{key}"' for key in required if key not in step]
        for key, value in step.items():
            if key == "action":
                continue
            if key not in known:
                found.append(f'{where}: unknown key "{key}"' + did_you_mean(key, known))
            elif problem := key_problem(action, key, value):
                found.append(f'{where}: "{key}" {problem}')
        if action == "expect_url" and sum(k in step for k in optional) != 1:
            found.append(f"{where}: needs exactly one of contains, path, equals")
        name = step.get("name") if action == "screenshot" else None
        if isinstance(name, str):
            if name.lower() in names:
                found.append(f'{where}: the name "{name}" is used twice; one would overwrite the other')
            names.add(name.lower())
    if isinstance(steps[0], dict) and steps[0].get("action") != "goto":
        found.append("the first step must be a goto: nothing can be expected of a blank page")
    return found


def no_duplicate_keys(pairs):
    keys = [key for key, _ in pairs]
    for key in keys:
        if keys.count(key) > 1:
            raise Unusable(f'the key "{key}" appears twice in one object of the scenario')
    return dict(pairs)


def load_steps(args) -> list[dict]:
    if bool(args.url) == bool(args.script):
        raise Unusable("give exactly one of --url or --script")
    if args.url:
        steps = [{"action": "goto", "url": args.url}]
    else:
        try:
            text = Path(args.script).read_text(encoding="utf-8-sig")  # a byte order mark is fine
            steps = json.loads(text, object_pairs_hook=no_duplicate_keys)
        except (OSError, UnicodeDecodeError) as exc:
            raise Unusable(f"cannot read the scenario {args.script}: {exc}") from exc
        except json.JSONDecodeError as exc:
            raise Unusable(f"the scenario {args.script} is not valid JSON: {exc}") from exc
    problems = problems_in(steps)
    if problems:
        raise Unusable("the scenario is not usable:\n  " + "\n  ".join(problems))
    return steps


def viewport_of(text: str) -> dict:
    match = re.fullmatch(r"(\d{1,5})x(\d{1,5})", text.strip().lower())
    size = [int(v) for v in match.groups()] if match else []
    if not size or not all(100 <= v <= 8000 for v in size):
        raise Unusable(f"--viewport must look like 1280x800, each side from 100 to 8000 (got {text!r})")
    return {"width": size[0], "height": size[1]}


# --- the evidence directory ---------------------------------------------------


def write_report(out: Path, report: dict) -> None:
    temporary = out / "result.json.tmp"
    temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temporary, out / "result.json")


def claim(out: Path) -> None:
    """Make `out` say that nothing has passed yet. What an earlier run of this
    driver left there is removed (and nothing else): an old PASS beside a new
    failure would be read as evidence. From here on there is always a result;
    if this process dies, it is the one written here."""
    out.mkdir(parents=True, exist_ok=True)
    names = {"result.json", "page.txt", "final.png", "failure.png"}
    try:
        old = json.loads((out / "result.json").read_text(encoding="utf-8"))
        for shot in old.get("screenshots", []):
            if Path(shot).resolve().parent == out.resolve():
                names.add(Path(shot).name)
    except (OSError, ValueError, AttributeError, TypeError):
        pass
    for name in names:
        (out / name).unlink(missing_ok=True)
    write_report(out, {"ok": False, "error": "the run did not finish"})


def new_report() -> dict:
    lists = ("steps", "console_errors", "page_errors", "failed_requests", "navigation_errors",
             "dialogs", "popups", "downloads", "screenshots")
    return {"ok": True, "steps_run": 0, "steps_total": 0, **{key: [] for key in lists}}


def fail(report: dict, reason: str) -> None:
    """A failure of the run as a whole, as opposed to one of its steps."""
    report["ok"] = False
    report["error"] = f"{report['error']}; {reason}" if report.get("error") else reason


def finish(out: Path, report: dict, code: int) -> int:
    """Write the result, print the summary, and return the exit code."""
    report["steps_run"] = len(report["steps"])
    try:
        write_report(out, report)
    except OSError as exc:
        print(f"[browse] cannot write {out / 'result.json'}: {exc}", file=sys.stderr)
        code = code or 1
    for entry in report["steps"]:
        mark = "ok  " if entry["ok"] else "FAIL"
        target = next((entry[k] for k in ("selector", "url", "text", "name") if entry.get(k)), "")
        print(f"[{mark}] {entry['index']:>2} {entry['action']} {target} {entry.get('error', '')}".rstrip())
    for key in ("console_errors", "page_errors", "failed_requests", "navigation_errors"):
        for item in report[key]:
            print(f"[{key[:-1]}] {item}")
    for dialog in report["dialogs"]:
        print(f"[dialog] {dialog['type']} {dialog['answer']}: {dialog['message']}")
    if report.get("error"):
        print(f"[error] {report['error']}")
    print(f"{'PASS' if report['ok'] else 'FAIL'}: evidence in {out}")
    sys.stdout.flush()
    return code


class Guard:
    """Ends the run when a step never returns. A frozen page or a promise
    that never settles is outside every Playwright timeout, and a run that is
    killed from outside would otherwise leave no result of its own."""

    def __init__(self, out: Path, report: dict):
        self.out, self.report = out, report
        self.entry, self.what, self.seconds, self.leaving = None, "", 0.0, False
        self.timer = hasattr(signal, "setitimer")  # not on Windows: no watchdog there

    def install(self) -> None:
        signal.signal(signal.SIGTERM, self.interrupted)
        signal.signal(signal.SIGINT, self.interrupted)
        if self.timer:
            signal.signal(signal.SIGALRM, self.expired)

    def arm(self, seconds: float, entry: dict | None, what: str = "the step") -> None:
        self.entry, self.what, self.seconds = entry, what, seconds
        if self.timer:
            signal.setitimer(signal.ITIMER_REAL, seconds)

    def disarm(self) -> None:
        self.entry = None
        if self.timer:
            signal.setitimer(signal.ITIMER_REAL, 0)

    def expired(self, *_):
        if self.leaving:
            return
        self.leaving = True
        reason = f"did not return within {self.seconds:g}s; the page or browser is not responding"
        if not self.close_entry(reason):
            fail(self.report, f"{self.what} {reason}")
        self.leave(1)

    def interrupted(self, signum, _frame):
        if self.leaving:  # the same signal again, e.g. once direct and once passed on by `uv run`
            return
        self.leaving = True
        self.close_entry("interrupted")
        fail(self.report, f"interrupted by {signal.Signals(signum).name} before the run finished")
        self.leave(128 + signum)

    def close_entry(self, reason: str) -> bool:
        """Put the step that was running into the report, as failed."""
        if self.entry is None:
            return False
        self.entry.update(ok=False, error=reason)
        self.report["steps"].append(self.entry)
        self.entry, self.report["ok"] = None, False
        return True

    def leave(self, code: int) -> None:
        # No unwinding: the Playwright connection may be the thing that hangs.
        # Its driver closes the browser when this process is gone.
        if self.timer:
            signal.setitimer(signal.ITIMER_REAL, 0)
        os._exit(finish(self.out, self.report, code))


# --- the steps ---------------------------------------------------------------


def explain(exc: BaseException) -> str:
    lines = str(exc).strip().splitlines()
    text = f"{type(exc).__name__}: {lines[0] if lines else ''}".rstrip(": ")
    if "strict mode violation" in str(exc):
        text += " - the selector matches more than one element: make it specific, or add ` >> nth=0` to take the first"
    return text


def settle(page, probe, wanted, timeout: int, hold: int, describe):
    """Poll `probe()` until `wanted(value)` has been true for `hold` ms on end;
    fail when it is still not true at the timeout. The hold is what makes an
    expectation of absence mean something: the error that appears a moment
    after a click is absent at the instant the click returns."""
    deadline = time.monotonic() + timeout / 1000
    since = None
    while True:
        try:
            value = probe()
            good = wanted(value)
        except Error as exc:
            if not any(sign in str(exc).split("\n")[0] for sign in NAVIGATED):
                raise
            value, good = None, False  # the page navigated under the probe: look again
        now = time.monotonic()
        if good:
            since = now if since is None else since
            if (now - since) * 1000 >= hold:
                return value
        else:
            since = None
            if now >= deadline:
                raise AssertionError(describe(value))
        page.wait_for_timeout(50 if good else 100)


def text_matches(page, step: dict):
    """Every element whose text matches, page-wide or inside the selector
    (the selected element itself included)."""
    exact = step.get("exact", False)
    found = page.get_by_text(step["text"], exact=exact)
    if step.get("selector"):
        scope = page.locator(step["selector"])
        found = scope.get_by_text(step["text"], exact=exact).or_(found.and_(scope))
    return found


def run_step(page, step: dict, out: Path, timeout: int, session: dict):
    """Carry out one step; returns a detail for the report, or raises."""
    action, selector = step["action"], step.get("selector")
    one = page.locator(selector) if selector else None  # used strictly: exactly one match
    hold = step.get("hold_ms", 500)

    def visible(locator, as_text: bool) -> int:
        return locator.evaluate_all(COUNT_VISIBLE_JS, as_text)

    if action == "type" and not one:
        page.keyboard.type(step["text"])  # to whatever has the focus, as a person's hands do
    elif action in ONE_ELEMENT:
        ONE_ELEMENT[action](one, step, timeout)
    elif action == "goto":
        errors = session["report"]["navigation_errors"]
        before = len(errors)
        response = page.goto(step["url"], timeout=timeout, wait_until=step.get("wait_until", "load"))
        status = response.status if response else None
        if "expect_status" in step:
            if status != step["expect_status"]:
                raise AssertionError(f"expected HTTP {step['expect_status']}, got {status}")
            del errors[before:]  # this error page is the one that was asked for
        elif status is not None and status >= 400:
            raise AssertionError(f"the page answered HTTP {status}")
        return f"HTTP {status}" if status is not None else "no response"
    elif action == "press":
        if one:
            one.press(step["key"], timeout=timeout)
        else:
            page.keyboard.press(step["key"])
    elif action == "upload":
        files = step["files"] if isinstance(step["files"], list) else [step["files"]]
        missing = [f for f in files if not Path(f).is_file()]
        if missing:
            raise ValueError("no such file: " + ", ".join(missing))
        one.set_input_files(files, timeout=timeout)
    elif action == "on_dialog":
        session["dialog"] = {"accept": step["accept"], "text": step.get("text")}
    elif action == "wait_for":
        state = step.get("state", "visible")
        probe = {
            "visible": lambda: visible(one, False) > 0,
            "hidden": lambda: visible(one, False) == 0,
            "attached": lambda: one.count() > 0,
            "detached": lambda: one.count() == 0,
        }[state]
        settle(page, probe, bool, timeout, 0, lambda _: f"{selector!r} was not {state} within {timeout} ms")
    elif action == "wait":
        page.wait_for_timeout(step["ms"])
    elif action in ("expect_text", "expect_no_text"):
        found = text_matches(page, step)
        what = repr(step["text"]) + (f" inside {selector!r}" if selector else "")

        def not_seen(_) -> str:
            total = found.count()
            return f"{what} is not visible: " + (
                f"{total} element(s) contain it, none of them visible" if total else "no element contains it")

        if action == "expect_text":
            settle(page, lambda: visible(found, True), lambda n: n > 0, timeout, 0, not_seen)
        else:
            settle(page, lambda: visible(found, True), lambda n: n == 0, timeout, hold,
                   lambda n: f"{what} is visible in {n} element(s)")
    elif action == "expect_count":
        kind = "visible" if step.get("visible", True) else "attached"
        probe = (lambda: visible(one, False)) if kind == "visible" else one.count
        count = settle(page, probe, lambda n: n == step["count"], timeout, hold,
                       lambda n: f"expected {step['count']} {kind} element(s) for {selector!r}, found {n}")
        return f"{count} {kind} element(s)"
    elif action == "expect_value":
        deadline = time.monotonic() + timeout / 1000
        settle(page, lambda: one.input_value(timeout=max(1.0, (deadline - time.monotonic()) * 1000)),
               lambda v: v == step["value"], timeout, 0,
               lambda v: f"expected value {step['value']!r}, found {v!r}")
    elif action == "expect_url":
        kind = next(k for k in ("contains", "path", "equals") if k in step)
        matches = {
            "contains": lambda url: step["contains"] in url,
            "path": lambda url: urlsplit(url).path == step["path"],
            "equals": lambda url: url == step["equals"],
        }[kind]
        return settle(page, lambda: page.url, matches, timeout, 0,
                      lambda url: f"the URL is {url}; expected {kind} {step[kind]!r}")
    elif action == "eval":
        value = page.evaluate(step["expression"])
        text = json.dumps(value, ensure_ascii=False, default=str, sort_keys=True)
        if "equals" in step:
            wanted = json.dumps(step["equals"], ensure_ascii=False, sort_keys=True)
            if text != wanted:  # compared as JSON, so that 1 is not true
                raise AssertionError(f"expected {wanted}, got {text[:200]}")
        return text if len(text) <= 20000 else f"{text[:20000]}... (cut; {len(text)} characters in all)"
    elif action == "screenshot":
        path = out / f"{step['name']}.png"
        page.screenshot(path=str(path), full_page=step.get("full_page", True), timeout=timeout)
        session["report"]["screenshots"].append(str(path))
        return str(path)
    return None


def watch(page, label: str, session: dict, main: bool) -> None:
    """Record what goes wrong in a page."""
    report = session["report"]

    def quiet(handler):
        # A handler must never raise: the exception would surface in whatever
        # step happens to be running.
        def run(*args):
            try:
                handler(*args)
            except Exception:  # noqa: BLE001
                pass
        return run

    def failed(text: str) -> None:
        if label + text not in report["failed_requests"]:
            report["failed_requests"].append(label + text)

    def navigation(request) -> bool:
        return main and request.is_navigation_request() and request.frame == page.main_frame

    def on_response(response) -> None:
        if response.status >= 400:
            failed(f"{response.request.method} {response.url}: HTTP {response.status}")
            if navigation(response.request):
                report["navigation_errors"].append(f"{response.url}: HTTP {response.status}")

    def on_request_failed(request) -> None:
        reason = request.failure or "failed"
        if "ERR_ABORTED" in reason:  # a download, or a request the next navigation cut off
            return
        failed(f"{request.method} {request.url}: {reason}")
        if navigation(request):
            report["navigation_errors"].append(f"{request.url}: {reason}")

    def on_dialog(dialog) -> None:
        answer = session["dialog"]
        # Until the scenario says otherwise, as Playwright does by itself:
        # dismiss, except "leave this page?", which lets the navigation go on.
        accept = dialog.type == "beforeunload" if answer is None else answer["accept"]
        if len(report["dialogs"]) < 100:  # a page that alerts in a loop would fill the report
            report["dialogs"].append({"type": dialog.type, "message": dialog.message,
                                      "answer": "accepted" if accept else "dismissed"})
        else:
            report["dialogs_not_listed"] = report.get("dialogs_not_listed", 0) + 1
        if not accept:
            dialog.dismiss()
        elif answer and answer["text"] is not None:
            dialog.accept(answer["text"])
        else:
            dialog.accept()

    page.on("console", quiet(
        lambda m: report["console_errors"].append(label + m.text) if m.type in ("error", "assert") else None))
    page.on("pageerror", quiet(lambda e: report["page_errors"].append(label + str(e))))
    page.on("crash", quiet(lambda _: report["page_errors"].append(label + "the page crashed")))
    page.on("response", quiet(on_response))
    page.on("requestfailed", quiet(on_request_failed))
    page.on("dialog", quiet(on_dialog))
    page.on("download", quiet(
        lambda d: report["downloads"].append({"file": d.suggested_filename, "url": d.url})))


def drive(args, steps: list[dict], viewport: dict, out: Path, report: dict, guard: Guard) -> None:
    session = {"report": report, "dialog": None}
    errors = report["navigation_errors"]
    strict = not args.allow_error_pages
    use_working_node()
    with sync_playwright() as pw:
        browser = launch(pw, args.headed)
        context = browser.new_context(viewport=viewport)
        context.set_default_timeout(args.timeout_ms)
        page = context.new_page()
        watch(page, "", session, main=True)
        popups: list = []

        def on_popup(popup) -> None:
            popups.append(popup)
            watch(popup, f"[popup {len(popups)}] ", session, main=False)

        context.on("page", on_popup)

        for index, step in enumerate(steps, 1):
            entry = {"index": index, **step, "ok": True}
            timeout = step.get("timeout_ms", args.timeout_ms)
            held = step.get("hold_ms", 500 if step["action"] in HELD else 0)
            judged = len(errors)
            guard.arm((timeout + step.get("ms", 0) + held) / 1000 + GRACE, entry)
            try:
                detail = run_step(page, step, out, timeout, session)
                if detail is not None:
                    entry["detail"] = detail
            except Exception as exc:  # noqa: BLE001 - a step may fail, the run must not crash
                entry.update(ok=False, error=explain(exc))
            guard.disarm()
            if entry["ok"] and strict and len(errors) > judged:
                entry.update(ok=False, error="the page ended on an error page: " + "; ".join(errors[judged:]))
            report["steps"].append(entry)
            if not entry["ok"]:
                report["ok"] = False
                break

        # What shows up a moment after the last step still belongs to the run.
        guard.arm((args.settle_ms + 3 * args.timeout_ms) / 1000 + GRACE, None, "the final capture")
        judged = len(errors)
        try:
            page.wait_for_timeout(args.settle_ms)
        except Error:
            pass
        if page.url.startswith("chrome-error://") and len(errors) == judged:
            errors.append(f"{page.url}: the browser shows its own error page")
        if report["ok"] and strict and len(errors) > judged:
            fail(report, "after the last step the page ended on an error page: " + "; ".join(errors[judged:]))
        if args.fail_on_console_error and (report["console_errors"] or report["page_errors"]):
            fail(report, "console errors or uncaught exceptions in the page")

        # Only now is it known whether this screenshot shows a pass or a failure.
        report["final_url"] = page.url
        last = out / ("final.png" if report["ok"] else "failure.png")
        try:
            page.screenshot(path=str(last), full_page=True, timeout=args.timeout_ms)
            report["screenshots"].append(str(last))
        except Error as exc:
            report["capture_error"] = explain(exc)
            fail(report, "the final screenshot could not be taken (is the page frozen, closed, or not a page?)")
        if "capture_error" not in report:
            try:
                report["title"] = page.title()
                text = page.inner_text("body", timeout=min(args.timeout_ms, 5000))
                (out / "page.txt").write_text(text, encoding="utf-8")
            except Error as exc:
                report["page_text_error"] = explain(exc)
        guard.arm((1 + len(popups)) * args.timeout_ms / 1000 + GRACE, None, "closing the browser")
        for number, popup in enumerate(popups, 1):
            entry = {"url": popup.url}
            try:
                path = out / f"popup-{number}.png"
                popup.screenshot(path=str(path), full_page=True, timeout=args.timeout_ms)
                entry["screenshot"] = str(path)
                report["screenshots"].append(str(path))
            except Error as exc:
                entry["capture_error"] = explain(exc)
            report["popups"].append(entry)
        context.close()
        browser.close()
        guard.disarm()


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    parser.add_argument("--out", required=True, help="directory for the evidence")
    parser.add_argument("--url", help="just open this URL and capture it")
    parser.add_argument("--script", help="JSON file with the scenario steps")
    parser.add_argument("--viewport", default="1280x800", help="WIDTHxHEIGHT (default 1280x800)")
    parser.add_argument("--timeout-ms", type=int, default=10000, help="default timeout of a step (10000)")
    parser.add_argument("--settle-ms", type=int, default=1000,
                        help="wait this long after the last step, so late errors are seen (1000)")
    parser.add_argument("--headed", action="store_true", help="show the browser window")
    parser.add_argument("--fail-on-console-error", action="store_true",
                        help="treat console errors and uncaught exceptions as a failure")
    parser.add_argument("--allow-error-pages", action="store_true",
                        help="do not fail when a click or redirect lands on an HTTP error page")
    for stream in (sys.stdout, sys.stderr):  # a console that cannot show a character must not end the run
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")

    # The evidence directory is claimed before the rest of the command line is
    # judged, so that even a mistyped flag does not leave an old PASS standing.
    first = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    first.add_argument("--out")
    out_arg = first.parse_known_args()[0].out
    if out_arg is not None and not {"-h", "--help"} & set(sys.argv[1:]):
        if not out_arg.strip():
            parser.error("--out needs a directory")
        try:
            claim(Path(out_arg))
        except OSError as exc:
            print(f"[browse] cannot write evidence to {out_arg}: {exc}", file=sys.stderr)
            return 2
    args = parser.parse_args()
    out = Path(args.out)

    report = new_report()
    try:
        if not 1 <= args.timeout_ms <= TEN_MINUTES:
            raise Unusable(f"--timeout-ms must be from 1 to {TEN_MINUTES}")
        if not 0 <= args.settle_ms <= 60_000:
            raise Unusable("--settle-ms must be from 0 to 60000")
        viewport = viewport_of(args.viewport)
        steps = load_steps(args)
    except Unusable as exc:
        fail(report, str(exc))
        return finish(out, report, 2)

    report["steps_total"] = len(steps)
    guard = Guard(out, report)
    guard.install()
    try:
        drive(args, steps, viewport, out, report, guard)
    except Exception as exc:  # noqa: BLE001 - no browser, no display, a dead driver
        fail(report, "the browser run broke off: " + explain(exc))
    guard.disarm()
    return finish(out, report, 0 if report["ok"] else 1)


if __name__ == "__main__":
    sys.exit(main())
