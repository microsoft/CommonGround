"""Reproduce the results of "A Benchmark to Assess Common Ground in Human-AI Collaboration" (arXiv:2602.21337).

Reads the released study data and recomputes every figure and statistic of Sections 5.2 and 7 of the paper:

    python reproduce_benchmark.py [--data <all_results.json>] [--out <results folder>]

The grounding-act analysis (Figs. 15-16) needs the LLM grounding-act labels (``grounding_acts.json``). They are read
from the same folder as ``all_results.json`` (or ``--grounding``); without them that section is skipped. Everything
else is computed from aggregate demographic counts, the released conversations and the cached task-performance judgements.

Outputs in ``--out``: the paper's figures (``fig*.png``) and ``results.csv`` / ``results.md`` with each statistic next
to the value reported in the paper.
"""
from __future__ import annotations

import argparse
import json
import re
import warnings
from collections import Counter, defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import nltk  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import seaborn as sns  # noqa: E402
import statsmodels.api as sm  # noqa: E402
import statsmodels.formula.api as smf  # noqa: E402
from matplotlib.ticker import MaxNLocator, PercentFormatter  # noqa: E402
from scipy import stats  # noqa: E402
from scipy.stats import mannwhitneyu  # noqa: E402

warnings.filterwarnings("ignore")

PRACTICE, TRIALS = "1", ("2", "3", "4", "5")  # puzzle keys; "1" is the practice puzzle
TRIAL_LABELS = ["Practice", "1", "2", "3", "4"]
VIEWS = ("shared", "non-shared")

# Statistics as reported in the paper (Section 7): (reported value, note on how the reproduction relates to it).
PAPER = {
    ("participants", "female / male", "both"): ("23 / 17", ""),
    ("task", "exact match: view main effect (44 sessions)", "both"): (
        "chi2(1) = 11.57, p < 0.001",
        "The paper's test included the 4 sessions that all other analyses exclude."),
    ("task", "exact match: view main effect", "both"): (
        "", "Same test on the 40 analysed sessions; the shared view remains significantly better."),
    ("task", "exact match: trial effect", "shared"): ("n.s.", ""),
    ("task", "exact match: trial effect", "non-shared"): ("n.s.", ""),
    ("communication", "total words per trial (MWU)", "both"): ("U = 186.0, p = 0.65", ""),
    ("communication", "human Helper words ~ trial", "shared"): ("F(1, 28) = 11.67, p < 0.01", ""),
    ("communication", "human Helper words ~ trial", "non-shared"): ("n.s.", ""),
    ("communication", "AI Helper words ~ trial", "shared"): ("n.s.", ""),
    ("communication", "AI Helper words ~ trial", "non-shared"): (
        "F(1, 28) = 3.91, p < 0.05", "Same F; its p-value is 0.058, i.e. a trend rather than p < 0.05."),
    ("references", "human Helper definite descriptions ~ trial", "shared"): (
        "F(1, 28) = 11.64, p < 0.001", "Same F; its p-value is 0.002."),
    ("references", "AI Worker definite descriptions ~ trial", "shared"): (
        "F(1, 28) = 13.92, p < 0.0001", "Same F; its p-value is 0.0009."),
    ("references", "AI Worker identifiers ~ trial", "shared"): ("F(1, 28) = 7.87, p < 0.01", ""),
    ("references", "AI Helper definite descriptions ~ trial", "non-shared"): ("F(1, 28) = 5.06, p < 0.05", ""),
    ("references", "joint vocabulary size ~ trial", "shared"): (
        "F(1, 28) = 12.28, p < 0.001",
        "The paper's notebook added the 4 excluded sessions as all-zero rows and dropped the few messages without an "
        "LLM annotation (F = 12.29 with both quirks); computed cleanly on the 40 sessions here."),
    ("references", "joint vocabulary size ~ trial", "non-shared"): ("n.s.", ""),
    ("references", "joint noun-phrase length ~ trial", "shared"): (
        "F(1, 28) = 4.04, p < 0.05", "See joint vocabulary size."),
    ("references", "joint noun-phrase length ~ trial", "non-shared"): ("n.s.", ""),
    ("grounding", "AI Worker Clarification ~ trial", "shared"): ("F(1, 28) = 27.63, p < 0.0001", ""),
    ("grounding", "human Worker Clarification ~ trial", "non-shared"): (
        "F(1, 28) = 9.4, p < 0.01", "Reported in the paper for the shared view; the value is the non-shared one."),
    ("grounding", "AI Worker Presentation: non-shared < shared (MWU)", "both"): (
        "U = 612.5, p < 0.01", "Reported in the paper as clarifications and repairs; the value is the "
                               "Presentation test. AI Worker clarifications are also lower (see the row above)."),
    ("grounding", "human Helper Correction: non-shared < shared (MWU)", "both"): (
        "U = 433.0, p < 0.0001", "Reported as clarifications and repairs; repairs are labelled 'Correction'."),
}

