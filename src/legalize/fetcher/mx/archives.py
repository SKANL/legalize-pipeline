"""Historical web captures and indexed official link imports.

Archive captures are secondary evidence, never counted as primary coverage.
Only explicit, scoped official URLs are queried; no access challenge is bypassed.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from legalize.fetcher.mx import channels, collection, snapshots

CDX = "https://web.archive.org/cdx/search/cdx"


def indexed_rows(source, links):
    """Accept externally indexed links; the original official host is downloaded."""
    for item in links:
        row = channels.document(
            source,
            item["url"],
            channels.ROOTS[source],
            item.get("title", ""),
            acquisition_method="search_index",
            catalogue_url=item.get("index_url"),
        )
        if row:
            yield row


def captures(source, url, emit, limit=100):
    if not channels.document(source, url, channels.ROOTS[source]):
        raise ValueError("Archive target must be a scoped official document URL")
    response = snapshots.request(
        CDX,
        params={
            "url": url,
            "matchType": "exact",
            "output": "json",
            "filter": "statuscode:200",
            "fl": "timestamp,original,mimetype",
            "limit": limit,
        },
    )
    data = response.json()
    if not data or data[0] != ["timestamp", "original", "mimetype"]:
        return
    for stamp, original, mime in data[1:]:
        if original != url or not re.fullmatch(r"\d{14}", stamp) or mime != "application/pdf":
            continue
        yield snapshots.record(
            f"https://web.archive.org/web/{stamp}id_/{original}",
            f"Historical capture {stamp}: {original}",
            "pdf",
            original_url=original,
            capture_timestamp=stamp,
            channel="archived_copy",
            preserve_original=True,
        )
    if len(data) - 1 >= limit:
        emit(url, "Archive capture limit reached")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--manifest", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    a = p.parse_args()
    errors = []
    for item in json.loads(a.manifest.read_text()):
        source = item["source"]
        target = a.out / source / ("historical" if item.get("archive") else "indexed")
        target.mkdir(parents=True, exist_ok=True)
        try:
            rows = (
                captures(
                    source, item["url"], lambda u, e: errors.append({"url": u, "error": str(e)})
                )
                if item.get("archive")
                else indexed_rows(source, [item])
            )
            for row in rows:
                collection.collect_one(row, target)
        except Exception as exc:
            errors.append({"url": item["url"], "error": str(exc)})
    snapshots.write_json(a.out / "archive-audit.json", errors)


if __name__ == "__main__":
    main()
