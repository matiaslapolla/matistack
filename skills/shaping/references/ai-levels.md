# AI levels

Start at level 0. Go up one level only when the brief holds proof that the current level fails the evals. "Feels limited" is not proof. A number from real inputs is proof.

The proof always has the same shape: the best version of the lower level, run on the eval seed cases, and the pass rate it reached against the target.

## Level 0: deterministic code

Rules, lookup tables, regex, SQL, classical statistics. No model.

- **Enough when:** the inputs are structured or enumerable, and a rule set reaches the target pass rate on the seed cases.
- **Signal to go up:** the rule table grows with each new case and does not converge, or the inputs are free text with a long tail.
- **Proof the brief must hold:** the coverage of the best rule set on real inputs, against the target. Example: "merchant rules tag 71% of 500 real expenses correctly; the target is 95%."

## Level 1: one call with typed output

One model call. Code builds the context, a schema types the output, and code acts on it. Example: AI SDK `generateObject` (or `generateText` with `Output.object()`) with a zod schema.

- **Enough when:** the task is one judgment, extraction or classification on context that code assembles. Deterministic checks (schema, allowed values, rules) can verify the output.
- **Signal to go up:** the task needs intermediate results that one call cannot hold, or the repair step needs a second model call.
- **Proof the brief must hold:** the level 0 coverage number, the residual cases that rules cannot handle, and the level 1 pass rate on the seed cases.

## Level 2: workflow

Fixed steps in code: a chain, a router, parallel calls, or a generate-then-evaluate loop. Code owns the control flow. Anthropic defines workflows as "systems where LLMs and tools are orchestrated through predefined code paths."

- **Enough when:** you can write the steps in advance, and the same path works for all inputs or for a small set of routes.
- **Signal to go up:** eval failures trace back to the fixed path. The number or the order of steps depends on what the system finds at runtime, and you cannot list the routes.
- **Proof the brief must hold:** the level 1 failures that a second fixed step fixes, or the failures that no fixed path fixes (for level 3).

## Level 3: agent

The model chooses its tools and its next step in a loop until a stop condition. An agent spends about 4x the tokens of a chat interaction.

- **Enough when:** the path is open-ended, the tools are well defined, the stop condition is clear, and the 4x cost fits the value of one task.
- **Signal to go up:** the task splits into independent subtasks that run in parallel, and together they exceed one context window.
- **Proof the brief must hold:** the eval cases that the best workflow fails because its path is fixed, and the cost per task at 4x.

## Level 4: multi-agent

An orchestrator agent starts subagents that work in parallel. Multi-agent systems spend about 15x the tokens of a chat interaction.

- **Enough when:** the task is wide (many independent directions), the value per task covers 15x, and the subtasks need little coordination.
- **Signal to go up:** none. This is the top level.
- **Proof the brief must hold:** a written case. It names the parallel subtasks, shows the eval cases where one agent fails, and shows that the value of one task covers the 15x cost.

## Sources

- Anthropic, "How we built our multi-agent research system": "agents typically use about 4× more tokens than chat interactions, and multi-agent systems use about 15× more tokens than chats." https://www.anthropic.com/engineering/multi-agent-research-system
- Anthropic, "Building effective agents": the workflow and agent definitions, and "finding the simplest solution possible, and only increasing complexity when needed." https://www.anthropic.com/engineering/building-effective-agents
- Vercel, "Introducing the v0 composite model family": error-free generation rate 93.87% for v0-1.5-md (retrieval, Sonnet 4 and a streaming fix-up model) against 64.71% for claude-4-sonnet alone. https://vercel.com/blog/v0-composite-model-family
