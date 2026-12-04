# Phase: build

Goal: work through the checklist in `.harness/PLAN.md` one item at a time,
each item run and checked for real before it is ticked, and the list kept true
to what you learn on the way.

## The loop

Always take the first open item, whatever its letter. An `S` item is worked
as described here. A `V` item that comes up before the end (a review placed
after a risky group, a plan check added later) is worked as `verify.md`
describes, and then the loop goes on.

### 1. Take the first open item

Set `next:` in `STATUS.md` to it. One item at a time, in order: do not start
another before this one is ticked and committed.

### 2. Do it

- **Read before changing.** The files you will touch, their callers, their
  tests, the conventions in use. For existing code, your notes in
  `.harness/analysis/codebase.md` say where to attach and what must not
  change. Before using a library call you are not certain of, look up the
  documentation of the installed version (`uv pip show <name>`).
- **Make the smallest change that satisfies the item**, in the style of the
  code around it. Do not refactor, rename or improve things the item does not
  ask for. A new project takes dependencies with `uv add`. In the user's
  own repository a dependency is added only when an item calls for one,
  and in the form that repository uses to declare them.
- **Write tests that would notice if it were wrong**: they call the real code
  and assert on real behaviour, for the cases this item serves, including
  their edges.

An **experiment** item needs more care, because a wrong number looks exactly
like a right one.

- Fix the design before running anything: hypothesis, metric, baseline, data
  and split, how many seeds, and what difference counts as a win given the
  spread between seeds. Decided afterwards, the rule only justifies whatever
  came out.
- Write it as a script run with `uv run`, configuration in one place, every
  seed set. Scripts and small results (tables, figures, logs) are committed,
  under `experiments/` and `results/`. Data and checkpoints go under an
  ignored `data/`, and caches are pointed inside the project
  (`HF_HOME=data/cache`, for example), so nothing lands outside the folder
  and nothing large lands in git. Each result file carries what produced it:
  the commit, the configuration, package versions, hardware. Name the
  settings you record; never dump the process environment into a result,
  because it can hold a credential and results are committed.
- Time a tiny configuration first and size the real run to this machine.
- A verdict belongs to the run that produced it. Before you write an outcome
  down, look up every run that holds the same comparison and state them
  together: a 5% gap was once "not distinguishable" in one run and "faster"
  in another, and the document reported only the first.
- **A run that takes more than a few minutes** cannot be a foreground
  command, and must survive the session ending. Make the script write one
  result file per unit of work (configuration and seed) as each finishes, and
  skip units whose file already exists; then running the same command again
  continues instead of starting over. Start it with the Bash tool's
  `run_in_background`, logging to a file, and write the command and the log
  path under the header of `STATUS.md`. The session is woken when it ends.
  The item's `check` inspects the result files; it does not run the
  experiment again.
- Sanity-check before believing: does the baseline give the number it should,
  does a result that looks too good survive a shuffled-label control? No
  tuning on test data, no picking the best run; several seeds are all
  reported. A result against the hypothesis is reported as exactly that.

A **research document** item follows the rules of evidence from discovery:
cite only sources you opened, state what they say in their own terms, and
open each cited URL once more before finishing.

### 3. Run the check, for real

Run the item's `check` and then the regression commands, exactly as written in
the plan, and read the output. When something fails, read all of it and find
the cause before changing anything. If a regression command fails, your change
broke something that worked: fix the change. Never weaken a check to get
through it; if a check is itself wrong, change it in the plan and note that
under "Changes".

Record what really went wrong, once understood, in `.harness/ISSUES.md` (the
format is in the rules, `RULES.md`, rule 6): a run that failed for a real reason, an
assumption that was false, an environment problem. Not a typo you fixed in
passing.

### 4. Look over the change

`git status` and `git diff`: debug output, commented-out code, hard-coded
paths, secrets, files that should not be there. If you change anything, run
the checks again.

### 5. Tick it, and commit

In `PLAN.md`, change the item's `- [ ]` to `- [x]` and add a line under it:

```
  - done: <YYYY-MM-DD> <one-line result of the check>
```

Then commit the work. In a new project:

```bash
git add -A && git commit -q -m "[<ID>] <title>"
```

In the user's own repository (worked in place, or a clone of one the
request named), stage the files of the item by name (`git add <paths>`),
never `git add -A` and never `git commit -a`: what they had not committed
when the run started is still in this tree and is not yours to commit, and
running their code leaves by-products (a lock file, build folders, caches)
that are not part of the work and would end up in the branch they take
back. A file that holds a change of theirs as well as yours is committed
with your part alone (`understand.md`, step 3). Write the message in the repository's
own style and put nothing of the harness in it, no item id either: these
commits become the user's history, and `[S3]` points at a plan they do not
have. If one of its commit hooks rejects the commit, fix what it reports;
never bypass a hook.

(`PLAN.md` itself is not in git: the tick is the record, the commit is the
work. An item that changed no tracked file has nothing to commit.)

If the item left something that will be looked for again (an evidence folder,
a script, a result file, a decision), give it its line in `INDEX.md` now.

Tick the moment the check has passed: not earlier, not at the end of the
session, never several at once. The file is how anyone watching follows the
work.

