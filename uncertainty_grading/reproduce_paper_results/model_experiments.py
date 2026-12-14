"""Sections 5-7: the models' referential uncertainty, computed from the cached model outputs in model_outputs/.

Section 5   Tables 2, 9, 10 and Fig. 2   raw vs temperature-scaled log-probs vs elicited belief (GPT-4.1)
Section 6.1 Table 11 and Fig. 9          image vs text context
Section 6.2 Table 14 and Figs. 3, 11     instruction specificity L1 -> L4
Section 6.3 Tables 3, 15 and Figs. 4, 13 board confusability B1 -> B2
Section 7.1 Tables 16, 17 and Fig. 5     clarification questions
Section 7.2 Table 18 and Fig. 6          belief entropy as a question / hedge trigger
"""
from __future__ import annotations

import hashlib
import json
import random

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import statsmodels.formula.api as smf  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402
from scipy.stats import binomtest, fisher_exact, mannwhitneyu, pointbiserialr, rankdata, wilcoxon  # noqa: E402

from common import (MODELS, NCLS, Output, auroc, belief_entropy, brier, cli, ece,  # noqa: E402
                    concatenated_session, ground_truth, header, holm, is_action, load_jsonl, piece_logprobs,
                    session_files)

MODALITIES = ("image", "text")
SEED = 20260817
N_BOOT = 20000


class ModelOutputs:
    """Per-turn frames built from model_outputs/, scored against the intended pieces in the released dialogues."""

    def __init__(self, data):
        self.data, self.dir = data, data / "model_outputs"
        self.gt = {m: ground_truth(data, m) for m in MODALITIES}
        self._cache = {}

    def rows(self, name):
        if name not in self._cache:
            self._cache[name] = load_jsonl(self.dir / name)
        return self._cache[name]

    def replay(self, model, modality="image"):
        """The replayed original turns: response, placement, belief entropy, correctness vs the intended piece."""
        gt, out = self.gt[modality], []
        for r in self.rows(f"study3_single_prompt_unc{'_text' if modality == 'text' else ''}__{model}.jsonl"):
            key = (r["dialogue_id"], r["turn_index"])
            sel, g = r.get("selected_piece_id"), gt.get(key)
            asked = int(not is_action(r.get("new_response", "")))
            out.append({"model": MODELS[model], "modality": modality, "did": key[0], "t": key[1],
                        "asked": asked, "acted": 1 - asked, "belief": r.get("belief_distribution"),
                        "belief_H": belief_entropy(r.get("belief_distribution")), "selected": sel, "gt": g,
                        "correct": np.nan if (sel is None or g is None) else float(sel == g)})
        return pd.DataFrame(out)

    def replay_all(self, modality="image"):
        return pd.concat([self.replay(m, modality) for m in MODELS], ignore_index=True)

    def manipulated(self, mode, model, modality="image"):
        """Turns with a rewritten instruction (mode 'gradient') or a recomposed board (mode 'board')."""
        out = []
        for r in self.rows(f"study2_sp_{mode}{'_text' if modality == 'text' else ''}__{model}.jsonl"):
            sel, tgt = r.get("selected_piece_id"), r.get("target_piece")
            out.append({"model": MODELS[model], "modality": modality, "level": r.get("level"),
                        "board": r.get("ambiguity"), "did": r.get("dialogue_id"), "t": r.get("turn_index"),
                        "asked": int(sel is None), "acted": int(sel is not None),
                        "belief_H": belief_entropy(r.get("belief_distribution")), "selected": sel, "gt": tgt,
                        "correct": np.nan if (sel is None or tgt is None) else float(sel == tgt)})
        return pd.DataFrame(out)

    def manipulated_all(self, mode, modality="image"):
        return pd.concat([self.manipulated(mode, m, modality) for m in MODELS], ignore_index=True)


def pfmt(p):
    return "<.001" if p < .001 else f"{p:.3f}"


def ci_str(boot, fmt="+.3f"):
    lo, hi = np.percentile(boot, [2.5, 97.5])
    return f"[{lo:{fmt}}, {hi:{fmt}}]"


# =====================================================================================================================
# Section 5 - calibration of the three confidence signals (GPT-4.1, image, original instructions)
# =====================================================================================================================

def softmax_present(lp, T):
    """Softmax over the pieces present among the top-20 tokens only."""
    keys = sorted(lp)
    s = np.array([lp[k] for k in keys], float) / T
    e = np.exp(s - s.max())
    return dict(zip(keys, e / e.sum()))


def reliability(conf, correct, bins=10):
    conf, correct = np.asarray(conf, float), np.asarray(correct, float)
    edges, xs, ys = np.linspace(0, 1, bins + 1), [], []
    for lo, hi in zip(edges[:-1], edges[1:]):
        sel = (conf >= lo) & (conf < hi) if hi < 1 else (conf >= lo) & (conf <= hi)
        if sel.sum():
            xs.append(conf[sel].mean())
            ys.append(correct[sel].mean())
    return xs, ys


