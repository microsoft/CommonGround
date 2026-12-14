"""Table 8: the source Helper-Worker dialogues (44 test sessions)."""
from __future__ import annotations

import statistics
from collections import Counter

import pandas as pd

from common import Output, cli, header, session_files


def run(data, out: Output) -> None:
    header("Section 3.1 / Appendix A.1 - dataset summary (Table 8)")
    sessions = session_files(data, "image")
    records = [r for _, rs in sessions for r in rs]
    roles = Counter(m["role"] for r in records for m in r["messages"])
    lengths = [len(r["messages"]) for r in records]
    shared = sum(bool(r["shared_view"]) for r in records)
    per_puzzle = Counter(r["puzzle_number"] for r in records)
    rows = [
        ("Dialogues (session x puzzle)", len(records)),
        ("Sessions (Helper-Worker pairs)", len(sessions)),
        ("View (shared / non-shared)", f"{shared} / {len(records) - shared}"),
        ("Puzzles per session", " ".join(f"P{k}:{v}" for k, v in sorted(per_puzzle.items()))),
        ("Target size (blocks)", Counter(r["num_pieces"] for r in records).most_common(1)[0][0]),
        ("Completed (pair agreed solved)", f"{sum(bool(r['completed']) for r in records)} / {len(records)}"),
        ("Messages total (Helper / Worker / system)",
         f"{sum(roles.values()):,} ({roles['user']:,} / {roles['assistant']:,} / {roles['system']:,})"),
        ("Messages per dialogue (mean / median / range)",
         f"{statistics.mean(lengths):.1f} / {statistics.median(lengths):g} / {min(lengths)}-{max(lengths)}"),
    ]
    out.table("table08_dataset", "Table 8 - source dialogues", pd.DataFrame(rows, columns=["Property", "Value"]),
              index=False)


if __name__ == "__main__":
    args = cli(__doc__)
    run(args.data, Output(args.out))
