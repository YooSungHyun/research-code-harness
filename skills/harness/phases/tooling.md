# Tooling review

Do this once in the `understand` phase, and again if the plan settles on a
technology this review did not know about. It answers one question: would this
project be done better with Claude Code tooling that is not already available
(a plugin, an MCP server, a skill, a language server)?

Be sceptical by default. Every plugin adds instructions, processes and other
people's code to the session, so "nothing needed" is the common answer and a
good one. A dependency added to the project with `uv add` is often better than
a plugin.

## 1. What would actually help

From the request and the kind of work, list the capabilities the project needs
beyond reading, writing and running code: looking up current documentation for
a library, code intelligence for a language, driving a browser, querying a
particular service or database, searching papers. Only capabilities with a
concrete use in this project.

## 2. What is already there

- `claude plugin list --json` - installed plugins, their scope, enabled or not
- `claude mcp list` - configured MCP servers
- the skills and agents of this session, the harness's own among them
  (browser checking is one of its skills)
- command-line tools on the machine (`command -v ...`)

A need that is already covered needs nothing new.

## 3. What exists for the gaps

`claude plugin list --available --json` lists every available plugin with its
description. It is large: filter it with a short script instead of printing
it. `claude plugin details <name>@<marketplace>` shows what a plugin contains
and what it costs in context.

Weigh each candidate: what exactly it adds for this project; what it brings
along (hooks, background processes, MCP servers, credentials, context it
occupies); who publishes it; whether it works on this machine. A plugin can
run arbitrary code with the user's privileges, so the source matters:

- the official Anthropic marketplace (`claude-plugins-official`) and
  marketplaces the user has already added may be installed;
- anything else is not installed: nobody is there to approve it. Note it in
  `TOOLING.md`; the report lists it under "Yours to do" as something the user
  may want to add themselves.

## 4. Write TOOLING.md

`.harness/TOOLING.md`, in the language of the request: the needs and where
each will be used; what already covers which need; what you decided to
install and why, with the exact install and removal commands; what you
considered and rejected, a line each. End it with:

```markdown
## Installed by the harness
(nothing installed)
```

## 5. Install, use through a child session, remove

A plugin installed during a session is not available in that session or to
agents started from it, and reloading needs the user. A session started
afterwards does have it. So the piece of work that needs the plugin is done
by a child session, and the plugin is on the machine only for as long as that
takes: install it just before, remove it as soon as the child returns. If a
later piece of work needs it again, install it again then. Tooling left
installed "for later" is what gets forgotten when a run ends early.

Install with local scope, so nothing outside this folder changes:

```bash
claude plugin install <name>@<marketplace> --scope local
claude mcp add --scope local <name> ...
```

After each install, replace `(nothing installed)` in `TOOLING.md` with one
line per item:

```
- [installed] plugin <name>@<marketplace> (local) - remove: claude plugin uninstall <name>@<marketplace> -s local
- [installed] mcp <name> (local) - remove: claude mcp remove <name> -s local
```

Record only what you installed. What was on the machine before is not yours to
remove.

Then start the child session from the project folder, with the Bash tool's
`run_in_background` (real work takes longer than a foreground command may
run) and its output in a file:

```bash
mkdir -p .harness/tooling
env -u CLAUDECODE -u CLAUDE_CODE_SESSION_ID -u CLAUDE_CODE_ENTRYPOINT -u CLAUDE_CODE_CHILD_SESSION \
  CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS=0 \
  claude -p "You are doing one task inside the harness run of this folder (.harness/). Do not invoke the harness skill and do not start a run of your own. <the request verbatim, what to do, the file to write>" \
  --permission-mode auto < /dev/null > .harness/tooling/<task>.log 2>&1
```

The first two sentences of that prompt matter: the child has the harness
plugin too and starts in a folder with an unfinished run, which the hook
tells it about. They say that the run is not the child's to continue, and
the request not one to run through the harness. Treat the child like any
other agent: give it the request
verbatim and a file to write, and check what it returns.

When it has returned, run the removal command of each line, confirm the thing
is gone (`claude plugin list --json`, `claude mcp list`), and change the line
to `[removed]` with the date. A hook holds the session at the end of the run
while any `[installed]` line is left, and the report phase checks once more.
