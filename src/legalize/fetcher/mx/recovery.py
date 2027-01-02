"""Durable, source-aware recovery of discovered Mexican public documents.

The repository is the checkpoint: each run publishes only new attempts, and
the next run reconciles every earlier catalogue and document record.
"""

from __future__ import annotations

import argparse
import json
import time
from collections import Counter
from datetime import date, timedelta
from pathlib import Path, PurePosixPath
from types import SimpleNamespace
from zipfile import BadZipFile, ZipFile

from legalize.fetcher.mx import collection, snapshots
from legalize.fetcher.mx.inventory import source_for


def read_records(root):
    """Read primary catalogues and matching metadata, including archived runs."""

    def decode(path, data, has_text):
        source = source_for(path)
        if source is None:
            return
        if isinstance(data, list) and path.name == "catalog.json":
            for row in data:
                if (
                    isinstance(row, dict)
                    and row.get("url")
                    and row.get("channel") not in ("official_alternative", "archived_copy")
                ):
                    yield source, row, False
        elif (
            isinstance(data, dict)
            and data.get("url")
            and data.get("status")
            and data.get("channel") not in ("official_alternative", "archived_copy")
        ):
            yield source, data, has_text and data["status"] == "extracted"

    for path in root.rglob("*.json"):
        if source_for(path) is None:
            continue
        try:
            yield from decode(path, json.loads(path.read_text()), path.with_suffix(".md").is_file())
        except (OSError, ValueError):
            continue
    for path in root.rglob("*.zip"):
        try:
            archive = ZipFile(path)
        except (BadZipFile, OSError):
            continue
        with archive:
            names = set(archive.namelist())
            for name in names:
                member = PurePosixPath(name)
                if member.suffix != ".json" or source_for(member) is None:
                    continue
                try:
                    yield from decode(
                        member,
                        json.loads(archive.read(name)),
                        str(member.with_suffix(".md")) in names,
                    )
                except (OSError, ValueError):
                    continue


def pending_rows(root, sources):
    catalogues = {s: {} for s in sources}
    complete = {s: set() for s in sources}
    failures = {s: Counter() for s in sources}
    for source, row, extracted in read_records(root):
        if source not in catalogues:
            continue
        url = row["url"].split("#", 1)[0]
        if extracted and (
            row.get("page_coverage") == "all_pages_have_text"
            or (row.get("page_coverage") != "partial" and not row.get("empty_pages"))
        ):
            complete[source].add(url)
        if (
            row.get("status") in ("failed", "downloaded_only")
            or row.get("page_coverage") == "partial"
        ):
            failures[source][url] += 1
        if row.get("kind"):
            catalogues[source][url] = {
                k: v
                for k, v in row.items()
                if k
                in (
                    "url",
                    "title",
                    "kind",
                    "source_id",
                    "publication_date",
                    "court",
                    "catalogue_url",
                )
            }
    return catalogues, complete, failures


