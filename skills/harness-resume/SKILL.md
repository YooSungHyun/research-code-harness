---
name: harness-resume
description: Continue the unfinished harness run of this folder in this session, or show where it stands. Use when the user wants to continue, resume or check on a run the harness started here, after a session ended or was cleared, or when the run is waiting.
argument-hint: "[take-over]"
---

# Resume a harness run

Your session id is `${CLAUDE_SESSION_ID}`.

A run lives in the folder it was started in: its records are in `.harness/`
of the project folder, which is the folder this session was started in. Paths
below are relative to it.

1. **See what there is.** The run keeps its state in the first lines of
   `.harness/STATUS.md` (`status`, `session`, `phase`, `next`, sometimes
   `note`), and its progress in the checklist of `.harness/PLAN.md` (`- [x]`
   passed, `- [ ]` open, `- [-]` closed without passing). If there is no
   `.harness/STATUS.md` here, no run was started in this folder: say so, and
   that a run is resumed from the folder it was started in. If the user only
   asked how things stand, report that in their language and stop here,
   changing nothing.
2. **Is someone else on it?** If the run is `running` with records that
   changed in the last few minutes, another session is most likely working
   on it right now: report that and do not take it over, because two sessions
   editing one checklist undo each other's work. An argument (`take-over`, or
   a name as earlier versions of this skill took) means whoever sent it knows
   the earlier session is gone: take it over.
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
     the first open item, and are kept only if its check passes. In the
     user's own repository, the context file lists what was theirs and
     uncommitted before the run started: that is not the item's, and stays
     as it is. Agents the session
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
   keeps this session on the run.
5. **Load the context**: the rules of every run
   (`${CLAUDE_SKILL_DIR}/../harness/RULES.md`), the project's context file
   (`CLAUDE.md` or `CLAUDE.local.md`),
   `.harness/INTENT.md` with the request in it, and `SYNTHESIS.md` and
   `PLAN.md` if they exist. You may have none of this in your context. The
   checklist in `PLAN.md` shows what is done: the first open item is where the
   work stands (with tracks, the first open item of each track). Where
   everything else is (evidence, decisions, places in the code) is in
   `.harness/INDEX.md`: search it for what you need instead of reading
   through the records and the tree.
6. **Continue**: read `${CLAUDE_SKILL_DIR}/../harness/SKILL.md` for how a run
   works and `${CLAUDE_SKILL_DIR}/../harness/phases/<phase>.md` for the
   current phase, then carry
   on from the `next` line. (Read as a file, the skill still shows its
   placeholders: the request is the one in `INTENT.md`, your session id
   is the one above, and where it says `${CLAUDE_SKILL_DIR}` it means the
   folder that file is in.) The run never waits for the user: see "Nobody is
   there to ask" in the `harness` skill.