### 6. Look at what is left

Before the next item, read the remaining list with what you now know:

- Something turned out to be needed that no item covers: add an item.
- An open item is wrong, too big, or in the wrong place: change it, split it,
  move it.
- An open item is no longer needed: remove it.

Write each change under "Changes" in `PLAN.md` with its reason. Changes to how
the work is cut up need nobody's approval. A change to what the user will get
(a case added or dropped, a reading changed) is different: update `INTENT.md`
first, with an entry under its "Changes", and add a `V` item, placed first
among the open items, for a fresh `intent-checker` to check the plan again.

If you learned something that must not be lost (a command, a convention, a
trap), add a line to the Notes in the project's context file.

## More than one track

When the shared items are ticked and committed, and the list goes on with
items marked `track:`, the tracks are worked side by side. `<branch>` below
is the project's branch: `main` in a new project, `harness/<name>` in the
user's own repository.

```bash
git status --porcelain            # must print nothing of yours: commit the shared work first
git worktree add -q tracks/T1 -b <branch>-T1
git worktree add -q tracks/T2 -b <branch>-T2
```

(`tracks/` is ignored: it was put into `.gitignore`, or into the
repository's exclude file, when the run started. In the user's own
repository, what they had not committed when the run started still shows in
that status and stays where it is: it is theirs, and it is in no track's
worktree.) Write `tracks parted at <commit>` under the header of `STATUS.md`.

If `tracks/` already exists, the tracks have parted before and this is a
session picking the work up: do not add the worktrees again. Look at
`git status` in each one (uncommitted changes belong to that track's first
open item; keep them only if its check passes), and start a `track-worker`
for every other track that still has open work items.

From here until the tracks are compared, **leave the project folder's own
tree alone**: edit nothing there, run nothing there, commit nothing on
`<branch>`. The recommended track is later put on `<branch>` by a
fast-forward, which needs `<branch>` to be where the tracks started and its
tree to be unchanged; and a command run there would also pick up the
worktrees under `tracks/`. The records in `.harness/` are not part of that
tree and are kept current as always.

- You work the recommended track yourself, in `tracks/T1/`, with the loop
  above.
- When the tracks differ by little (the same base, some dozens of lines of
  their own each), work the other tracks yourself too, one after the other,
  each in its own worktree: a `track-worker` is a whole new conversation
  that has to learn the project first, and what it buys is only time. Say
  in the report that one session built them. The independent review of
  each track stays.
- Otherwise start one `track-worker` for each other track, all in a single
  message, with the request verbatim, the harness root, the project folder,
  the track id, its worktree, its branch and the ids of its work items. They
  run while you work.
- Each track has its own copy of every tracked file, the project's context
  file included: a track's commands and notes go into the copy in its
  worktree and are committed there with its items. What everyone needs to
  know meanwhile goes under the header of `STATUS.md`.
- The project's records are in `.harness/` of the project folder, outside
  git, and there is one copy of them: a worktree has none. Everyone ticks their own
  items in that one `PLAN.md`, re-reading it just before each edit and
  changing only their own lines.
- An item of one track never changes files of another. If a shared item
  turns out to need a fix after the tracks have parted, make the fix in one
  worktree as its own commit, apply that commit to every other track with
  `git cherry-pick`, and untick the verification items of each track it
  affects.

When a `track-worker` returns, check its items the way you check your own: run
their checks in its worktree before accepting its ticks. If it stopped at an
item it could not do, that track's plan is yours to change (as under "When an
item will not pass"); then start a fresh `track-worker` for the items that
remain. The verification items of every track are yours: they need agents,
which a worker cannot start.

## When an item has to be done again

When a later item, a review or a verification shows that a ticked item is
wrong:

1. Change its `- [x]` back to `- [ ]` and add under it
   `  - reopened: <YYYY-MM-DD> <what was found, and by what>`.
   Keep its earlier `done` line; the history stays readable.
2. Untick every verification item whose result no longer describes the code
   as it will be after the fix.
3. Note it under "Changes", and record the defect in `.harness/ISSUES.md`.

A reopened item is then simply the first open item again.

## When an item will not pass

- Twice with the same symptom: stop patching. Reproduce the failure in
  isolation and find the cause before changing more.
- Still failing: step back from the code to the plan. Is the item too big,
  impossible to check, or built on something that turned out false? Then
  change the plan, not the check.
- If the obstacle is something you cannot supply (a credential, access, a
  device, data that is not public): the run does not wait for it. Take the
  path that needs no one: open data, an experiment sized to this machine, a
  stand-in that is clearly labelled as one. Change the plan accordingly,
  record in `.harness/ISSUES.md` (status `open`) what could not be done and
  exactly what the user would have to provide, and go on with everything
  else.
- If no such path exists for this item, close it as the plan guide describes
  (`- [-]` with a `closed:` line): the run ends with it reported as not
  achieved, which is better than a run that never ends and far better than a
  tick that is not true.
- If two things the request asks for exclude each other: that is an open
  choice. Settle it by experiment as in `discover.md`, step 3, and change the
  plan to match.

When every `S` item is ticked or closed: set `phase: verify` and `next:` in
`STATUS.md`, read `verify.md` and continue.
