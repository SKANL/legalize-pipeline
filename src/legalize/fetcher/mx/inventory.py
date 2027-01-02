"""Count persisted Mexican legal source snapshots, deduplicated by source URL."""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path, PurePosixPath
from zipfile import BadZipFile, ZipFile

from legalize.fetcher.mx.collection import SOURCE_IDS


def source_for(path):
    for part in path.parts[:-1]:
        if part in SOURCE_IDS:
            return part
        if part == "merida-gazette":
            return "merida_gaceta"
    return None


def inventory(root):
    records = defaultdict(dict)
    alternatives = defaultdict(dict)
    historical = defaultdict(dict)
    catalogues = defaultdict(set)
    errors = []

    def add(path, value, has_text, legacy=False):
        source = source_for(path)
        if isinstance(value, list) and path.name == "catalog.json" and source:
            for row in value:
                if (
                    isinstance(row, dict)
                    and row.get("url")
                    and row.get("channel") not in ("official_alternative", "archived_copy")
                ):
                    catalogues[source].add(row["url"].split("#", 1)[0])
            return
        if not isinstance(value, dict):
            return
        if source is None and legacy:
            catalogue = value.get("catalog", "")
            if catalogue == "https://www.diputados.gob.mx/LeyesBiblio/index.htm":
                source = "diputados"
            elif catalogue.startswith("https://www.congresoyucatan.gob.mx/legislacion"):
                section = catalogue.rstrip("/").rsplit("/", 1)[-1]
                source = {
                    "leyes": "yuc_leyes",
                    "codigos": "yuc_codigos",
                    "reglamentos": "yuc_reglamentos",
                    "legislacion": "yuc_constitucion",
                }.get(section)
        if source is None:
            return
        url = value.get("url") or value.get("source")
        status = value.get("status")
        if not isinstance(url, str) or not url.startswith(("http://", "https://")):
            return
        if status not in ("extracted", "downloaded_only", "failed", "pdf_only"):
            return
        key = url.split("#", 1)[0]
        rank = (
            2
            if status == "extracted" and has_text
            else 1
            if value.get("downloaded") or (legacy and value.get("pdf_bytes"))
            else 0
        )
        table = (
            historical
            if value.get("channel") == "archived_copy"
            else alternatives
            if value.get("channel") == "official_alternative"
            else records
        )
        table[source][key] = max(rank, table[source].get(key, 0))

    for path in root.rglob("*.json"):
        legacy = "full" in path.relative_to(root).parts
        if (source_for(path) is None and not legacy) or path.name.endswith(".source.json"):
            continue
        try:
            add(path, json.loads(path.read_text()), path.with_suffix(".md").is_file(), legacy)
        except (ValueError, OSError) as exc:
            errors.append(f"{path}: {exc}")
    for path in root.rglob("*.zip"):
        try:
            with ZipFile(path) as archive:
                names = set(archive.namelist())
                legacy = "full" in path.relative_to(root).parts
                for name in names:
                    member = PurePosixPath(name)
                    if member.suffix != ".json" or (source_for(member) is None and not legacy):
                        continue
                    try:
                        add(
                            member,
                            json.loads(archive.read(name)),
                            str(member.with_suffix(".md")) in names,
                            legacy,
                        )
                    except (ValueError, OSError) as exc:
                        errors.append(f"{path}:{name}: {exc}")
        except (BadZipFile, ValueError, OSError) as exc:
            errors.append(f"{path}: {exc}")
    return {
        "method": "Deduplicated by source and document URL; extracted requires persisted Markdown. "
        "Legacy records with explicit authoritative catalogue URLs are included; unattributable records are excluded. Official alternatives are counted separately. Catalogue URLs are not an authoritative universe. No historical completeness claim.",
        "sources": [
            {
                "source": source,
                "recorded_urls": len(records[source]),
                "downloaded": sum(rank >= 1 for rank in records[source].values()),
                "extracted": sum(rank == 2 for rank in records[source].values()),
                "historical_archive_extracted": sum(
                    rank == 2 for rank in historical[source].values()
                ),
                "alternative_extracted": sum(rank == 2 for rank in alternatives[source].values()),
                "alternative_recorded_urls": len(alternatives[source]),
                "catalogue_urls": len(catalogues[source]),
                "catalogue_not_extracted": len(
                    catalogues[source] - {url for url, rank in records[source].items() if rank == 2}
                ),
                "coverage": "unverified",
            }
            for source in SOURCE_IDS
        ],
        "errors": errors,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result = inventory(args.root)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
