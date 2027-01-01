"""Mérida's numbered official gazette PDF archive, with explicit issue ranges.

A numbered candidate is not a discovered document until the server returns a PDF.
Numbering is the observed archive convention, not a guarantee an issue exists.
"""

from __future__ import annotations

import argparse
import time
from pathlib import Path

from legalize.fetcher.mx.snapshots import GAC, extract, record, write_json


def issue_url(number, suffix=""):
    lower = (number - 1) // 100 * 100 + 1
    return GAC + f"doc/{lower}-{lower + 99}/gaceta_{number}{suffix}.pdf"


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--start", type=int, required=True)
    p.add_argument("--end", type=int, required=True)
    p.add_argument("--include-bis", action="store_true")
    p.add_argument("--budget-seconds", type=int, default=5400)
    args = p.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    rows = []
    for n in range(args.end, args.start - 1, -1):
        for suffix in ("", "Bis") if args.include_bis else ("",):
            rows.append(record(issue_url(n, suffix), f"Gaceta Municipal {n}{suffix}"))
    write_json(args.out / "candidates.json", rows)
    results = []
    deadline = time.monotonic() + args.budget_seconds
    for row in rows:
        if time.monotonic() >= deadline:
            break
        results.append(extract(row, args.out))
        write_json(
            args.out / "summary.json",
            {
                "candidates": len(rows),
                "attempted": len(results),
                "downloaded": sum(bool(r.get("downloaded")) for r in results),
                "extracted": sum(r["status"] == "extracted" for r in results),
            },
        )
    print((args.out / "summary.json").read_text(), flush=True)


if __name__ == "__main__":
    main()
