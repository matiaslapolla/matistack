# Principles

Eight rules for AI features. `shaping` uses them as a checklist. `skeptic` uses them as its rubric. Each rule has one line of why and the question it puts into the idea brief. The sources for the numbers are in [ai-levels.md](ai-levels.md#sources).

## 1. The product builds the context

**Rule:** The product assembles the context. The user does not paste it into an empty chat.

**Why:** The product already holds the data. Pasted context is partial, stale and different each time.

**Brief question:** Which objects and sources does the product read to build the context, and how, with no copy and paste from the user?

## 2. Intelligence lives in the product's objects

**Rule:** The output appears on the object the user works with (a row, a record, a field, a draft). Chat is the fallback.

**Why:** A suggestion where the work happens gets used. A chat box makes the user describe the work again.

**Brief question:** On which object, and in which existing view, does the output appear? If there is a chat fallback, what is it for?

## 3. The simplest architecture that passes your evals

**Rule:** Climb in this order: deterministic code, one call with typed output, a workflow, an agent. An agent spends about 4x the tokens of a chat. Multi-agent spends about 15x.

**Why:** Each level adds cost, latency and new failure modes. The evals decide the level, not the ambition.

**Brief question:** Which level, and what evidence shows that the level below fails the evals? See [ai-levels.md](ai-levels.md).

## 4. Close the loop: generate, verify, repair

**Rule:** Each output goes through a check before the user sees it. A failed check triggers a repair or a fallback.

**Why:** A model alone ships its errors. Vercel's v0 pipeline (retrieval, Sonnet 4, a streaming fix-up model) reported 93.87% error-free generations. Sonnet 4 alone reported 64.71%.

**Brief question:** What checks each output, and what does the system do when the check fails?

## 5. Evals come from error analysis

**Rule:** Minimum viable evals: store every trace, review 20 to 50 outputs by hand for each change, cluster the failures, and make the top clusters into pass/fail checks.

**Why:** Invented test cases measure the failures you imagined. Real traces show the failures that occur.

**Brief question:** Where are the traces stored, who reviews them for each change, and which failure clusters are checks now?

## 6. The product learns from use

**Rule:** Measure the acceptance rate, the edit rate and the undo rate for each feature.

**Why:** These three numbers are the cheapest labeled data you get, and they are the real eval.

**Brief question:** Which event logs each accept, edit and undo, and which value of each number triggers a change?

## 7. Thin scaffolding, durable assets

**Rule:** Invest in assets: your own context, tools, evals and feedback data. Keep the scaffolding thin.

**Why:** Each patch for a weakness of the current model gets erased by the next model. Assets compound across models.

**Brief question:** Which parts of the design are assets that survive a model change, and which parts are scaffolding that you expect to delete?

## 8. Don't use AI when it does not pay

**Rule:** Do not use AI if a rule or a query solves the problem, if an error is expensive and irreversible without verification, or if you cannot define a pass/fail criterion.

**Why:** In these three cases AI adds cost and risk with no measurable gain.

**Brief question:** The three Gate checks below.

## Gate

Answer each check with yes or no, and give the evidence.

| # | Check | Result |
|---|---|---|
| G1 | Does a rule, a lookup or a query give the correct output for all the inputs that matter? | **Yes:** level 0, no AI. **Partly:** level 0 for that part. Continue the gate only for the remainder. |
| G2 | Is a wrong output expensive and irreversible, with no check or confirm step before it takes effect? | **Yes:** parked, until the design adds a verify step that makes the error cheap or reversible. |
| G3 | Can you write a pass/fail check for one output, that runs before launch? An acceptance rate after launch does not count. | **No:** parked, until such a check exists. |

The idea goes above level 0 only when G1 is "no" (or "partly"), G2 is "no", and G3 is "yes".