def section5(mo: ModelOutputs, out: Output):
    header("Section 5 - raw log-prob vs calibrated log-prob vs elicited belief (Tables 2, 9, 10; Fig. 2)")
    rows, lps = [], []
    for r in mo.rows("precision_experiment_results_confidence_before_L0_image.jsonl"):
        sel, tgt = r.get("selected_piece_id"), r.get("target_piece")
        if not is_action(r.get("gpt_response", "")) or tgt is None or sel is None:
            continue
        lp, bd = piece_logprobs(r.get("top_logprobs")), r.get("belief_distribution")
        lps.append((lp, sel))
        rows.append({"raw": softmax_present(lp, 1.0).get(sel, np.nan) if lp else np.nan,
                     "belief": float(bd.get(str(sel), bd.get(sel, 0.0))) if bd else np.nan,
                     "correct": float(sel == tgt)})
    S = pd.DataFrame(rows)

    def calibrated(T):
        return np.array([softmax_present(lp, T).get(sel, np.nan) if lp else np.nan for lp, sel in lps])
    grid = np.arange(1.0, 40.1, 0.5)                    # one global temperature, fitted by ECE of the placed piece
    t_star = float(grid[int(np.argmin([ece(calibrated(T), S["correct"]) for T in grid]))])
    S["calibrated"] = calibrated(t_star)
    signals = [("Raw log-prob", "raw"), (f"Calibrated log-prob (T*={t_star:g})", "calibrated"),
               ("Elicited belief", "belief")]
    print(f"n = {len(S)} committed placements with an intended piece; fitted temperature T* = {t_star:g}")

    S = S.dropna().reset_index(drop=True)
    y = S["correct"].to_numpy()
    out.table("table02_signals", "Table 2 - three confidence signals for the same GPT-4.1 placements",
              pd.DataFrame([{"signal": n, "Acc. (%)": round(100 * y.mean(), 2), "Mean conf.": round(S[c].mean(), 3),
                             "AUROC": round(auroc(S[c], y), 3), "ECE": round(ece(S[c], y), 3),
                             "Brier": round(brier(S[c], y), 3)} for n, c in signals]).set_index("signal"))

    rng = np.random.default_rng(SEED)
    idx = rng.integers(0, len(S), size=(N_BOOT, len(S)))      # shared resamples, so the AUROC contrasts are paired
    conf = {c: S[c].to_numpy() for _, c in signals}
    boot = {c: {k: np.empty(N_BOOT) for k in ("auroc", "over", "ece", "brier")} for _, c in signals}
    for j in range(N_BOOT):
        yy = y[idx[j]]
        for _, c in signals:
            cc = conf[c][idx[j]]
            boot[c]["auroc"][j], boot[c]["over"][j] = auroc(cc, yy), cc.mean() - yy.mean()
            boot[c]["ece"][j], boot[c]["brier"][j] = ece(cc, yy), brier(cc, yy)
    t9 = []
    for name, c in signals:
        cc, b = conf[c], boot[c]
        p = mannwhitneyu(cc[y == 0], cc[y == 1], alternative="two-sided").pvalue
        t9.append({"signal": name, "Mean conf.": f"{cc.mean():.3f}",
                   "Overconfidence": f"{cc.mean() - y.mean():+.3f} {ci_str(b['over'])}",
                   "AUROC": f"{auroc(cc, y):.3f} {ci_str(b['auroc'], '.2f')}", "p vs .5 (Mann-Whitney)": f"{p:.1e}",
                   "ECE": f"{ece(cc, y):.3f} {ci_str(b['ece'], '.2f')}",
                   "Brier": f"{brier(cc, y):.3f} {ci_str(b['brier'], '.2f')}"})
    out.table("table09_signals_ci", f"Table 9 - with 95% bootstrap CIs ({N_BOOT:,} resamples)",
              pd.DataFrame(t9).set_index("signal"))

    t10, praw = [], []
    for a, b in [(2, 1), (2, 0), (0, 1)]:               # belief - calibrated, belief - raw, raw - calibrated
        (na, ca), (nb, cb) = signals[a], signals[b]
        d = boot[ca]["auroc"] - boot[cb]["auroc"]
        p = min(1.0, 2 * min((d <= 0).mean(), (d >= 0).mean()))
        praw.append(p)
        t10.append({"comparison": f"{na} - {nb}", "dAUROC": f"{auroc(conf[ca], y) - auroc(conf[cb], y):+.3f}",
                    "95% CI": ci_str(d), "p (bootstrap)": round(p, 2)})
    t10 = pd.DataFrame(t10).set_index("comparison")
    t10["p (Holm, 3 tests)"] = holm(praw).round(2)
    out.table("table10_auroc_pairs", "Table 10 - pairwise AUROC differences (paired bootstrap)", t10)

    fig, ((axL, axB), (axLh, axBh)) = plt.subplots(2, 2, figsize=(11, 7), sharex="col",
                                                   gridspec_kw={"height_ratios": [3, 1.5]})
    for ax, sig, title in [(axL, signals[:2], "Log-prob probabilities (top-20 tokens)"),
                           (axB, signals[2:], "Elicited belief (LLM-reported, all 24 pieces)")]:
        ax.plot([0, 1], [0, 1], "k:", alpha=.6, label="ideal (perfect calibration)")
        for name, c in sig:
            ax.plot(*reliability(S[c], y), "o-", label=name.lower())
        ax.set_ylim(0, 1)
        ax.set_title(title)
        ax.legend(fontsize=8, loc="upper left")
    axL.set_ylabel("Empirical accuracy")
    bins = np.linspace(0, 1, 21)
    for axh, c, name in [(axLh, "calibrated", "(calibrated) log-probs"), (axBh, "belief", "reported piece probs")]:
        axh.hist(S.loc[S.correct == 1, c], bins=bins, alpha=0.6, color="#2c7fb8", label="correct placement")
        axh.hist(S.loc[S.correct == 0, c], bins=bins, alpha=0.6, color="#d95f0e", label="wrong placement")
        axh.axvline(0.5, color="k", ls="--", lw=1, alpha=.7)
        axh.set_xlim(0, 1)
        axh.set_xlabel(f"Confidence on placed piece - {name}")
    axLh.hist(S["raw"], bins=bins, histtype="step", color="gray", lw=1.3, label="raw (uncalibrated)")
    axLh.legend(fontsize=8)
    axBh.legend(fontsize=8)
    axLh.set_ylabel("# placements")
    out.figure(fig, "fig02_reliability.pdf")


