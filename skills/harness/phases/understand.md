# Phase: understand

Goal: the project folder made ready, and a settled, written understanding of
what the user is asking for, reached by more than one reading of their words.

Paths are relative to the project folder: the folder this session was started
in.

## 1. This machine

Nothing about the machine is kept from one project to the next: what was
true for another request, or last month, is not known to be true now, and a
list of earlier findings steers a new request towards earlier answers. Ask
the machine what this request depends on (a GPU, a display, a tool, a
version), now and again whenever the work comes to depend on something
else. What matters goes into the Notes of the project's context file once
that exists (step 4), which is where everyone working on this project, now
or in a later round, will find it:

```bash
uname -srm; nproc; free -g | sed -n 2p; df -h . | tail -1
nvidia-smi --query-gpu=name,memory.total --format=csv,noheader 2>/dev/null || echo "no GPU"
uv --version; uv python list --only-installed; git --version; node --version 2>/dev/null
command -v ego-browser || echo "ego-browser: not installed"
echo "display: ${DISPLAY:-none}"
```

## 2. Starting point and type

The run works in the folder it was started in, on what is there. Look at it
(`ls -A`, `git rev-parse --is-inside-work-tree`, `git log --oneline -3`,
`cat .harness/STATUS.md`) and decide which this is:

- **New**: the folder is empty, or holds nothing to build on.
- **This same request, begun earlier and not finished**: `.harness/` holds
  this request and its status is not `done`. Do not start over and do not
  archive anything: continue it as the `harness-resume` skill describes
  (that skill runs only when typed, so read it:
  `skills/harness-resume/SKILL.md` under the harness root).
- **More work on an earlier project**: `.harness/` is there from an earlier
  run, and that run is `done`. Same folder. Move its earlier records
  (`.harness/*` except `history/`) into `.harness/history/<n>/`, `<n>` being
  the next free number, and start fresh records. Its code counts as existing
  code. Keep its context file: put the new request above the old one and
  update the rest as the work goes. If it still has track branches the user
  never chose between, the work continues from the branch the folder is on;
  leave the other branches as they are and say so in the report.
- **Another request, while an earlier run here was never finished**: one
  folder holds one run. If its records changed in the last few minutes,
  another session is working here right now, and two runs in one folder undo
  each other's work: say that in one message and stop, starting nothing.
  Otherwise that run was left behind. Move its records to
  `.harness/history/<n>/` as above, note under the header of the new
  `STATUS.md` that it was unfinished, count what it left in the folder (its
  commits, changes it had not committed) as existing code, and say so in the
  report.
- **The user's own repository**: the folder is, or is inside, a git
  repository that has commits. The work is done here, in place, on a branch
  of its own.
- **Code that is not a git repository**: it becomes one, here.
- **A repository the request names that is somewhere else** (a git URL, or a
  path outside this folder): nothing is written there. If this folder is
  empty, it is cloned here and the work is done on the clone. If this folder
  holds something else, the run has no place to put it: say in one message
  that the run is to be started in that repository's folder, or in an empty
  one, and stop, starting nothing.

A run is not started in a home directory or at the root of a filesystem
either. Those are not a project, and the records and a repository would land
where every other session of the user looks: say so and stop.

Then the type, which decides what has to be looked into and how the result is
verified:

- `research` - the result is knowledge: a survey, an analysis, an answer to a
  question, an experiment design.
- `code` - the result is working software.
- `hybrid` - a question answered by building and measuring, such as
  implementing a paper's method and evaluating it.

If the request does not make the type clear, decide it in step 6 with the
readings in hand.

## 3. Name the run and prepare the folder

Choose the name yourself: short, lowercase, words joined by dashes, saying
what the thing is (`todo-webapp`, `rag-eval-survey`). Do not ask the user for
it. The folder keeps the name it has; yours names the run, and its branch in
a repository of the user's. The commands below are run from the project
folder.

**New project** (Python 3.12 unless the work needs another version):

```bash
uv init --bare --no-workspace --vcs none --pin-python --name <name> --python 3.12 .
[ -d .git ] || git init -q -b main
printf '%s\n' .harness/ tracks/ .venv/ __pycache__/ .pytest_cache/ .ruff_cache/ .env >> .gitignore
```

