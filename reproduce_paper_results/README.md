# Reproducing "A Benchmark to Assess Common Ground in Human–AI Collaboration"

One script recomputes every figure and statistic of the user study in Poelitz, Doshi-Velez and Lindley,
[arXiv:2602.21337](https://arxiv.org/abs/2602.21337), from the released, de-identified study data. No new study or LLM
calls are needed.

## Run

First [extract the included dataset ZIP](../data/README.md#getting-the-data).
From the repository root, using a separate Python 3.12 virtual environment for this paper:

```shell
python -m pip install -r reproduce_paper_results/requirements.txt
python reproduce_paper_results/reproduce_benchmark.py
```

The default input is [all_results.json](../data/puzzle_study/all_results.json) (40 sessions: 10 per role × view).
Use `--data <file>` to override it. The grounding-act labels are read from
`grounding_acts.json` next to it (or `--grounding <file>`); if that file is missing, Figs. 15–16 and their tests are
skipped. On first use, NLTK downloads its English tokenizer and tagger resources if not already installed.
Outputs go to `results/` next to the script, or to `--out <folder>`.

## Output

| File | Paper |
|---|---|
| `fig4a_age_group.png`, `fig4b_ai_interaction_frequency.png` | Fig. 4, participants |
| `fig5a/b_task_performance_*.png` | Fig. 5, exact matches per trial |
| `fig6_total_communication.png` | Fig. 6, words per trial and session |
| `fig9a_human_helper_words.png`, `fig9b_ai_helper_words.png` | Fig. 9, Helper words per trial |
| `fig12*_reference_types_*.png`, `fig13*_…` | Figs. 12–13, reference types |
| `fig15*_grounding_acts_*.png`, `fig16*_…` | Figs. 15–16, grounding acts |
| `results.md`, `results.csv` | every test, next to the value reported in the paper, with notes |

## What is computed, and from what

| Analysis | Input | Method |
|---|---|---|
| Participants | `demographics`: separate category counts for all 40 respondents | Gender totals and percentages by age group and AI interaction frequency (Fig. 4) |
| Task performance | `task_performance`: a cached GPT-5 judgement of each final board vs. its target | GEE (binomial, logit), `success ~ view * trial`, Wald tests |
| Communication effort | `conversations` | words per trial; Mann–Whitney U between views; linear mixed model `words ~ trial` (random intercept per session) per view |
| Reference types and vocabulary | `conversations` | NLTK noun-phrase chunking plus rules (definite / indefinite description, identifier); mixed models per view |
| Grounding acts | `grounding_acts.json`: GPT-5.2 labels per message (Presentation, Clarification, Correction/Repair, Acceptance, Followup) | counts per trial; mixed models per view; Mann–Whitney U between views |

F statistics are reported as in the paper: F(1, df) = z² of the trial slope, with df = observations − fixed effects −
sessions.

## Differences from the paper

All reported statistics are reproduced; `results.md` notes where the paper's text deviates:

- **Task performance.** The paper's χ²(1) = 11.57 included the four sessions that every other analysis excludes
  (reproduced exactly with all 44 sessions). With the 40 analysed sessions the view effect is χ²(1) = 9.05, p = 0.003.
- **Vocabulary.** The paper's notebook added the four excluded sessions as all-zero rows and dropped the few messages
  that had no LLM annotation (giving F = 12.29). Computed cleanly on the 40 sessions, the joint vocabulary still shrinks
  significantly in the shared view only (F = 13.03, p < 0.001), and so does the length of joint noun phrases (F = 4.08,
  p = 0.048).
- **Grounding acts.** U = 612.5 (AI Worker) is the test on Presentations, and U = 433.0 (human Helper) the test on
  Corrections (repairs); the text describes both as clarifications and repairs. The AI Worker's clarifications are also
  lower without a shared view (U = 549.5, p = 0.004). The human Worker's decrease of clarifications, F(1, 28) = 9.4, is
  in the non-shared view, not the shared view.
- **p-values.** A few p-values in the paper are rounded down: AI Helper words in the non-shared view, F = 3.91, p = 0.058
  (paper: p < 0.05); human Helper definite descriptions, p = 0.002 (paper: p < 0.001); AI Worker definite descriptions,
  p = 0.0009 (paper: p < 0.0001).
- **Figures.** The data plotted are identical; styling (fonts, titles) differs slightly.
