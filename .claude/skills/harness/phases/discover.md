# Phase: discover

Goal: build the plan on what is actually true - what the existing code does,
what has been published, what tools exist and how they behave, and what could
make the idea fail.

## 1. Choose the angles, and how deep to go

Look at the problem from each side it needs. Take the angles from
`INTENT.md`:

- an ambiguous point that facts could settle;
- every open choice in `INTENT.md` (see step 3);
- a case that looks hard, or that you do not yet know how to verify;
- a term that may mean something specific in the field;
- what already exists: libraries, reference implementations, how others
  solved it (code, hybrid);
- what has been published: methods, the strongest results, baselines,
  datasets, how the field evaluates this (research, hybrid);
- how a library or tool behaves in the version that would be used;
- what this machine can and cannot run: try it (`command -v`, a version, a
  one-line run) and note the answer in the project's context file.

Match the depth to the request. A small, well-understood task needs a few
facts checked, which takes minutes; a research question needs real reading.
Do not manufacture angles, and do not skip one the cases depend on.

## 2. Investigate, in parallel where the angles are independent

With two or more angles that do not depend on each other, run them side by
side: start one `scout` per angle in a single message, each with the request
verbatim, the one question it owns and what is outside it, and the file to
write (`.harness/analysis/<angle>.md`). Give each a bounded question sized to
the request, so that a small task gets a short answer. While they work, take
the angle that most needs your own judgment, or the quick checks, yourself.
A single angle, or something you can settle in a few minutes, you just do: an
agent would take longer than the check.

When scouts return, read their files critically. You make the decisions that
rest on these facts, so a claim that matters gets checked by you first-hand.

The rules of evidence, for you and for them:

- Check instead of recalling. Read the code, run the command, open the page.
  Software and papers change faster than memory.
- For a package: the registry for the current version, release date, Python
  support and licence; the documentation of the version that would be
  installed. Try the call the project would depend on without adding it to
  the project (`uv run --with <package> python -c "..."`, from a temporary
  directory), and keep the command and its output.
- For a paper or any source: open it. A search snippet is not a source. Cite
  only what you opened, and record what it says in its own terms. Where
  sources disagree, keep the disagreement.

Each angle ends as a note in `.harness/analysis/<angle>.md`: the answer, the
evidence behind it (URL, command and output, `file:line`), and what could not
be verified. Short notes for a small task are fine. Give each note its line
in `INDEX.md`, with the answer in it.

## 3. Settle open choices by experiment

For each open choice in `INTENT.md`, decide by trying, not by taste.

An open choice is a choice about what to deliver or how to build it. The
hypotheses a research question is about are not open choices and are not
settled here: a quick test in discovery has no seeds, no controls and no
review behind it, and the answer to the user's main question must not rest on
that. Each such hypothesis gets experiment items in the plan, all of them run
under the experiment rules of `build.md` and all reported. Discovery may run
a pilot only to learn how to size those experiments.

1. **Fix what "better" means before running anything**, from the request: what
   would the user value here (it gets the cases right, it is simple, it is
   fast enough, it fits the existing code, it answers the question asked)?
   Criteria chosen after seeing results only justify a preference.
2. **Design the smallest test that tells the candidates apart**: a minimal
   prototype of each, run on the same input, or a measurement on real data.
   Build the prototypes under `.harness/analysis/choice-<name>/`, one folder
   per candidate, and leave them there with their output: that is inside the
   project and outside git, so the evidence for the decision is still there
   when the user reads the report. When the candidates can be tried
   independently, start one `scout` per candidate in a single message.
   A prototype is a throwaway that exists to be measured once: it gets no
   tests of its own, no tooling beyond what the measurement needs, and no
   polish. The experiment costs what its brief asks for, for every candidate:
   the two or three criteria that can change the decision, measured once on
   a rough prototype, tell you which is better; ten criteria on finished
   prototypes cost many times as much and tell you the same. (Three scouts
   on one such comparison once cost $60 of a $222 run.) What the winner still
   needs is the work of the build phase.
3. **Decide from the results**, and write them to
   `.harness/analysis/choice-<name>.md` (what was tried, the commands, the
   numbers or observations, per criterion).
   - One candidate is better on what matters: take it. The others are
     dropped; say why.
   - Each has a real advantage the other lacks, on something the user
     plausibly cares about: that is a trade-off, and both become tracks, `T1`
     (the one you recommend) and `T2`. Each will be carried to a finished,
     verified result. Do not call a clear result a trade-off to avoid
     deciding, and do not call a trade-off a clear result to save work.
   - The test cannot separate them, because the question is not which works
     better but which the user meant: if one result can serve both readings
     at modest cost, build that. If it cannot, and a user who meant the other
     reading would be left with nothing usable, that is a trade-off too: both
     become tracks. Otherwise take the reading the independent readers found
     most plausible and say so under "Decided without you" in the report.
4. Record the outcome in `INTENT.md` under "Open choices" and "Changes", and
   give every case its track in the Cases table.

Tracks are whole alternatives of the result, so they multiply: keep them to
three at most. If more than one choice ends as a trade-off, form the tracks
from the combinations most worth having and record which were not built.

## 4. Synthesise, and argue against yourself

Write `.harness/SYNTHESIS.md`, in the language of the request:

- **What we now know**: the findings that shape the work, each pointing to its
  note and source.
- **Decisions**: the approach chosen, the alternatives rejected, and why.
- **What could make this fail**: make the strongest case against your own
  plan. Is the premise right, and is this already solved or known not to
  work? Can it be done and verified on this machine? Does the understanding in
  `INTENT.md` survive what you found? Which cases look hardest? For research:
  confounds, missing baselines, an evaluation that cannot tell the hypothesis
  from its alternative. For each point: what will be done about it, or why it
  is accepted.
- **Existing code**: where the work attaches and what must not change.

## 5. Feed it back into the understanding

Discovery often changes what the request should be taken to mean: a term turns
out to have a standard meaning, one reading turns out to be impossible, a case
nobody listed turns out to matter. Update `INTENT.md` and add a dated entry
under "Changes" with the reason.

If discovery shows the request cannot be met as understood (already solved,
impossible on this machine, built on a false premise), do not stop and do not
ask: decide what the user would most want given what you now know. Usually
that is the nearest thing that can be done and still serves their purpose (a
smaller experiment, an existing solution evaluated instead of rebuilt, the
question answered in the negative with the evidence). If more than one such
way is defensible, that is an open choice: settle it as in step 3. Record the
finding and the decision in `INTENT.md` under "Changes"; the report will lead
with it.

Add to the project's context file what must not be lost (the library and
version chosen, a trap found).

Set `phase: plan` and `next:` in `STATUS.md`, read `plan.md` and continue.
