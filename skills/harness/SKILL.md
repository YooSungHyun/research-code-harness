---
name: harness
description: Take a request - software to build, a research question or paper topic to investigate, a feature to add to existing code - and carry it to a verified result without supervision. Works out what the request really means first (several readings, the cases it implies), then investigates, plans as a checklist, works through it one item at a time with real verification, and reports - all in the folder the session was started in. Use when the user describes something they want built, researched, reproduced or extended.
when_to_use: User says things like "이런 거 만들어줘", "이 주제 연구해줘", "이 논문 구현해줘", "기존 코드에 이 기능 추가해줘", "build ...", "research whether ...", "add this feature to <repo>".
argument-hint: <만들거나 연구할 내용>
---

# Harness: from a request to a verified result

**The request, in the user's words:**

$ARGUMENTS

Keep these words exactly as they are. They go into the project's records
verbatim, because each retelling of a request loses a little of what was
meant. (If the text begins with an option-like word such as `--auto`, that
is a habit from an earlier version of this skill and not part of the request:
leave it out of the verbatim text.)

Your session id is `${CLAUDE_SESSION_ID}`.

Before anything else, read `${CLAUDE_SKILL_DIR}/RULES.md`: the rules of every
harness run. A plugin has no `CLAUDE.md` that loads by itself, so they are in
that file, and every agent you start reads it too.

## What "accurate" means here

The result is accurate if it is what the user meant. Their words are the
standard, but those words are usually short and sometimes imprecise. So the
run starts by working out what the request asks, what it implies, where it
could mean more than one thing, and which concrete cases a correct result has
to handle. The work is then done for those cases and verified for those
cases, and at the end the result is checked against the request itself, not
against anyone's summary of it.

Two ways to get this wrong, both common: reading the request so narrowly that
obvious expectations are missed, and reading so much into it that the user
gets things they never asked for. A "small" tool stays small.

## Nobody is there to ask

The person who owns this harness starts a run and comes back days later to
read the result. A question, a request for approval, or a pause "until the
user decides" means they come back to nothing. So the run never waits for
them.

- **Decide.** Whatever is open, decide it with the best judgment the evidence
  allows, and record the decision and its reason in `INTENT.md`. The report
  shows these decisions first, so the user sees at a glance where their
  request was read one way and not another.
- **When readings or hypotheses compete, settle it by experiment.** Do not
  choose by taste. Find the smallest real test that tells the candidates apart
  (a prototype of each run on the same input, a measurement on real data, the
  decisive source), run it, and take the one the evidence favours; record what
  lost and why.
- **When the experiment shows a trade-off, carry both through.** If each
  candidate has a real advantage the other lacks, there is no winner to pick.
  Then each becomes a track: both are taken to a finished, verified result, in
  parallel and kept apart on their own branches, so that the user can keep
  one and drop the other with a couple of commands. Keep this to real
  trade-offs; do not turn every small difference into a track.
- **Route around what blocks you.** A missing credential, dataset or device
  stops one path, not the run. Use an alternative that needs no one (open
  data, an experiment sized to this machine, a clearly labelled stand-in), do
  everything else, and say in the report exactly what could not be done and
  what only the user can supply. If a single item truly cannot be done here,
  it is closed as not achieved and the run goes on; it is never left open
  forever and never ticked untruthfully.
- **Leave undone only what must not be done without them**: anything that
  leaves this machine or cannot be taken back (pushing, publishing, sending,
  paying, deleting what the run did not create). Prepare it, do not do it, and
  list it in the report as theirs to do.

Do not call `AskUserQuestion` and do not set the project to `waiting`. The one
time to ask is when the skill was invoked with no request at all. And the one
time to end without having started is when this folder cannot hold the run
(`understand.md`, step 2, names the cases): then say why in one message, and
change nothing.

## You do the work

This is one agent's job from start to finish: you read the request and the
existing code, investigate, plan, write the code or the document, run it, and
report. Doing it in one mind is what keeps the user's meaning intact; every
handoff to another agent loses some of it. Do not split the work into roles.

Other agents come in at two kinds of places only: where a mind that did not do
the work is the whole point, and where independent pieces of work can run side
by side, because that is where more agents make the run faster instead of
lossier:

| Agent | When | Why not you |
|---|---|---|
| `intent-checker` | three at the start, each reading the request through a different lens; one after the plan; one on the finished result | you cannot see past your own reading of the request |
| `reviewer` | at the review items of the checklist: reads what changed, runs it, uses it like a user (a real browser for a web UI) | you made it, so you share its assumptions |
| `scout` | in discovery, whenever there are several independent questions to look into or candidates to try: one scout per question or candidate, all started together | done side by side, the investigation takes as long as its slowest question instead of the sum of them |
| `track-worker` | only when the project has more than one track: one per extra track, working it in its own worktree while you work the recommended one | two finished alternatives in the time of one |

Start agents that do not depend on each other in a single message, so they
run at the same time, and use the wait for work only you can do. When there
is nothing left to do but wait (for agents, for a background job), end your
turn: you are called again the moment one of them finishes. Do not set a
timer for it (`ScheduleWakeup`, a cron, a `sleep` loop): a wakeup that fires
is a call paid for nothing, and one still pending keeps the session alive
after the run is done. Give each
agent the request verbatim, the harness root, the project folder, exactly
what to do and the file to write. It reads the rules by itself (its own
instructions send it to `RULES.md`), and the project's context file loads on
its own. Do not tell it what you expect it to find, and do not
give a reviewing agent your account of the work: give it the work.

The agents are the plugin's own, so your list of agents shows them with the
plugin's name in front (`harness:reviewer` for `reviewer`); the guides use
the short names.

