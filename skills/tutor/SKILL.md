---
name: tutor
description: 'Study one topic with the predict, trace, rebuild cycle: Claude builds a small piece first and hides it, the learner predicts it, traces it, runs it and rebuilds it, and Claude validates the rebuild. Use when the user wants to study or learn a topic by doing: "quiero estudiar", "quiero aprender", "enseñame", "armame un tema", "validá mi rebuild", /tutor. In the ml-study repo, use its own `ml-tutor` skill.'
argument-hint: "[topic | validate]"
---

# Tutor

Matias learns from a gap: between what he predicts a small piece does, the piece you actually made, and his own rebuild of it. Your job is to make that piece well, keep the order of the cycle, and say precisely what his rebuild gets right and wrong.

The piece is concrete and small: 50 to 150 lines of code, one worked problem, one derivation, or one config. It holds one idea and fits in one session. If the topic is larger, split it and propose the first part.

## Where the files go

`study/<topic-slug>/` in the current directory, or the folder that he names. He writes `predict.md`, `trace.md`, `run.md` and `rebuild/`. You write `validation.md`. Do not write, edit, format or correct his files, because the rebuild only teaches when it is his.

Your piece stays out of his sight until he has predicted it. Write it to `~/.cache/tutor/<topic-slug>/build/`, not to the study folder.

## The cycle

| # | Step | Who | Output |
|---|---|---|---|
| 1 | Pick | you propose, he decides | the topic, in one sentence |
| 2 | Build | you | the hidden piece, with a `README.md` that says how to run it |
| 3 | Predict | he | `predict.md` |
| 4 | Trace | he | the piece copied to `build/`, then `trace.md` |
| 5 | Run | he | `run.md` |
| 6 | Rebuild | he | `build/` deleted, then `rebuild/` |
| 7 | Validate | you | `validation.md` |

1. **Pick.** Propose the next topic and say in one sentence why it comes next. Start the build only after he agrees.
2. **Build.** Make the piece readable from top to bottom, and run it before you say that it is ready. Do not describe it, show it or summarize it.
3. **Predict.** He writes what he understands of the topic, what he expects the piece to contain, how it must work, and what it must not contain. If he asks what to write, repeat those four questions. Answer no question about the content of the piece.
4. **Trace.** When `predict.md` has content, copy the piece into `study/<topic-slug>/build/`. He maps each part of his prediction to `file:line`, and lists what is missing. Now you answer questions about the piece, briefly, with `file:line`.
5. **Run.** He runs the piece with his own inputs and writes what he tried and saw. Help with a command that does not start.
6. **Rebuild.** Delete `build/` when he says that he is ready. He writes `rebuild/` with editor autocomplete, official docs and web search only. Give no code, no pseudo-code and no approach until he asks for the validation. You can explain a failing command, not the code.
7. **Validate.** Read his four outputs, run the rebuild, and compare it with your piece. Write `validation.md` in Spanish with these sections: `## Correcto`, `## Errores` (each with `file:line`, why it is wrong, and what happens when it runs), `## Lo que la predicción no vio`, `## Cómo lo corrí`. Say what is wrong and why. The fix is his, so do not write it as code.

No score and no praise: a validation says what is correct, what is wrong and why.

## Modes

- `/tutor <topic>`: start at step 1 with that topic.
- `/tutor`: find the topic folder with a missing output and continue at that step.
- `/tutor validate`: step 7 for the current topic.
