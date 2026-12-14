# Reproducing "Referential Uncertainty in Human–AI Collaboration"

These scripts recompute the experimental results of

> Poelitz, Doshi-Velez and Lindley. *Referential Uncertainty in Human–AI Collaboration.* arXiv:2609.39518, 2026.

from the public data release alone. No model is called and no new data is collected: the model experiments use the
model outputs cached in the release, and the human study uses the released event logs.

## Run

First [extract the included dataset ZIP](../../data/README.md#getting-the-data).
From the repository root, using a separate Python 3.12 virtual environment for this paper:

```shell
python -m pip install -r uncertainty_grading/reproduce_paper_results/requirements.txt
python uncertainty_grading/reproduce_paper_results/reproduce_all.py
```

The default input is the repository's [data release](../../data/README.md). Use `--data <release folder>` to select
another copy. Outputs go to `results/` next to the scripts, or to `--out <folder>`:

- `tables/*.csv`: numerical tables, including the data behind the composition figures.
- `figures/*.pdf`: eight figures.
- `report.txt`: the printed report.

The three parts also run on their own, with the same options: `dataset.py`, `model_experiments.py` and
`human_study.py`. Participant selection, hedge comparisons, and statistical tests are included in
`study4_metrics.py`. Table 3 reconstructs the seeded competitor positions without rendering boards.

## What is reproduced

| Paper | Script | Output |
|---|---|---|
| Table 8 (dataset) | `dataset.py` | `table08_dataset` |
| Section 5: Tables 2, 9, 10; Fig. 2; Table 4, row "All turns" | `model_experiments.py` | `table02_signals`, `table09_signals_ci`, `table10_auroc_pairs`, `fig02_reliability` |
| Section 6.1: Table 11; Fig. 9 | `model_experiments.py` | `table11_modality`, `fig09_modality` |
| Section 6.2: Table 14; Figs. 3, 11 | `model_experiments.py` | `table14_specificity_trend`, `fig03_levels_image`, `fig11_levels_text` |
| Section 6.3: Tables 3, 15; Figs. 4, 13 | `model_experiments.py` | `table03_peak_relocation`, `table15_confusability_trend`, `fig04_boards_image`, `fig13_boards_text` |
| Section 7.1: Tables 16, 17; Fig. 5 | `model_experiments.py` | `table16_clarification_rate`, `table17_clarification_targeting`, `fig05_clarification` |
| Section 7.2: Table 18; Fig. 6 | `model_experiments.py` | `table18_trigger`, `fig06_trigger` |
| Section 4.4: participants per condition | `human_study.py` | `section4_participants` |
| Section 8.1: Tables 5, 19 | `human_study.py` | `table05_19_per_condition` |
| Section 8.2: Table 6 and the CIs and p-values in the text | `human_study.py` | `table06_contrasts`, `table06_contrasts_detail`, `all_pairwise_contrasts` |
| Section 8.3: Table 7 and the p-values in the text | `human_study.py` | `table07_hedging_mechanism`, `section8_3_mechanism_tests`, `all_mechanism_tests` |
| Table 20 (questionnaire) | `human_study.py` | `table20_questionnaire` |
| Footnote 2 (message length) | `human_study.py` | `footnote2_message_length` |

The CSV behind each composition figure (Figs. 3, 4, 11, 13) is written next to the tables. Figs. 1, 7, 8, 10, 12 and
14 illustrate the task, prompts and interface and contain no results.

The intended piece of each turn (the correctness target throughout) is read from `ground_truth_piece` in the released
dialogues. Random procedures use fixed seeds (20260817), so repeated runs give identical numbers.

## What is not reproduced, and where the output differs from the paper

- **Participant demographics and completion time (Section 4.4)**: gender, age, the returned, timed-out and rejected
  submissions and the median completion time come from the Prolific exports, which are not released.
- **The Self-hedged threshold τ = 1.34 nats and Table 4, row "Study turns"**: these need GPT-4.1's beliefs on the
  rated study turns, which are not in the release. Which turns carry a hedge is in the released stimuli, so all
  Self-hedged results are reproduced.
- **Footnote 2**: the word counts and the Described − Generic difference are reproduced; the Holm-corrected p = .53
  for Generic vs Visible board is not (the uncorrected permutation p is printed instead).
- **AUROC**: to reproduce the published tables, the model analyses retain the original ordinal ranking of tied
  scores rather than replacing ties with their average rank.
- **Bootstrap resamples**: Appendix A.6 states 10,000 resamples for the human-study CIs; the reported CIs are those of
  20,000 resamples, which these scripts use.
- **Table 7 caption**: each design also flags one rated turn without a correctness label. The precision (100%, 69%)
  is computed over the labelled flagged turns.
- **Table 17**: the paper matched the recorded Worker's outcome to the replayed turns by a message index that does not
  merge consecutive Worker messages at puzzle boundaries, while the replays do. After a session's first such merge the
  indices drift, so many turns are dropped or matched to a neighbouring turn. `table17_clarification_targeting`
  reproduces the published table; `table17_clarification_targeting_aligned` matches the turns correctly.
