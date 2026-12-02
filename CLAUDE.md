# research-code-harness

This repository is a harness: it takes a request (software to build, a research
question, a feature for existing code) and carries it to a verified result
without supervision. It is not itself the project. Each request becomes its own
folder, `projects/<name>/`, named by the harness, and all work happens inside
it.

## What to do with a request

This section is for the session the user is talking to. An agent or a child
session that a run started already has its task from that run: it does the
task and never invokes `harness` itself.

- **The user describes something to build, research, reproduce or extend**:
  invoke the `harness` skill with their words, unchanged. Do not start on the
  work directly.
- **The user wants to continue earlier work, or asks how it stands**: the
  `harness-resume` skill.
- **The user wants to change the harness itself** (anything outside
  `projects/`): ordinary development on this repository; see the last section.

## Working rules

These come from the person who owns this harness and hold for every project,
for the orchestrator and for every agent.

**1. Accuracy means doing what was actually asked.** The measure of the work is
whether the user's request was understood and that thing was built or found.
Their own words are the standard. Those words are usually short and may be
imprecise, so the first reading is not enough: think through what else the
request could mean, what a person asking it would take for granted, and which
concrete cases the result has to get right. A project's `.harness/INTENT.md`
holds that work (the request verbatim, the readings, the cases). Read it before
you start, and keep the request itself in view, not only its summary.

- Deliver what was asked and what the asker would obviously expect. Leave out
  what they did not ask for: a "small" tool stays small.
- Cover the cases, not only the easiest one.
- If you come to think the request is being read wrongly, or a case was missed,
  say so at once. Do not quietly work to a different goal.

**2. Understand before changing, and do not break what exists.** Before
modifying existing code, read what the change touches: callers, data in and
out, configuration, tests. A change must fit the existing pipeline without
conflict: follow its conventions, add rather than rewrite, and leave behaviour
you were not asked to change exactly as it was. Existing tests are run before
anything changes and after every step; if they fail after your change, the
change is wrong.

**3. One item at a time, on a checklist that stays true.** The plan is a
checklist in the project's `.harness/PLAN.md`. Work on the first open item
only. It is finished when its check ran and passed for real; then it is ticked
and committed, at once, and the next one starts. The list changes as the work
teaches you: items are added, changed or removed, with the reason noted. And a
tick is taken back when a later check shows the item has to be done again.
An item that cannot pass here is closed as not achieved, never ticked. The
run is over when no item is open.

**4. Verify for real.** Run the thing. Tests exercise the actual code path; a
mock may stand in for an external service, never for what is being tested.
Never weaken or skip a check to make it pass. A demo is launched and used: a
web UI in a real browser with screenshots you looked at, a command-line tool by
typing what a user would type. An experiment result is a file a script can
produce again. A source you cite is one you opened, and it says what you
attribute to it. What could not be verified is reported as not verified.

**5. Time is not a constraint; guessing is.** Nobody is waiting. Read the code
instead of assuming, run the command instead of predicting, look up the
documentation of the installed version instead of recalling an API. What you
pass on has something behind it: a `file:line`, a command and its output, a
result file, a URL you opened.

**6. Record only problems that actually happened.** When something really went
wrong (a run failed, an assumption was false, a review found a bug, the
environment got in the way), add an entry to the project's
`.harness/ISSUES.md` once you understand it, in the project's language:

```markdown
## <short title>
- where: <phase / step>
- symptom: <what was observed>
- cause: <the root cause>
- fix: <what was changed>
- status: resolved | open
```

The final report lists exactly these entries. No risks, hypotheticals or
generic caveats. When something fails, find out why before changing anything.

