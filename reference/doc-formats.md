# Doc formats

Each working doc and each grilling round obeys this file. The voice rules of the global `CLAUDE.md` apply in each section.

## General rules

- The word limit counts prose and lists. It does not count code blocks, the header line or tables of real data.
- If a doc does not fit its limit, split it into docs that can each ship alone. Do not cut a required section to make it fit.
- A section that you cannot answer gets "Unknown:" and the reason.
- Each term that is not in `CONTEXT.md` gets a definition at first use, or a plain word in its place.
- Write each fact one time. A later section points to it and does not repeat it.

## Grilling round

Five questions or less in each round. Each question has this format:

```
❓ **Q<n> — <title>**: <the question, 2 sentences or less>
- a) <option, 1 line>
- b) <option, 1 line>

➡️ <recommendation and the reason, 1 line>
```

Put a line with `---` between two questions. If a question needs a fact first, give the fact in one sentence before the options.

## Idea brief

File: `docs/ideas/<slug>.md`. Limit: 400 words. The real inputs for the evaluation go in `docs/ideas/<slug>-eval.md`.

```markdown
# <Idea name>

**Status:** shaped | parked | killed · **Date:** YYYY-MM-DD · **AI level:** <name>

## Idea
<The restatement that the user accepted. 3 sentences or less.>

## Problem
- **Who:** <the user or role>
- **Today:** <what they do now, and what it costs>

## Data it reads
<The objects and data that the product reads to make the context.>

## Where the output shows
<The screen or object where the user sees the result. AI levels only.>

## AI level
<The chosen level. For each lower level: its best version and why it fails.>

## Pass/fail check
<One check that a person or code can run on one output.>

## Check and repair
<What checks each output before the user sees it, and what happens when the check fails. AI levels only.>

## Learn from use
<Acceptance, edit and undo rates: the event that logs each one, and the value that starts a change. AI levels only.>

## Conditions to stop
<3 conditions: metric, value, date. Then the cheapest test (1 day or less) and the result that stops the idea.>

## Open tests
<Each question that only a test can answer.>

## Next step
<One step: a prototype for the first open test, or "write the spec at docs/specs/<slug>.md".>
```

The AI levels, 0 to 4, and their names are in `~/.claude/skills/shaping/references/ai-levels.md`.

A parked brief keeps Idea, Problem, the check that failed and the change that unparks it. A killed brief keeps Idea, Problem and the reason.

## Spec

File: `docs/specs/<slug>.md`. Limit: 1000 words.

```markdown
# <Title>

**Status:** draft | approved YYYY-MM-DD · **Source:** <grilling session, brief or issue>

## Problem
<3 sentences or less.>

## Goal
<What is true when the spec ships. A short list is permitted.>

## Non-goals

## Terms
<Each new term, 1 sentence. Copy the terms to `CONTEXT.md` when the spec is approved.>

## Design
<One subsection for each part. Each subsection says what changes, where and why.>

## Acceptance criteria
- [ ] <one check that a command or a person can do>
```

## Plan

File: `docs/plans/<slug>.md`. Limit: 600 words. One section for each unit. Each unit can be one commit or one branch.

```markdown
## U<n> — <title>
- **Files:** <paths>
- **Steps:** <numbered, one action each>
- **Check:** <the command or observation that shows the unit is done>
```

## ADR

File: `docs/adr/NNNN-<slug>.md`. Limit: 250 words.

```markdown
# <The decision, as a plain sentence>

**Status:** accepted YYYY-MM-DD

## Context
<The problem and the constraint. 3 sentences or less.>

## Decision
<What we do.>

## Consequences
<What becomes easier, what becomes harder, and the options that we rejected and why.>
```

The title says the decision in plain words. It is not a slogan.

## CONTEXT.md entry

Two sentences or less. Say what the thing is, not what it does.

```markdown
**<Term>**:
<Definition.>
_Avoid_: <other names for the same thing>
```
