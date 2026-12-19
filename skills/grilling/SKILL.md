---
name: grilling
description: A relentless interview to sharpen a plan, design, decision, or idea. Use when the user wants to stress-test their thinking, has a new idea or fuzzy request that needs a spec or plan, or uses any 'grill' trigger phrase (grill me, grilling).
---

If the subject is a new product or feature idea with no idea brief in `docs/ideas/` yet, and `shaping` did not call you, call the Skill tool with "shaping" instead. `shaping` calls grilling at its shape step.

Interview the user until you both understand the subject in the same way. Each decision can open more decisions that depend on it. Keep a list of the open decisions and what each one depends on. This list is for you. Do not show it, and do not name it, to the user.

Work in rounds. In each round, ask each open question that does not depend on an unanswered question. Write the round in the grilling format of `~/.claude/reference/doc-formats.md`: 5 questions or less, each with options and your recommendation. Then wait for the answers.

After each round, update the list. An answer can close a question and open the questions that depended on it. If more than 5 questions are ready, ask the 5 that block the most other questions.

Finding facts is your job, not the user's. If a question needs a fact from the environment (files, tools, the web), send a subagent to find it. Do not ask the user for a fact that you can find. Do not wait for the subagent: ask the questions that do not depend on its fact now. The decisions belong to the user. Put each one to them and wait.

The interview is done when no open question is left and nothing is assumed without a decision. Then give a summary of the decisions in 10 lines or less. Do not act until the user confirms the summary.
