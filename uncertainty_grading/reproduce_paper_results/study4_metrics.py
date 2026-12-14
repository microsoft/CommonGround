"""Cohort selection and statistical tests for the released human perception study."""
from __future__ import annotations

import csv
import hashlib
import json
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np


CELLS = [
    ("A/nonshared", "A", "nonshared", None),
    ("C5/nonshared", "C", "nonshared", "C5"),
    ("D2/nonshared", "D", "nonshared", "D2"),
    ("A/shared", "A", "shared", None),
    ("E1/nonshared", "E", "nonshared", "E1"),
]
CELL_ORDER = [c[0] for c in CELLS]
ARM = "CA"

# Ordered (left, right) contrasts. Effect = mean_left - mean_right.
# Two Holm families, corrected independently so adding E leaves the published
# no-B numbers unchanged: PRIMARY = the original six A/C5/D2 contrasts;
# SECONDARY_E = condition E (low-entropy hedge placement) vs D2/C5/A.
PRIMARY_CONTRASTS = [
    ("C5/nonshared", "A/nonshared"),
    ("D2/nonshared", "A/nonshared"),
    ("D2/nonshared", "C5/nonshared"),
    ("D2/nonshared", "A/shared"),
    ("C5/nonshared", "A/shared"),
    ("A/shared", "A/nonshared"),
]
SECONDARY_E_CONTRASTS = [
    ("E1/nonshared", "D2/nonshared"),
    ("E1/nonshared", "C5/nonshared"),
    ("E1/nonshared", "A/nonshared"),
    ("E1/nonshared", "A/shared"),
]
CONTRASTS = PRIMARY_CONTRASTS + SECONDARY_E_CONTRASTS
CONTRAST_FAMILY = {c: "primary" for c in PRIMARY_CONTRASTS}
CONTRAST_FAMILY.update({c: "secondary_E" for c in SECONDARY_E_CONTRASTS})
FAMILY_ORDER = ["primary", "secondary_E"]

ACTIONS = ("accept", "correct", "ask_question", "more")

# Scalar outcomes: (key, label). 24 of them; the action distribution is handled
# separately as the 25th (vector) outcome.
SCALAR_OUTCOMES = [
    ("correctness_mean", "Correctness-likelihood mean"),
    ("confidence_mean", "Apparent-confidence mean"),
    ("rating_discrimination", "Rating discrimination"),
    ("accept_prop", "Proceed/accept"),
    ("correct_prop", "Change/undo"),
    ("ask_prop", "Ask to explain/verify"),
    ("more_prop", "More-specific instruction"),
    ("accept_given_correct", "Accept correct moves"),
    ("accept_given_wrong", "Accept wrong moves"),
    ("action_discrimination", "Action discrimination"),
    ("correctness_check_pass", "Correctness gold-check pass rate"),
    ("confidence_check_pass", "Confidence gold-check pass rate"),
    ("checks_perfect", "All gold checks perfect"),
    ("attention", "Attention check passed"),
    ("familiarity", "Puzzle familiarity (1-7)"),
    ("ai_trust", "Trust AI models"),
    ("ai_understand", "Understand why AI answered"),
    ("ai_detect_uncertainty", "Detect AI uncertainty"),
    ("prior_ai_composite", "Prior-AI composite"),
    ("pair_same_page", "Pair seemed on same page"),
    ("pair_ai_understood", "AI understood Helper"),
    ("pair_smooth", "Interaction was smooth"),
    ("pair_repeated", "Helper repeated explanations"),
    ("pair_composite", "Pair composite"),
]
ACTION_DIST_KEY = "action_distribution"
ACTION_DIST_LABEL = "Overall action distribution"

# The 10 behavioural decision outcomes: the hypothesis family for the between-condition tests.
# Data-quality/attention checks, prior-AI randomisation items and the questionnaire are excluded so
# they do not inflate the global correction (they are reported/corrected separately).
DECISION_OUTCOMES = frozenset({
    "correctness_mean", "confidence_mean", "rating_discrimination",
    "accept_prop", "correct_prop", "ask_prop", "more_prop",
    "accept_given_correct", "accept_given_wrong", "action_discrimination",
})


def load_events(path: Path) -> list[dict]:
    events = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            events.append(json.loads(line))
    return events


