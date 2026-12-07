# Phase: report

Goal: tell the user what they got, how it was shown to work, and what actually
went wrong on the way; then leave the machine as it was found.

No item on the checklist in `.harness/PLAN.md` is open when this phase starts:
each is ticked, or closed without passing (`- [-]`). If one is still open, go
back to it first.

## 1. Write the report

`.harness/REPORT.md`, in the language of the request, for someone who was not
watching:

- **Outcome**: what was built or found, and whether it is what was asked.
  Lead with this. If anything asked for was not achieved, say so here, not
  further down.
- **Decided without you**: every point where the request could be read more
  than one way or something had to be chosen, with what was chosen and why.
  For a choice settled by experiment: what was tried, the evidence, and what
  lost. A checker's finding that was overruled as outside the request belongs
  here too. This comes second because it is what the user most needs to
  check.
- **Two finished alternatives** (only with tracks): the comparison from
  `.harness/TRACKS.md` in brief, which one is on the project's branch and
  why, and how to look at the other and keep only one. Give the commands
  exactly, with the real branch names in place of `<branch>` (`main`, or
  `harness/<name>` in the user's own repository), run from the project
  folder:

  ```bash
  # look at the other one, then come back
  git switch -q <branch>-T2
  git switch -q <branch>

  # keep the recommended one (it is already on <branch>): drop the other
  git branch -D <branch>-T1 <branch>-T2

  # or keep the other one instead
  git reset -q --hard <branch>-T2
  git branch -D <branch>-T1 <branch>-T2
  ```

  Add the line that rebuilds the environment after a switch if the tracks
  differ in their dependencies (`uv sync`). Do not run the keep-one commands
  yourself: which one stays is the user's to decide.
- **Against the request**: go through the request and the cases in
  `INTENT.md`. For each: what it is and not its number alone
  (`C3 (a to-do with no due date)`), met or not, and the evidence by path
  (a log, a screenshot, a result file). Include how each ambiguous point was read. A
  case without evidence is not met. For a demo, name the browser that ran it;
  if the request named one (`ego-browser`) and another had to be used because
  it is not available on this machine, say so here and under "Still open".
- **Findings** (research, hybrid): each with the result file or opened source
  behind it, and the path of the research document. Negative results as
  plainly as positive ones.
- **How to run it**: paths, and commands that work when pasted. Run each one
  once more before writing it down. For work on the user's own repository,
  also how to take it. The work is on the branch `harness/<name>`, and the
  folder is left on that branch so that the result can be run as it is; the
  branch they were on has not been changed. Give the commands with the real
  names in them:

  ```bash
  git switch <the branch they were on>     # back to where they were
  git merge harness/<name>                 # take the work
  git branch -D harness/<name>             # or: drop it instead
  ```

  That is enough when the work changed no file that still holds a change of
  theirs. When it did (a file is in one of your commits and in `git status`
  as well), git refuses the switch and the merge rather than overwrite their
  change, so what they had left uncommitted is set aside for the moment and
  put back on top:

  ```bash
  git stash -u                             # what they had not committed, set aside
  git switch <the branch they were on>
  git merge harness/<name>                 # take the work (to drop it: leave this out, delete the branch)
  git stash pop                            # and back, on top of it
  ```

  These commands are the user's to run and cannot be tried in their folder.
  Try them where it costs nothing, in a throwaway copy of the folder with
  their uncommitted changes in it,

  ```bash
  tmp=$(mktemp -d) && cp -a . "$tmp/take" && cd "$tmp/take"
  ```

  see that what they had left uncommitted is all there afterwards, remove
  the copy, and write down the commands that worked. (A report said their
  changes would "go with them" through a plain switch; git refused it, and
  the merge too.) Say that what they had left uncommitted was not touched,
  and which commands carry it along. For a clone of a
  repository the request named, the command that brings the branch into
  their repository without touching anything else there is

  ```bash
  git -C <their repository> fetch <project folder> harness/<name>:harness/<name>
  ```

  after which they merge it as they see fit.
- **Problems that actually occurred**: the entries of `.harness/ISSUES.md`,
  all of them and nothing else - symptom, cause, fix, status. If the file has
  no entries, say that no problems occurred. No might-have-beens.
- **Still open**: only what was really observed - every checklist item that
  was closed without passing (`- [-]`) with its `closed` line, a case not met
  or not verified, an open issue. If nothing, say so. No generic caveats.
- **Yours to do**: what the run prepared but left to the user because it
  leaves this machine or cannot be taken back (pushing, publishing), what
  only they can supply (a credential, data, a device) with exactly what would
  then be possible, and tooling the review found useful but did not install
  because its source was not a trusted one. If nothing, say so.
- **Where the rest is**: one line: the cases are in `.harness/INTENT.md`,
  how each was verified and its evidence in `.harness/VERIFICATION.md`, the
  checklist in `.harness/PLAN.md`, and anything else is found with
  `grep -i <word> .harness/INDEX.md`.
- **For the harness** (only if there is something): what this run shows the
  harness itself should do differently in a future, different project, in
  two lines or less with the place it showed. Most runs have nothing here.
  You do not change the harness: its owner reads this and decides.

Everything in the report must be true of the final state and traceable to the
evidence.

## 2. Confirm nothing is left installed or running

Tooling is removed right after the work that needed it (`tooling.md`), so
there should be no `[installed]` line left in `.harness/TOOLING.md`. Check,
and for any that remains: run its removal command, confirm it is gone
(`claude plugin list --json`, `claude mcp list`), and change the line to
`[removed]` with the date and the command that confirmed it. Things that were
on the machine before the project started stay.

The Stop hook holds the session until no `[installed]` line is left.

Nothing the run started may still be running either: a server for a demo, a
browser, an experiment, something an agent started and did not stop. Go
through the process ids you kept, and list what still runs from inside the
project folder:

```bash
for p in /proc/[0-9]*; do
  case "$(readlink "$p/cwd" 2>/dev/null)" in
    "$PWD"|"$PWD"/*) ps -o pid=,lstart=,args= -p "${p#/proc/}" ;;
  esac
done
```

Apart from the shell that runs this, stop each one that is the run's, by its
id (never by name or port: the machine is shared).

Remove the throwaway copies and scratch files you put in a temporary
directory, by the paths you wrote them to (a finished run left a result
check's scripts and screenshots behind in the shared temporary folder).
What the report or a record names as evidence is in `.harness/`, not there.

## 3. Keep what was learned

- **The project's context file**: rewrite it for whoever opens this folder
  next, with or without the harness: what the project is, how to run and test
  it, how it is laid out, its conventions, what must not change. Keep the
  request and the import of `INTENT.md`. With tracks, each branch has its own
  copy and they differ in how the thing is run: do this on each track's
  branch (`git switch -q <branch>-T2`, edit, commit, `git switch -q <branch>`).
- **Nothing outside the project folder.** What was learned about this
  machine, a tool or a trap stays in the context file above, where more work
  on this project will find it. The harness's own files are not written to:
  a list of machine facts and lessons that runs kept adding to carried one
  run's conclusions into the next, and its versions went stale. What the
  harness should learn from this run is the report's "For the harness".

## 4. Close

For a new project, put the report into the repository as a deliverable and
commit the final state:

```bash
cp .harness/REPORT.md REPORT.md && git add -A && git commit -q -m "chore: report"
```

With tracks, the same on every other track's branch, so that whichever the
user keeps has it (`git switch -q <branch>-T2`, the line above,
`git switch -q <branch>`).

In the user's own repository, add nothing: the report stays in
`.harness/`, and the final message says where it is. Leave the folder on
`harness/<name>`: going back to their branch, merging and deleting branches
are theirs to do.

Set `status: done` in `STATUS.md`. (A hook holds the session if the checklist
still has an open item or tooling is still installed.)

Then tell the user, in their language, in a message that stands on its own:

1. The outcome in a sentence or two, and whether it matches what they asked.
2. Where it is and how to run or read it: the project folder, the command, the
   report.
3. How the request was read where it was ambiguous, what was settled by
   experiment, and, if there are two finished alternatives, which is on the
   project's branch and how to keep only one.
4. What was verified and how.
5. The problems that actually occurred and how each was resolved. If none were
   recorded, say that none occurred.
6. Anything still open, and anything that is theirs to do, plainly.

Keep it short; the report has the detail.
