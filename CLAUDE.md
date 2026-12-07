# research-code-harness

This repository is the source of a Claude Code plugin, `harness`. Installed,
it takes a request (software to build, a research question, a feature for
existing code) and carries it to a verified result without supervision, in
the folder the session was started in. Requests are not run in this
repository: work here is work on the plugin itself.

## Layout

- `.claude-plugin/plugin.json` - the plugin's manifest;
  `.claude-plugin/marketplace.json` makes this repository a marketplace that
  offers it.
- `skills/harness/` - the skill that runs a request (`SKILL.md`), the rules
  of every run (`RULES.md`) and one guide per phase (`phases/`).
  `skills/harness-resume/` continues a run; `skills/harness-browser/` checks
  a web UI in a real browser.
- `agents/` - `intent-checker`, `reviewer`, `scout`, `track-worker`.
- `hooks/hooks.json` registers the two hooks; `hooks/harness_hook.py` is
  both of them.
- `scripts/` - the runner for unattended runs (`scripts/run.sh`, which starts
  `scripts/run.py`) and `scripts/cost.py`, which says what a session's money
  went on.
- `tests/` - the tests of all of the above.

## The rules of a run are not in this file

A plugin's `CLAUDE.md` is not loaded into the sessions that use the plugin.
So the working rules that hold for every run, and the lessons real runs
taught, are in `skills/harness/RULES.md`: the `harness` skill reads it first,
and every agent's prompt sends it there. A rule for runs goes into that file;
this one is only for whoever changes the plugin.

A run works in place, in the folder its session was started in: its records
are in `.harness/` there, and in the user's own repository its commits go on
a branch `harness/<name>`. Nothing of a run is ever written to this
repository or to the installed copy of the plugin.

## Changing the harness itself

- The code is small on purpose: the hook (`hooks/harness_hook.py`),
  the browser driver, the runner for unattended runs (`scripts/run.sh`,
  which starts `scripts/run.py`), and `scripts/cost.py`, which says what a
  session's money went on.
  Each has tests in `tests/`; run them all with
  `python3 -B -m unittest discover -s tests` after any change, and add a test
  for whatever you fix.
- The hook must stay standard-library Python and must never trap a session:
  any error lets the session stop. It must also stay silent in a folder that
  has no `.harness/`: the plugin may be enabled in every project of its user.
  Try a change by piping a payload to it, for example
  `echo '{"session_id":"x"}' | python3 -B hooks/harness_hook.py stop`.
- A session that is only developing the harness must not put its own id in a
  run's `STATUS.md`: the Stop hook would hold it.
- Skills and agent prompts are instructions for a capable reader: explain the
  reason behind a rule.
- A run starts only when its name is typed. A run takes minutes and dollars
  where an ordinary answer takes seconds, and the plugin may be enabled in
  every project of its user, so no ordinary request may start a run or pull
  in a part of one: the `harness` and `harness-resume` skills carry
  `disable-model-invocation: true`, and the descriptions of the four agents
  and of `harness-browser` begin by limiting them to a harness run. Before
  this, a plain feature request, a review request, a browser check and a
  research question each reached for a harness skill or agent. After a
  change to a description, ask a session what it would reach for
  (`claude -p ... --plugin-dir .`) with requests like those.
- Paths inside the plugin are written as `${CLAUDE_SKILL_DIR}` (in a skill)
  or `${CLAUDE_PLUGIN_ROOT}` (in an agent, in `hooks/hooks.json`): the plugin
  is installed somewhere else on every machine, and nothing may assume where.
- Check the plugin itself with `claude plugin validate .`, and try it where
  it will be used: `claude --plugin-dir <this repository>` in another folder.
- Check a change to the run by running a small real request through it, and
  read what it cost with `scripts/cost.py`: a change to a guide changes what
  every later run spends.
- The README is five files: `README.md` in English, which is the one GitHub
  shows to everyone, and `README.ko.md`, `README.zh.md`, `README.ja.md` and
  `README.fr.md`. The Korean one is the original. A change goes into all five
  together, and the tests hold them to one skeleton (headings, steps, code
  blocks, tables, commands, figures). The documents in `docs/` are Korean only,
  and the other four READMEs say so beside each link.
- People who installed the plugin get a change only when `version` in
  `.claude-plugin/plugin.json` changes: raise it with every change that is
  meant to reach them.
