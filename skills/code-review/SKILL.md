---
name: code-review
description: "Review the changes since a fixed point (commit, branch, tag, or merge-base) along three axes: Standards (does the code follow this repo's documented coding standards?), Spec (does the code match what the originating issue/spec asked for?) and Bugs (does it behave correctly at edges, failures and concurrency? each finding verified by a separate sub-agent). Runs the three reviews in parallel sub-agents, reports them side by side, then runs the repo's checks. Use when the user wants to review a branch, a PR, work-in-progress changes, or asks to \"review since X\"."
---

Three-axis review of the diff between `HEAD` and a fixed point the user supplies:

- **Standards**: does the code conform to this repo's documented coding standards?
- **Spec**: does the code faithfully implement the originating issue / spec?
- **Bugs**: does the change behave correctly at edges, failures and concurrency?

All three axes run as **parallel sub-agents** so they don't pollute each other's context, then this skill verifies the Bugs findings, aggregates, and runs the repo's checks.

## Process

### 1. Pin the fixed point

Whatever the user said is the fixed point (a commit SHA, branch name, tag, `main`, `HEAD~5`, etc.). If they didn't specify one, ask for it.

First run `git status --short --branch` for the branch and the status. Capture the diff command once: `git diff <fixed-point>...HEAD` (three-dot, so the comparison is against the merge-base). Also note the list of commits via `git log <fixed-point>..HEAD --oneline`.

Before going further, confirm the fixed point resolves (`git rev-parse <fixed-point>`) and the diff is non-empty. A bad ref or empty diff should fail here, not inside three parallel sub-agents.

### 2. Identify the spec source

Look for the originating spec, in this order:

1. A path the user passed as an argument.
2. Issue references in the commit messages (`#123`, `Closes #45`). Fetch each one with `gh issue view <n>`.
3. `docs/specs/<branch slug>.md`. The slug is the part of the branch name after the last `/`, and a date prefix such as `2026-10-24-` on the file name does not count. If no file matches exactly, use the one spec whose name is a run of words in the slug.
4. If nothing is found, ask the user where the spec is. If they say there isn't one, the **Spec** sub-agent will skip and report "no spec available".

### 3. Identify the standards sources

Anything in the repo that documents how code should be written, such as `CODING_STANDARDS.md` or `CONTRIBUTING.md`.

On top of whatever the repo documents, the Standards axis always carries the **smell baseline** below: a fixed set of Fowler code smells (_Refactoring_, ch.3) that applies even when a repo documents nothing. Two rules bind it:

- **The repo overrides.** A documented repo standard always wins; where it endorses something the baseline would flag, suppress the smell.
- **Always a judgement call.** Each smell is a labelled heuristic ("possible Feature Envy"), never a hard violation. Like any standard here, skip anything tooling already enforces.

Each smell reads *what it is* → *how to fix*; match it against the diff:

- **Mysterious Name**: a function, variable, or type whose name doesn't reveal what it does or holds. → rename it; if no honest name comes, the design's murky.
- **Duplicated Code**: the same logic shape appears in more than one hunk or file in the change. → extract the shared shape, call it from both.
- **Feature Envy**: a method that reaches into another object's data more than its own. → move the method onto the data it envies.
- **Data Clumps**: the same few fields or params keep travelling together (a type wanting to be born). → bundle them into one type, pass that.
- **Primitive Obsession**: a primitive or string standing in for a domain concept that deserves its own type. → give the concept its own small type.
- **Repeated Switches**: the same `switch`/`if`-cascade on the same type recurs across the change. → replace with polymorphism, or one map both sites share.
- **Shotgun Surgery**: one logical change forces scattered edits across many files in the diff. → gather what changes together into one module.
- **Divergent Change**: one file or module is edited for several unrelated reasons. → split so each module changes for one reason.
- **Speculative Generality**: abstraction, parameters, or hooks added for needs the spec doesn't have. → delete it; inline back until a real need shows.
- **Message Chains**: long `a.b().c().d()` navigation the caller shouldn't depend on. → hide the walk behind one method on the first object.
- **Middle Man**: a class or function that mostly just delegates onward. → cut it, call the real target direct.
- **Refused Bequest**: a subclass or implementer that ignores or overrides most of what it inherits. → drop the inheritance, use composition.