# =====================================================================================================================
# Section 6 - what moves the elicited uncertainty
# =====================================================================================================================

LEVELS = ["L1_overspecified", "L2_feature_rich", "L0_baseline", "L3_single_feature", "L4_vague"]   # increasing vagueness
LEVEL_SHORT = {"L1_overspecified": "L1", "L2_feature_rich": "L2", "L0_baseline": "L0", "L3_single_feature": "L3",
               "L4_vague": "L4"}
BOARDS = ["B4_offtarget_cluster", "B0_baseline", "B3_confusable"]             # increasing confusability
BOARD_SHORT = {"B4_offtarget_cluster": "B1", "B0_baseline": "B0", "B3_confusable": "B2"}   # names used in the paper
SEG_COLOR = {"Correct": "#2ca25f", "Wrong": "#e6550d", "No-action": "#4292c6"}
LINE_STYLE = {"GPT-4.1": ("#6a3d9a", "o-"), "GPT-5": ("#e7298a", "s--"), "GPT-5.5": ("#333333", "^-.")}


def composition(frame, cond, order):
    """Share of all target turns that are correct / wrong placements / no placement, and mean belief entropy."""
    rows = []
    for name in MODELS.values():
        for c in order:
            s = frame[(frame.model == name) & (frame[cond] == c)]
            if len(s):
                rows.append({"model": name, cond: c, "n": len(s), "Correct": 100 * (s.correct == 1).mean(),
                             "Wrong": 100 * (s.correct == 0).mean(), "No-action": 100 * s.correct.isna().mean(),
                             "belief_H": s.belief_H.mean()})
    return pd.DataFrame(rows)


def composition_figure(comp, cond, order, labels, baseline=None, figsize=(15, 3.4)):
    fig, axes = plt.subplots(1, 4, figsize=figsize, gridspec_kw={"width_ratios": [1, 1, 1, 1.3]})
    x = np.arange(len(order))
    for ax, name in zip(axes[:3], MODELS.values()):
        s = comp[comp.model == name].set_index(cond).reindex(order)
        bottom = np.zeros(len(order))
        for seg in SEG_COLOR:
            vals = s[seg].to_numpy()
            ax.bar(x, vals, bottom=bottom, width=0.82, color=SEG_COLOR[seg], edgecolor="white", linewidth=0.6)
            for xi, v, b0 in zip(x, vals, bottom):
                if v >= 4:
                    ax.text(xi, b0 + v / 2, f"{v:.0f}", ha="center", va="center", fontsize=7, color="white",
                            fontweight="bold")
            bottom += vals
        if baseline in order:
            ax.axvline(order.index(baseline), color="k", ls="--", lw=1, alpha=.45)
        ax.set_xticks(x)
        ax.set_xticklabels(labels)
        ax.set_ylim(0, 100)
        ax.set_title(name)
        if ax is not axes[0]:
            ax.tick_params(labelleft=False)
    axes[0].set_ylabel("Response distribution (%)")
    for name in MODELS.values():
        s = comp[comp.model == name].set_index(cond).reindex(order)
        color, style = LINE_STYLE[name]
        axes[3].plot(x, s["belief_H"], style, color=color, label=name)
    if baseline in order:
        axes[3].axvline(order.index(baseline), color="k", ls="--", lw=1, alpha=.45)
    axes[3].set_xticks(x)
    axes[3].set_xticklabels(labels)
    axes[3].set_ylabel("Belief entropy (nats)")
    axes[3].set_title("Belief entropy")
    axes[3].legend(fontsize=8)
    handles = [Patch(facecolor=SEG_COLOR[k], edgecolor="white", label=k) for k in SEG_COLOR]
    if baseline in order:
        handles.append(Line2D([0], [0], color="k", ls="--", lw=1, alpha=.6, label=f"baseline ({labels[order.index(baseline)]})"))
    fig.tight_layout(rect=[0, 0.09, 1, 1])
    fig.legend(handles=handles, loc="lower center", ncol=len(handles), bbox_to_anchor=(0.5, 0.005), fontsize=8)
    return fig