That gives a uv project (`pyproject.toml`, and `.python-version` so that
`uv run` really uses that Python and not a newer one that happens to be
installed) and nothing else, on purpose. The layout of the code and the
development tools it needs follow from the request and are decided in the
plan; a package skeleton laid down now would be structure nobody asked for.
Add to `.gitignore` whatever the work generates.

The harness's records (`.harness/`) are deliberately not in git: they are
working state, like `.git` itself, and keeping them out means no git operation
on the code (a merge, a reset, a branch switch) can ever undo a tick or lose
the report.

**The user's own repository**:

```bash
git status --porcelain            # what they had not committed: write it down, it stays theirs
git rev-parse --abbrev-ref HEAD   # the branch they are on: write it down too
git switch -q -c harness/<name>
printf '%s\n' .harness/ tracks/ CLAUDE.local.md .venv/ >> .git/info/exclude
```

The run commits on `harness/<name>` and nowhere else. The branch they were on
is left where it is, and the report tells them how to merge the work or drop
it. The last line keeps the harness's records out of every commit without
touching their `.gitignore` (from a subfolder of the repository, or in a
linked worktree, the file is the one `git rev-parse --git-path info/exclude`
names). Four things to keep straight, and to note in the context file:

- What they had not committed stays in the working tree and stays theirs.
  The run does not stage, stash, revert or tidy it, and commits only the
  files of its own items, by name (`build.md`, step 5). If an item has to
  change a file they were in the middle of changing, commit your part of it
  alone: `git diff -- <file>` shows both, a patch that holds only your hunks
  goes into the index with `git apply --cached`, and `git diff --cached`
  must then show nothing of theirs. Their part stays in the working tree,
  uncommitted. Where the two cannot be told apart (the same lines), the
  commit carries their part too: say so in the report.
