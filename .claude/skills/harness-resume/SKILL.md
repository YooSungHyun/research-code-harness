---
name: harness-resume
description: Continue an unfinished harness project in this session, or show where the projects stand. Use when the user wants to continue, resume or check on a project the harness started, after a session ended or was cleared, or when a project is waiting.
argument-hint: "[프로젝트 이름]"
---

# Resume a harness project

Your session id is `${CLAUDE_SESSION_ID}`.

1. **See what there is.** Each project keeps its state in the first lines of
   `projects/<name>/.harness/STATUS.md` (`status`, `session`, `phase`, `next`,
   sometimes `note`), and its progress in the checklist of
   `.harness/PLAN.md` (`- [x]` passed, `- [ ]` open, `- [-]` closed without
   passing). Read them for every project in `projects/`. If the user only
   asked how things stand, report that in their language and stop here,
   changing nothing.
2. **Pick the project**: the name given as argument; otherwise the only
   unfinished one; if there are several and the user is not there to say
   which, take the one whose `STATUS.md` changed most recently. If no name
   was given and the project you would pick is `running` with records that
   changed in the last few minutes, another session is most likely working
   on it right now: report that and do not take it over, because two sessions
   editing one checklist undo each other's work. A name given as argument
   means "take it over": do.
3. **Look before continuing.**
   - `waiting`: the run was paused from outside; the `note` says why. If the
     hook set it because the session kept stopping with nothing changing,
     read the end of `STATUS.md`, the first open item of the checklist and the
     newest files under `.harness/evidence/` to see what it was stuck on, and
     decide what to do differently: change the plan around the obstacle
     instead of repeating the attempt.
   - `done`: nothing to resume. New work on it starts with the `harness` skill.
   - **What the earlier session left behind.** It may have died in the middle
     of an item. Run `git status` and `git diff` in the project (and in each
     `tracks/*` worktree, if there are any): uncommitted changes belong to
     the first open item, and are kept only if its check passes. Agents it
     started died with it: if the current step expects their files
     (readings, scout notes, a review), check that each exists and is
     complete, and start again the ones that are not. A job it left running
     or half done is noted under the header of `STATUS.md` (command and log):
     run the same command again, which continues from the results already
     written, instead of starting over. If `.harness/TOOLING.md` still has an
     `[installed]` line, the work that needed it was interrupted: finish or
     drop that work, then remove the tooling as `tooling.md` says.
4. **Take it over**: in `STATUS.md`, set `session: ${CLAUDE_SESSION_ID}` and
   `status: running`, and remove the `note` line. From now on the Stop hook
   keeps this session on the project.
5. **Load the context**: the project's `CLAUDE.md` (or `CLAUDE.local.md`),
   `.harness/INTENT.md` with the request in it, and `SYNTHESIS.md` and
   `PLAN.md` if they exist. You may have none of this in your context. The
   checklist in `PLAN.md` shows what is done: the first open item is where the
   work stands (with tracks, the first open item of each track). Where
   everything else is (evidence, decisions, places in the code) is in
   `.harness/INDEX.md`: search it for what you need instead of reading
   through the records and the tree.
6. **Continue**: read `.claude/skills/harness/SKILL.md` for how a run works and
   `.claude/skills/harness/phases/<phase>.md` for the current phase, then carry
   on from the `next` line. (Read as a file, the skill still shows its
   placeholders: the request is the one in `INTENT.md`, and your session id
   is the one above.) The run never waits for the user: see "Nobody is there
   to ask" in the `harness` skill.