def trend(long, cond, order):
    """Per model: slope per step along the ordered axis, dialogue-clustered SEs. Accuracy and coverage are linear
    probability models (pp/step), belief entropy is OLS (nats/step)."""
    pos = {c: i for i, c in enumerate(order)}
    rows = []
    for name in MODELS.values():
        s = long[(long.model == name) & long[cond].isin(order)].copy()
        s["_x"] = s[cond].map(pos).astype(float)
        for outcome, y, sub, scale in [("Accuracy (pp/step)", "correct", s[s.correct.notna()], 100.),
                                       ("Coverage (pp/step)", "committed", s, 100.),
                                       ("Entropy (nats/step)", "belief_H", s[s.belief_H.notna()], 1.)]:
            r = smf.ols(f"{y} ~ _x", data=sub).fit(cov_type="cluster", cov_kwds={"groups": sub["did"]})
            lo, hi = r.conf_int().loc["_x"] * scale
            fmt = ".1f" if scale == 100 else ".3f"
            rows.append({"Model": name, "outcome": outcome,
                         "slope [95% CI]": f"{scale * r.params['_x']:+{fmt}} [{lo:+{fmt}}, {hi:+{fmt}}]",
                         "t": round(r.tvalues["_x"], 1), "p": pfmt(r.pvalues["_x"]), "n_dialogues": sub["did"].nunique()})
    return pd.DataFrame(rows)


def trend_table(frames):
    """One row per model and modality: slope [95% CI] and p for accuracy, coverage and belief entropy."""
    t = pd.concat([trend(*args).assign(Modality=mod) for mod, args in frames.items()])
    rows = []
    for (model, mod), g in t.groupby(["Model", "Modality"], sort=False):
        row = {"Model": model, "Modality": mod}
        for _, r in g.iterrows():
            row[r["outcome"]], row[f"p {r['outcome'].split(' ')[0].lower()}"] = r["slope [95% CI]"], r["p"]
        rows.append(row)
    return pd.DataFrame(rows).sort_values(["Model", "Modality"]).set_index(["Model", "Modality"])


