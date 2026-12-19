# AI slop catalogue

These patterns mark a text as machine-made. Remove them in every tone. In a check, name the pattern, quote the line and give the fix in a few words.

A pattern is evidence, not proof: a person can write each one. Do not say that AI wrote a text.

## Vocabulary

1. **AI vocabulary and inflated words.** Banned outright: additionally, beacon, crucial, cutting-edge, delve, elevate, embark, empower, enduring, enhance, ever-evolving, facilitate, foster, game changer, garner, harness, interplay, intricate, landscape (abstract), leverage, meticulous, multifaceted, paradigm shift, paramount, pivotal, realm, robust, showcase, streamline, supercharge, tapestry, testament, this changes everything, this is huge, transformative, underscore, unlock the power, utilize, vibrant. Use the plain word: "utilize" is "use", "facilitate" is "help", "numerous" is "many", "in the event that" is "if". Research on model output adds: advancements, align with, amidst, bolstered, camaraderie, comprehensive, groundbreaking, insights, intricacies, notably, palpable, solace, and "Additionally," at the start of a sentence. The list changes with each model generation, so read it as examples.
2. **Puffery.** "pivotal moment", "testament to", "plays a vital role", "solidifies its position", "indelible mark", "deeply rooted". State the fact and let the reader judge. "The launch marks a pivotal moment" becomes "The launch is the company's first paid product."
3. **Promotional language.** "nestled", "vibrant", "breathtaking", "groundbreaking", "renowned", "stunning", "must-visit". Neutral description.
4. **Abstract metaphor nouns.** Substrate, wedge, vector, locus, vantage, nexus, primitive (noun), harness (metaphor), surface ("API surface"), bedrock, scaffolding (metaphor), modality, paradigm, gold-plating, ratchet (metaphor), evacuate (for moving code), endgame, north star, flywheel. Pick the concrete word: "substrate" is "base", "wedge in" is "add", "vector" is "way", "gold-plating" is "more than the job needs", "evacuate" is "move out", "endgame" is "the last phase".
5. **Fancy ways to say "is".** "serves as", "stands as", "boasts", "features". "The app serves as a centralized hub for sponsor management" becomes "The app tracks sponsors, drafts, due dates, and approvals in one place." Also "marks", "represents", "functions as" and "refers to" for "is", and "features", "offers" and "boasts" for "has".
6. **Weak verb phrases.** "made a decision" is "decided"; "has the ability to" is "can".
7. **Nominalizations.** "the implementation of the change" is "we implemented the change". Model text holds about twice as many as human text.
8. **Empty adverbs.** just, literally, honestly, simply, actually, truly, fundamentally, importantly, crucially, inherently, inevitably, completely, exactly, significantly. Cut them, or use a stronger verb or the number: "runs quickly" is "is fast" or the measurement; "significantly improves" is the measured delta. Keep one only when it carries contrast, uncertainty, or the writer's spoken rhythm.
9. **Filler phrases.** "in order to" is "to"; "due to the fact that" is "because"; delete "it is important to note that", "it's worth noting", "at the end of the day", "when it comes to", "at its core", "in today's world", "in the age of", "the reality is", "the truth is", "in terms of", "with regard to", "going forward", "in this article", "let's dive in".
10. **Excessive hedging.** "could potentially possibly be argued that it might" becomes "may". Keep "I think", "maybe", "to be honest" when they express real uncertainty or the writer's rhythm.
11. **Synonym cycling.** If the clear word is right, repeat it. Protagonist, main character, central figure, hero in one paragraph becomes one word used four times.

## Sentences

12. **Say what it does, not how it feels.** "the database stays close at hand", "SQL you can read" name a feeling. Name the mechanism or a number: "`.toSQL()` returns the exact string sent to the database", "a column rename fails the build". If you can't restate it as a concrete instruction, fact, or number, cut it.
13. **Portability test.** If a sentence could move unchanged to another person, company, product, or project's docs, it says nothing about this one. Cut it or replace it with a fact, example, mechanism, consequence, or judgment specific to this subject.
14. **Protect the specific fact.** Don't smooth a useful detail into generic importance. "significantly improves productivity" becomes "cut review time from 30 minutes to 8". Names, numbers, dates, mechanisms, examples.
15. **Active voice, named actor.** "queries are validated" becomes "the compiler validates queries". Never let inanimate things do human verbs ("the decision emerged"). Passive only when the actor is unknown or genuinely doesn't matter.
16. **One idea per sentence.** If the reader has to backtrack, split it or drop clauses. Keep longer spoken sentences that are clear and characteristic of the writer.
17. **Vague attribution.** "experts believe", "industry reports suggest", "some critics argue", "studies show", "widely regarded as". Name the source or cut the claim. Never invent one; ask. The same applies to a vague connection: "associated with", "in connection with". Say what the connection is.
18. **Name-dropping.** Listing outlets or names without content. Pick one and say what was said.
19. **Superficial -ing clauses.** Trailing "highlighting...", "underscoring...", "reflecting...", "showcasing...", "ensuring...", "fostering..." pretend to explain meaning. Delete, or replace with the real consequence: "adds file search, highlighting the team's commitment" becomes "adds file search, so users can find old drafts without leaving the editor".
20. **Formulaic challenges.** "Despite challenges... continues to thrive." Specific facts instead. Sections named "Challenges" or "Future outlook" that hold no fact are the same pattern.
21. **False ranges.** "from X to Y" where X and Y aren't on a scale. List the topics.
22. **Rule of three.** Ideas forced into groups of three. Use the natural number.

