---
name: writing
description: 'Write or rewrite a text in a tone that the user chooses, with sourced rules for each tone: reference, how-to, microcopy, changelog, explanation, plain, corporate, brand, marketing, news, academic. The user can save a tone as the default of a repo, move a tone on an axis ("brand, more formal"), and add a custom tone from samples. Also reports the AI slop patterns of a draft without a rewrite. Use when the user asks for a tone or a register ("make this corporate", "más formal", "tono de marca", "escribilo como docs"), asks to edit or tighten a draft, asks if a text reads as AI, or runs /writing. Not for everyday replies: the global CLAUDE.md covers those.'
argument-hint: "[<tone> | set <tone> | check | new <name>] [text or file]"
---

# Writing tones

A tone is one file of rules with its sources, in `references/tones/`. The slop catalogue in `references/slop.md` applies in each tone.

## How it starts

| Invocation | Do this |
|---|---|
| `/writing` | Show the tone table. Ask which tone the user wants: offer the three tones that fit the text best, and accept any other name. |
| `/writing <tone> <text or file>` | Write or rewrite that text in the tone. |
| `/writing <tone>` | Use the tone for each text that you write in this session. The conversation keeps its own voice. |
| `/writing set <tone>` | Save the tone as the default of the repo (see "Default tone"). |
| `/writing check <text or file>` | Report the slop patterns. Do not rewrite. |
| `/writing new <name>` | Make a custom tone (see "Custom tone"). |

If the user gives no tone, use the default tone of the repo. If the repo has no default, choose the tone from the type of text and say which tone you chose in one line.

## Tones

| Tone | Use for | Voice |
|---|---|---|
| `reference` | API and CLI reference, config options | formal, describes only |
| `how-to` | tutorials, guides, runbooks, setup steps | conversational, numbered imperative steps |
| `microcopy` | buttons, labels, dialogs, error messages | fewest words, no blame |
| `changelog` | changelogs, release notes, commit messages | fixed format |
| `explanation` | design docs, engineering articles | friendly but formal, gives reasons |
| `plain` | public information, policies, support articles | short sentences, no spin |
| `corporate` | reports, investor updates, formal letters | formal and precise, "we" and "you" |
| `brand` | product pages, onboarding, customer emails | warm, clear, restrained |
| `marketing` | landing pages, ads, social posts, launches | casual, specific, sparse humor |
| `news` | news posts, press releases, public incident reports | neutral, sourced, third person |
| `academic` | papers, abstracts, research reports | formal, clear to other disciplines |

Each voice has a position on four axes (Nielsen Norman Group): formal or casual, serious or funny, respectful or irreverent, matter-of-fact or enthusiastic. The user can move a tone on one axis, for example "brand, more formal". Apply the move as a change to that tone, and stay away from the two ends of an axis.

## Procedure

1. Find the tone: the argument, then the default of the repo, then your choice.
2. Read the tone file. A file at `.claude/tones/<tone>.md` in the repo has priority over `references/tones/<tone>.md`.
3. Read `references/slop.md`.
4. Write the text, or rewrite it. For this text, the tone file has priority over the everyday voice rules of the global `CLAUDE.md`.
5. Check the text against each rule of the tone, then against the slop catalogue. Fix each failure.
6. Give the text. After a rewrite, add **What changed**: the rules that you applied, and each change that changed more than wording.

## Rules for each tone

- Keep the meaning. Do not invent a claim, a number, a quote or a source. If a claim has no source, ask.
- Make the minimum edit that satisfies the tone. Keep the words and the rhythm of the writer where the tone permits them.
- Code, commands, identifiers, measured numbers and quoted text keep their exact form.
- Write in the language of the text. The sources are English guides, so apply the intent of a rule in another language.
- An example in a tone file that names a source comes from that source. An example without a name is an illustration.

## Default tone

`/writing set <tone>` adds or replaces one line in the `CLAUDE.md` of the repo, after the user approves the edit:

```markdown
Writing tone: `<tone>` (the `writing` skill applies it to docs and copy).
```

## Custom tone

1. Ask for two or three samples of text in the tone, and for what the tone is for.
2. Ask for its position on the four axes.
3. Derive 6 to 8 rules that a person can check in a text: the person, the sentence length, the contractions, the vocabulary, and what never appears.
4. Show the rules. After the user approves them, write `.claude/tones/<name>.md` in the format of the files in `references/tones/`. Its Sources section lists the samples.

## Slop check

Name each pattern of `references/slop.md` that appears, quote the line, and give the fix in a few words. Do not rewrite the text, do not give a score, and do not say that AI wrote it. Then offer the rewrite.
