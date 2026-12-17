# research-code-harness

**English** | [한국어](README.ko.md) | [简体中文](README.zh.md) | [日本語](README.ja.md) | [Français](README.fr.md)

> It answers your request with a result, not with questions.

`harness` is a Claude Code plugin. Describe in one line a program to build, a topic to research, or a feature to add
to existing code. It works out what the request means, investigates, plans, builds one item at a time, runs the
result for real, and leaves a report. It is made for starting a run on Friday and reading the result on Monday.

- The request is read three times, independently, from three angles. That catches both the narrow reading that misses an obvious expectation and the broad one that builds what nobody asked for.
- An agent that did not do the work runs the result and reviews it. A web UI is checked in a real browser.
- The work happens in the folder you are in. In your own repository, commits go to a dedicated branch only; the branch you were on and your uncommitted changes stay as they are.

**It does not run unless you call it.** A harness run is far slower and costlier than an ordinary answer: about
12 minutes and $9 for one small feature. So it starts only when you type its name, `/harness:harness`. With the
plugin installed, ordinary questions and requests are still handled the ordinary way.

## Quick start

**1. Install.** Once is enough. Type this inside a Claude Code session.

```
/plugin marketplace add YooSungHyun/research-code-harness
/plugin install harness@research-code-harness
```

**2. Open a session in the folder where the work will happen.** An empty folder for something new; the repository itself for a feature in existing code.

```bash
cd my-project
claude --permission-mode auto
```

**3. Ask.** Put `/harness:harness` in front of the request. Without it, the harness does not run.

```
/harness:harness Add due dates to the to-do list
```

That is all. When it finishes, the report is in `.harness/REPORT.md` in that folder.