## Rhetoric and structure

23. **Binary contrasts.** "This is not X. It's Y." / "The question isn't X, it's Y." / "It's not just X but Y." State Y. "The question isn't the model. It's the eval." becomes "The eval matters more than the model." Variants: "not just X, but also Y", "no X, no Y, just Z", "Y rather than X".
24. **Negative listing.** "Not a X. Not a Y. A Z." Say Z.
25. **Throat-clearing openers.** "Here's the thing", "Here's what I mean", "Let me be clear", "I'll be honest", "The uncomfortable truth is". Cut and state the point.
26. **Faux-insight setups.** "What most people get wrong", "the part everyone misses", "here's what nobody tells you", "the single most useful habit I picked up". They flatter the writer as the lone expert. "The part everyone misses: distribution is the real moat" becomes "Distribution is the moat."
27. **Rhetorical setups.** "What if I told you...", "Think about it:", "Plot twist:", self-answered "Question? Answer." pairs. Drop them.
28. **Interpretive metadiscourse.** "That last part matters more than it sounds", "the key point is", "as you can see", "this distinction matters", redundant "in other words". If the example shows it, delete the aside; otherwise replace it with support already in the content.
29. **Dramatic fragmentation and robotic rhythm.** "X. And Y. And Z.", "That's it. That's the whole thing.", repeated sentence shapes, identical paragraph structures, stacked punchy fragments. Complete sentences; vary the shape only when it helps the point.
30. **Fake-profound kickers.** Cut the final "deep" line that turns the point into a metaphor, aphorism, or mic drop. Do not rewrite it into a better metaphor. End on the clearest concrete sentence already in the draft, or add a plain takeaway or next action.
31. **Summary-recap endings and generic conclusions.** "In conclusion", "Ultimately", "Overall", "The future looks bright", a last paragraph that restates the piece. The reader was just there. End on the last concrete point, takeaway, or next action.

## Punctuation and formatting

32. **Em dashes.** None. Periods or commas. No parentheses, en dashes, or hyphens standing in for a dash; that trades one tell for another. A thought that needs separation gets its own sentence. (Quoted material and code keep whatever they had.)
33. **Colons.** Fine before a list, a label, a quote, or an example. Not as a mid-sentence connector, and not as a colon reveal ("The best part: it learns." becomes "It learns, which is the best part."). Sentence case after a colon unless grammar, a proper noun, a title, or code requires otherwise.
34. **Bold.** Not on proper nouns, acronyms, numbers, or mid-sentence emphasis. Bold survives only as a lead-in label at the start of a line that names the item and is followed by new detail: "**Schema in TypeScript.** Tables live in one file." The tell is a bold label plus colon that restates the line ("**Performance:** Performance improved..."); convert those to prose.
35. **Headings.** Sentence case. No decorative emoji in headings or bullets. No header over a two-sentence section.
36. **Lists.** Bullets where two sentences of prose would read better are slop. Format follows the content.
37. **Quotes.** Straight, not curly.

## Chat artifacts

38. **Chatbot phrases.** "I hope this helps!", "Let me know if...", "Of course!", "Certainly!", "Found the smoking gun!" Remove.
39. **Cutoff disclaimers.** "While specific details are limited..." Find sources or remove. Also "based on available information" and "does not establish that".
40. **Sycophancy.** "Great question! You're absolutely right!" Respond directly.
41. **Placeholders and tool leaks.** "[Year]", "2025-XX-XX", "INSERT_SOURCE_URL", "contentReference[oaicite:1]", "utm_source=chatgpt.com", raw Markdown or a `---` divider in a target that does not render Markdown.
42. **Citation faults.** A DOI or an ISBN that does not resolve or that opens a different work, a link to a home page, a book with no page number. Open each citation before you keep it.
43. **Self-reported compliance.** "I ensured that the text adheres to...", "refined, enhanced and streamlined". Remove it. The text shows the work.

## Calibration

These are not reliable signs alone: perfect grammar, formal prose, one transition word, one passive. Model text has fewer passives without an agent than human text.

## Sources

- Wikipedia, Signs of AI writing: https://en.wikipedia.org/wiki/Wikipedia:Signs_of_AI_writing
- Kobak et al., "Delving into LLM-assisted writing in biomedical publications through excess vocabulary", Science Advances (2025): https://arxiv.org/abs/2406.07016
- Reinhart et al., "Do LLMs write like humans? Variation in grammatical and rhetorical styles", PNAS (2025): https://arxiv.org/abs/2410.16107
- Juzek and Ward, "Why Does ChatGPT 'Delve' So Much?", COLING (2025): https://arxiv.org/abs/2412.11385