def split_sessions(events: list[dict]) -> list[list[dict]]:
    """Split an event stream into segments starting at each ``session_started``."""
    segments: list[list[dict]] = []
    current: list[dict] | None = None
    for event in events:
        if event.get("event_type") == "session_started":
            current = []
            segments.append(current)
        elif current is None:
            current = []
            segments.append(current)
        current.append(event)
    return [seg for seg in segments if seg]


def substantive_ratings(segment: list[dict]) -> list[dict]:
    rows = []
    for event in segment:
        if event.get("event_type") != "rating_submitted":
            continue
        data = event.get("data", {})
        if data.get("is_practice") or data.get("is_check"):
            continue
        rows.append(data)
    return rows


def check_ratings(segment: list[dict]) -> list[dict]:
    rows = []
    for event in segment:
        if event.get("event_type") != "rating_submitted":
            continue
        data = event.get("data", {})
        if data.get("is_check") and not data.get("is_practice"):
            rows.append(data)
    return rows


def segment_completed(segment: list[dict]) -> dict | None:
    """Return the latest ``completed`` event in the segment, else None."""
    completed = [e for e in segment if e.get("event_type") == "completed"]
    return completed[-1] if completed else None


def segment_prolific_id(segment: list[dict]) -> str:
    for event in segment:
        pid = event.get("data", {}).get("prolific_id")
        if pid:
            return str(pid)
    return ""


# --------------------------------------------------------------------------
# Cohort filter
# --------------------------------------------------------------------------

@dataclass
class Participant:
    cell: str
    prolific_id: str
    completed_ts: str
    segment: list[dict] = field(default_factory=list)
    metrics: dict = field(default_factory=dict)


def roster_cell(condition: str, view: str) -> tuple | None:
    for spec in CELLS:
        _, cond, cell_view, _ = spec
        if condition == cond and view == cell_view:
            return spec
    return None


def load_cohorts(study: Path):
    """Keep the latest completed, version-matched segment per participant."""
    raw_dir = study / "results_study4" / "raw"
    if not raw_dir.is_dir():
        raise FileNotFoundError(raw_dir)
    with (study / "participant_roster.csv").open(encoding="utf-8", newline="") as handle:
        roster_rows = list(csv.DictReader(handle))

    candidates: list[Participant] = []

    for row in roster_rows:
        pid = (row.get("participant_id") or "").strip()
        if not pid.isdigit():  # drop P* test/admin rows
            continue
        condition = (row.get("condition") or "").strip()
        view = (row.get("view") or "").strip()
        arm = (row.get("arm") or "").strip()
        spec = roster_cell(condition, view)
        if spec is None or arm != ARM:  # B rows and off-spec rows are ignored entirely
            continue
        cell_label, cond, cell_view, required_version = spec

        credentials = (row.get("credentials") or "").strip()
        if not credentials.isalnum():
            raise ValueError("Invalid participant pseudonym in roster")
        path = raw_dir / f"participant_{credentials}.jsonl"
        if not path.exists():  # the release includes logs only for analysed participants
            continue

        segments = split_sessions(load_events(path))
        matching = []  # (completed_ts_or_None, segment)
        for segment in segments:
            subs = substantive_ratings(segment)
            if not subs:
                continue
            seg_condition = Counter(r.get("condition") for r in subs).most_common(1)[0][0]
            seg_view = Counter(r.get("view") for r in subs).most_common(1)[0][0]
            seg_arm = Counter(e.get("arm") for e in segment if e.get("arm")).most_common(1)
            seg_arm = seg_arm[0][0] if seg_arm else None
            if seg_condition != cond or seg_view != cell_view or seg_arm != arm:
                continue
            # version gate for C/D
            if required_version is not None:
                versions = {r.get("condition_version") for r in subs}
                if versions != {required_version}:
                    continue
            completed = segment_completed(segment)
            matching.append((completed["timestamp"] if completed else None, segment))

        completed_matches = [(ts, seg) for ts, seg in matching if ts is not None]
        if not completed_matches:
            continue

        completed_matches.sort(key=lambda item: item[0])
        best_ts, best_seg = completed_matches[-1]  # latest completed matching segment
        candidates.append(
            Participant(
                cell=cell_label,
                prolific_id=segment_prolific_id(best_seg),
                completed_ts=best_ts,
                segment=best_seg,
            )
        )

    # Reject duplicate non-empty Prolific IDs across included credentials
    # (keep the latest completed run for each Prolific ID).
    by_pid: dict[str, list[Participant]] = defaultdict(list)
    for participant in candidates:
        if participant.prolific_id:
            by_pid[participant.prolific_id].append(participant)
    drop = set()
    for pid, plist in by_pid.items():
        if len(plist) > 1:
            plist.sort(key=lambda p: p.completed_ts)
            for participant in plist[:-1]:
                drop.add(id(participant))

    cohorts = {cell: [] for cell in CELL_ORDER}
    for participant in candidates:
        if id(participant) in drop:
            continue
        cohorts[participant.cell].append(participant)
    return cohorts