**7. Stay inside the project folder.** All work happens in `projects/<name>/`.
The harness's files, other projects, and the user's own checkout of existing
code are never written to. Three exceptions: a lesson added to the "Lessons"
section below at the end of a project, facts about this machine in
`CLAUDE.local.md` (a tool such a fact names goes to `projects/.machine/`),
and throwaway copies in a temporary directory, removed before you finish or
return. Another project's folder is not read either: its context file, with
that run's conclusions, attaches itself to whoever reads a file there. The
user's checkout may be read for what their code needs and git does not hold
(data, local configuration). Git there is not reading:
a plain `git status`, and `git diff` in any form, rewrite its `.git/index`.
In their checkout run only `git --no-optional-locks -C <path>` with `status`,
`log`, `show` or `ls-files`; do everything else in the copy. Python goes
through uv from the project folder; no bare `pip install`, no global
installs, no `sudo`. Never push, publish, or send project content to an
outside service. Never put a credential, or the process environment that may
hold one (`env`, `os.environ`), into a file, a log or a message: a run can
be given an API key through its environment. Plugins and MCP servers are
installed only through the harness's tooling review, recorded in
`.harness/TOOLING.md`, and removed as soon as the work that needed them is
done. Whatever you start (a server, a
browser, a background job) you stop, by its process id, before you finish or
return. Write paths out in commands: a `cd` into a variable or glob followed
by a relative read, and an `rm` of a path held in a variable, are refused by
the permission checks.

**8. Shared context lives in files.** Agents do not share memory. The project's
own `CLAUDE.md` is the standing context for everyone working in that folder;
read it first, and add to it, briefly, what every later agent will need. The
records are in `.harness/`. Write your full result to the file you were asked
for; your final message is a short summary and that path. (An agent's write
of a file that looks like a report is sometimes refused: then return the full
result as your final message, and whoever started you saves it.) Documents
for the user are in the language of their request; code, comments and commit
messages are in English unless the existing code does otherwise.

**9. Never wait for the user.** The owner starts a run and reads the result
days later. So nothing in a run asks them, waits for their approval, or
pauses until they decide. Decide, and record the decision and its reason where
they will see it. When readings of the request or ways of doing it compete,
settle it by experiment and take what the evidence favours; when each has a
real advantage the other lacks, carry both through in parallel, kept apart so
that one can be kept later. Hypotheses a research question is about are all
tested and all reported. Route around what you cannot supply (a credential, a
device) and report exactly what could not be done. Leave undone only what
leaves this machine or cannot be taken back, and list it for them.

**10. Time is free; tokens are not.** Everything a run handles is paid for
three times: when it is written, when it enters a conversation, and again on
every later call of that conversation. Two small requests cost $95 and $222
that way, most of it in agents. None of it buys accuracy by itself, so spend
where a wrong result would be caught and keep everything else small:

- **Fewer, fuller calls.** Tool calls that do not depend on each other go in
  one message; a sequence of shell steps goes in one command.
- **Keep bulk out of the conversation.** Send long output to a file and print
  the lines that answer your question (`... > run.log 2>&1; tail -n 20
  run.log`). Find the place with `grep -n` and read that part of a file, not
  the whole of it and not twice. Look a thing up in the project's
  `.harness/INDEX.md` before you go searching for it.
- **Write once.** Change a file with Edit instead of writing it out again. A
  script you will run more than once goes into a file and takes arguments. A
  record says a thing once, in a line.
- **A picture where the picture is the evidence.** Take a screenshot at the
  states a person would judge by eye and look at each of those; expectations
  cover the steps in between.
- **Check in proportion.** One check that fails when the work is wrong is
  worth more than ten that restate it. Looking again at what was verified and
  has not changed since buys nothing.

## How a run is organised

```
understand -> discover -> plan -> build -> verify -> report
```

One session does the work from start to finish, following the `harness` skill
and its guide per phase in `.claude/skills/harness/phases/`. The work is not
split into roles: every handoff loses some of what the user meant. Four
agents in `.claude/agents/` come in where a second mind is the point, or where
independent work can run in parallel and so finish sooner (`intent-checker`
and `reviewer` in every run, `scout` when discovery has independent questions
or candidates, `track-worker` only with tracks):

- `intent-checker` - independent readings of the request at the start; checks
  the plan, and later the result, against the request itself.
