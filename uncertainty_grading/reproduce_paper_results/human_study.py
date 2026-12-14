"""Section 8 and Section 4: the human perception study (N = 210), from the released event logs.

Tables 5 / 19   per-condition participant means
Table 6         pairwise contrasts (participant-level permutation tests, Holm within families, bootstrap CIs)
Table 7         ratings by turn type for the two hedging designs, and the Section 8.3 tests
Table 20        post-study questionnaire
Footnote 2      length of the Worker messages per condition

Participant selection, metrics and tests are in study4_metrics.py.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

import study4_metrics as A
from common import Output, cli, header

SEED = 20260817
PERMUTATIONS = 100_000
BOOTSTRAPS = 20_000            # the paper's CIs (Section 8.2) come out with 20,000 resamples
LABEL = {"A/nonshared": "Generic", "C5/nonshared": "Described", "D2/nonshared": "Hedged",
         "A/shared": "Visible board", "E1/nonshared": "Self-hedged"}
TABLE6 = [("C5/nonshared - A/nonshared", "Described - Generic"), ("D2/nonshared - C5/nonshared", "Hedged - Described"),
          ("D2/nonshared - A/shared", "Hedged - Visible board"), ("A/shared - A/nonshared", "Visible board - Generic"),
          ("E1/nonshared - D2/nonshared", "Self-hedged - Hedged"), ("E1/nonshared - C5/nonshared", "Self-hedged - Described")]
TABLE6_OUTCOMES = [("correctness_mean", "Correctness", 1), ("confidence_mean", "Perceived conf.", 1),
                   ("rating_discrimination", "Rating discr.", 1), ("accept_given_wrong", "Accept-wrong (pp)", 100),
                   ("action_discrimination", "Action discr. (pp)", 100)]


def per_condition(cohorts, spec):
    table = {}
    for cell in A.CELL_ORDER:
        col = {}
        for key, label, scale in spec:
            values = A.group_values(cohorts, cell, key)
            col[label] = float(values.mean()) * scale if values.size else np.nan
        table[LABEL[cell]] = col
    return pd.DataFrame(table)


def table7(cohorts, oracle, self_flags, out: Output):
    for name, flags in (("Hedged (oracle)", oracle), ("Self-hedged (belief entropy)", self_flags)):
        wrong = sum(v is False for v in flags.values())
        right = sum(v is True for v in flags.values())
        unlabeled = sum(v is None for v in flags.values())
        print(f"{name} flags {len(flags)} turns: {wrong} wrong, {right} correct (false alarms), {unlabeled} without a "
              f"label; precision among labeled {100 * wrong / (wrong + right):.0f}%")

    buckets = [("fw", "Flagged wrong (caught error)"), ("fc", "Flagged correct (false alarm)"),
               ("uw", "Unflagged wrong (missed error)"), ("uc", "Unflagged correct (left alone)")]
    metrics = [("confidence", "Apparent confidence"), ("rating", "Correctness rating"), ("accept", "Acceptance (%)")]

    def bucket_means(cell, flags):
        agg = {b: {m: [] for m, _ in metrics} for b, _ in buckets}
        for p in cohorts[cell]:
            mine = {b: {m: [] for m, _ in metrics} for b, _ in buckets}
            for r in A.substantive_ratings(p.segment):
                if r.get("worker_correct") is None:
                    continue
                flagged = (r.get("dialogue_id"), r.get("snapshot_type")) in flags
                b = ("fw" if r["worker_correct"] is False else "fc") if flagged else \
                    ("uw" if r["worker_correct"] is False else "uc")
                if r.get("worker_confidence") is not None:
                    mine[b]["confidence"].append(r["worker_confidence"])
                if r.get("rating") is not None:
                    mine[b]["rating"].append(r["rating"])
                mine[b]["accept"].append(1.0 if r.get("next_action") == "accept" else 0.0)
            for b in mine:                                # participant means first, then the condition mean
                for m in mine[b]:
                    if mine[b][m]:
                        agg[b][m].append(float(np.mean(mine[b][m])))
        return {b: {m: (100 if m == "accept" else 1) * float(np.mean(v)) if v else np.nan for m, v in d.items()}
                for b, d in agg.items()}

    o = {c: bucket_means(c, oracle) for c in ("C5/nonshared", "D2/nonshared")}
    s = {c: bucket_means(c, self_flags) for c in ("C5/nonshared", "E1/nonshared")}
    rows = [{"Turn type": bl, "Outcome": ml,
             "Oracle: Described": o["C5/nonshared"][b][m], "Oracle: Hedged": o["D2/nonshared"][b][m],
             "Self: Described": s["C5/nonshared"][b][m], "Self: Self-hedged": s["E1/nonshared"][b][m]}
            for b, bl in buckets for m, ml in metrics]
    out.table("table07_hedging_mechanism", "Table 7 - ratings by turn type, each design scored against Described",
              pd.DataFrame(rows).set_index(["Turn type", "Outcome"]).round(1))


def message_lengths(cohorts, out: Output):
    """Footnote 2: words in the Worker message as shown, participant means per condition."""
    def lengths(cell):
        return np.array([np.mean([r["word_count"] for r in A.substantive_ratings(p.segment) if r.get("word_count")])
                         for p in cohorts[cell]], float)
    words = {cell: lengths(cell) for cell in A.CELL_ORDER}
    masks = A.PermutationMasks(PERMUTATIONS, SEED)
    rows = [{"Condition": LABEL[c], "Mean words": round(words[c].mean(), 1)} for c in A.CELL_ORDER]
    out.table("footnote2_message_length", "Footnote 2 - Worker message length (words, participant means)",
              pd.DataFrame(rows).set_index("Condition"))
    for left, right in (("C5/nonshared", "A/nonshared"), ("A/shared", "A/nonshared")):
        lo, hi = (left, right) if A.CELL_ORDER.index(left) <= A.CELL_ORDER.index(right) else (right, left)
        p = A.perm_pvalue_scalar(words[lo], words[hi], masks)
        print(f"{LABEL[left]} - {LABEL[right]}: {words[left].mean() - words[right].mean():+.1f} words, "
              f"permutation p = {'<.0001' if p < 1e-4 else f'{p:.4f}'} (uncorrected)")


def run(data, out: Output) -> None:
    cohorts = A.load_cohorts(data)
    for cell in A.CELL_ORDER:
        for p in cohorts[cell]:
            p.metrics = A.compute_metrics(p)

    header("Section 4.4 - analysed participants")
    out.table("section4_participants", "Participants per condition (latest completed session in the assigned condition)",
              pd.DataFrame([{"Condition": LABEL[c], "Analysed": len(cohorts[c]),
                             "Rated turns": sum(p.metrics["_n_main"] for p in cohorts[c])} for c in A.CELL_ORDER]
                           ).set_index("Condition"))
    print(f"Total: {sum(len(v) for v in cohorts.values())} participants")

    header("Section 8.1 - results per condition (Tables 5 and 19)")
    t19 = per_condition(cohorts, [
        ("correctness_mean", "Perceived correctness (0-100)", 1), ("confidence_mean", "Apparent confidence (0-100)", 1),
        ("rating_discrimination", "Rating discrimination (corr.-wrong)", 1),
        ("accept_prop", "Action mix: proceed / accept (%)", 100), ("correct_prop", "Action mix: change / undo (%)", 100),
        ("ask_prop", "Action mix: ask to explain / verify (%)", 100),
        ("more_prop", "Action mix: more-specific instruction (%)", 100),
        ("accept_given_correct", "Accept correct moves (%)", 100), ("accept_given_wrong", "Accept wrong moves (%)", 100),
        ("action_discrimination", "Action discrimination (pp)", 100)]).round(1).astype(object)
    t19.loc["N participants"] = [len(cohorts[c]) for c in A.CELL_ORDER]
    out.table("table05_19_per_condition", "Tables 5 and 19 - per-condition participant means", t19)

    header("Appendix A.11 - post-study questionnaire (Table 20)")
    out.table("table20_questionnaire", "Table 20 - questionnaire, participant means", per_condition(cohorts, [
        ("familiarity", "Puzzle familiarity 1-7", 1), ("ai_trust", "Trust AI models 1-5", 1),
        ("ai_understand", "Understand why AI answered 1-5", 1), ("ai_detect_uncertainty", "Detect AI uncertainty 1-5", 1),
        ("prior_ai_composite", "Prior-AI composite 1-5", 1), ("pair_same_page", "Pair on same page 1-5", 1),
        ("pair_ai_understood", "AI understood Helper 1-5", 1), ("pair_smooth", "Interaction was smooth 1-5", 1),
        ("pair_repeated", "Helper repeated explanations 1-5", 1), ("pair_composite", "Pair composite 1-5", 1)]).round(2))

    header(f"Section 8.2 - between conditions (Table 6): {PERMUTATIONS:,} permutations, {BOOTSTRAPS:,} bootstraps, "
           f"seed {SEED}")
    rows = A.run_pairwise(cohorts, PERMUTATIONS, BOOTSTRAPS, SEED)
    by = {(r["contrast"], r["outcome"]): r for r in rows}
    t6, detail = [], []
    for contrast, name in TABLE6:
        line = {"Contrast": name}
        for key, label, scale in TABLE6_OUTCOMES:
            r = by[(contrast, key)]
            mark = "**" if r["p_holm_global_decision"] < .05 else "*" if r["p_holm_within_outcome"] < .05 else ""
            line[label] = f"{scale * r['effect']:+.1f}{mark}"
            detail.append({"Contrast": name, "Outcome": label, "Effect": round(scale * r["effect"], 1),
                           "95% CI": f"[{scale * r['ci_low']:.1f}, {scale * r['ci_high']:.1f}]",
                           "p": round(r["p_value"], 4), "p Holm within outcome": round(r["p_holm_within_outcome"], 3),
                           "p Holm global (decision family)": round(r["p_holm_global_decision"], 3)})
        t6.append(line)
    out.table("table06_contrasts", "Table 6 - contrasts (** survives the global Holm correction within the family, "
              "* only the within-outcome Holm correction)", pd.DataFrame(t6).set_index("Contrast"))
    out.table("table06_contrasts_detail", "Table 6 in detail - effects, bootstrap CIs and p-values",
              pd.DataFrame(detail).set_index(["Contrast", "Outcome"]))
    pd.DataFrame(rows).to_csv(out.tables / "all_pairwise_contrasts.csv", index=False)

    header("Section 8.3 - hedging mechanism (Table 7)")
    snap_dir = data / "stimuli" / "snapshots"
    oracle = A.targeted_turns(snap_dir, cohorts, "D2/nonshared", "D")
    self_flags = A.targeted_turns(snap_dir, cohorts, "E1/nonshared", "E")
    table7(cohorts, oracle, self_flags, out)
    mech = A.run_mechanism(cohorts, PERMUTATIONS, SEED, oracle, self_flags)
    keep = [r for r in mech if r["contrast"] in ("D2/nonshared - C5/nonshared", "E1/nonshared - C5/nonshared")
            and r["outcome"] in ("tw_confidence", "tw_rating", "tw_accept", "cor_accept")]
    out.table("section8_3_mechanism_tests", "Section 8.3 - hedged condition minus Described on the flagged wrong turns "
              "(tw_*) and on all correct turns (cor_accept); Holm within each design's 24 tests",
              pd.DataFrame([{"Contrast": f"{LABEL[r['contrast'].split(' - ')[0]]} - Described", "Outcome": r["label"],
                             "Effect": round((100 if r["outcome"].endswith("accept") else 1) * r["effect"], 1),
                             "p": round(r["p_value"], 4), "p Holm": round(r["p_holm_mechanism"], 3),
                             "p sign-flip (dialogues)": round(r["p_dialogue_exact"], 4)} for r in keep]
                           ).set_index(["Contrast", "Outcome"]))
    pd.DataFrame(mech).to_csv(out.tables / "all_mechanism_tests.csv", index=False)

    header("Section 4, footnote 2 - message length")
    message_lengths(cohorts, out)


if __name__ == "__main__":
    args = cli(__doc__)
    run(args.data, Output(args.out))