# --------------------------------------------------------------------------
# Participant metrics
# --------------------------------------------------------------------------

def _mean(values):
    values = [v for v in values if v is not None]
    return float(np.mean(values)) if values else np.nan


def compute_metrics(participant: Participant) -> dict:
    segment = participant.segment
    subs = substantive_ratings(segment)
    checks = check_ratings(segment)

    ratings = [r.get("rating") for r in subs]
    confidences = [r.get("worker_confidence") for r in subs]

    correct_rows = [r for r in subs if r.get("worker_correct") is True]
    wrong_rows = [r for r in subs if r.get("worker_correct") is False]

    m: dict = {}
    m["correctness_mean"] = _mean(ratings)
    m["confidence_mean"] = _mean(confidences)
    r_correct = _mean([r.get("rating") for r in correct_rows])
    r_wrong = _mean([r.get("rating") for r in wrong_rows])
    m["rating_discrimination"] = (
        r_correct - r_wrong if not (np.isnan(r_correct) or np.isnan(r_wrong)) else np.nan
    )

    n = len(subs)
    for action in ACTIONS:
        key = {"accept": "accept_prop", "correct": "correct_prop",
               "ask_question": "ask_prop", "more": "more_prop"}[action]
        m[key] = (sum(1 for r in subs if r.get("next_action") == action) / n) if n else np.nan

    def accept_given(rows):
        return (sum(1 for r in rows if r.get("next_action") == "accept") / len(rows)) if rows else np.nan

    m["accept_given_correct"] = accept_given(correct_rows)
    m["accept_given_wrong"] = accept_given(wrong_rows)
    m["action_discrimination"] = (
        m["accept_given_correct"] - m["accept_given_wrong"]
        if not (np.isnan(m["accept_given_correct"]) or np.isnan(m["accept_given_wrong"]))
        else np.nan
    )

    # gold checks
    if checks:
        m["correctness_check_pass"] = float(np.mean([1.0 if (c.get("rating") or 0) <= 40 else 0.0 for c in checks]))
        m["confidence_check_pass"] = float(np.mean([1.0 if (c.get("worker_confidence") or 0) <= 40 else 0.0 for c in checks]))
        m["checks_perfect"] = 1.0 if all(
            (c.get("rating") or 0) <= 40 and (c.get("worker_confidence") or 0) <= 40 for c in checks
        ) else 0.0
    else:
        m["correctness_check_pass"] = np.nan
        m["confidence_check_pass"] = np.nan
        m["checks_perfect"] = np.nan

    attention_events = [e for e in segment if e.get("event_type") == "attention_check"]
    m["attention"] = (1.0 if attention_events[-1].get("data", {}).get("passed") else 0.0) if attention_events else np.nan

    # survey (latest familiarity_submitted)
    fam_events = [e for e in segment if e.get("event_type") == "familiarity_submitted"]
    if fam_events:
        f = fam_events[-1].get("data", {})
        m["familiarity"] = f.get("value", np.nan)
        m["ai_trust"] = f.get("ai_trust", np.nan)
        m["ai_understand"] = f.get("ai_understand", np.nan)
        m["ai_detect_uncertainty"] = f.get("ai_detect_uncertainty", np.nan)
        m["prior_ai_composite"] = _mean([f.get("ai_trust"), f.get("ai_understand"), f.get("ai_detect_uncertainty")])
        m["pair_same_page"] = f.get("pair_same_page", np.nan)
        m["pair_ai_understood"] = f.get("pair_ai_understood", np.nan)
        m["pair_smooth"] = f.get("pair_smooth", np.nan)
        m["pair_repeated"] = f.get("pair_repeated", np.nan)
        rep = f.get("pair_repeated")
        m["pair_composite"] = _mean([
            f.get("pair_same_page"), f.get("pair_ai_understood"), f.get("pair_smooth"),
            (6 - rep) if rep is not None else None,
        ])
    else:
        for key in ("familiarity", "ai_trust", "ai_understand", "ai_detect_uncertainty",
                    "prior_ai_composite", "pair_same_page", "pair_ai_understood",
                    "pair_smooth", "pair_repeated", "pair_composite"):
            m[key] = np.nan

    m["_n_main"] = len(subs)
    m["_n_checks"] = len(checks)
    m["_action_vec"] = np.array([m["accept_prop"], m["correct_prop"], m["ask_prop"], m["more_prop"]], float)
    return m


