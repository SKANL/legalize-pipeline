"""Lossless storage of oversized original documents in Git repositories."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

CHUNK_BYTES = 40 * 1024 * 1024


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def restore(directory, output):
    """Reassemble and validate every part before exposing the original."""
    manifest = json.loads((directory / "manifest.json").read_text())
    temporary = output.with_name(output.name + ".restoring")
    try:
        with temporary.open("wb") as stream:
            for part in manifest["parts"]:
                path = directory / part["name"]
                if path.stat().st_size != part["bytes"] or digest(path) != part["sha256"]:
                    raise ValueError(f"Corrupt chunk: {path}")
                stream.write(path.read_bytes())
        if temporary.stat().st_size != manifest["bytes"] or digest(temporary) != manifest["sha256"]:
            raise ValueError("Reassembled original checksum mismatch")
        temporary.replace(output)
    finally:
        temporary.unlink(missing_ok=True)


def split(path, chunk_bytes=CHUNK_BYTES):
    if chunk_bytes <= 0:
        raise ValueError("Chunk size must be positive")
    directory = path.with_name(path.name + ".parts")
    directory.mkdir(exist_ok=True)
    manifest = {
        "file": path.name,
        "bytes": path.stat().st_size,
        "sha256": digest(path),
        "parts": [],
    }
    with path.open("rb") as stream:
        index = 0
        while data := stream.read(chunk_bytes):
            index += 1
            name = f"{index:06d}.part"
            checksum = hashlib.sha256(data).hexdigest()
            part = directory / name
            part.write_bytes(data)
            if digest(part) != checksum:
                raise ValueError(f"Failed to persist chunk: {part}")
            manifest["parts"].append({"name": name, "bytes": len(data), "sha256": checksum})
    (directory / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    verification = path.with_name(path.name + ".verified")
    try:
        restore(directory, verification)
        path.unlink()
    finally:
        verification.unlink(missing_ok=True)
    return directory


def split_large_files(root, chunk_bytes=CHUNK_BYTES):
    return [
        split(path, chunk_bytes)
        for path in list(root.rglob("*"))
        if path.is_file()
        and not any(parent.name.endswith(".parts") for parent in path.parents)
        and path.stat().st_size > chunk_bytes
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    if not args.root.is_dir():
        parser.error("Root directory does not exist")
    for directory in split_large_files(args.root):
        print(directory)


if __name__ == "__main__":
    main()
