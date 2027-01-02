"""Native Legalize snapshot collection for Mexico's public legal sources.

Snapshots are not legislative history. No publication date, status or fictional
amendment is inferred from a download date.
"""

from __future__ import annotations

import json
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

import click

from legalize.fetcher.mx import (
    courts,
    expanded,
    hybrid,
    formats,
    imports,
    platiica,
    publications,
    scjn_export,
    senado,
    snapshots,
)

SOURCE_IDS = (*snapshots.SOURCE_IDS, "scjn_sentencias", "sjf_gaceta", *expanded.PAGES)
PUBLICATIONS = {"ojn_federal", "merida_ojn", "merida_registro", "scjn_sentencias", "sjf_gaceta"}


def discover(source, args, emit):
    if source == "platiica":
        yield from platiica.discover(emit, args.pages)
    elif source == "senado":
        yield from senado.discover(emit, args.pages)
    elif source in expanded.PAGES:
        yield from expanded.discover(source, emit, args.pages)
    elif source in PUBLICATIONS:
        yield from publications.discover(source, lambda err: emit("catalogue", err))
    elif source in ("yuc_tsj", "yuc_consejo"):
        start = args.end - timedelta(days=args.days - 1)
        instance = 2 if source == "yuc_tsj" else 1
        for matter in range(1, 9):
            try:
                yield from courts.discover(instance, matter, start, args.end)
            except Exception as e:
                emit(f"matter {matter}", e)
    else:
        yield from snapshots.discover(source, args, emit)


def collect_one(row, target):
    """Idempotent extraction: do not discard previously verified snapshots."""
    import hashlib

    key = hashlib.sha256(row["url"].encode()).hexdigest()[:24]
    metadata = target / (key + ".json")
    if metadata.exists() and (target / (key + ".md")).exists():
        previous = json.loads(metadata.read_text(encoding="utf-8"))
        if (
            previous.get("status") == "extracted"
            and previous.get("page_coverage") != "partial"
            and not row.get("preserve_original")
        ):
            return previous
    # Recognize supported office file formats even when older catalogues named
    # them "html"; keep all incompatible formats explicitly failed.
    suffix = row["url"].lower().split("?", 1)[0]
    structured = formats.kind_for(row["url"])
    if structured or row.get("kind") in formats.KINDS.values():
        return formats.store({**row, "kind": structured or row["kind"]}, target)
    if suffix.endswith(".docx"):
        row = {**row, "kind": "docx"}
    elif suffix.endswith(".doc"):
        row = {**row, "kind": "word"}
    return publications.collect(row, target)


def collect_alternatives(source, args, target):
    """Keep alternative coverage separate from the primary catalogue."""
    target = target / "alternatives"
    target.mkdir(parents=True, exist_ok=True)
    errors = []
    rows = {}

    def emit(scope, error):
        errors.append({"scope": str(scope), "error": str(error)})

    deadline = getattr(args, "deadline", None)

    def expired():
        return deadline is not None and time.monotonic() >= deadline

    catalog = target / "catalog.json"
    if catalog.exists():
        rows.update({row["url"]: row for row in json.loads(catalog.read_text())})
    if not expired():
        for row in hybrid.discover(source, args, emit):
            rows[row["url"]] = row
            if expired():
                break
    snapshots.write_json(catalog, list(rows.values()))
    results = []
    for row in list(rows.values())[: args.limit or None]:
        if expired():
            break
        try:
            results.append(collect_one(row, target))
        except Exception as exc:
            emit(row["url"], exc)
    summary = {
        "channel": "official_alternative",
        "discovered": len(rows),
        "attempted": len(results),
        "extracted": sum(r["status"] == "extracted" for r in results),
        "pending": len(rows) - len(results),
        "errors": errors,
        "coverage": "unverified",
    }
    snapshots.write_json(target / "summary.json", summary)
    return summary