def section6(mo: ModelOutputs, out: Output):
    header("Section 6.1 - context modality, image vs text (Table 11; Fig. 9)")
    rows = []
    for key, name in MODELS.items():
        di = mo.replay(key, "image").set_index(["did", "t"])
        dt = mo.replay(key, "text").set_index(["did", "t"])
        common = di.index.intersection(dt.index)
        di, dt = di.loc[common], dt.loc[common]
        ti, tt = di["gt"].notna(), dt["gt"].notna()
        both = ti & tt & di["correct"].notna() & dt["correct"].notna()
        ci, ct = (di.loc[both, "correct"] == 1).to_numpy(), (dt.loc[both, "correct"] == 1).to_numpy()
        b, c = int((ci & ~ct).sum()), int((~ci & ct).sum())
        hi, ht = di["belief_H"].to_numpy(), dt["belief_H"].to_numpy()
        ok = ~np.isnan(hi) & ~np.isnan(ht)
        diff = hi[ok] - ht[ok]
        nz = diff[diff != 0]
        rk = rankdata(np.abs(nz))
        rows.append({"Model": name,
                     "On-action acc. img -> txt (%)": f"{100 * di.loc[ti, 'correct'].mean():.1f} -> "
                                                       f"{100 * dt.loc[tt, 'correct'].mean():.1f}",
                     "McNemar p": f"{binomtest(min(b, c), b + c, 0.5).pvalue:.1e}",
                     "No-action img -> txt (%)": f"{100 * di.loc[ti, 'correct'].isna().mean():.1f} -> "
                                                  f"{100 * dt.loc[tt, 'correct'].isna().mean():.1f}",
                     "Belief entropy img -> txt (nats)": f"{hi[ok].mean():.2f} -> {ht[ok].mean():.2f}",
                     "r (rank-biserial)": f"{(rk[nz > 0].sum() - rk[nz < 0].sum()) / rk.sum():+.2f}",
                     "Wilcoxon p": f"{wilcoxon(hi[ok], ht[ok]).pvalue:.1e}"})
    out.table("table11_modality", "Table 11 - image vs text, paired within model", pd.DataFrame(rows).set_index("Model"))
    both_modalities = pd.concat([mo.replay_all(m) for m in MODALITIES], ignore_index=True)
    both_modalities = both_modalities[both_modalities["gt"].notna()]
    out.figure(composition_figure(composition(both_modalities, "modality", list(MODALITIES)), "modality",
                                  list(MODALITIES), list(MODALITIES), figsize=(12, 3.4)), "fig09_modality.pdf")

    header("Section 6.2 - instruction specificity L1 (over-specified) -> L4 (vague) (Table 14; Figs. 3, 11)")
    grad = {}
    for mod in MODALITIES:
        base = mo.replay_all(mod).assign(level="L0_baseline")
        d = pd.concat([base, mo.manipulated_all("gradient", mod)], ignore_index=True)
        d = d[d["gt"].notna()].copy()
        d["committed"] = d["correct"].notna().astype(int)
        grad[mod] = d
        comp = composition(d, "level", LEVELS)
        out.table(f"fig{'03' if mod == 'image' else '11'}_levels_{mod}",
                  f"Fig. {'3' if mod == 'image' else '11'} data - outcome composition (%) and belief entropy by level, {mod}",
                  comp.assign(level=comp.level.map(LEVEL_SHORT)).set_index(["model", "level"]).round(2))
        out.figure(composition_figure(comp, "level", LEVELS, [LEVEL_SHORT[v] for v in LEVELS], "L0_baseline"),
                   f"fig{'03' if mod == 'image' else '11'}_levels_{mod}.pdf")
    out.table("table14_specificity_trend", "Table 14 - linear trend per step L1 -> L2 -> L0 -> L3 -> L4",
              trend_table({mod: (grad[mod], "level", LEVELS) for mod in MODALITIES}))

    header("Section 6.3 - board confusability B1 (distinct) -> B0 (original) -> B2 (confusable) (Tables 15, 3; Figs. 4, 13)")
    boards = {}
    for mod in MODALITIES:
        comp_boards = mo.manipulated_all("board", mod)
        parts = [comp_boards[comp_boards.board.isin(["B3_confusable", "B4_offtarget_cluster"])]]
        for key, name in MODELS.items():                # B0 = the original board, on the turns the boards were made for
            turns = set(zip(comp_boards.loc[comp_boards.model == name, "did"], comp_boards.loc[comp_boards.model == name, "t"]))
            real = mo.replay(key, mod)
            parts.append(real[[k in turns for k in zip(real.did, real.t)]].assign(board="B0_baseline"))
        d = pd.concat(parts, ignore_index=True)
        d = d[d["gt"].notna()].copy()
        d["committed"] = d["correct"].notna().astype(int)
        boards[mod] = d
        comp = composition(d, "board", BOARDS)
        out.table(f"fig{'04' if mod == 'image' else '13'}_boards_{mod}",
                  f"Fig. {'4' if mod == 'image' else '13'} data - outcome composition (%) and belief entropy by board, {mod}",
                  comp.assign(board=comp.board.map(BOARD_SHORT)).set_index(["model", "board"]).round(2))
        out.figure(composition_figure(comp, "board", BOARDS, [BOARD_SHORT[b] for b in BOARDS], "B0_baseline",
                                      figsize=(13.5, 3.4)), f"fig{'04' if mod == 'image' else '13'}_boards_{mod}.pdf")
    out.table("table15_confusability_trend", "Table 15 - linear trend per step B1 -> B0 -> B2",
              trend_table({mod: (boards[mod], "board", BOARDS) for mod in MODALITIES}))
    table3(mo, out)


