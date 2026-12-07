# Phase: plan

Goal: a design, and a checklist of small items that each say which cases they
serve and how they will be checked for real. The checklist is then worked
through one item at a time, and it is expected to change on the way.

## 1. Write PLAN.md

Write `.harness/PLAN.md` yourself, in the language of the request. Plan for
what was asked, at the size it was asked: no items for things the request
neither asks for nor implies.

```markdown
# Plan - <title>

## Design
<The approach in a paragraph and why this one. Software: the parts, what each
is responsible for, how data moves; for existing code, exactly where the new
work attaches, which existing pattern it follows, what stays untouched.
Research: the question, each hypothesis, the method, the baseline, the metric,
the data, and what result would count against each hypothesis. With tracks in
`INTENT.md`: what the tracks share and where they part.>

## Coverage
| Case | Items | Verified by |
|---|---|---|
| C1 | S1, S3 | <test / experiment result / demo scenario / source> |

## Regression
<The command(s) run after every item to show that what worked still works.
"None" only for a project with no code.>

## Demo scenarios
<For anything a person uses: what the user does, and what they should then
see. One scenario per way of using it that the cases imply. "None" when the
result is not something a person operates.>

## Checklist

- [ ] S1 <imperative title>
  - cases: C1, C2
  - do: <what to do, in which files, following which existing pattern>
  - check: `<command that fails before this is done and passes after>`
- [ ] S2 <...>
  - cases: C3
  - do: <...>
  - check: `<...>`
- [ ] V1 Run everything from a clean state
  - check: `<the regression commands and the full test suite>`
- [ ] V2 Independent review and real use (reviewer)
  - cases: <the cases a user would meet>
  - check: `.harness/evidence/V2-review/notes.md` ends with `VERDICT: pass`
- [ ] V3 Every case verified, with evidence
  - check: every row of `.harness/VERIFICATION.md` has evidence and a result
- [ ] V4 Result checked against the request (intent-checker)
  - check: `.harness/intent/result-check.md` ends with `VERDICT: pass`

## Changes
<One line per change to the checklist after it was first written:
- YYYY-MM-DD added|changed|removed|reopened|closed <ID>: <reason>>
```

### The checklist format is a contract

People and tools follow the work from this section, so keep it exact, and
keep it short: this file is read again by you after every compaction and by
every reviewer, so a `done:` or a "Changes" entry is one line, and the story
of an item lives in its evidence folder, with a line in `INDEX.md` saying
where.

- An item is one line at the start of a line, with nothing else on it:
  - `- [ ] <ID> <title>` - open;
  - `- [x] <ID> <title>` - its check ran and passed;
  - `- [-] <ID> <title>` - closed without passing (see below).
- `<ID>` is a letter and a number: `S` for work items, `V` for verification
  items. An id is never reused. An item added later takes the next free
  number, or a suffix when it belongs between two (`S2a`).
- Details are indented bullets under the item, as `key: value`. Keys: `cases`,
  `do`, `check`, `track` (when the project has tracks and the item belongs to
  one), and later `done`, `reopened`, `closed`, `note`.
- The order of the list is the order of the work: the first open item is the
  one being worked on (with tracks, the first open item of each track). An
  item added later goes where it has to be done, not at the end by habit.

**An item that cannot pass is closed, not ticked and not deleted.** A tick
says the check passed, so it is never given to something that did not. But a
run also has to end when one thing is out of reach: an application that
cannot be started here because it needs a credential nobody can supply, an
experiment that needs hardware this machine lacks, a review that still fails
after the rounds `verify.md` allows. After you have really tried and changed
the plan around the obstacle (`build.md`, "When an item will not pass"),
change the item to `- [-]` and add

```
  - closed: <YYYY-MM-DD> <what was tried, why it cannot pass here, what is missing>
```

with an entry in `.harness/ISSUES.md` (status `open`). The report lists every
closed item under "Still open". This is for what cannot be done, never for a
check that fails because the work is wrong.

### Rules for items

- **Small**: one concern, finished in one sitting, with a check you can run.
  Many small items beat a few large ones.
- **Every item leaves the project working.** The regression commands must pass
  before the first item: for existing code, on the untouched code (if some
  existing tests already fail, name them, leave them out, and say why). A new
  software project starts as a bare uv project, so the first item lays out the
  code in whatever shape fits the request, adds the development tools the
  checks need (`uv add --dev ...`), and includes a first real test (pytest
  exits non-zero when it collects nothing).
- **Existing code with no test on the paths you will touch**: then nothing
  would notice a conflict, and "it still works" would rest on reading alone.
  The first item creates the missing net on the untouched code: a test that
  pins down the current behaviour of those paths, or a run of the pipeline on
  a small input whose output is saved and compared after every item. That
  becomes a regression command. Tests that cannot run on this machine (a GPU,
  private data) are named in `baseline.md` and reported as not verified.
