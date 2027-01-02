"""Evidence-based coverage audit; no inferred historical completeness."""

from __future__ import annotations

import argparse
import json
import hashlib
from collections import defaultdict
from pathlib import Path, PurePosixPath
from zipfile import BadZipFile, ZipFile

from legalize.fetcher.mx.collection import SOURCE_IDS
from legalize.fetcher.mx.inventory import inventory, source_for
from legalize.fetcher.mx.snapshots import write_json


def original_evidence(root):
    """Verify preserved original bytes and track observed checksums, not legal versions."""
    originals = defaultdict(set)
    partial = defaultdict(set)
    checksums = defaultdict(set)

    verified_parts = set()
    for manifest_path in root.rglob("*.parts/manifest.json"):
        try:
            meta = json.loads(manifest_path.read_text())
            combined = hashlib.sha256()
            total = 0
            for part in meta["parts"]:
                component = manifest_path.parent / part["name"]
                if component.parent != manifest_path.parent:
                    raise ValueError("Unsafe part path")
                data = component.read_bytes()
                if len(data) != part["bytes"] or hashlib.sha256(data).hexdigest() != part["sha256"]:
                    raise ValueError("Part checksum mismatch")
                combined.update(data)
                total += len(data)
            if total == meta["bytes"] and combined.hexdigest() == meta["sha256"]:
                verified_parts.add(meta["sha256"])
        except (OSError, ValueError, KeyError):
            continue

    def register(path, meta, get_raw):
        source = source_for(path)
        url = meta.get("url")
        expected = meta.get("checksum")
        if (
            not source
            or not url
            or not expected
            or meta.get("channel") in ("official_alternative", "archived_copy")
        ):
            return
        checksums[source, url].add(expected)
        if expected in verified_parts:
            originals[source].add(url)
        if meta.get("page_coverage") == "partial":
            partial[source].add(url)
        for suffix in (
            ".pdf",
            ".doc",
            ".docx",
            ".raw.json",
            ".html",
            ".csv",
            ".tsv",
            ".xml",
            ".xlsx",
            ".xls",
            ".zip",
        ):
            raw = get_raw(path.with_suffix(suffix))
            if raw is not None and hashlib.sha256(raw).hexdigest() == expected:
                originals[source].add(url)
                break

    for path in root.rglob("*.json"):
        if (
            source_for(path) is None
            or path.name in ("catalog.json", "summary.json", "recovery.json")
            or path.name.endswith(".raw.json")
        ):
            continue
        try:
            meta = json.loads(path.read_text())
            if isinstance(meta, dict):
                register(path, meta, lambda p: p.read_bytes() if p.is_file() else None)
        except (OSError, ValueError):
            continue
    for path in root.rglob("*.zip"):
        try:
            with ZipFile(path) as archive:
                names = set(archive.namelist())
                for name in names:
                    member = PurePosixPath(name)
                    if (
                        member.suffix != ".json"
                        or source_for(member) is None
                        or member.name in ("catalog.json", "summary.json", "recovery.json")
                        or name.endswith(".raw.json")
                    ):
                        continue
                    try:
                        meta = json.loads(archive.read(name))
                        if isinstance(meta, dict):
                            register(
                                member,
                                meta,
                                lambda p, archive=archive, names=names: (
                                    archive.read(str(p)) if str(p) in names else None
                                ),
                            )
                    except (OSError, ValueError):
                        continue
        except (OSError, BadZipFile):
            continue
    versioned = defaultdict(int)
    for (source, _), revisions in checksums.items():
        if len(revisions) > 1:
            versioned[source] += 1
    return originals, partial, versioned


def audit(root, authoritative=None):
    result = inventory(root)
    official = authoritative or {}
    originals, partial, versioned = original_evidence(root)
    for row in result["sources"]:
        source = row["source"]
        evidence = official.get(source)
        row["verified_original_urls"] = len(originals[source])
        row["observed_partial_text_urls"] = len(partial[source])
        row["observed_byte_revision_urls"] = versioned[source]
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