### 4. Bugs checklist

Given to the Bugs sub-agent. Scope: the diff plus its direct call sites. No performance, no style.

- **Boundaries**: off-by-one; empty, one, max; time zones; unicode.
- **Null**: null / undefined / missing optionals.
- **Error paths**: swallowed errors; partial failure without rollback; non-idempotent retries.
- **Concurrency**: races; TOCTOU; missing `await`; ordering assumptions.
- **Resources**: unclosed handles; leaked listeners, timers, connections; unbounded growth.
- **Contract breaks**: changed signatures or response shapes with callers not updated.
- **Security-lite**: SQL / shell / HTML injection; missing authz on a new endpoint; path traversal; secrets in logs.

### 5. Spawn the three sub-agents in parallel

**Standards sub-agent prompt** should include:

- The full diff command and commit list.
- The list of standards-source files you found in step 3, **plus the smell baseline from step 3** pasted in full (the sub-agent has no other access to it).
- The brief: "Report, per file/hunk where relevant, (a) every place the diff violates a documented standard: cite the standard (file + the rule); and (b) any baseline smell you spot: name it and quote the hunk. Distinguish hard violations from judgement calls: documented-standard breaches can be hard, but baseline smells are always judgement calls, and a documented repo standard overrides the baseline. Skip anything tooling enforces. Under 400 words."

**Spec sub-agent prompt** should include:

- The diff command and commit list.
- The path or fetched contents of the spec.
- The brief: "Report: (a) requirements the spec asked for that are missing or partial; (b) behaviour in the diff that wasn't asked for (scope creep); (c) requirements that look implemented but where the implementation looks wrong. Quote the spec line for each finding. Under 400 words."

If the spec is missing, skip the Spec sub-agent and note this in the final report.

**Bugs sub-agent prompt** should include:

- The diff command and commit list.
- The Bugs checklist from step 4, pasted in full.
- The brief: "Find bugs the diff introduces, in the diff and its direct call sites. Per finding: id, `file:line`, category (from the checklist), a concrete trigger (input or state), expected vs actual, confidence. No 'consider adding validation': if you can't name the trigger, drop it. No performance or style. At most 8 findings. Under 400 words."

### 6. Verify Bugs findings

When the Bugs sub-agent returns, spawn a **separate verifier sub-agent** (not the one that produced the findings) with the findings and the diff command. Per finding, in order:

1. **Reproduce**: write a throwaway test or script in a scratch copy of HEAD (`git archive HEAD | tar -x -C <scratch>/verify`), never in the working tree. No network, no production credentials. Delete the copy after.
2. **Else trace**: follow the path and cite the lines that make the trigger reachable.
3. **Else** keep it as unverified.

Label each: **CONFIRMED** (command + output quoted), **PLAUSIBLE** (path traced), **REFUTED** (cite the guarding line), **UNVERIFIED** (could neither reproduce nor trace).

### 7. Aggregate

Present the three reports under `## Standards`, `## Spec` and `## Bugs` headings, verbatim or lightly cleaned. Under `## Bugs`, list CONFIRMED first, then PLAUSIBLE; give REFUTED and UNVERIFIED only as counts, side by side. Do **not** merge or rerank findings, because the three axes are deliberately separate (see _Why three axes_).

### 8. Checks

Run `devflow check` in the repo. Exit 0 is OK, 1 failed, 2 devflow error. Append its stdout verbatim under `## Checks`; do not restate or reinterpret it. If the script is missing, say so in one line and skip.

End with a one-line summary: total findings per axis, the worst issue _within each axis_ (if any), and the result of the checks. Don't pick a single winner across axes: that's the reranking the separation exists to prevent.

## Why three axes

A change can pass one axis and fail another:

- Code that follows every standard but implements the wrong thing → **Standards pass, Spec fail.**
- Code that does exactly what the issue asked but breaks the project's conventions → **Spec pass, Standards fail.**
- Code that meets spec and standards and still crashes on empty input → **Standards pass, Spec pass, Bugs fail.**

Reporting them separately stops one axis from masking another.
