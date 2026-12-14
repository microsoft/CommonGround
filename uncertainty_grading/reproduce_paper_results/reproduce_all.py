"""Reproduce the tables and figures of "Referential Uncertainty in Human-AI Collaboration" (arXiv:2609.39518) from
the public data release. Prints every table, writes them to <out>/tables/*.csv, the figures to <out>/figures/*.pdf
and the printed report to <out>/report.txt.

    python reproduce_all.py [--data <release folder>] [--out <results folder>]
"""
from __future__ import annotations

import sys
import time

import dataset
import human_study
import model_experiments
from common import Output, cli


class Tee:
    def __init__(self, *streams):
        self.streams = streams

    def write(self, text):
        for s in self.streams:
            s.write(text)

    def flush(self):
        for s in self.streams:
            s.flush()


def main():
    args = cli(__doc__)
    out = Output(args.out)
    with open(args.out / "report.txt", "w", encoding="utf-8") as report:
        stdout, sys.stdout = sys.stdout, Tee(sys.stdout, report)
        try:
            start = time.time()
            print(f"Data: {args.data.resolve()}")
            dataset.run(args.data, out)
            model_experiments.run(args.data, out)
            human_study.run(args.data, out)
            print(f"\nDone in {time.time() - start:.0f} s. Tables: {out.tables}  Figures: {out.figures}")
        finally:
            sys.stdout = stdout


if __name__ == "__main__":
    main()