def collect_source(source, args):
    target = args.out / source
    target.mkdir(parents=True, exist_ok=True)
    errors = []

    def emit(scope, error):
        errors.append({"scope": str(scope), "error": str(error)})

    deadline = getattr(args, "deadline", None)

    def expired():
        return deadline is not None and time.monotonic() >= deadline

    if expired():
        summary = {
            "source": source,
            "coverage": "unverified",
            "interrupted": True,
            "errors": [{"scope": "budget", "error": "Source not started"}],
        }
        if not (target / "summary.json").exists():
            snapshots.write_json(target / "summary.json", summary)
        return summary

    if source == "scjn":
        # The open repository is not the individual SJF search interface.
        collections = [
            scjn_export.collect(c, target / c, args.pages or 100, args.limit)
            for c in ("tesis", "engroses")
        ]
        summary = {
            "source": source,
            "discovered": sum(c["discovered"] for c in collections),
            "downloaded": sum(c["extracted"] for c in collections),
            "extracted": sum(c["extracted"] for c in collections),
            "errors": [e for c in collections for e in c["errors"]],
            "coverage": "unverified",
            "collections": collections,
        }
    else:
        rows = {}
        interrupted = False
        # Reserve time for actual downloads when discovery itself is large.
        discovery_cutoff = None
        if deadline is not None and source in ("senado", "platiica"):
            now = time.monotonic()
            discovery_cutoff = now + max(0, deadline - now) * 0.4
        try:
            for row in discover(source, args, emit):
                rows.setdefault(row["url"], row)
                if expired() or (
                    discovery_cutoff is not None and time.monotonic() >= discovery_cutoff
                ):
                    interrupted = True
                    emit(
                        "catalogue", "Discovery time budget reached; reserving time for extraction"
                    )
                    break
        except Exception as e:
            emit("discovery", e)
        catalog = target / "catalog.json"
        reused = 0
        if catalog.exists():
            for row in json.loads(catalog.read_text(encoding="utf-8")):
                if row["url"] not in rows:
                    rows[row["url"]] = row
                    reused += 1
        snapshots.write_json(catalog, list(rows.values()))
        if not rows and not errors:
            emit("discovery", "No verified document links; interactive catalogue or parser pending")
        results = []
        selected = list(rows.values())[: args.limit or None]

        def checkpoint():
            return {
                "source": source,
                "discovered": len(rows),
                "attempted": len(results),
                "downloaded": sum(bool(x.get("downloaded")) for x in results),
                "extracted": sum(x["status"] == "extracted" for x in results),
                "statuses": dict(Counter(x["status"] for x in results)),
                "errors": errors,
                "coverage": "unverified",
                "limit": args.limit,
                "catalogue_reused": reused,
                "interrupted": interrupted,
                "pending": len(selected) - len(results),
            }

        # Persist progress during long downloads; never report a complete catalogue.
        snapshots.write_json(target / "summary.json", checkpoint())
        for row in selected:
            if expired():
                interrupted = True
                break
            try:
                results.append(collect_one(row, target))
            except Exception as e:
                emit(row["url"], e)
                results.append({"status": "failed"})
            if len(results) % 25 == 0:
                snapshots.write_json(target / "summary.json", checkpoint())
        summary = checkpoint()
    if getattr(args, "official_alternatives", False) and source in hybrid.ALTERNATE_SOURCES:
        summary["alternatives"] = collect_alternatives(source, args, target)
    snapshots.write_json(target / "summary.json", summary)
    return summary


def run(args, sources):
    args.out.mkdir(parents=True, exist_ok=True)
    # Persist each source independently; interrupted runs retain their evidence.
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        summaries = list(pool.map(lambda s: collect_source(s, args), sources))
    snapshots.write_json(args.out / "summary.json", summaries)
    return summaries


@click.command("mx-collect")
@click.option("--out", type=click.Path(path_type=Path), required=True)
@click.option("--source", "sources", multiple=True, type=click.Choice(SOURCE_IDS))
@click.option("--end", type=click.DateTime(formats=["%Y-%m-%d"]), required=True)
@click.option("--days", type=click.IntRange(min=1), default=1, show_default=True)
@click.option("--years", type=int, multiple=True)
@click.option("--registry-pages", type=click.IntRange(min=1), default=1, show_default=True)
@click.option("--pages", type=click.IntRange(min=0), default=5, show_default=True)
@click.option("--limit", type=click.IntRange(min=0), default=3, show_default=True)
@click.option("--workers", type=click.IntRange(1, 8), default=4, show_default=True)
@click.option("--budget-seconds", type=click.IntRange(min=0), default=0, show_default=True)
@click.option("--official-alternatives/--primary-only", default=True, show_default=True)
@click.option(
    "--import-manifest", type=click.Path(exists=True, dir_okay=False, path_type=Path), default=None
)
def mx_collect(
    out,
    sources,
    end,
    days,
    years,
    registry_pages,
    pages,
    limit,
    workers,
    budget_seconds,
    official_alternatives,
    import_manifest,
):
    """Collect legal source snapshots; zero limit means every discovered document."""
    if import_manifest:
        imports.ingest(import_manifest, out, SOURCE_IDS)
    end_date = date(end.year, end.month, end.day)
    args = SimpleNamespace(
        out=out,
        end=end_date,
        days=days,
        years=years or (end_date.year,),
        registry_pages=registry_pages,
        pages=pages,
        limit=limit,
        workers=workers,
        official_alternatives=official_alternatives,
        deadline=time.monotonic() + budget_seconds if budget_seconds else None,
    )
    for summary in run(args, sources or SOURCE_IDS):
        click.echo(json.dumps(summary, ensure_ascii=False))