def run(
    root,
    out,
    sources,
    budget,
    limit=0,
    history_end=None,
    history_days=0,
    browser=False,
    extra_channels=False,
    profiles=None,
    quality_pages=0,
):
    catalogues, complete, failures = pending_rows(root, sources)
    deadline = time.monotonic() + budget if budget else float("inf")
    summaries = []
    for index, source in enumerate(sources):
        # Reserve a fair share of the remaining wall-clock budget for each source.
        source_deadline = min(
            deadline,
            time.monotonic() + max(0, deadline - time.monotonic()) / (len(sources) - index),
        )
        target = out / source
        target.mkdir(parents=True, exist_ok=True)
        errors = []
        if history_days and time.monotonic() < source_deadline:
            args = SimpleNamespace(
                end=history_end,
                days=history_days,
                years=tuple(
                    range(
                        history_end.year,
                        (history_end - timedelta(days=history_days - 1)).year - 1,
                        -1,
                    )
                ),
                registry_pages=54,
                pages=0,
                limit=0,
            )
            try:
                for row in collection.discover(
                    source,
                    args,
                    lambda u, e, errors=errors: errors.append({"scope": str(u), "error": str(e)}),
                ):
                    catalogues[source][row["url"]] = row
                    if time.monotonic() >= source_deadline:
                        errors.append(
                            {"scope": "history", "error": "Time budget exhausted during discovery"}
                        )
                        break
            except Exception as exc:
                errors.append({"scope": "history", "error": str(exc)})
        channel_deadline = time.monotonic() + max(0, source_deadline - time.monotonic()) * 0.35
        if extra_channels and time.monotonic() < channel_deadline:
            from legalize.fetcher.mx.channels import discover as discover_channels

            try:
                for row in discover_channels(
                    source,
                    lambda u, e, errors=errors: errors.append({"scope": str(u), "error": str(e)}),
                    profile=(profiles or {}).get(source),
                ):
                    catalogues[source].setdefault(row["url"], row)
                    if time.monotonic() >= channel_deadline:
                        break
            except Exception as exc:
                errors.append({"scope": "channels", "error": str(exc)})
        if browser and time.monotonic() < source_deadline:
            from legalize.fetcher.mx.browser import discover

            try:
                for row in discover(
                    source,
                    lambda u, e, errors=errors: errors.append({"scope": str(u), "error": str(e)}),
                    profile=(profiles or {}).get(source),
                ):
                    catalogues[source][row["url"]] = row
                    if time.monotonic() >= source_deadline:
                        break
            except Exception as exc:
                errors.append({"scope": "browser", "error": str(exc)})
        rows = catalogues[source]
        snapshots.write_json(target / "catalog.json", list(rows.values()))
        queue = sorted(
            (url for url in rows if url not in complete[source]),
            key=lambda url: (failures[source][url], url),
        )
        counts = Counter()

        def checkpoint(
            source=source, rows=rows, complete=complete, queue=queue, counts=counts, errors=errors
        ):
            return {
                "source": source,
                "catalogue_urls": len(rows),
                "previously_extracted": len(set(rows) & complete[source]),
                "queued": len(queue),
                "attempted": sum(counts.values()),
                "statuses": dict(counts),
                "pending": len(queue) - counts["extracted"],
                "errors": errors,
                "coverage": "unverified",
            }

        snapshots.write_json(target / "recovery.json", checkpoint())
        for url in queue[: limit or None]:
            if time.monotonic() >= source_deadline:
                break
            row = {**rows[url], "preserve_original": True}
            try:
                result = collection.collect_one(row, target)
                status = result["status"]
                if status == "extracted" and result.get("page_coverage") == "partial":
                    status = "partial"
                counts[status] += 1
                if (
                    quality_pages
                    and result.get("id")
                    and (target / (result["id"] + ".pdf")).exists()
                ):
                    from legalize.fetcher.mx.quality import pdf_tables

                    try:
                        pdf = (target / (result["id"] + ".pdf")).read_bytes()
                        tables, truncated = pdf_tables(pdf, quality_pages)
                        if tables:
                            (target / (result["id"] + ".tables.md")).write_text(tables)
                        snapshots.write_json(
                            target / (result["id"] + ".quality.json"),
                            {
                                "table_page_budget_reached": truncated,
                                "table_text": bool(tables),
                                "validated": False,
                            },
                        )
                    except Exception as exc:
                        errors.append(
                            {"scope": url, "error": "Supplemental table extraction: " + str(exc)}
                        )
            except Exception as exc:
                errors.append({"scope": url, "error": str(exc)})
                counts["failed"] += 1
            snapshots.write_json(target / "recovery.json", checkpoint())
        summaries.append(checkpoint())
    out.mkdir(parents=True, exist_ok=True)
    snapshots.write_json(out / "summary.json", summaries)
    return summaries


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--source", action="append", choices=collection.SOURCE_IDS)
    p.add_argument("--budget", type=int, default=1800)
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--history-end", type=date.fromisoformat, default=date.today())
    p.add_argument("--history-days", type=int, default=0)
    p.add_argument("--browser", action="store_true")
    p.add_argument("--extra-channels", action="store_true")
    p.add_argument("--channel-profile", type=Path)
    p.add_argument("--quality-pages", type=int, default=0)
    a = p.parse_args()
    print(
        json.dumps(
            run(
                a.root,
                a.out,
                a.source or collection.SOURCE_IDS,
                a.budget,
                a.limit,
                a.history_end,
                a.history_days,
                a.browser,
                a.extra_channels,
                json.loads(a.channel_profile.read_text()) if a.channel_profile else None,
                a.quality_pages,
            ),
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
