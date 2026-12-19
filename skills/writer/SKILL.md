---
name: writer
description: 'Turn a vague topic and a wanted output (an article, a summary, a guide, a report) into one finished Markdown file: research the topic, interview the user about scope, audience, depth and angle with what the research found, write with the `writing` skill in the tone that the user chooses, and deliver a `.md` file with its sources. Use when the user asks for a piece about a topic: "write an article about", "summarize what is known about", "make a guide on", "escribime un artículo sobre", "armame una guía de", "haceme un resumen de", /writer. Not for an edit of a text that exists (use `writing`), and not for the docs of the code in a repo.'
argument-hint: "<topic> [wanted output]"
---

# Writer

The input is a topic and the output that the user wants. A vague input does not tell you the audience, the scope or the angle. Do not assume them: research first, then ask.

If the topic is missing, ask for it and stop. If the wanted output is missing, it is the first question of step 2.

Work the steps in order. Do not write the piece before the user confirms the brief of step 2.

## 1. Research the topic

The goal of this step is a map that lets you ask good questions. It is not the research for the full piece.

1. Restate the topic in one sentence, and list what the input leaves open.
2. Search the web, and the repo if the topic touches it. Prefer primary sources. If the search is wide, send one sub-agent for each sub-question.
3. Keep a source list: URL, title, publisher, date, and the facts that you took from each one. Open each page. A fact that you did not find in an opened source is "unverified".
4. Show the user the map in 10 lines or less: the sub-topics, the possible angles, what the sources dispute, what is recent, and what you could not find.

## 2. Interview the user

Call the Skill tool with "grilling", and say that writer is the caller. The open decisions are the brief:

- **Output:** the type (article, summary, guide, report) and the length.
- **Audience:** who reads it and what they know already.
- **Scope:** the sub-topics of the map that go in, and the ones that stay out.
- **Depth:** an overview, a working knowledge, or an expert level.
- **Angle:** a neutral survey, or a position that the piece defends.
- **Tone:** one tone of the `writing` skill. Offer the three that fit the output and the audience.
- **Language** of the piece.
- **Sources:** sources that the user requires or refuses, and how to cite them.
- **File:** the path of the `.md` file. The default is `docs/<slug>.md` if the repo has `docs/`, and `<slug>.md` in the current directory if it does not.

Each question offers options that come from the map, with your recommendation. Do not ask what the input or the research answers already.

The interview ends with the brief in 10 lines or less. Wait for the user to confirm it.

## 3. Close the gaps

1. Research only what the brief needs and step 1 did not cover. Add each new source to the source list.
2. Write the outline: each heading, with one line for its claim and the source of that claim.
3. If the piece has more than 1000 words, show the outline and wait for the approval of the user.

## 4. Write with `writing`

Call the Skill tool with "writing" and the tone of the brief. Write the piece from the outline under its procedure: the tone file, the slop catalogue, then the check against both.

- Each claim comes from the source list. Do not invent a number, a quote or a source.
- Remove an unverified claim, or mark it as unverified in the text.
- The scope of the brief is a limit. Do not add a sub-topic that the user left out.

## 5. Deliver the file

1. Write the piece to the path of the brief. If a file exists at that path, ask before you replace it.
2. The file has a title, the body, and a `## Sources` section with one link for each source that the text uses.
3. Report the path, the word count, the tone, each claim that stays unverified, and one next action. Do not paste the full text in the reply.