- **A check proves the item**: it fails before the work is done and passes
  after. Usually the item's own tests. Deterministic, no prompts, no server
  left running. For something a person uses, using it once for real (one
  scenario, a web UI in the real browser) may be part of the check; the full
  set of demo scenarios is run by the reviewer at the review item, so do not
  add a work item that only repeats them.
- **Verification items close the list.** Always the four above, adapted to the
  type: the review in V2 covers code, real use (a web UI in a real browser),
  and for research the tracing of every claim to a result or an opened source.
  In a long plan, or where a mistake would be expensive to discover late, put
  an extra review item (`V..`) after the risky group of items as well.
- **Sized to this machine**: its cores, memory, disk and GPU as you measured
  them for this project.

### Research and experiments

- **The deliverable of a research project is a document** in the project
  folder, named for its subject (`<subject>.md`): the question; the answer in
  a paragraph; a table of claims, each with the result file or the opened
  source behind it; method; results, negative ones as plainly as positive
  ones; what was not verified; references with the date each was opened. The
  report of the run (`REPORT.md`) is about the run and points to it. Plan the
  document as items by section. The check of a document item is that every
  claim in its section has its row in the claims table with evidence that
  exists; whether the content holds is judged at V2.
- A project with no code has no regression command and no demo scenarios, and
  needs no code layout and no test framework; do not add them for form's
  sake. V1 then means: open every cited URL once more and run every
  experiment's tiny configuration again.
- **Every hypothesis the research is about gets its own experiment items**,
  all run and all reported (see `discover.md`, step 3: they are not open
  choices to be settled by a quick test).
- **An experiment item's check inspects result files**: present, complete,
  every configuration and seed there, the reported figure recomputed from the
  raw results. It does not run the experiment again. How a long experiment is
  run is in `build.md`.
- **Before the first experiment that takes more than about an hour**, put a
  review item: a `reviewer` checks the design (what is compared, on what, how
  a win is decided) and the output of the tiny run. A flaw found there costs
  minutes; found after the run it costs the run.

### Tracks (only when `INTENT.md` has them)

Two finished alternatives, of which the user keeps one. The list has four
parts:

1. **Shared items**, with no `track` key, done on the project's branch
   (`main` in a new project, `harness/<name>` in the user's own
   repository). Everything both alternatives need belongs here.
2. **Each track's work items**, marked `track: T1`, `track: T2`. They are
   worked in parallel, each on its own branch `<project's branch>-<id>` (for
   example `main-T1`) in its own worktree `tracks/<id>/` inside the project
   folder, so the tracks never touch each other.
3. **Each track's verification items**, also marked with the track: its run
   from a clean state, its review and real use, its cases, its check against
   the request. Every track is carried to a verified result; none is a sketch.
4. **One closing item without a track**: compare the tracks in
   `.harness/TRACKS.md`, put the recommended one on the project's branch and
   remove the worktrees (`verify.md` has the commands). Its check:
   `.harness/TRACKS.md` exists, `git merge-base --is-ancestor <project's branch>-T1 HEAD`
   succeeds in the project folder, `tracks/` is gone, and the regression
   commands pass there.

Tracks are whole alternatives of the result. If more than one choice ended as
a trade-off, form at most three tracks from the combinations most worth
having, and record under "Open choices" in `INTENT.md` which combinations
were not built and why.

## 2. Check the plan against the request

Start an `intent-checker`, job "check the plan", with the request verbatim and
the project folder; it writes `.harness/intent/plan-check.md`. It reads the
request before the plan and reports what is missing, what was added that
nobody asked for, what is read differently, which cases have no check that
could fail, and whether each choice settled by experiment is supported by its
recorded results.

On `VERDICT: fail`, fix the plan (and `INTENT.md` first, with an entry under
its "Changes", if the finding shows the understanding is wrong), then have a
fresh `intent-checker` check it again. A finding that asks for something
`INTENT.md` lists under "Not asked" is not a reason to grow the plan: answer
it in a line under "Changes" in `PLAN.md` and go on.

## 3. Existing code: record the starting point

Before anything is changed, run the regression commands on the untouched code
and write `.harness/baseline.md`: each command, its exit code, and the summary
line of its output. They must pass. Without a passing baseline nobody can tell
later whether the new work broke something.

## 4. Before starting

If the plan settles on a technology the tooling review did not know about,
follow `tooling.md` again. Put the regression commands and the run and test
commands into the project's context file, and commit it if it is tracked.

Set `phase: build` and `next: <first item>` in `STATUS.md`, read `build.md`
and continue.
