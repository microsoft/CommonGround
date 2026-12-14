"""Shared paths, loaders and metrics for reproducing "Referential Uncertainty in Human-AI Collaboration"
(Poelitz, Doshi-Velez, Lindley; arXiv:2609.39518) from the public data release."""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
DEFAULT_DATA = HERE.parents[1] / "data"
DEFAULT_OUT = HERE / "results"
TEST_SESSIONS = "sessions_01_15_and_01_16_2026.json"
DIALOGUES = {"image": "puzzles_worker_dialogues_organized", "text": "puzzles_worker_dialogues_text_organized"}
MODELS = {"gpt41": "GPT-4.1", "gpt5": "GPT-5", "gpt55": "GPT-5.5"}
NCLS = 24                                      # pieces on the Worker's palette

pd.set_option("display.width", 250)
pd.set_option("display.max_columns", 40)
pd.set_option("display.max_colwidth", 60)


def cli(description: str) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--data", type=Path, default=DEFAULT_DATA, help="the public release folder (default: %(default)s)")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="where tables and figures go (default: %(default)s)")
    return parser.parse_args()


class Output:
    """Prints each table and writes it as CSV; writes figures as PDF."""

    def __init__(self, out: Path):
        self.tables, self.figures = out / "tables", out / "figures"
        self.tables.mkdir(parents=True, exist_ok=True)
        self.figures.mkdir(parents=True, exist_ok=True)

    def table(self, name: str, title: str, df: pd.DataFrame, index: bool = True) -> None:
        print(f"\n### {title}\n{df.to_string(index=index)}")
        df.to_csv(self.tables / f"{name}.csv", index=index)

    def figure(self, fig, name: str) -> None:
        import matplotlib.pyplot as plt
        fig.savefig(self.figures / name, bbox_inches="tight")
        plt.close(fig)
        print(f"[figure] {self.figures / name}")


def header(text: str) -> None:
    print("\n" + "=" * 100 + f"\n{text}\n" + "=" * 100)


def load_jsonl(path: Path) -> list[dict]:
    with open(path, encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def test_sessions(data: Path) -> set[str]:
    return set(json.loads((data / TEST_SESSIONS).read_text(encoding="utf-8")))


def session_files(data: Path, modality: str = "image") -> list[tuple[Path, list[dict]]]:
    """The test-set dialogue files: one per session, one record per puzzle."""
    allowed = test_sessions(data)
    out = []
    for path in sorted((data / DIALOGUES[modality]).glob("*.jsonl")):
        records = load_jsonl(path)
        if records and records[0].get("session_id", "") in allowed:
            out.append((path, records))
    return out


def concatenated_session(records: list[dict]) -> list[dict]:
    """A session's puzzles as one dialogue, as replayed to the models: the first system prompt, then every other
    message in puzzle order, with consecutive messages of the same role merged. turn_index indexes this list."""
    merged = [next(m for m in records[0]["messages"] if m["role"] == "system")]
    for record in records:
        for message in record["messages"]:
            if message["role"] == "system":
                continue
            if merged[-1]["role"] == message["role"]:
                previous = merged[-1]
                if isinstance(previous.get("content"), str) and isinstance(message.get("content"), str):
                    merged[-1] = {**previous, "content": previous["content"] + "\n" + message["content"]}
            else:
                merged.append(message)
    return merged


def ground_truth(data: Path, modality: str = "image") -> dict[tuple[str, int], int | None]:
    """{(dialogue_id, turn_index): intended piece} for every Worker turn, from ground_truth_piece on the Helper's
    preceding message (annotated by the research team; included in the released dialogues)."""
    gt = {}
    for path, records in session_files(data, modality):
        messages = concatenated_session(records)
        for t, message in enumerate(messages):
            if message["role"] == "assistant":
                previous = messages[t - 1] if t >= 1 else {}
                g = previous.get("ground_truth_piece") if previous.get("role") == "user" else None
                gt[(path.stem, t)] = int(g) if g is not None else None
    return gt


# --- responses -------------------------------------------------------------------------------------------------------

def placed_piece(text):
    m = re.search(r"\bPLACE\s+piece\s*#?(\d{1,2})\b", text or "", re.I)
    return int(m.group(1)) if m and 0 <= int(m.group(1)) <= 23 else None


def is_action(text) -> bool:
    return placed_piece(text) is not None or bool(re.search(r"\bMOVE\s+piece\b", text or "", re.I))


def belief_entropy(belief) -> float:
    if not belief:
        return np.nan
    p = np.array([float(v) for v in belief.values()], float)
    p = p[p > 0]
    return float(-(p * np.log(p)).sum()) if p.size else np.nan


def piece_logprobs(top_logprobs) -> dict[int, float]:
    """{piece: highest log-prob} over the piece-number tokens among the top-20 alternatives."""
    lp = {}
    for entry in top_logprobs or []:
        token = (entry.get("token") or "").strip()
        if re.fullmatch(r"[0-9]{1,2}", token) and int(token) < NCLS:
            lp[int(token)] = max(lp.get(int(token), -1e9), entry["logprob"])
    return lp


# --- metrics ---------------------------------------------------------------------------------------------------------

def auroc(score, positive) -> float:
    """Rank-based AUROC as reported in the paper (argsort ordinal ranks, not averaged ties)."""
    score, positive = np.asarray(score, float), np.asarray(positive, float)
    keep = ~np.isnan(score) & ~np.isnan(positive)
    score, positive = score[keep], positive[keep].astype(int)
    n1, n0 = int(positive.sum()), int((1 - positive).sum())
    if n1 == 0 or n0 == 0:
        return np.nan
    order = score.argsort()
    ranks = np.empty(len(score), float)
    ranks[order] = np.arange(1, len(score) + 1)
    return (ranks[positive == 1].sum() - n1 * (n1 + 1) / 2) / (n1 * n0)


def ece(conf, correct, n_bins: int = 10) -> float:
    """Expected calibration error with equal-width bins."""
    conf, correct = np.asarray(conf, float), np.asarray(correct, float)
    keep = ~np.isnan(conf) & ~np.isnan(correct)
    conf, correct = conf[keep], correct[keep]
    if not len(conf):
        return np.nan
    edges = np.linspace(0, 1, n_bins + 1)
    total = 0.0
    for lo, hi in zip(edges[:-1], edges[1:]):
        sel = (conf >= lo) & (conf < hi) if hi < 1 else (conf >= lo) & (conf <= hi)
        if sel.sum():
            total += abs(correct[sel].mean() - conf[sel].mean()) * sel.sum() / len(conf)
    return float(total)


def brier(conf, correct) -> float:
    conf, correct = np.asarray(conf, float), np.asarray(correct, float)
    keep = ~np.isnan(conf) & ~np.isnan(correct)
    return float(np.mean((conf[keep] - correct[keep]) ** 2)) if keep.any() else np.nan


def holm(pvals) -> np.ndarray:
    p = np.asarray(pvals, float)
    out, running = np.empty(len(p)), 0.0
    for rank, idx in enumerate(np.argsort(p)):
        running = max(running, min(1.0, (len(p) - rank) * p[idx]))
        out[idx] = running
    return out
