---
name: harness-browser
description: For a harness run only (the session working a folder that has .harness/, and its reviewer); not for an ordinary request to look at a page. How to launch a web application and verify it in a real browser with evidence - ego-browser when it is installed, a bundled Playwright driver otherwise - when a web UI or demo of the run has to be opened, clicked through and screenshotted to confirm it really works.
---

# Verify a web UI in a real browser

Looking at code or at an HTTP 200 does not show that a UI works. Open it in a
browser, do what a user would do, and look at what the browser shows.

The driver is part of this skill: `${CLAUDE_SKILL_DIR}/scripts/browse.py`.
(If that path does not exist as written, it is
`skills/harness-browser/scripts/browse.py` under the harness root, whose
absolute path the orchestrator gives you.)

**The evidence folder** is the one you were given for this check (a reviewer
gets `.harness/evidence/<ID>-<a few words>/`). Only if you were given none, use
`<project dir>/.harness/evidence/demo/`. Everything below is written there;
`EV` stands for its absolute path.

## 1. Start the application yourself, on a free port

This machine may be shared, and other people's servers may already be
listening. Never assume a port is free and never assume the server answering on
a port is yours.

Each Bash call is a new shell, so a variable set in one call is gone in the
next. Keep the port and the process id in files in the evidence folder and
read them back:

```bash
EV=<evidence folder, absolute>; mkdir -p "$EV"
python3 -c "import socket; s=socket.socket(); s.bind(('127.0.0.1',0)); print(s.getsockname()[1])" > "$EV/port"
( cd <project dir> && exec uv run <start command using $(cat "$EV/port")> ) > "$EV/server.log" 2>&1 &
echo $! > "$EV/server.pid"
for i in $(seq 1 100); do curl -s -o /dev/null "http://127.0.0.1:$(cat "$EV/port")/" && break; sleep 0.3; done
kill -0 "$(cat "$EV/server.pid")"   # still alive? if not, read server.log: it failed to start
```

- Start it the way the project's README tells a user to. If that does not
  work, that is a finding, not something to work around.
- Keep the `exec`: with it the recorded process id is the server's own.
  Written as `cd ... && uv run ... &`, the id belongs to a shell in between,
  and killing it leaves the server running.
- The last line matters: when the port answers but your process has died, the
  server that answered is someone else's.
- Stop it when you are done with `kill "$(cat "$EV/server.pid")"`, and check
  that the port no longer answers. Kill only the process id you started.
  Never kill by port or by name.

## 2. Choose the browser

```bash
command -v ego-browser
```

### ego-browser is installed

ego-browser drives ego lite, a real browser the user also uses (macOS and
Windows only). Run `ego-browser skill` first and follow the guide it prints; it
is the authority on the commands for the installed version. The guide ends with
a line starting `[ego-browser:skill] end of guide`. If that line is missing, the
output was cut off: write it to a file (`ego-browser skill > <file>`) and read
it in parts.

Use it to open `http://127.0.0.1:<port>/...`, perform the scenario, and save
screenshots into the evidence folder. It shares the user's browser profile:
do not clear cookies, cache or storage, and stay on the application under test.

### Otherwise: the bundled Playwright driver

```bash
uv run "${CLAUDE_SKILL_DIR}/scripts/browse.py" \
   --out "$EV/<scenario-id>" --script <scenario.json>
```

It runs headless Chromium (installing it on first use), so it works on a server
with no display. A scenario is a JSON list of steps, the first one a `goto`:

```json
[
  {"action": "goto", "url": "http://127.0.0.1:PORT/"},
  {"action": "fill", "selector": "#title", "value": "Buy milk"},
  {"action": "click", "selector": "role=button[name=\"Add\"]"},
  {"action": "expect_text", "selector": "#list", "text": "Buy milk"},
  {"action": "expect_count", "selector": "#list li", "count": 1},
  {"action": "screenshot", "name": "after-add"}
]
```

`uv run "${CLAUDE_SKILL_DIR}/scripts/browse.py" --help` lists every
action with its keys. What they mean, where it is not obvious:

- **Acting on an element** (`click`, `fill`, `type`, `press`, `select`,
  `check`, `uncheck`, `hover`, `upload`) needs a selector that matches exactly
  one element. With several matches the step fails rather than pick one for
  you; say which with a more specific selector or ` >> nth=0`. Selectors are
  Playwright selectors (CSS, `text=...`, `role=button[name="..."]`).