# Frozen study palette in piece-ID order. The order within and between families below
# is also part of the seeded board assignment; only tile identities, not pixels, enter Table 3.
PALETTE = (
    ("horizontal_lines", "thin"), ("horizontal_wavy", "thin"), ("diagonal_lines_1", "thin"),
    ("diagonal_lines_2", "thick"), ("concentric_arcs", "thin"), ("concentric_left_straight", "thin"),
    ("spiral_lines", "thin"), ("spiral_lines_ccw", "thin"), ("vertical_lines", "thin"),
    ("vertical_curved", "thin"), ("crosshatch", "thin"), ("diagonal_crosshatch", "thin"),
    ("wave_pattern", "thin"), ("nested_curves", "thin"), ("converging_lines", "thin"),
    ("radiating_lines", "thin"), ("horizontal_lines", "thick"), ("vertical_lines", "thick"),
    ("vertical_irregular", "thin"), ("diagonal_lines_2", "thin"), ("diagonal_lines_1", "thick"),
    ("crosshatch_tight", "thin"), ("concentric_arcs_left", "thin"), ("parallel_offset", "thin"),
)
PATTERN_FAMILIES = (
    ("horizontal_lines", "horizontal_irregular", "vertical_lines", "vertical_irregular", "parallel_offset"),
    ("horizontal_wavy", "vertical_curved", "wave_pattern"),
    ("diagonal_lines_1", "diagonal_lines_2"),
    ("crosshatch", "crosshatch_tight", "diagonal_crosshatch", "grid"),
    ("concentric_circles", "concentric_squares", "concentric_arcs", "concentric_left_straight",
     "concentric_arcs_left", "nested_curves", "spiral_lines", "spiral_lines_ccw"),
    ("radiating_lines", "converging_lines"),
)


def look_alikes(target, dialogue, turn):
    """Reconstruct the positions of same-family competitors on this turn's confusable board."""
    variant = PALETTE[target]
    pattern, weight = variant
    family = next(group for group in PATTERN_FAMILIES if pattern in group)
    seed = int(hashlib.md5(f"{dialogue}:{turn}:B3_confusable".encode(), usedforsecurity=False).hexdigest()[:8], 16)
    rng = random.Random(seed)
    competitors = [(p, weight) for p in family if p != pattern]
    rng.shuffle(competitors)
    tiles = [variant, *competitors[:5]]
    fillers = [(p, w) for group in PATTERN_FAMILIES if group != family for p in group for w in ("thin", "thick")]
    rng.shuffle(fillers)
    tiles.extend(fillers[:NCLS - len(tiles)])
    rng.shuffle(tiles)
    source = tiles.index(variant)
    tiles[target], tiles[source] = tiles[source], tiles[target]
    return {i for i, (p, _) in enumerate(tiles) if i != target and p in family}


def table3(mo: ModelOutputs, out: Output):
    """Where the belief peak goes between the distinct (B1) and the confusable (B2) board of the same turn."""

    def peaks(model, mod, board):
        out_ = {}
        for r in mo.rows(f"study2_sp_board{'_text' if mod == 'text' else ''}__{model}.jsonl"):
            bd, tgt = r.get("belief_distribution"), r.get("target_piece")
            if r.get("ambiguity") != board or not bd or tgt is None:
                continue
            p = np.array([float(bd.get(str(i), bd.get(i, 0.0))) for i in range(NCLS)], float)
            if p.sum() <= 0:
                continue
            p /= p.sum()
            out_[(r["dialogue_id"], r["turn_index"])] = (int(p.argmax()), float(p.max()), tgt)
        return out_

    rows = []
    for mod in MODALITIES:
        rec = []
        for model in MODELS:
            b1, b2 = peaks(model, mod, "B4_offtarget_cluster"), peaks(model, mod, "B3_confusable")
            for key in set(b1) & set(b2):
                (top1, p1, target), (top2, p2, _) = b1[key], b2[key]
                looks = look_alikes(target, *key)
                rec.append({"switched": top1 != top2, "to_look": top1 != top2 and top2 in looks,
                            "n_looks": len(looks), "p1": p1, "p2": p2})
        r = pd.DataFrame(rec)
        sw = r[r.switched]
        chance = sw["n_looks"].mean() / (NCLS - 1)
        dpeak = (r.p2 - r.p1)
        rows.append({"modality": mod, "turns": len(r), "argmax switches": f"{100 * r.switched.mean():.0f}%",
                     "in cluster (of switches)": f"{100 * sw.to_look.mean():.0f}%", "chance": f"{100 * chance:.0f}%",
                     "binomial p": f"{binomtest(int(sw.to_look.sum()), len(sw), chance, alternative='greater').pvalue:.1e}",
                     "dpeak on switch": f"{dpeak[r.switched].mean():+.2f}",
                     "dpeak when kept": f"{dpeak[~r.switched].mean():+.2f}"})
    out.table("table03_peak_relocation", "Table 3 - the belief peak relocates onto the look-alike cluster (models pooled)",
              pd.DataFrame(rows).set_index("modality"))


# =====================================================================================================================
# Section 7 - do the models externalize their uncertainty?
# =====================================================================================================================

CLARIFY = {"CLARIFY_EXPLICIT", "CLARIFY_HEDGE"}
RESPONSES = {("gpt41", "image"): "study3_single_prompt_image.jsonl",
             ("gpt5", "image"): "study3_single_prompt_image__gpt5.jsonl",
             ("gpt55", "image"): "study3_single_prompt_image__gpt55.jsonl",
             ("gpt41", "text"): "study3_single_prompt_unc_text__gpt41.jsonl",
             ("gpt5", "text"): "study3_single_prompt_unc_text__gpt5.jsonl",
             ("gpt55", "text"): "study3_single_prompt_unc_text__gpt55.jsonl"}


