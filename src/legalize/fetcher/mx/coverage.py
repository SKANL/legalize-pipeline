"""Evidence-based coverage audit; no inferred historical completeness."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from legalize.fetcher.mx.collection import SOURCE_IDS
from legalize.fetcher.mx.inventory import inventory
from legalize.fetcher.mx.snapshots import write_json


def audit(root, authoritative=None):
    result = inventory(root)
    official = authoritative or {}
    for row in result["sources"]:
        source = row["source"]
        evidence = official.get(source)
        row["authoritative_total"] = None
        row["authoritative_scope"] = None
        row["catalogue_percent"] = (
            round(
                100
                * (row["catalogue_urls"] - row["catalogue_not_extracted"])
                / row["catalogue_urls"],
                2,
            )
            if row["catalogue_urls"]
            else None
        )
        if evidence:
            # A count alone cannot establish matching identity, archival scope or text fidelity.
            row["authoritative_total"] = evidence["total"]
            row["authoritative_scope"] = evidence["scope"]
            row["authoritative_evidence"] = evidence["url"]
        row["coverage"] = "unverified"
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--authoritative", type=Path)
    a = p.parse_args()
    evidence = json.loads(a.authoritative.read_text()) if a.authoritative else {}
    if set(evidence) - set(SOURCE_IDS):
        p.error("Unknown source in official count manifest")
    write_json(a.out, audit(a.root, evidence))


if __name__ == "__main__":
    main()