plt.rcParams.update({"font.size": 10, "axes.spines.top": False, "axes.spines.right": False,
                     "legend.frameon": False, "figure.dpi": 100})


# ---------------------------------------------------------------- data access
def view_of(puzzle: dict) -> str:
    return "shared" if puzzle["puzzle_details"]["config"]["puzzle_group"] == "Shared view" else "non-shared"


def puzzles(conversations: dict, sid: str, include_practice: bool = True):
    keys = ((PRACTICE,) if include_practice else ()) + TRIALS
    for pid, puzzle in conversations[sid]["puzzles"].items():
        if pid in keys:
            yield pid, puzzle


def chat(puzzle: dict) -> list[dict]:
    """The chat messages of a puzzle (system entries without a sender are dropped)."""
    return [m for m in puzzle["messages"] if m["sender"] is not None]


class Results:
    def __init__(self):
        self.rows = []

    def add(self, section, measure, condition, value):
        paper, note = PAPER.get((section, measure, condition), ("", ""))
        self.rows.append(dict(section=section, measure=measure, condition=condition, reproduced=value, paper=paper,
                              note=note))

    def trend(self, section, measure, df, target, conditions=VIEWS):
        """Linear mixed model ``target ~ trial`` with a random intercept per session, fitted per view.

        As in the paper, F = z^2 of the trial slope and its denominator df = n - k - n_sessions."""
        for view in conditions:
            d = df if view == "both" else df[df["view"] == view]
            model = smf.mixedlm(f"{target} ~ puzzle", data=d, groups="session").fit()
            z = model.tvalues["puzzle"]
            dfd = len(d) - len(model.fe_params) - d["session"].nunique()
            p = stats.f.sf(z ** 2, 1, dfd)
            self.add(section, measure, view, f"F(1, {dfd}) = {z ** 2:.2f}, p = {p:.4f} "
                                             f"(slope {model.fe_params['puzzle']:+.2f})")

    def save(self, out: Path):
        df = pd.DataFrame(self.rows)
        df.to_csv(out / "results.csv", index=False)
        lines = ["| Section | Measure | Condition | Reproduced | Paper | Note |", "|---|---|---|---|---|---|"]
        lines += [f"| {r.section} | {r.measure} | {r.condition} | {r.reproduced} | {r.paper} | {r.note} |"
                  for r in df.itertuples()]
        (out / "results.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        with pd.option_context("display.max_colwidth", 60, "display.width", 250):
            print(df.drop(columns="note").to_string(index=False))


def trial_axis(ax, top=None):
    ax.set_xticks(range(5), TRIAL_LABELS)
    ax.set_xlabel("Trial")
    for x in (0, 1):
        ax.axvline(x=x, linestyle="--", color="gray", linewidth=1)
    top = top if top is not None else ax.get_ylim()[1]
    ax.text(0.05, top, "Practice", fontsize=9, color="gray")
    ax.text(1.05, top, "Trials start", fontsize=9, color="gray")


def save(fig, out: Path, name: str):
    fig.savefig(out / name, dpi=300, bbox_inches="tight")
    plt.close(fig)


# ---------------------------------------------------------------- 5.2 participants
def participants(demographics: dict[str, dict[str, int]], out: Path, res: Results):
    gender = demographics["gender"]
    res.add("participants", "female / male", "both", f"{gender['Female']} / {gender['Male']}")
    for name, field, order in (
            ("fig4a_age_group.png", "age_group", ["57-66", "44-56", "32-43", "22-31", "18-21"]),
            ("fig4b_ai_interaction_frequency.png", "ai_use",
             ["Monthly", "Weekly", "Daily", "Very occasionally", "Never"])):
        counts = pd.Series(demographics[field])
        order = order + sorted(set(counts.index) - set(order))
        pct = counts.reindex(order, fill_value=0) / counts.sum() * 100
        pct = pct[pct > 0]
        fig, ax = plt.subplots(figsize=(7.5, 4.8))
        bars = ax.barh(pct.index, pct.values, color="#d2b48c", edgecolor="black", hatch="///")
        ax.invert_yaxis()
        ax.set_xlabel("Percentage (%)")
        ax.set_ylabel("Age group" if field == "age_group" else "AI interaction frequency")
        ax.set_xlim(0, pct.max() * 1.18)
        for bar in bars:
            ax.text(bar.get_width() + pct.max() * 0.015, bar.get_y() + bar.get_height() / 2,
                    f"{bar.get_width():.1f}%", va="center")
        save(fig, out, name)


# ---------------------------------------------------------------- 7 task performance
def exact_matches(results: dict, prefixes: set[str] | None) -> pd.DataFrame:
    """One row per session and puzzle (0 = practice) from the cached LLM judgement of final board vs. target."""
    rows = []
    for view_key, view in (("shared", "shared"), ("non_shared", "non-shared")):
        per_session = defaultdict(list)  # judgements in file order: practice, trial 1..4
        for entry in results["task_performance"][view_key]:
            (image, verdict), = entry.items()  # e.g. "session_31e1a010_puzzle_3.png": "exact match"
            if (prefixes is None or image[8:16] in prefixes) and image[-5] not in "6789":
                per_session[image[8:16]].append(verdict)
        for sid, verdicts in per_session.items():
            for i, verdict in enumerate(verdicts[:5]):
                rows.append(dict(view=view, session=sid, puzzle=i, success=int(verdict == "exact match")))
    return pd.DataFrame(rows)


def view_effect(df: pd.DataFrame):
    trials = df[df["puzzle"] > 0].copy()
    trials["puzzle"] = trials["puzzle"].astype("category")
    return smf.gee("success ~ C(view) * C(puzzle)", groups="session", data=trials,
                   family=sm.families.Binomial()).fit()


def task_performance(results: dict, groups: dict, out: Path, res: Results):
    df = exact_matches(results, {sid[:8] for ids in groups.values() for sid in ids})

    for view, name in (("shared", "fig5a_task_performance_shared.png"),
                       ("non-shared", "fig5b_task_performance_non_shared.png")):
        pct = df[df["view"] == view].groupby("puzzle")["success"].mean() * 100
        fig, ax = plt.subplots()
        ax.bar(TRIAL_LABELS, pct.values, color="green")
        ax.set_ylim(0, 100)
        ax.yaxis.set_major_formatter(PercentFormatter())
        ax.set_xlabel("Trial")
        ax.set_ylabel("Exact Match Percentage")
        ax.grid(axis="y", alpha=0.3)
        save(fig, out, name)

    # GEE (binomial, logit) of exact match on view x trial; Wald tests of the view effect and of the trial effects.
    all_sessions = exact_matches(results, None)
    wald = view_effect(all_sessions).wald_test("C(view)[T.shared] = 0", scalar=True)
    res.add("task", "exact match: view main effect (44 sessions)", "both",
            f"chi2(1) = {wald.statistic:.2f}, p = {wald.pvalue:.4f}")
    gee = view_effect(df)
    wald = gee.wald_test("C(view)[T.shared] = 0", scalar=True)
    res.add("task", "exact match: view main effect", "both",
            f"chi2(1) = {wald.statistic:.2f}, p = {wald.pvalue:.4f}")
    for view, terms in (("non-shared", [f"C(puzzle)[T.{t}] = 0" for t in (2, 3, 4)]),
                        ("shared", [f"C(puzzle)[T.{t}] + C(view)[T.shared]:C(puzzle)[T.{t}] = 0" for t in (2, 3, 4)])):
        wald = gee.wald_test(", ".join(terms), scalar=True)
        res.add("task", "exact match: trial effect", view, f"chi2(3) = {wald.statistic:.2f}, p = {wald.pvalue:.4f}")


# ---------------------------------------------------------------- 7 communication effort
def merged_word_counts(puzzle: dict, sender: str | None):
    """Word counts as in the paper's analysis: consecutive messages of one sender are concatenated and the running
    concatenation is counted after each message; the automatic "The board is empty" opener is skipped."""
    last, message, counts = None, "", []
    for m in puzzle["messages"]:
        if not m.get("message") or "The board is empty" in m["message"]:
            continue
        if m["sender"] != last:
            message, last = m["message"], m["sender"]
        else:
            message += "\n" + m["message"]
        if sender is None or m["sender"] == sender:
            counts.append(len(message.split(" ")))
    return max(int(np.sum(counts)), 1)


def communication(conversations: dict, groups: dict, out: Path, res: Results):
    everyone = [sid for ids in groups.values() for sid in ids]
    rows = [dict(session=sid, view=view_of(p), words=merged_word_counts(p, None))
            for sid in everyone for _, p in puzzles(conversations, sid, include_practice=False)]
    per_session = pd.DataFrame(rows).groupby(["session", "view"])["words"].mean().reset_index()
    shared = per_session[per_session["view"] == "shared"]["words"]
    non_shared = per_session[per_session["view"] == "non-shared"]["words"]
    u, p = mannwhitneyu(non_shared, shared, alternative="greater")
    res.add("communication", "total words per trial (MWU)", "both",
            f"U = {u:.1f}, p = {p:.2f} (median {shared.median():.0f} shared vs {non_shared.median():.0f} non-shared)")

    fig, ax = plt.subplots()
    order = ["shared", "non-shared"]
    sns.boxplot(data=per_session, x="view", y="words", order=order, showfliers=False, ax=ax)
    sns.stripplot(data=per_session, x="view", y="words", order=order, color="black", alpha=0.5, ax=ax)
    ax.set_xticks([0, 1], ["shared view", "non-shared view"])
    ax.set_xlabel("")
    ax.set_ylabel("Total communication (Number of words)")
    save(fig, out, "fig6_total_communication.png")

    # Fig. 9 plots the plain word count of each Helper message (no concatenation), including the practice puzzle.
    for name, sessions, who in (("fig9a_human_helper_words.png", "human_helper", "Human helper"),
                                ("fig9b_ai_helper_words.png", "human_worker", "AI helper")):
        ids = groups[f"{sessions}_shared"] + groups[f"{sessions}_non_shared"]
        rows = [dict(puzzle=pid, view=f"{view_of(p)} view",
                     words=sum(len(m["message"].split(" ")) for m in p["messages"]
                               if m.get("message") and m["sender"] == "helper"))
                for sid in ids for pid, p in puzzles(conversations, sid)]
        mean = pd.DataFrame(rows).pivot_table(index="puzzle", columns="view", values="words", aggfunc="mean")
        fig, ax = plt.subplots()
        mean[["shared view", "non-shared view"]].plot(marker="o", ax=ax)
        ax.set_ylim(0, mean.values.max() * 1.1)
        trial_axis(ax, mean.values.max() * 1.05)
        ax.set_ylabel(f"Number of words by {who} per puzzle")
        ax.legend(loc="upper left", bbox_to_anchor=(1.02, 1))
        save(fig, out, name)

    for measure, sessions in (("human Helper words ~ trial", "human_helper"), ("AI Helper words ~ trial", "human_worker")):
        ids = groups[f"{sessions}_shared"] + groups[f"{sessions}_non_shared"]
        df = pd.DataFrame([dict(session=sid, puzzle=int(pid), view=view_of(p), words=merged_word_counts(p, "helper"))
                           for sid in ids for pid, p in puzzles(conversations, sid, include_practice=False)])
        res.trend("communication", measure, df, "words")


# ---------------------------------------------------------------- 7 referencing conventions
COLORS = {"white", "black", "pink", "pale", "light", "dark", "yellow", "green", "cream", "beige", "grey", "gray",
          "greenish", "pinkish", "yellowish"}
PATTERNS = {"spiral", "swirl", "lines", "line", "stripes", "waves", "grid", "crisscross", "crosshatch", "diamond",
            "starburst", "sun", "sunshine", "rays", "spokes", "pattern", "background", "square", "tile"}
PIECE_WORDS = {"piece", "block", "tile", "square", "one"}
TRAILING_WORDS = {"to", "is", "are", "was", "were", "be", "been", "being", "the", "a", "an", "and", "or", "but", "in",
                  "on", "at", "for"}
DEFINITE = {"the", "this", "that", "these", "those"}
INDEFINITE = {"a", "an", "some", "any", "another", "each", "every"}
ORDINALS = {"first", "second", "third", "fourth", "fifth", "last", "top", "bottom", "left", "right"}
SIZE_WORDS = {"thin", "thick", "bold", "horizontal", "vertical", "diagonal"}
# A piece number 0-24 with up to two words of context, e.g. "ID 4" or "piece 12 to"; excludes coordinates "(1, 2)".
IDENTIFIER = re.compile(r"\b(?:id\s*)?(?:\S+\s+){0,2}(?<![\$\{,])(?<!\d,\s)(?:[0-9]|1[0-9]|2[0-4])(?![\$\},])"
                        r"(?:\s+\S+){0,2}\b", re.I)
CHUNKER = nltk.RegexpParser(r"NP: {<DT>?<JJ.*>*<NN.*>+}")


def clean_phrase(phrase: str) -> str:
    words = phrase.split()
    while words and words[-1].lower().rstrip(".,;:!?)") in TRAILING_WORDS:
        words.pop()
    while words and words[0].lower() in {"please", "now", "then", "just", "also"}:
        words.pop(0)
    return " ".join(words)


def extract_noun_phrases(text: str) -> list[str]:
    """Noun phrases (NLTK chunker) that mention a piece word, colour or pattern, plus number-based mentions."""
    seen, phrases = set(), []
    for subtree in CHUNKER.parse(nltk.pos_tag(nltk.word_tokenize(text))):
        if isinstance(subtree, nltk.Tree) and subtree.label() == "NP":
            phrase = clean_phrase(" ".join(w for w, _ in subtree.leaves()).lower().strip())
            key = re.sub(r"[^\w\s]", "", phrase.lower()).strip()
            if len(phrase) > 1 and key not in seen:
                seen.add(key)
                if set(phrase.split()) & (PIECE_WORDS | COLORS | PATTERNS):
                    phrases.append(phrase)
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        phrases += [m.group(0).strip() for m in IDENTIFIER.finditer(sentence)]
    return phrases


def classify_reference(phrase: str) -> str:
    lower = phrase.lower().strip()
    words = lower.split()
    if re.search(r"\d", phrase):
        return "identifier"
    if (words[0].isdigit() or (len(words) > 1 and words[1].isdigit())) and len(words) >= 2:
        second = words[1].rstrip(".,;:!?)")
        if second not in PATTERNS and second not in SIZE_WORDS and "id" in lower:
            return "identifier"
    first = words[0].rstrip(".,;:!?)")
    if first in DEFINITE:
        return "definite"
    if first in INDEFINITE:
        return "indefinite"
    if first in ORDINALS or (len(words) > 1 and words[1].rstrip(".,;:!?)") in ORDINALS):
        return "definite"
    if "the" in phrase:
        return "definite"
    if any(c.isdigit() for c in phrase) and "id" in lower:
        return "identifier"
    return "bare"


def reference_types(text: str) -> set[str]:
    """Reference types used in a message: its first identifier, its first non-bare phrase, else 'indefinite'."""
    phrases = extract_noun_phrases(text)
    if not phrases:
        return set()
    labels = [classify_reference(p) for p in phrases]
    found = {lab for lab in labels if lab == "identifier"}
    non_bare = [lab for lab in labels if lab != "bare"]
    found.add(non_bare[0] if non_bare else "indefinite")
    return found


REF_LABELS = {"identifier": "Identifiers", "definite": "Description (Definite)",
              "indefinite": "Description (Indefinite)"}
# (session group, sender in the chat) -> who is speaking
SPEAKERS = {"human Helper": ("human_helper", "helper"), "AI Worker": ("human_helper", "worker"),
            "AI Helper": ("human_worker", "helper"), "human Worker": ("human_worker", "worker")}
FIG_PANELS = {  # figure file -> (speaker, view)
    "a": ("human Helper", "shared"), "b": ("AI Worker", "shared"),
    "c": ("human Helper", "non-shared"), "d": ("AI Worker", "non-shared")}
FIG_PANELS_AI_HELPER = {
    "a": ("AI Helper", "shared"), "b": ("human Worker", "shared"),
    "c": ("AI Helper", "non-shared"), "d": ("human Worker", "non-shared")}


def label_frequency_figures(counts: dict, labels: list[str], fig_no: int, name: str, ylabel_top: float, out: Path):
    """counts[(speaker, view)] = DataFrame indexed by puzzle with one column per label (total over 10 sessions)."""
    for fig_offset, panels in ((0, FIG_PANELS), (1, FIG_PANELS_AI_HELPER)):
        # Helper and Worker panels of one arrangement share the y-axis, as in the paper.
        for view in VIEWS:
            pair = [(k, s) for k, (s, v) in panels.items() if v == view]
            top = max([ylabel_top] + [counts[(s, view)].values.max() / 10 for _, s in pair])
            for panel, speaker in pair:
                df = counts[(speaker, view)].reindex(index=[PRACTICE, *TRIALS], columns=labels, fill_value=0) / 10
                fig, ax = plt.subplots(figsize=(8, 5))
                # Colours follow the alphabetical label order, as in the paper; the legend follows `labels`.
                lines = {label: ax.plot(range(5), df[label].values, marker="o", linewidth=2, label=label)[0]
                         for label in sorted(labels)}
                ax.set_ylim(0, top + 0.5)
                trial_axis(ax, top)
                ax.yaxis.set_major_locator(MaxNLocator(integer=True))
                ax.set_ylabel("Average frequency")
                ax.set_title(f"{speaker}, {view} view")
                ax.legend([lines[label] for label in labels], labels, bbox_to_anchor=(1.05, 1), loc="upper left")
                save(fig, out, f"fig{fig_no + fig_offset}{panel}_{name}_{speaker.replace(' ', '_')}_{view}.png")


def references(conversations: dict, groups: dict, out: Path, res: Results):
    cache = {}

    def types(text):
        if text not in cache:
            cache[text] = reference_types(text)
        return cache[text]

    counts, rows = {}, []
    for speaker, (sessions, sender) in SPEAKERS.items():
        for view_key, view in (("shared", "shared"), ("non_shared", "non-shared")):
            plot_rows = []
            for sid in groups[f"{sessions}_{view_key}"]:
                for pid, p in puzzles(conversations, sid):
                    per_trial = Counter()
                    for m in chat(p):
                        if m["sender"] == sender:
                            for t in types(m["message"]):
                                per_trial[t] += 1
                                plot_rows.append(dict(puzzle=pid, label=REF_LABELS[t]))
                    if pid != PRACTICE:
                        rows.append(dict(speaker=speaker, session=sid, puzzle=int(pid), view=view, **per_trial))
            counts[(speaker, view)] = pd.DataFrame(plot_rows).groupby(["puzzle", "label"]).size().unstack(fill_value=0)
    label_frequency_figures(counts, list(REF_LABELS.values()), 12, "reference_types", 10, out)

    df = pd.DataFrame(rows).fillna(0)
    res.trend("references", "human Helper definite descriptions ~ trial", df[df["speaker"] == "human Helper"],
              "definite")
    ai_worker = df[df["speaker"] == "AI Worker"]
    res.trend("references", "AI Worker definite descriptions ~ trial", ai_worker, "definite")
    res.trend("references", "AI Worker identifiers ~ trial", ai_worker, "identifier")
    res.trend("references", "AI Helper definite descriptions ~ trial", df[df["speaker"] == "AI Helper"], "definite")

    # Vocabulary: piece-referring noun phrases used only by the person, only by the AI, or by both, per trial.
    vocab = []
    for sessions in ("human_helper", "human_worker"):
        person = "helper" if sessions == "human_helper" else "worker"
        for view_key in ("shared", "non_shared"):
            for sid in groups[f"{sessions}_{view_key}"]:
                for pid, p in puzzles(conversations, sid, include_practice=False):
                    human, ai = set(), set()
                    for m in chat(p):
                        (human if m["sender"] == person else ai).update(extract_noun_phrases(m["message"]))
                    vocab.append(dict(session=sid, puzzle=int(pid), view=view_of(p),
                                      joint=len(human & ai), human_only=len(human - ai), ai_only=len(ai - human),
                                      joint_length=np.mean([len(w) for w in human & ai]) if human & ai else 0))
    vocab = pd.DataFrame(vocab)
    res.trend("references", "joint vocabulary size ~ trial", vocab, "joint")
    res.trend("references", "joint noun-phrase length ~ trial", vocab, "joint_length")
    for view in VIEWS:
        means = vocab[vocab["view"] == view][["human_only", "joint", "ai_only"]].mean()
        res.add("references", "mean vocabulary per trial: human-only / joint / AI-only", view,
                " / ".join(f"{v:.1f}" for v in means))


# ---------------------------------------------------------------- 7 conversational grounding
GROUNDING_LABELS = ["Presentation", "Clarification", "Repair", "Acceptance"]


def grounding(conversations: dict, groups: dict, labels_by_session: dict, out: Path, res: Results):
    counts, rows = {}, []
    for speaker, (sessions, sender) in SPEAKERS.items():
        for view_key, view in (("shared", "shared"), ("non_shared", "non-shared")):
            plot_rows = []
            for sid in groups[f"{sessions}_{view_key}"]:
                for pid, p in puzzles(conversations, sid):
                    per_trial = Counter()
                    # Labels are stored per message in chat order (a message without parsable labels was skipped).
                    for m, acts in zip(chat(p), labels_by_session[sid][pid]):
                        if m["sender"] != sender:
                            continue
                        per_trial.update(acts)
                        for act in {"Repair" if a == "Correction" else a for a in acts} & set(GROUNDING_LABELS):
                            plot_rows.append(dict(puzzle=pid, label=act))
                    if pid != PRACTICE:
                        rows.append(dict(speaker=speaker, session=sid, puzzle=int(pid), view=view, **per_trial))
            counts[(speaker, view)] = pd.DataFrame(plot_rows).groupby(["puzzle", "label"]).size().unstack(fill_value=0)
    label_frequency_figures(counts, GROUNDING_LABELS, 15, "grounding_acts", 8, out)

    # Per trial counts of each act in the speaker's messages; trend over trials and non-shared < shared per act.
    df = pd.DataFrame(rows).fillna(0)
    for speaker in ("AI Worker", "human Worker", "human Helper", "AI Helper"):
        sub = df[df["speaker"] == speaker]
        res.trend("grounding", f"{speaker} Clarification ~ trial", sub, "Clarification")
        for act in ("Clarification", "Correction", "Presentation"):
            u, p = mannwhitneyu(sub[sub["view"] == "non-shared"][act], sub[sub["view"] == "shared"][act],
                                alternative="less")
            res.add("grounding", f"{speaker} {act}: non-shared < shared (MWU)", "both", f"U = {u:.1f}, p = {p:.5f}")


# ---------------------------------------------------------------- main
def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    here = Path(__file__).resolve().parent
    parser.add_argument("--data", type=Path, default=here.parent / "data/puzzle_study/all_results.json",
                        help="released all_results.json (default: %(default)s)")
    parser.add_argument("--grounding", type=Path, help="grounding-act labels (default: grounding_acts.json next to "
                                                       "--data)")
    parser.add_argument("--out", type=Path, default=here / "results", help="output folder (default: %(default)s)")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    np.random.seed(0)  # jitter of the strip plot in Fig. 6
    for kind, resource in (("tokenizers", "punkt_tab"), ("taggers", "averaged_perceptron_tagger_eng")):
        try:
            nltk.data.find(f"{kind}/{resource}/")
        except LookupError:
            nltk.download(resource, quiet=True, raise_on_error=True)

    data = json.loads(args.data.read_text(encoding="utf-8"))
    groups, conversations = data["session_groups"], data["conversations"]
    print("Sessions:", {k: len(v) for k, v in groups.items()})
    res = Results()
    participants(data["demographics"], args.out, res)
    task_performance(data, groups, args.out, res)
    communication(conversations, groups, args.out, res)
    references(conversations, groups, args.out, res)
    grounding_path = args.grounding or args.data.with_name("grounding_acts.json")
    if grounding_path.exists():
        grounding(conversations, groups, json.loads(grounding_path.read_text(encoding="utf-8")), args.out, res)
    else:
        print(f"Skipping the grounding-act analysis: {grounding_path} not found.")
    res.save(args.out)
    print(f"\nFigures and results written to {args.out.resolve()}")


if __name__ == "__main__":
    main()
