---
name: new-stage
description: Start a new research stage or track. Use when the user asks to begin a new analysis, model, data source or research question. Produces a design and the decisions that matter before any code.
---

Start a new stage: $ARGUMENTS

1. Read `docs/STATUS.md`, `docs/DECISIONS.md`, `docs/RESEARCH_PROTOCOL.md` and the findings in `docs/findings/` that bear on the question. Check what data already exists (`data/MANIFEST.md`, `configs/panel.yaml`).
2. Write a short design (in the chat, not a file yet):
   - the question and the decision it drives;
   - data we have and data we would need (source, history, as-of time, cost);
   - target, primary specification, baselines, metric and test;
   - a rough power estimate (effective observations, smallest detectable effect);
   - the fair test (development, test period run once, forward months);
   - the main ways we could fool ourselves, and the placebo tests against them.
3. Ask the user only the decisions that matter (usually 3 to 6), each with a recommendation. Do not ask what a sensible default settles; state the default instead.
4. After the answers: record them in `docs/DECISIONS.md` (dated), update `docs/STATUS.md`, and write the pre-registration with `/prereg`. Code starts only after the pre-registration is committed.