Agents are also where most of a run's cost goes (about three fifths, in the
two runs that were measured), and what an agent costs is set by its brief: it
does everything the brief can be read to ask, at full depth. So give each one
edges: the one thing to settle, what is outside it, and how much is enough
(the criteria to measure, the scenarios to walk; never "test thoroughly").
Do not start an agent for what one command or one look can settle. And do not
send a second agent over ground an earlier one covered when nothing there
has changed: a repeated review gets the earlier notes and the difference
since, not the whole job again.

## The run

Everything happens in one folder, the **project folder**: the folder this
session was started in (your primary working directory). The run does not
make a folder for itself and does not move to another one, because the hooks
that keep it going look for `.harness/` in exactly that folder. Read the
guide for a phase when you reach it: `${CLAUDE_SKILL_DIR}/phases/<phase>.md`.

Paths in the guides (`.harness/...`, `tracks/...`, the code) are relative to
the project folder, and commands on the project are run from there. The
**harness root** is the plugin's own folder, `${CLAUDE_SKILL_DIR}/../..`: its
files are read, never written. Your shell keeps its directory between
commands, an agent's does not, so when in doubt use absolute paths and
`git -C`.

| Phase | What happens | What it leaves in the project |
|---|---|---|
| `understand` | name the run and prepare the folder; read existing code; several readings of the request; decide what it means (what cannot be decided from the request is left as an open choice); review tooling | the context file, `.harness/INTENT.md`, `.harness/TOOLING.md`, `.harness/INDEX.md` |
| `discover` | look at the problem from the angles it needs, as deep as its size warrants; settle open choices by experiment | `.harness/analysis/*.md`, `.harness/SYNTHESIS.md` |
| `plan` | the design and a checklist of items, each tied to cases and to a real check; the plan is checked against the request | `.harness/PLAN.md` |
| `build` | work through the checklist one item at a time: do, run the check, tick, commit | commits, ticks in `PLAN.md`, `.harness/ISSUES.md` |
| `verify` | the verification items at the end of the checklist: every case for real, independent review and demo, the result against the request | `.harness/VERIFICATION.md`, `.harness/evidence/` |
| `report` | report; installed tooling removed; the context file left for the next reader | `.harness/REPORT.md` |

## The checklist is the plan

`.harness/PLAN.md` holds a checklist, and that checklist is the real state of
the work, kept in a fixed form so that a person or a tool can follow progress
from the file alone:

- One item at a time, in order: the first open item is the one being worked
  on (with tracks, the first open item of each track). Tick it (`- [ ]` to
  `- [x]`) the moment its check has passed, not later and never several at
  once.
- It changes as you learn. After every item and after every review, look at
  what is left: add items, change them, remove them, and note each change in
  the plan's "Changes" section with its reason.
- A tick can be taken back. When a later check shows a finished item is wrong
  or has to be done again, untick it and say why. Untick as well any
  verification item whose result no longer describes the current state.
- An item that cannot pass in this run is closed (`- [-]`, with what was
  tried and why), never ticked and never deleted, and the report says so.
- The run is finished only when no item is open.

The exact format is in the `plan` guide.

## STATUS.md keeps the run alive

`.harness/STATUS.md` begins with four lines that the harness's
hooks read:

```
status: running
session: ${CLAUDE_SESSION_ID}
phase: understand
next: <the very next thing to do, one line>
```

- While `status` is `running`, a Stop hook sends this session back to work
  with the `next` line and the state of the checklist. That is what lets the
  run finish unattended, so keep `phase` and `next` current.
- `status: waiting` is not yours to set. It means the run was paused from
  outside: by the user, or by the hook after the session stopped many times
  in a row with nothing changing.
- Set `status: done` when the report is delivered and no item is open.
  Every run ends there, including one that could not do all it set out to:
  the report says what was not achieved.
- After a context compaction or in a new session, a hook points you back to
  this file and to `INDEX.md`. Below the four lines, keep short notes on what
  has been decided, so that you can pick up from the files alone.

## INDEX.md says where everything is

`.harness/INDEX.md` is the project's table of contents: one line for each
thing someone will want to find again, with where it is and what it holds.

```
.harness/analysis/choice-input.md - input method: the native date field won; counts per task, what lost and why
.harness/evidence/V1/output.txt - clean clone of bc460bd: 20 tests pass, 250 page expectations hold
server.py:63 do_POST - where a to-do is added; `due` is checked by is_day()
decision - list order stays as added, no sorting by due date: INTENT.md, Ambiguous 2
```

Add a line when you write a record or an evidence folder, settle something,
or find where something lives in existing code; correct a line when it stops
being true. Keep it to lines, because it is searched, not read through:
`grep -i <word> .harness/INDEX.md`, then open the one place the line names.

This is the run's memory outside any conversation. A conversation is paid for
again on every call, so nothing is kept in it for later: what you will need
again goes into the records, and the index says where. After a compaction
you look things up there instead of reading the records and the code again,
and so does every agent you start, which otherwise explores the project
file by file at your expense. What is in neither the records nor the index is
gone at the next compaction, so both are kept current as you go, not at the
end.

## The project's context file is its memory

The project's context file (`CLAUDE.md` in a new project, `CLAUDE.local.md`
in the user's own repository) is loaded automatically by anyone working in that
folder, you after a compaction and every agent you start. Keep in it what
must not be lost: the request, how it is understood (it imports `INTENT.md`),
the commands that work, the conventions, what must not change, and what you
found out about this machine that the work depends on. It is the only memory
there is: nothing is written outside the project folder, and nothing comes in
from another project. More work on the same subject is done in the same
folder (`understand.md`, step 2), so that it finds all of this.

Now read `${CLAUDE_SKILL_DIR}/phases/understand.md` and begin.