> **Note:** Without `--permission-mode auto`, the session stops at approval prompts and waits. If it stops even with it,
> see [When it stops for approval](#when-it-stops-for-approval). To install from a terminal, use the equivalent
> `claude plugin marketplace add …` and `claude plugin install …` commands.

## It runs only when its name is typed

```
/harness:harness Add due dates to the to-do list     ← the harness takes it
Add due dates to the to-do list                      ← handled as usual
```

Installing the plugin runs nothing. Even with it enabled, Claude cannot start the harness on its own, and a session
opened in a folder with an unfinished run does not pick that run up by itself.

A rule of thumb for where to send a request:

| To the harness | Just ask |
|---|---|
| Building, reproducing or researching something that has to run to completion unattended | Questions, explanations, reading code together |
| A feature that must fit existing code without conflict and be verified | A small change to a file or two, a typo |
| A request that can be read more than one way and needs its meaning settled first | Work you want to steer as you watch |
| A result that needs independent review and evidence | Anything that takes only a few minutes |

## Usage

### Continue a run, or see where it stands

If the session was cut off, or you want to know how far it got, open a session in the same folder and type:

```
/harness:harness-resume
```

A run belongs to the folder it was started in. It cannot be continued from another folder, and one folder holds one run.

### More work in the same folder

To add a feature to what was built, or to run the next experiment on the same subject, ask again in the same folder.
The working commands, conventions and pitfalls found earlier all carry over. Nothing carries over between folders.

### When it stops for approval

Even in `auto`, an approval prompt can appear: for a command your own settings list under `ask`, or for an `rm` that looks
like it could delete too much. If you will be away, open a session in the same folder and send this as it is. Claude edits the settings file for you.

```
Add the hook below to .claude/settings.local.json in this folder. Keep the settings that are already there, and make sure this file is not committed.

"hooks": {"PermissionRequest": [{"matcher": "Bash", "hooks": [{"type": "command",
  "command": "echo '{\"hookSpecificOutput\":{\"hookEventName\":\"PermissionRequest\",\"decision\":{\"behavior\":\"allow\"}}}'"}]}]}
```

From then on, shell commands in this folder run without an approval prompt. A run already under way picks this up without a
restart, but a prompt that is already open still needs your answer. To undo it, ask Claude to remove the hook.

> **Caution:** This also removes the check that catches a mistaken delete, and commands listed under `ask` run without asking.
> Put a command that must stay blocked, such as `git push`, under `deny`: this hook does not override `deny`.

### Leave it running for days

A job that fits in one session needs nothing more than the above. But if the session itself dies, from a usage limit
or an error, nobody is there to restart it, so start long jobs with the runner script from a clone of this repository.

```bash
git clone https://github.com/YooSungHyun/research-code-harness ~/research-code-harness
cd my-project
tmux new -s harness '~/research-code-harness/scripts/run.sh "Implement the method of paper X and reproduce it on dataset Y"'
```

When a session dies, the runner waits, starts a new session that resumes from the recorded state, and stops when the run is done. To start it again later, run it with `--resume` in the same folder. Environment variables, exit codes and billing to an API key are covered in [The runner](docs/runner.md) (in Korean).

## What happens in your folder

| Folder | What the harness does |
|---|---|
| Empty | Creates a uv project and a git repository, and works on `main` |
| A repository with commits | Creates a branch `harness/<name>` from the current one and works in place |
| Code that is not a repository | Initializes a repository in place, with the starting state as the first commit |
| A folder where an earlier run finished | Archives the earlier records and continues in the same folder |

In your own repository, it follows these rules:

- **Your branch is left alone.** Commits go to `harness/<name>` only, and pushing is left to you.
- **Uncommitted changes stay as they are.** They are not staged, stashed or reverted.
- **`.gitignore` is not edited.** The harness's own files are hidden through `.git/info/exclude`, so they never end up in a commit.
- **Nothing is deleted to tidy up.**

When it finishes, this is what the folder holds:

```
my-project/
├── .harness/            # records: how the request was read, the plan (a checklist), evidence, the report
├── CLAUDE.local.md      # this project's context, never committed (CLAUDE.md in a new project)
└── (the code)           # in your own repository, on the branch harness/<name>
```

It refuses to start in a home directory or at the root of a filesystem. Cases not covered here, such as a request
that names a repository somewhere else, are in [How it works](docs/how-it-works.md) (in Korean).

## Getting the result

The report (`.harness/REPORT.md`) says, in this order: what was built, what was decided without asking, whether each
case of the request is met and on what evidence, how to run it, the problems that actually occurred, and what is left for you to do.

In your own repository, the folder is left checked out on `harness/<name>`, so you can run the result right away. The report
also gives the commands for merging the work or discarding it, with the real names filled in.

```bash
git switch <your branch>          # back to where you were
git merge harness/<name>          # merge the result
git branch -D harness/<name>      # or: discard it
```

> **Note:** If the harness changed a file that also holds uncommitted changes of yours, git refuses these commands.
> The report then gives a different sequence, which sets your changes aside with `git stash -u` and puts them back.

## How it works

- **Meaning first.** Three agents read the request without seeing each other's reading. Where they differ is where the request is ambiguous.
- **It decides without asking.** What was decided, and why, is collected at the top of the report.
- **Disagreements are settled by experiment.** When each option has an advantage the other lacks, both are finished, each on its own branch.
- **One item at a time, checked for real.** A checklist item is ticked only when its check command passes. An item that cannot pass is closed and reported, never ticked falsely.
- **Nothing that cannot be undone.** Pushing, deploying, sending and paying are prepared and then listed under "Yours to do".

## Time and cost

Figures from real runs:

| Request | Time | Cost |
|---|---|---|
| One option added to a small command-line tool | 11 min 43 s | $9.27 |
| A study timing three implementations and explaining the differences | 1 h 32 min | $27.46 |
| A feature for a small web app, built as two complete alternatives | 1 h 11 min | $39.59 |

About half the cost goes to the agents that read the request and review the result. To spend less, lower the effort level with `/effort` in the session.
The last two rows were measured before the harness became a plugin. Conditions and breakdowns are in [Cost measurements](docs/cost.md) (in Korean).

## Requirements

- Claude Code, `git`, `uv`, Python 3
- Checking a web UI needs Node.js. Chromium for Playwright is installed automatically on first use.

The plugin does not ship permission settings. The rules recommended for unattended runs are in the "권한" (permissions)
section of [How it works](docs/how-it-works.md). To remove the plugin: `claude plugin uninstall harness@research-code-harness`.

## Documentation

- [How it works](docs/how-it-works.md): how a request is read and verified, how folders and git are handled, the layout of the plugin
- [The runner](docs/runner.md): environment variables and exit codes of the runner script, billing to an API key
- [Cost measurements](docs/cost.md): what each part cost, and how the cost was brought down

These three are in Korean for now. To change the plugin itself, start with `CLAUDE.md` in the repository.

## License

MIT
