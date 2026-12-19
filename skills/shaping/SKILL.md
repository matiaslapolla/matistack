---
name: shaping
description: 'Turn a new product or feature idea into a one-page idea brief before any spec, plan or code: restate it, gate it (does it need AI at all), attack it with skeptic, shape it with grilling up the AI levels (code, one typed call, workflow, agent, multi-agent), then write docs/ideas/<slug>.md with status shaped, parked or killed and one next step. Use when the user brings an idea: "I have an idea", "what if the app could", "should this use AI", "should this be an agent", "think this idea through", "shape this", "tengo una idea", "se me ocurrió", "quiero agregar", "estaría bueno que", "darle vueltas a", "¿le meto IA?". Not for decisions inside work that already exists (use grilling), and not for an idea that already has a spec in docs/specs/.'
argument-hint: "[idea text]"
---

# Shaping

An idea gets a **brief** before it gets a spec. The brief says if the idea is worth building, the lowest AI level that works, and how you will know it works.

Rubric: [principles.md](references/principles.md). AI levels: [ai-levels.md](references/ai-levels.md). Output: the idea brief format in `~/.claude/reference/doc-formats.md`.

Work the steps in order. Do not skip a step because the idea looks clear.

## 0. Read the context

Read `CONTEXT.md`, `docs/ideas/`, `docs/specs/`, and the code for the objects that the idea touches. Dispatch a sub-agent when the search is wide. If a brief for this idea exists, continue from it. If a spec exists, stop: this skill is not for it. If no code relates to the idea, say so and continue from the user's words.

## 1. Restate

Restate the idea in plain sentences (the voice rules of the global `CLAUDE.md`): who has the problem, what they do today, what changes, where the output appears. Under it, list the **gaps**: each thing the restatement had to assume. Ask the user to accept or correct it. Loop until they accept.

## 2. Gate

Answer the three Gate checks in [principles.md](references/principles.md#gate) with evidence from step 0. If a check needs a number that you do not have yet (for example, rule coverage), give your best answer and add the measurement to **Open tests**.

- **G1 yes:** level 0. Continue, and drop the AI sections from the brief.
- **G1 partly:** level 0 for the covered part. Continue for the remainder only.
- **G2 yes or G3 no:** first ask the user for a verify step or a pass/fail check. If none exists, go to step 5 with status **parked**.

## 3. Attack

Call the Skill tool with "skeptic". It runs in a fresh context with no conversation history, so pass everything in the argument: the accepted restatement, the gaps, the gate answers, and the paths of the files that you read in step 0. Keep its conditions to stop and cheapest test for the brief.

- **KILL:** show the verdict. If the user agrees, go to step 5 with status **killed**. If the user overrides, record the override and the reason in the brief, and continue.
- **TEST FIRST:** continue. The cheapest test goes into **Open tests**.
- **PROCEED:** continue.

## 4. Shape

Call the Skill tool with "grilling", and say that shaping is the caller. Start the open questions with each brief section that is still unanswered (see the idea brief format in `~/.claude/reference/doc-formats.md`). Skip the AI sections at level 0.

Go up the AI levels from level 0. Each step up is a question, and its answer must hold the proof that the lower level fails ([ai-levels.md](references/ai-levels.md)). Without proof, stay on the lower level.

Collect the eval seed cases from real inputs: the repo's data, fixtures, logs, or examples from the user. Write them in `docs/ideas/<slug>-eval.md`, one table row for each input. If there are fewer than 20, write the count in the brief and add "collect real inputs" to **Open tests**.

When a term settles, call the Skill tool with "domain-modeling" to record it in `CONTEXT.md`.

## 5. Write the brief

Write `docs/ideas/<slug>.md` in English with the idea brief format in `~/.claude/reference/doc-formats.md`. Status is one of:

- **shaped:** the sections for its level are complete, or marked "Unknown:" with an open test.
- **parked:** a gate check failed. The next step is the change that unparks it.
- **killed:** skeptic's KILL, accepted by the user.

The brief ends with exactly one next step:

- An open test remains: a throwaway prototype, with the first open test as its question. A query or a throwaway script counts as a prototype.
- No open test: write the spec at `docs/specs/<slug>.md`.

Show the user the path, the status and the next step. Do not start the next step until they say so.
