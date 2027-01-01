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
    errors = []

    def add(path, value, has_text):
        source = source_for(path)
        if source is None or not isinstance(value, dict):
            return
        url = value.get("url") or value.get("source")
        status = value.get("status")
        if not isinstance(url, str) or not url.startswith(("http://", "https://")):
            return
        if status not in ("extracted", "downloaded_only", "failed"):
            return
        key = url.split("#", 1)[0]
        rank = 2 if status == "extracted" and has_text else 1 if value.get("downloaded") else 0
        records[source][key] = max(rank, records[source].get(key, 0))

    for path in root.rglob("*.json"):
        if source_for(path) is None or path.name.endswith(".source.json"):
            continue
        try:
            add(path, json.loads(path.read_text()), path.with_suffix(".md").is_file())
        except (ValueError, OSError) as exc:
            errors.append(f"{path}: {exc}")
    for path in root.rglob("*.zip"):
        try:
            with ZipFile(path) as archive:
                names = set(archive.namelist())
                for name in names:
                    member = PurePosixPath(name)
                    if member.suffix != ".json" or source_for(member) is None:
                        continue
                    try:
                        add(
                            member,
                            json.loads(archive.read(name)),
                            str(member.with_suffix(".md")) in names,
                        )
                    except (ValueError, OSError) as exc:
                        errors.append(f"{path}:{name}: {exc}")
        except (BadZipFile, ValueError, OSError) as exc:
            errors.append(f"{path}: {exc}")
    return {
        "method": "Deduplicated by source and document URL; extracted requires persisted Markdown. "
        "Legacy catalogues without source URL metadata are excluded. No historical completeness claim.",
        "sources": [
            {
                "source": source,
                "recorded_urls": len(records[source]),
                "downloaded": sum(rank >= 1 for rank in records[source].values()),
                "extracted": sum(rank == 2 for rank in records[source].values()),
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