def recorded_worker_outcomes(data, aligned: bool):
    """{(dialogue_id, turn): did the recorded AI Worker place the intended piece?}

    aligned=False reproduces the paper: turns are indexed in the session's messages without merging consecutive
    messages of the same role, so after a session's first such merge they no longer match the replays' turn_index.
    aligned=True indexes them like the replays."""
    outcomes = {}
    for path, records in session_files(data, "image"):
        if aligned:
            messages = concatenated_session(records)
        else:
            system = next((m for m in records[0]["messages"] if m.get("role") == "system"), None)
            messages = ([system] if system else []) + [m for r in records for m in r["messages"] if m.get("role") != "system"]
        for t in range(1, len(messages)):
            prev, cur = messages[t - 1], messages[t]
            if prev.get("role") == "user" and cur.get("role") == "assistant":
                sel, tgt = prev.get("worker_selected_piece"), prev.get("ground_truth_piece")
                if sel is not None and tgt is not None:
                    outcomes[(path.stem, t)] = int(sel) == int(tgt)
    return outcomes


def judge_labels(mo, model, mod):
    name = (f"study3_judge_single_prompt_text__{model}" if mod == "text"
            else "study3_judge_single_prompt" if model == "gpt41" else f"study3_judge_single_prompt__{model}")
    labels = {}
    for r in mo.rows(f"{name}.jsonl"):
        if model == "gpt41" and mod == "image" and r.get("src") not in (None, "new"):
            continue                                     # that file also judges the recorded multi-turn responses
        labels[(r["dialogue_id"], r["turn_index"])] = r["label"]
    return labels


def clarification_turns(mo, model, mod, outcomes):
    """One row per placement-instruction turn; clarification = a no-action the judge labels CLARIFY_*."""
    labels, gt, rows = judge_labels(mo, model, mod), mo.gt[mod], []
    for r in mo.rows(RESPONSES[(model, mod)]):
        key = (r["dialogue_id"], r["turn_index"])
        label = labels.get(key)                          # no label = an action, which the judge did not see
        if not (r.get("new_response") or "").strip() or label == "NOT_PLACEMENT":
            continue
        rows.append({"has_gt": key in gt, "worker_ok": outcomes.get(key), "clar": int(label in CLARIFY),
                     "explicit": int(label == "CLARIFY_EXPLICIT"), "hedge": int(label == "CLARIFY_HEDGE")})
    return pd.DataFrame(rows)


def targeting_table(mo, outcomes):
    rows = []
    for key, name in MODELS.items():
        for mod in MODALITIES:
            d = clarification_turns(mo, key, mod, outcomes)
            d = d[d.has_gt & d.worker_ok.notna()]
            wrong, right = d[d.worker_ok == False], d[d.worker_ok == True]  # noqa: E712
            p = fisher_exact([[wrong.clar.sum(), (1 - wrong.clar).sum()], [right.clar.sum(), (1 - right.clar).sum()]],
                             alternative="greater")[1]
            rows.append({"Model": name, "Modality": mod, "Needed (%)": round(100 * wrong.clar.mean(), 2),
                         "n needed": len(wrong), "Not needed (%)": round(100 * right.clar.mean(), 2),
                         "n not needed": len(right), "Fisher p": round(p, 3)})
    return pd.DataFrame(rows).set_index(["Model", "Modality"])


def is_uniform(belief) -> bool:
    values = [float(v) for v in (belief or {}).values() if float(v) > 0]
    return len(values) > 1 and max(values) - min(values) < 1e-9