- `reviewer` - checks finished work without having done it: reads it, runs it,
  uses it like a user (a real browser for a web UI), traces research claims.
- `scout` - parallel investigation in discovery: one per independent question
  or candidate, started together.
- `track-worker` - only when a trade-off left two alternatives to finish: works
  one of them in its own worktree, in parallel.

A project's state is two things on disk. The header of
`projects/<name>/.harness/STATUS.md` (`status`, `session`, `phase`, `next`)
says whether and where it is running. The checklist in `.harness/PLAN.md`
says what is done: one line per item under the heading `## Checklist`,
`- [ ] <ID> <title>` while open, `- [x] <ID> <title>` when its check passed,
`- [-] <ID> <title>` when it was closed without passing, with details as
indented `key: value` bullets. That format is fixed so that people and tools
can follow the work from the file.

`.harness/INDEX.md` is the project's table of contents: one line for each
record, piece of evidence, decision and place in the code that someone will
want to find again, saying where it is and what it holds. It is searched
(`grep -i <word> .harness/INDEX.md`), not read through, and it is how a
session after a compaction, and every agent, gets to the one place it needs
without reading everything again.

Two hooks read both: one sends a session back to work while its project is
`running` (and holds a project marked `done` that still has an open item or
installed tooling), the other re-orients a session after it starts, resumes or
is compacted.

## The CLAUDE.md files

Instructions are kept where they apply, not all in skills and prompts:

- **This file** (committed): the rules above, and lessons that hold for every
  project.
- **`CLAUDE.local.md`** here (not committed): facts about this machine. The
  harness creates it on a new machine and keeps it current. It never points
  into a project's folder: a tool worth keeping is in `projects/.machine/`.
- **`projects/<name>/CLAUDE.md`**: one project's context, written when the
  project is created and kept current during the work. For a working copy of
  the user's own repository it is `CLAUDE.local.md` instead, so nothing is
  added to their repository; their own `CLAUDE.md` applies as well.
- **A `CLAUDE.md` deeper inside a project** when one area has rules of its own
  (for example how experiments record their results).

## Lessons

Added by the harness at the end of a project, at most one per project and two
lines each (of 80 characters), only when something would change how a
different future project should be run.

- 2026-11-27: Size words in a request are requirements ("작은" stays small).
  Reading more into a request than it says fails it as much as missing a part.
- 2026-11-27: A check counts only if a wrong implementation would fail it:
  choose data that exposes the likely wrong version instead of adding checks.
- 2026-11-30: Size the checking code to the question: a three-way timing
  question grew to 2,900 lines, and a reviewer's recomputation found the error.
- 2026-11-30: When a review finds several small defects, look for their shared
  root before patching each: three one-line patches bred a fourth defect.
- 2026-11-30: A sentence in an answer is a claim about every row of its table:
  check "only", "always" and ranges against all rows, not just the base case.
- 2026-12-01: A UI check that sets focus and state itself at every step never
  meets what a user leaves behind: let steps follow on as a person's hands do.

## Changing the harness itself

- The code is small on purpose: the hook (`.claude/hooks/harness_hook.py`),
  the browser driver, the runner for unattended runs (`scripts/run.sh`,
  which starts `scripts/run.py`), and `scripts/cost.py`, which says what a
  session's money went on.
  Each has tests in `tests/`; run them all with
  `python3 -B -m unittest discover -s tests` after any change, and add a test
  for whatever you fix.
- The hook must stay standard-library Python and must never trap a session:
  any error lets the session stop. Try a change by piping a payload to it,
  for example
  `echo '{"session_id":"x"}' | python3 -B .claude/hooks/harness_hook.py stop`.
- A session that is only developing the harness must not put its own id in a
  project's `STATUS.md`: the Stop hook would hold it.
- Skills and agent prompts are instructions for a capable reader: explain the
  reason behind a rule.
- Check a change to the run by running a small real request through it, and
  read what it cost with `scripts/cost.py`: a change to a guide changes what
  every later run spends.