- Nothing in the folder is deleted to tidy up, not even a cache or a build
  folder: what was there before the run cannot be told, by looking, from
  what a command of yours just made (a run deleted bytecode from a
  `__pycache__` that was the user's). What running their code leaves behind
  stays where it falls, ignored.
- Files their code needs that git does not hold (data, local configuration,
  a `.env`) are here and are used as they are. They are not committed, not
  copied anywhere else and not printed.
- If the repository has a `.harness/` or `tracks/` folder of its own (other
  tools use those names), the harness's files will sit beside theirs,
  untracked and ignored: note that too, and never stage, change or delete
  what is theirs.

A repository of theirs that holds no code yet (a README, a licence) is still
theirs: branch and exclude as above, and then the `uv init` line of a new
project gives it the same start.

**A repository the request names, cloned into this folder** (a local path or
a URL; the folder is empty):

```bash
git clone -q <path or url> .
git switch -q -c harness/<name>
printf '%s\n' .harness/ tracks/ CLAUDE.local.md .venv/ >> .git/info/exclude
```

A clone, not a worktree: nothing at all is written to the repository it came
from, not a branch, not an ignore rule. The work happens on the branch
`harness/<name>` of the clone, and the report tells the user how to fetch that
branch when they want it. Two things to note in the context file: uncommitted
changes in the user's checkout are not in the clone; and files their code
needs that git does not hold (data, local configuration) may be read from
their checkout by absolute path, never written there.

Looking at their checkout is also done without writing to it, and git makes
that easy to get wrong: `git status`, `git diff` and `git describe --dirty`
look like reading but rewrite `.git/index` (a run did exactly that to a
user's repository). There, use only

```bash
git --no-optional-locks -C <their repository> status --porcelain   # uncommitted changes?
git --no-optional-locks -C <their repository> log --oneline -5
```

and `show` or `ls-files` in the same way. `--no-optional-locks` does not make
`git diff` safe. To see what an uncommitted change is, compare the two files
from outside (`git diff --no-index <file> <their repository>/<file>`);
everything else you want to know, ask the clone.

**Code that is not a git repository**:

```bash
git init -q -b main
printf '%s\n' .harness/ tracks/ CLAUDE.local.md .venv/ >> .git/info/exclude
git add -A && git commit -q -m "chore: starting point"
```

Before that first commit, add to the exclude file what is not source and
must not go into a history: data, virtual environments, build output, and
anything that holds a credential (`.env`).

**The environment of existing code** is built the way the code declares its
dependencies, in the project folder, before anything is run in step 4: `uv sync`
for a uv project; otherwise `uv venv` and then `uv pip install -e .` or
`uv pip install -r requirements.txt`; the project's own tool for another
language. An environment of theirs that is already there and works is used
as it is, not built a second time. Do not convert it to something else (`uv add` on a project that
lists its dependencies in `requirements.txt` changes how the user's project
is built, which nobody asked for). What this leaves behind that the
repository does not already track (a lock file, build folders, caches) goes
into the exclude file, so it never ends up in a commit.

**Then, in every case**, create `.harness/` with `STATUS.md` (the four header
lines from the skill, `phase: understand`), an `INDEX.md` that starts with
one line saying what it is (`# Index: where things are, one line each;
search it, do not read it through`), and the project's context file:
`CLAUDE.md` in the project folder, or `CLAUDE.local.md` if the repository is
the user's (leave any `CLAUDE.md` of theirs as it is; it is loaded too, and
its rules apply). If they already keep a `CLAUDE.local.md`, that is theirs as
well: put the harness's part at its end, under the one heading
`# Harness run: <name>`, and change nothing above it.

```markdown
# <title>

## Request
> <the user's words, verbatim>

## Working here
- Type: <research | code | hybrid; "open" until step 6 decides it>. Started
  from commit <sha> on <date>.
- Branch (the user's repository only): `harness/<name>`, from <the branch
  they were on>. Not committed when the run started: <the files, or nothing>.
- Environment: <new project: Python goes through uv from this folder,
  `uv run ...`, `uv add ...` | existing code: how its environment was built>
- Run / test / lint: <fill in when these exist; only commands that work>

## Notes
<what must not be lost: conventions, traps. How things are now, not a
history.>

## Where things are
`.harness/INDEX.md`: one line per record, piece of evidence, decision and
place in the code. Search it (`grep -i <word> .harness/INDEX.md`) before
reading files to find something.
```

For a new project, commit the scaffold (`git add -A && git commit -q -m "chore: scaffold"`)
and put that commit's hash in the file.

## 4. Existing code: read it yourself, all of what matters, first

If there is existing code, read it before interpreting the request: what a
request means inside an existing system depends on what is there, and work
added without understanding the system conflicts with it. Do this reading
yourself; you are the one who will change the code.

- The overall shape: README and docs, build and dependency files, layout, the
  entry points (commands, services, job definitions, `__main__`, scheduled
  tasks), the tests and how they run, CI configuration, recent history. The
  repository's own `CLAUDE.md` or `AGENTS.md`, if any: those are its owner's
  rules.
- The paths the request will touch, from entry point to output. Read the
  functions on those paths in full, with their callers (search for every use)
  and the tests that cover them. Do not infer what a function does from its
  name.
- How it is really run and tested: run it. Find the exact commands that pass
  on the untouched code today. If some tests already fail, note which and how.
- What a newcomer would break: shared state, ordering assumptions between
  pipeline stages, schemas and file formats other parts read, configuration
  keys, names other code imports, generated files, anything loaded
  dynamically or by name.

Write what you established to `.harness/analysis/codebase.md`. Begin it with
an inventory: every top-level package or module, a line on what it does, and
whether you read it in full, skimmed it, or did not read it. A repository
that can be read in a sitting is read whole; for a large one the inventory is
what shows, to you and to the reviewer, where a gap could be. Then, every
statement with its `file:line`: how to run and test it; the pipeline the
request touches, stage by stage; what the terms of the request correspond to in the code (and
where they could correspond to more than one thing); where new work should
attach and which existing example to follow; what must not change and who
depends on it; concrete conflict risks. Copy the "must not change" list and
the commands that pass today into the project's context file. And put the
places you will come back to into `INDEX.md` as you find them
(`server.py:63 do_POST - where a to-do is added`): those lines are what saves
you, and every agent after you, from reading the code again to find them.

## 5. Several readings of the request

Your reading of the request is one reading, and you cannot see its blind spot
from inside it. Write your own reading down first, in a few lines in
`STATUS.md`, so that it is on record before you see the others. Then start
three `intent-checker` agents in a single message, job "read the request",
each given the request verbatim, the project folder, its lens and the file to
write (and, for existing code, the path of `codebase.md`). Nothing about what
you think it means, and not each other's files.

- lens **literal** -> `.harness/intent/reading-literal.md`
- lens **purpose** -> `.harness/intent/reading-purpose.md`
- lens **misreading** -> `.harness/intent/reading-misreading.md`

While they run, do the tooling review: read `tooling.md` in this folder and
follow it.

## 6. Compare the readings and decide

Nobody is there to ask (see the skill). Read the three files side by side,
with your own reading as the fourth, and settle every open point yourself.

- Where all agree, the meaning is solid.
- Where they differ, the request is ambiguous at that point. For each such
  point decide:
  - one reading is clearly right in context -> take it, and write down why;
  - several readings can all be served by one result at little cost -> serve
    them all;
  - the readings lead to materially different results and nothing in the
    request or the code lets you choose -> an **open choice**. Write down the
    candidates and what would tell them apart; discovery settles it by
    experiment. The readers' "Open questions" sections are a good source.
    Keep this to differences in what the user would get, a handful at most.
- An open choice is about what to deliver or how to build it. The hypotheses
  a research question is *about* ("why does A beat B?") are something else:
  they are the subject, each becomes cases here and experiments in the plan,
  and all of them are run and reported.
- The type, if the request left it open: take the one that serves the most
  plausible reading, and write it into the context file.
- For existing code: if the reading you settled on touches parts that
  `codebase.md` marks as skimmed or not read, read them now and extend the
  file. The first pass was guided by your first reading, which is exactly
  what this step may have corrected.
- Merge the cases into one list. Keep a case if the user would be surprised to
  find it unhandled; drop it if they would be surprised that time was spent
  on it, and write the dropped ones down under "Not asked", so that a later
  checker who thinks of the same case can see it was set aside on purpose.
  Size words in the request ("small", "simple", "quick", "prototype",
  "thorough", "all") move this line; respect them.

## 7. Write INTENT.md

`.harness/INTENT.md`, in the language of the request:

```markdown
# Intent - <title>

## Request
> <verbatim>

## In short
<what is being asked for, in one paragraph of plain words>

## Type
<research | code | hybrid> - <why>

## Asked
- <requirement> - "<the words of the request it comes from>"

## Implied
- <expectation> - <why someone asking this would take it for granted>

## Ambiguous
- <point>: could mean A or B. Taken as A because <reason>. B: <also served |
  an open choice, below | set aside because ...>

## Open choices
<"None." unless readings or ways of building it that lead to different
results could not be told apart from the request alone. Discovery settles
each one.>
- <the choice>: candidates A / B. Settled by: <the experiment that tells them
  apart, and what "better" means here, taken from the request>. Outcome:
  <pending | A, because <evidence, with its file> | a trade-off: both carried
  as tracks T1 (recommended) and T2>

## Not asked
- <things a builder might add that are out of scope here, and cases that
  were considered and set aside, each with the reason>

## Cases
| # | Track | Situation | Correct outcome | Follows from | Verified by |
|---|---|---|---|---|---|
| C1 | all | ... | ... | <words of the request, or the implied expectation> | <test / experiment / demo / source> |

## Changes
<dated entries when a later phase changes this understanding, with the reason>
```

Every later phase works from this file together with the request. It is not
frozen: when later work shows that a reading was wrong or a case was missed,
change it and add an entry under "Changes".

Then add this section to the project's context file, so that the
understanding is loaded automatically by anyone working in the folder:

```markdown
## How the request is understood
@.harness/INTENT.md
```

## 8. Say what you understood, and move on

Write a few lines, in the user's language, on how the request was understood:
the project name and folder, the type, the main cases, the readings you chose,
and the choices left open for experiment, if any. This is for a user who
happens to be watching; do not wait for a reply.

Set `phase: discover` and `next:` in `STATUS.md`, then read `discover.md` in
this folder and continue.