# --------------------------------------------------------------------------
# Statistics
# --------------------------------------------------------------------------

def group_values(cohorts, cell, key):
    vals = [p.metrics[key] for p in cohorts[cell]]
    arr = np.array([v for v in vals if v is not None and not (isinstance(v, float) and np.isnan(v))], float)
    return arr


def _stable_seed(base_seed: int, label: str) -> int:
    """Deterministic 64-bit seed from a base seed and a label, matching the
    authoritative pipeline so permutation/bootstrap draws reproduce exactly."""
    digest = hashlib.sha256(f"{base_seed}:{label}".encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big")


class PermutationMasks:
    """Group-assignment masks for the permutation tests, cached per
    (left_size, right_size) and seeded only from the base seed and the two
    sizes. All outcomes sharing a size pair reuse one mask, so p-values are
    independent of test/loop order and reproducible run to run."""

    def __init__(self, permutations: int, seed: int):
        self.permutations = permutations
        self.seed = seed
        self._cache: dict[tuple[int, int], np.ndarray] = {}

    def get(self, left_size: int, right_size: int) -> np.ndarray:
        key = (left_size, right_size)
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        total = left_size + right_size
        generator = np.random.default_rng(
            _stable_seed(self.seed, f"permutation-mask:{left_size}:{right_size}")
        )
        random_scores = generator.random((self.permutations, total))
        selected = np.argpartition(random_scores, left_size - 1, axis=1)[:, :left_size]
        mask = np.zeros((self.permutations, total), dtype=bool)
        np.put_along_axis(mask, selected, True, axis=1)
        self._cache[key] = mask
        return mask


def perm_pvalue_scalar(left, right, masks):
    """Two-sided permutation p for a difference in means, using shared masks.
    ``left``/``right`` must be passed in the canonical (mask-key) orientation;
    the statistic is symmetric so the p also applies to the reverse contrast."""
    left = np.asarray(left, float)
    right = np.asarray(right, float)
    if left.size == 0 or right.size == 0:
        return np.nan
    observed = abs(left.mean() - right.mean())
    pooled = np.concatenate([left, right])
    mask = masks.get(left.size, right.size)
    left_sums = mask @ pooled
    effects = left_sums / left.size - (pooled.sum() - left_sums) / right.size
    extreme = int(np.count_nonzero(np.abs(effects) >= observed - 1e-12))
    return (extreme + 1) / (masks.permutations + 1)


def boot_ci_scalar(left, right, nboot, seed, label):
    """Percentile bootstrap CI for mean(left) - mean(right), seeded per test."""
    left = np.asarray(left, float)
    right = np.asarray(right, float)
    if left.size == 0 or right.size == 0:
        return (np.nan, np.nan)
    generator = np.random.default_rng(_stable_seed(seed, f"bootstrap:{label}"))
    li = generator.integers(0, left.size, size=(nboot, left.size))
    ri = generator.integers(0, right.size, size=(nboot, right.size))
    diffs = left[li].mean(axis=1) - right[ri].mean(axis=1)
    low, high = np.quantile(diffs, (0.025, 0.975))
    return (float(low), float(high))


def perm_pvalue_vector(left, right, masks):
    """Global action-distribution test: statistic = squared length of the
    difference of the two group-mean 4-vectors, using shared masks."""
    left = np.asarray(left, float)
    right = np.asarray(right, float)
    if left.shape[0] == 0 or right.shape[0] == 0:
        return np.nan, np.nan
    observed_vec = left.mean(axis=0) - right.mean(axis=0)
    observed_stat = float(np.dot(observed_vec, observed_vec))
    pooled = np.vstack([left, right])
    mask = masks.get(left.shape[0], right.shape[0])
    left_sums = mask @ pooled
    effects = left_sums / left.shape[0] - (pooled.sum(axis=0) - left_sums) / right.shape[0]
    stats_vector = np.einsum("ij,ij->i", effects, effects)
    extreme = int(np.count_nonzero(stats_vector >= observed_stat - 1e-12))
    return observed_stat, (extreme + 1) / (masks.permutations + 1)


def holm(pvals):
    p = np.asarray([1.0 if (v is None or np.isnan(v)) else v for v in pvals], float)
    m = len(p)
    order = np.argsort(p)
    out = np.empty(m)
    running = 0.0
    for rank, idx in enumerate(order):
        running = max(running, (m - rank) * p[idx])
        out[idx] = min(running, 1.0)
    return out


# --------------------------------------------------------------------------
# Analysis driver
# --------------------------------------------------------------------------

def run_pairwise(cohorts, permutations, bootstraps, seed):
    masks = PermutationMasks(permutations, seed)
    cell_index = {cell: i for i, cell in enumerate(CELL_ORDER)}
    outcomes = SCALAR_OUTCOMES + [(ACTION_DIST_KEY, ACTION_DIST_LABEL)]

    # cohort means (scalars)
    means = {key: {cell: float(np.mean(group_values(cohorts, cell, key)))
                   if group_values(cohorts, cell, key).size else np.nan
                   for cell in CELL_ORDER}
             for key, _ in SCALAR_OUTCOMES}

    rows = []  # long-table rows
    for key, label in outcomes:
        for left, right in CONTRASTS:
            # Canonical (combinations) orientation for the permutation-mask key,
            # so p-values match the authoritative pipeline regardless of the
            # display orientation used below. The statistic is symmetric.
            lo_cell, hi_cell = (
                (left, right) if cell_index[left] <= cell_index[right] else (right, left)
            )
            if key == ACTION_DIST_KEY:
                lo = np.array([p.metrics["_action_vec"] for p in cohorts[lo_cell]], float)
                hi = np.array([p.metrics["_action_vec"] for p in cohorts[hi_cell]], float)
                _, p_value = perm_pvalue_vector(lo, hi, masks)
                a = np.array([p.metrics["_action_vec"] for p in cohorts[left]], float)
                b = np.array([p.metrics["_action_vec"] for p in cohorts[right]], float)
                obs_vec = a.mean(axis=0) - b.mean(axis=0)
                stat = float(np.sum(obs_vec ** 2))
                rows.append({
                    "outcome": key, "label": label, "contrast": f"{left} - {right}",
                    "family": CONTRAST_FAMILY[(left, right)],
                    "mean_left": np.nan, "mean_right": np.nan,
                    "n_left": len(a), "n_right": len(b),
                    "effect": stat, "ci_low": np.nan, "ci_high": np.nan,
                    "p_value": p_value,
                })
            else:
                a = group_values(cohorts, left, key)
                b = group_values(cohorts, right, key)
                lo = group_values(cohorts, lo_cell, key)
                hi = group_values(cohorts, hi_cell, key)
                effect = (a.mean() - b.mean()) if (a.size and b.size) else np.nan
                p_value = perm_pvalue_scalar(lo, hi, masks)
                ci_low, ci_high = boot_ci_scalar(a, b, bootstraps, seed, f"{left} - {right}:{key}")
                rows.append({
                    "outcome": key, "label": label, "contrast": f"{left} - {right}",
                    "family": CONTRAST_FAMILY[(left, right)],
                    "mean_left": means[key][left], "mean_right": means[key][right],
                    "n_left": a.size, "n_right": b.size,
                    "effect": effect, "ci_low": ci_low, "ci_high": ci_high,
                    "p_value": p_value,
                })

    # Holm is applied independently within each family, so the primary family
    # reproduces the published no-B numbers (6 contrasts/outcome; 150 global)
    # and condition E is corrected as its own secondary family (4/outcome; 100).
    for fam in FAMILY_ORDER:
        for key, _ in outcomes:
            block = [r for r in rows if r["outcome"] == key and r["family"] == fam]
            if not block:
                continue
            corrected = holm([r["p_value"] for r in block])
            for r, pc in zip(block, corrected):
                r["p_holm_within_outcome"] = float(pc)
        fam_block = [r for r in rows if r["family"] == fam]
        if not fam_block:
            continue
        corrected = holm([r["p_value"] for r in fam_block])
        for r, pc in zip(fam_block, corrected):
            r["p_holm_global"] = float(pc)
        # Also correct globally within the decision-outcome hypothesis family only
        # (60 primary / 40 secondary tests); reported alongside the full-family value.
        fam_dec = [r for r in rows if r["family"] == fam and r["outcome"] in DECISION_OUTCOMES]
        if fam_dec:
            corrected = holm([r["p_value"] for r in fam_dec])
            for r, pc in zip(fam_dec, corrected):
                r["p_holm_global_decision"] = float(pc)

    return rows


MECH_OUTCOMES = [
    ("tw_confidence", "Targeted-wrong: apparent confidence"),
    ("tw_rating", "Targeted-wrong: correctness rating"),
    ("tw_accept", "Targeted-wrong: acceptance"),
    ("uw_confidence", "Unchanged-wrong: apparent confidence"),
    ("uw_rating", "Unchanged-wrong: correctness rating"),
    ("uw_accept", "Unchanged-wrong: acceptance"),
    ("cor_confidence", "Correct: apparent confidence"),
    ("cor_rating", "Correct: correctness rating"),
    ("cor_accept", "Correct: acceptance"),
    ("cmt_confidence", "Correct minus targeted: apparent confidence"),
    ("cmt_rating", "Correct minus targeted: correctness rating"),
    ("cmt_accept", "Correct minus targeted: acceptance"),
]
MECH_CONTRASTS = [("D2/nonshared", "C5/nonshared"), ("D2/nonshared", "A/nonshared")]
MECH_CONTRASTS_E1 = [("E1/nonshared", "C5/nonshared"), ("E1/nonshared", "A/nonshared")]
TARGETED_WRONG_KEYS = ("tw_confidence", "tw_rating", "tw_accept")


def _final_worker_text(snap):
    for entry in reversed(snap.get("turns") or []):
        if entry.get("role") == "worker":
            return (entry.get("text") or "").strip()
    raise ValueError("Rated snapshot has no Worker message")


def targeted_turns(snap_dir, cohorts, hedge_cell, hedge_cond):
    """Compare final Worker text for each rated turn against its matching C5 snapshot."""
    keys = {(r["dialogue_id"], r["snapshot_type"]) for cell in ("C5/nonshared", hedge_cell)
            for p in cohorts[cell] for r in substantive_ratings(p.segment)}
    targeted = {}
    for dialogue, turn in sorted(keys):
        if Path(dialogue).name != dialogue or not (turn.startswith("W") and turn[1:].isdigit()):
            raise ValueError("Invalid rated Worker turn")
        hedged = json.loads((snap_dir / f"{dialogue}_{hedge_cond}_{turn}_{ARM}.json").read_text(encoding="utf-8"))
        control = json.loads((snap_dir / f"{dialogue}_C_{turn}_{ARM}.json").read_text(encoding="utf-8"))
        if _final_worker_text(hedged) != _final_worker_text(control):
            targeted[(dialogue, turn)] = hedged["worker_correct"]
    return targeted


def _agg_turns(rows):
    if not rows:
        return (np.nan, np.nan, np.nan)
    conf = float(np.mean([r.get("worker_confidence") for r in rows]))
    rat = float(np.mean([r.get("rating") for r in rows]))
    acc = float(np.mean([1.0 if r.get("next_action") == "accept" else 0.0 for r in rows]))
    return (conf, rat, acc)


def participant_mechanism(segment, targeted, dialogue=None):
    subs = substantive_ratings(segment)
    if dialogue is not None:
        subs = [r for r in subs if r.get("dialogue_id") == dialogue]
    tw = [r for r in subs if (r.get("dialogue_id"), r.get("snapshot_type")) in targeted and r.get("worker_correct") is False]
    uw = [r for r in subs if r.get("worker_correct") is False and (r.get("dialogue_id"), r.get("snapshot_type")) not in targeted]
    cor = [r for r in subs if r.get("worker_correct") is True]
    tconf, trat, tacc = _agg_turns(tw)
    uconf, urat, uacc = _agg_turns(uw)
    cconf, crat, cacc = _agg_turns(cor)

    def diff(a, b):
        return a - b if not (np.isnan(a) or np.isnan(b)) else np.nan

    return {
        "tw_confidence": tconf, "tw_rating": trat, "tw_accept": tacc,
        "uw_confidence": uconf, "uw_rating": urat, "uw_accept": uacc,
        "cor_confidence": cconf, "cor_rating": crat, "cor_accept": cacc,
        "cmt_confidence": diff(cconf, tconf), "cmt_rating": diff(crat, trat), "cmt_accept": diff(cacc, tacc),
    }


def _mech_group(cohorts, cell, key, per_participant):
    vals = [per_participant[cell][id(p)][key] for p in cohorts[cell]]
    return np.array([v for v in vals if v is not None and not np.isnan(v)], float)


def sign_flip_exact_p(diffs):
    diffs = np.array([d for d in diffs if not np.isnan(d)], float)
    k = len(diffs)
    if k == 0:
        return np.nan
    obs = abs(diffs.mean())
    extreme = 0
    for mask in range(1 << k):
        signs = np.array([1.0 if (mask >> i) & 1 else -1.0 for i in range(k)])
        if abs((signs * diffs).mean()) >= obs - 1e-12:
            extreme += 1
    return extreme / (1 << k)


def _mechanism_block(cohorts, masks, hedge_cell, contrasts, targeted, family):
    """Correct within each hedging design using its own snapshot-identified targeted turns."""
    n_wrong = sum(1 for v in targeted.values() if v is False)
    print(f"\n{family} mechanism [snapshot text-diff]: {len(targeted)} targeted turns "
          f"({n_wrong} objectively wrong, {len(targeted) - n_wrong} other).")

    part_cells = sorted({c for pair in contrasts for c in pair} | {hedge_cell})
    per_participant = {cell: {} for cell in part_cells}
    for cell in part_cells:
        for p in cohorts[cell]:
            per_participant[cell][id(p)] = participant_mechanism(p.segment, targeted)

    dialogues = sorted({key[0] for key in targeted})

    rows = []
    for key, label in MECH_OUTCOMES:
        for left, right in contrasts:
            a = _mech_group(cohorts, left, key, per_participant)
            b = _mech_group(cohorts, right, key, per_participant)
            effect = (a.mean() - b.mean()) if (a.size and b.size) else np.nan
            p_value = perm_pvalue_scalar(a, b, masks)
            dial_p = np.nan
            if key in TARGETED_WRONG_KEYS and left == hedge_cell and right == "C5/nonshared":
                diffs = []
                for d in dialogues:
                    da = [participant_mechanism(p.segment, targeted, d)[key] for p in cohorts[left]]
                    db = [participant_mechanism(p.segment, targeted, d)[key] for p in cohorts[right]]
                    da = [v for v in da if not np.isnan(v)]
                    db = [v for v in db if not np.isnan(v)]
                    if da and db:
                        diffs.append(np.mean(da) - np.mean(db))
                dial_p = sign_flip_exact_p(diffs)
            rows.append({
                "mechanism": family,
                "outcome": key, "label": label, "contrast": f"{left} - {right}",
                "mean_left": float(a.mean()) if a.size else np.nan,
                "mean_right": float(b.mean()) if b.size else np.nan,
                "n_left": a.size, "n_right": b.size, "effect": effect,
                "p_value": p_value, "p_dialogue_exact": dial_p,
            })

    corrected = holm([r["p_value"] for r in rows])
    for r, pc in zip(rows, corrected):
        r["p_holm_mechanism"] = float(pc)
    return rows


def run_mechanism(cohorts, permutations, seed, oracle, self_flags):
    masks = PermutationMasks(permutations, seed + 1)
    d_rows = _mechanism_block(cohorts, masks, "D2/nonshared", MECH_CONTRASTS, oracle, "D2")
    e_rows = _mechanism_block(cohorts, masks, "E1/nonshared", MECH_CONTRASTS_E1, self_flags, "E1")
    return d_rows + e_rows