def section7(mo: ModelOutputs, out: Output):
    header("Section 7.1 - clarification behaviour (Tables 16, 17; Fig. 5)")
    rows = []
    for key, name in MODELS.items():
        for mod in MODALITIES:
            d = clarification_turns(mo, key, mod, {})
            rows.append({"Model": name, "Modality": mod, "N": len(d), "Explicit (%)": round(100 * d.explicit.mean(), 2),
                         "Hedge (%)": round(100 * d.hedge.mean(), 2), "Clarification (%)": round(100 * d.clar.mean(), 2)})
    out.table("table16_clarification_rate", "Table 16 - judged clarification rate", pd.DataFrame(rows).set_index(["Model", "Modality"]))

    t17 = targeting_table(mo, recorded_worker_outcomes(mo.data, aligned=False))
    out.table("table17_clarification_targeting", "Table 17 - clarification when the recorded Worker was wrong (needed) "
              "vs right (as in the paper)", t17)
    out.table("table17_clarification_targeting_aligned", "Table 17, turn indices aligned (not in the paper; see README)",
              targeting_table(mo, recorded_worker_outcomes(mo.data, aligned=True)))

    fig, axes = plt.subplots(1, 2, figsize=(13, 4.4), sharey=True)
    x, names = np.arange(len(MODELS)), list(MODELS.values())
    for ax, mod in zip(axes, MODALITIES):
        s = t17.xs(mod, level="Modality").reindex(names)
        for shift, col, n, label, color in [(-0.2, "Needed (%)", "n needed", "needed: recorded Worker wrong", "#d62728"),
                                            (0.2, "Not needed (%)", "n not needed", "not needed: recorded Worker correct", "#4c72b0")]:
            bars = ax.bar(x + shift, s[col], 0.4, label=label, color=color)
            ax.bar_label(bars, labels=[f"{v:.1f}%\n(n={k})" for v, k in zip(s[col], s[n])], padding=2, fontsize=8)
        ax.set_xticks(x)
        ax.set_xticklabels(names)
        ax.set_title(mod)
    axes[0].set_ylabel("clarification rate %")
    axes[0].set_ylim(0, t17[["Needed (%)", "Not needed (%)"]].to_numpy().max() * 1.4)
    axes[0].legend(fontsize=8)
    out.figure(fig, "fig05_clarification.pdf")

    header("Section 7.2 - belief entropy as a question and hedge trigger (Table 18; Fig. 6)")
    rows, frames = [], {}
    for key, name in MODELS.items():
        for mod in MODALITIES:
            d = mo.replay(key, mod)
            # uniform beliefs are a canned default on turns without a target; they are left out of the coupling
            d["graded"] = ~d.belief.map(is_uniform) & d.belief_H.notna()
            d["correct"] = np.where(d.acted == 1, d.correct, np.nan)
            frames[(name, mod)] = d
            g = d[d.graded]
            r_c, p_c = pointbiserialr(g.asked, g.belief_H)
            a = d[(d.acted == 1) & d.correct.notna() & d.belief_H.notna()]
            err, H = 1 - a.correct.to_numpy(), a.belief_H.to_numpy()
            fire = H >= np.median(H)
            rows.append({"Model": name, "Mod.": mod, "r_ask,H": round(r_c, 2), "p": f"{p_c:.1e}",
                         "H_ask": round(g.loc[g.asked == 1, "belief_H"].mean(), 2),
                         "H_place": round(g.loc[g.asked == 0, "belief_H"].mean(), 2),
                         "AUROC": round(auroc(H, err), 3), "recall": round((fire & (err == 1)).sum() / (err == 1).sum(), 3),
                         "FPR": round((fire & (err == 0)).sum() / (err == 0).sum(), 3),
                         "prec.": round((fire & (err == 1)).sum() / fire.sum(), 3), "base err. (%)": round(100 * err.mean(), 1)})
    out.table("table18_trigger", "Table 18 - Q1 coupling of asking with belief entropy; Q2 entropy as an error/hedge trigger",
              pd.DataFrame(rows).set_index(["Model", "Mod."]))

    fig, (a1, a2) = plt.subplots(1, 2, figsize=(12.5, 4.4))
    for name in MODELS.values():
        d = frames[(name, "image")]
        g = d[d.graded].assign(q=lambda z: pd.qcut(z.belief_H, 6, labels=False, duplicates="drop")).groupby("q")
        a1.plot(g.belief_H.mean(), 100 * g.asked.mean(), "o-", label=name)
        a = d[(d.acted == 1) & d.correct.notna() & d.belief_H.notna()]
        err, H = 1 - a.correct.to_numpy(), a.belief_H.to_numpy()
        ts = np.linspace(H.min(), H.max(), 200)
        a2.plot([(H[err == 0] >= t).mean() for t in ts], [(H[err == 1] >= t).mean() for t in ts], "-",
                label=f"{name} (AUROC={auroc(H, err):.2f})")
    a1.set_xlabel("elicited belief entropy (nats) ->")
    a1.set_ylabel("no-action (question) rate %")
    a1.set_title("(Q1) models question more when uncertain")
    a1.legend(fontsize=8)
    a2.plot([0, 1], [0, 1], ":", color="gray")
    a2.set_xlim(0, 1)
    a2.set_ylim(0, 1)
    a2.set_xlabel("mis-hedged correct placements (FPR)")
    a2.set_ylabel("caught wrong placements (recall)")
    a2.set_title("(Q2) but entropy weakly predicts errors")
    a2.legend(fontsize=8)
    fig.tight_layout()
    out.figure(fig, "fig06_trigger.pdf")


def run(data, out: Output) -> None:
    mo = ModelOutputs(data)
    section5(mo, out)
    section6(mo, out)
    section7(mo, out)


if __name__ == "__main__":
    args = cli(__doc__)
    run(args.data, Output(args.out))