- **`type` and `press` without a selector** send the keys to whatever has
  the focus at that moment. A step that names its element puts the focus
  there first, which a person does not do: they type, press Enter and type
  again. So a scenario that names the element at every step cannot see a
  page that moves the focus or loses what was half typed (one run's hundred
  such checks passed while the second of two to-dos typed in a row was
  lost). Let the steps of a flow follow each other without a selector at
  least once, and say where the focus should be with
  `{"action": "eval", "expression": "document.activeElement.id", "equals": "..."}`.
- **`expect_text`** holds when some element with that text is visible, in the
  whole page or inside `selector`. Text is a case-insensitive substring
  ("Success" also matches "Unsuccessful"); `"exact": true` asks for the whole
  text, case included.
- **`expect_no_text`** and **`expect_count`** look at every match, count only
  what is visible (`"visible": false` counts what is in the document), and
  must hold for `hold_ms` (500 by default) without interruption. The error
  that appears a moment after a click is not there yet when the click returns.
- **An expectation of absence proves little by itself.** A misspelled
  selector or a wrong text also "matches nothing". Pair it with a positive
  expectation that uses the same selector or wording at a moment when the
  thing is there, or check what should be there instead.
- **`goto`** fails on an HTTP status of 400 or more. To look at an error page
  on purpose, add `"expect_status": 404`. A click or redirect that ends on an
  error page or a dead server fails the run too; `--allow-error-pages` turns
  that off for a scenario that is about such a page.
- **`expect_url`** takes one of `path` (the path, exactly), `equals` (the whole
  URL), or `contains` (a substring of the whole URL, so `/dashboard` is also
  "contained" in `/login?next=/dashboard`).
- **`on_dialog`** says how `alert`, `confirm` and `prompt` are answered from
  that step on: `{"action": "on_dialog", "accept": true}`, with `"text"` for a
  prompt. Until then they are dismissed, except a "leave this page?" prompt,
  which lets the navigation go on. Every dialog is recorded in `result.json`.
- **`eval`** records the value of an expression; with `"equals"` it is also
  checked. Use it to read state, not to put the page into the state you then
  expect.
- Every step takes `timeout_ms` and a free-text `note`. A key the action does
  not know is an error, so a typo is not silently ignored.

The driver first removes its own files from an earlier run in `--out`, then
writes `result.json` (each step, console errors, uncaught page errors, failed
requests, navigation errors, dialogs, other tabs, downloads), a PNG per
`screenshot` step, `final.png` or `failure.png`, and `page.txt` with the text
of the page at the end.

Exit code 0 means every step and expectation held. 1 means something failed
or the browser could not be run. 2 means the scenario or the arguments were
not usable and nothing ran; `result.json` says what to correct.
`--fail-on-console-error` also fails on console errors and uncaught
exceptions; `--url <url>` just opens a page and captures it.

Write the scenario from the user's point of view, from the scenario's
description in the plan: the actions a person would take, then expectations
about what they would see. Put a `screenshot` at the states a person would
judge by eye: where a scenario ends, where the layout matters, where an error
is shown. The steps in between are covered by expectations, and every
screenshot is an image somebody then has to open and look at, so a scenario
usually needs two or three, not one per step. Find selectors by reading the
page (the application's templates, or a first `--url` run and `page.txt`),
not by guessing.

**What the expectations cannot see.** "Visible" means rendered, not
transparent, not clipped away and not moved off the page. The driver cannot
tell whether text is covered by an overlay, has the colour of its background,
is painted on a canvas, drawn by CSS (`::before`), sits in an iframe or a
closed shadow root, or is the value typed into a field (that is
`expect_value`). For all of these the screenshot is the evidence, which is
one more reason the next section is not optional.

## 3. Look at the evidence

Passing expectations are necessary, not sufficient. For every scenario:

1. Open each screenshot with the Read tool and look at it. Is this what the
   scenario is meant to show? Is the page laid out sensibly, with no error
   banner, no overlay on top of the content, no empty area where content
   should be, no unstyled or broken rendering?
2. Read `result.json`: any console error, uncaught exception or failed request
   needs an explanation. One caused by the application is a defect.
3. Read the server log for tracebacks.

## 4. Write the notes

If you are a reviewer, what you observed here goes into your own `notes.md`,
in the form your instructions give; do not write a second file.

Otherwise write `notes.md` in the evidence folder: the scenario and what it is
meant to show, how the application was started (the exact command), which
browser ran it, what you did, what you observed (referring to the screenshots
by file name), anything wrong, and the verdict: `pass` only if the real
application, really running, did what the scenario expects and nothing else
was broken. If you could not run it for real, the verdict is `fail` with the
reason; do not substitute reasoning for the run.
