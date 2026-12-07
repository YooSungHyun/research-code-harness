# Phase: verify

Goal: show, for real, that the finished result handles every case and is what
the user asked for. This phase is the `V` items at the end of the checklist,
worked like any other items: one at a time, ticked when they pass.

Each work item passed its own check. These items ask the larger questions:
does the whole thing work when used the way a person would use it, in every
case that matters, and is it what was meant?

## The verification items

**Run everything from a clean state.** A clean state is a fresh copy of the
final commit, so that a file that was never committed or a package that was
never declared shows up as the failure it is:

```bash
tmp=$(mktemp -d) && git clone -q . "$tmp/copy" && cd "$tmp/copy"
```

Build the environment there the way the README tells a user to, then run the
regression commands and the full test suite. What the code needs and git does
not hold (data, local configuration) is linked or copied in; say what was.
Save the output under `.harness/evidence/<ID>-<a few words>/`
(`V1-clean-clone/`). For a research project with
no code: open every cited URL once more and run each experiment's tiny
configuration again.

**Independent review and real use.** Start a `reviewer` with the request
verbatim, the harness root, the project folder, the tree to review (the
project folder itself, or with tracks one track's worktree), what to review
(everything since the starting commit) and the evidence folder
`.harness/evidence/<ID>-<a few words>/` (`V2-review/`). It reads the changes, runs them, and uses the
result as a user would: a web UI is driven in a real browser (`ego-browser`
where it is installed, the bundled Playwright driver otherwise) with
screenshots, through every demo scenario of the plan; a command-line tool is
run in a terminal; research claims are traced to results and opened sources.
Give it the work, not your account of it, and say how much is enough: the
demo scenarios of the plan and the cases a user would meet, each once. When
it returns, open the screenshots its verdict rests on yourself (the end
state of each scenario, not every step) before accepting a pass.

**Every case verified.** Write `.harness/VERIFICATION.md` with one row per
case in `INTENT.md`:

| Case | Situation | Track | How it was verified | Evidence | Result |
|---|---|---|---|---|---|

The situation is the case's own from `INTENT.md`, in a few words, so that
the table can be read without that file.

Fill each row from something that was actually run or opened: a test, a
result file, the reviewer's screenshots or transcript, a source. A case that
could not be verified for real gets the result "not verified" and the reason;
never fill a row from reasoning. With tracks, each track has its own rows.

**The result against the request.** Start an `intent-checker`, job "check the
result", with the request verbatim, the project folder and the tree to check;
it writes `.harness/intent/result-check.md` (with tracks,
`result-check-<track>.md`). It reads the request first, uses the result the
way the user would, and reports what is missing, what is there that nobody
asked for, what was read differently, and which cases were not really
verified.

Tick each item when its check holds, with a `done` line naming the evidence.
The evidence is in `.harness/`, outside git, so there is nothing to commit.

## With tracks

Every track is verified in its own right, in its own worktree, through its
own verification items: the clean run, the review and real use, its cases,
and its check against the request. Reviews of different tracks do not depend
on each other, so start them together (one `reviewer` per track in a single
message, each given its track's worktree as the tree to review and its own
evidence folder); the same for the request checks.

Then the closing item. Compare the tracks in `.harness/TRACKS.md`, in the
language of the request:

- the criteria fixed in discovery, and each track's result on each, with the
  evidence behind it (a number, a log, a screenshot);
- what each track is better at, what it costs, and for whom it would be the
  right choice;
- your recommendation and the reason.

Then put the recommended track on the project's branch, which is still where
the tracks started, and take the worktrees away. Run this from the project
folder (`<branch>` is `main`, or `harness/<name>` in the user's own
repository):

```bash
git merge -q --ff-only <branch>-T1
git worktree remove --force tracks/T1
git worktree remove --force tracks/T2
rmdir tracks
```

If git refuses the fast-forward because it would overwrite a file the user
had left uncommitted, do not force it and do not touch their file: leave
`<branch>` where it is, take the worktrees away, and say in `TRACKS.md` and
in the report that the recommended result is on `<branch>-T1`.

Every track stays whole on its own branch (`<branch>-T1`, `<branch>-T2`),
finished and verified, so the user can keep either. The worktrees go because
they were only a place to work side by side: left in the project folder they
would be picked up by every test run and search there. Finish the item by
running the regression commands once more in the project folder.

## When a verification fails

A failed run, a blocking review finding or a failed request check has to be
looked at, not obeyed blindly and not waved through. Check each blocking
finding yourself, then:

**It is a real defect in what was asked.** The checklist has to say so:

1. Record it in `.harness/ISSUES.md` (status `open`).
2. In `PLAN.md`, untick the work items that have to be done again, with a
   `reopened` line each (the reviewer and the intent-checker name the items
   they think are affected; decide yourself whether they are right). If no
   existing item covers the defect, add one, with a check that would have
   caught it.
3. Untick every verification item whose result will no longer describe the
   code after the fix. Leave the failed one open.
4. Note it under "Changes", set `phase: build`, and work the open items in
   order as in `build.md`. Mark the issue `resolved` when it is.
5. The verification items then come up again in their turn. A review or a
   request check that is repeated is done by a fresh agent, and it is a
   review of the difference, not the whole job again: give it the earlier
   notes, the commit they were written against, and the instruction to
   settle three things only: is each finding fixed, did the fix damage
   anything it touches, do the checks still pass. What the change cannot
   have reached was reviewed already. (Two such "delta" reviews once cost as
   much as the full review before them, because nothing told them to stop
   there.) The clean run is repeated in full; it is a command, not a review.

**It asks for more than the request.** A finding about something `INTENT.md`
lists under "Not asked", or about a fault that was there before this work and
is outside it, is not a defect of this run, however true. Do not grow the
result to satisfy it: every fresh checker is told to look where nobody looked,
and a small request that answers each of them stops being small. Write the
finding and your reason into `INTENT.md` under "Changes" (the report shows it
under "Decided without you"), and judge the item on its remaining findings: if
nothing else is blocking, the item has passed. Tick it, and say in its `done`
line that the verdict was overruled on that finding and where the reason is,
so that nobody reading the list takes it for an unqualified pass.

**It cannot be checked here.** The reviewer could not run the result for
real (it needs a service or a device this machine does not have). First give
it something real to run: a local stand-in for the missing service, clearly
labelled, or the part of the result that does run. If there is no such way,
close the item (`- [-]`, as the plan guide describes) with what was reviewed
and what was not.

**It keeps failing.** If the same verification item has failed five times,
each followed by real fixes, do not start a sixth round. Fix what the fifth
found, then close the item (`- [-]`) with the findings that remain. Five
rounds of real fixes mean the result has been looked at hard; what is left is
reported under "Still open" for the user to judge, which serves them better
than a run that is still going round on Monday.

Something that was built and not asked for is a defect too: add an item to
remove it, unless removing it would break what was asked.

Do not edit code outside an open item; every change belongs to an item that
is then checked and ticked.

When no item on the checklist is open: set `phase: report` and `next:` in
`STATUS.md`, read `report.md` and continue.
