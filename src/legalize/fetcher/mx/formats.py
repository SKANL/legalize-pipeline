"""Loss-aware extraction of structured public documents and office formats."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit
from zipfile import ZipFile

from lxml import etree

KINDS = {
    ".csv": "csv",
    ".tsv": "tsv",
    ".xml": "xml",
    ".json": "json",
    ".xlsx": "xlsx",
    ".xls": "xls",
    ".zip": "zip",
}
MAX_ARCHIVE_BYTES = 100 * 1024 * 1024


def kind_for(url):
    return KINDS.get(Path(urlsplit(url).path).suffix.lower())


def xml_root(raw):
    if b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper():
        raise ValueError("DTD and entity declarations are not accepted")
    return etree.fromstring(raw, parser=etree.XMLParser(resolve_entities=False, no_network=True))


def table(rows):
    rows = [list(row) for row in rows]
    if not rows:
        return ""
    width = max(len(row) for row in rows)

    def cell(value):
        return str(value).replace("|", r"\|").replace("\n", " ⏎ ").replace("\r", "")

    def line(row):
        return "| " + " | ".join(cell(v) for v in row + [""] * (width - len(row))) + " |"

    return "\n".join([line(rows[0]), line(["---"] * width), *(line(row) for row in rows[1:])])


def _archive_members(archive):
    infos = archive.infolist()
    if len(infos) > 10000 or sum(x.file_size for x in infos) > MAX_ARCHIVE_BYTES:
        raise ValueError("Archive exceeds safe extraction budget")
    for info in infos:
        name = PurePosixPath(info.filename)
        if name.is_absolute() or ".." in name.parts or "\\" in info.filename or info.flag_bits & 1:
            raise ValueError("Unsafe or encrypted archive member")
    return infos


def xlsx_text(raw):
    ns = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with ZipFile(io.BytesIO(raw)) as archive:
        _archive_members(archive)
        names = archive.namelist()
        if "xl/workbook.xml" not in names:
            raise ValueError("Not an XLSX workbook")
        strings = []
        if "xl/sharedStrings.xml" in names:
            strings = [
                "".join(n.xpath(".//s:t/text()", namespaces=ns))
                for n in xml_root(archive.read("xl/sharedStrings.xml")).xpath(
                    "//s:si", namespaces=ns
                )
            ]
        output = []
        for name in sorted(n for n in names if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)):
            rows = []
            for row in xml_root(archive.read(name)).xpath("//s:row", namespaces=ns):
                cells = []
                for c in row.xpath("s:c", namespaces=ns):
                    ref = c.get("r", "A1")
                    col = 0
                    for letter in re.match(r"[A-Z]+", ref).group():
                        col = col * 26 + ord(letter) - 64
                    if col > 16384:
                        raise ValueError("Invalid XLSX column")
                    cells.extend([""] * max(0, col - 1 - len(cells)))
                    value = "".join(c.xpath("s:v/text()|s:is//s:t/text()", namespaces=ns))
                    if c.get("t") == "s":
                        value = strings[int(value)]
                    formula = c.xpath("s:f/text()", namespaces=ns)
                    cells.append(value + (" [formula: " + formula[0] + "]" if formula else ""))
                rows.append(cells)
            output.append("## " + name + "\n\n" + table(rows))
    return "\n\n".join(output)


def extract_text(raw, kind, depth=0):
    if raw[:1000].lstrip().lower().startswith((b"<!doctype html", b"<html")):
        raise ValueError("HTML received instead of expected document")
    if kind in ("csv", "tsv"):
        source = raw.decode("utf-8-sig", errors="strict")
        delimiter = "\t" if kind == "tsv" else ","
        if kind == "csv":
            try:
                delimiter = csv.Sniffer().sniff(source[:8192], delimiters=",;\t").delimiter
            except csv.Error:
                pass
        return table(csv.reader(io.StringIO(source), delimiter=delimiter)), []
    if kind == "xml":
        root = xml_root(raw)
        return "\n".join(" ".join(t.split()) for t in root.itertext() if t.strip()), []
    if kind == "json":
        data = json.loads(raw)
        if not isinstance(data, (dict, list)):
            raise ValueError("Expected structured JSON document")
        return "~~~json\n" + json.dumps(data, ensure_ascii=False, indent=2) + "\n~~~", []
    if kind == "xlsx":
        return xlsx_text(raw), []
    if kind == "xls":
        if not raw.startswith(bytes.fromhex("d0cf11e0a1b11ae1")) or not shutil.which("libreoffice"):
            raise ValueError("Legacy Excel conversion requires LibreOffice and valid XLS bytes")
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "input.xls"
            p.write_bytes(raw)
            subprocess.run(
                [
                    "libreoffice",
                    "-env:UserInstallation=file://" + d + "/profile",
                    "--headless",
                    "--convert-to",
                    "xlsx",
                    "--outdir",
                    d,
                    str(p),
                ],
                check=True,
                capture_output=True,
                timeout=90,
            )
            return xlsx_text((Path(d) / "input.xlsx").read_bytes()), []
    if kind == "zip" and depth == 0:
        from legalize.fetcher.mx import publications, snapshots

        result, missing = [], []
        with ZipFile(io.BytesIO(raw)) as archive:
            for info in _archive_members(archive):
                if info.is_dir():
                    continue
                member = archive.read(info)
                suffix = PurePosixPath(info.filename).suffix.lower()
                try:
                    if suffix == ".pdf":
                        text, pages, empty = snapshots.pdf_text(member)
                        if empty:
                            text, unreadable, _ = snapshots.fill_missing_pages(member, text, pages)
                            if unreadable:
                                missing.append(info.filename)
                    elif suffix == ".docx":
                        text = publications.docx_text(member)
                    elif suffix in KINDS and suffix != ".zip":
                        text, _ = extract_text(member, KINDS[suffix], depth=1)
                    else:
                        raise ValueError("Unsupported archive member")
                    if not text.strip():
                        raise ValueError("Empty member")
                    result.append("## " + info.filename + "\n\n" + text)
                except Exception:
                    missing.append(info.filename)
        return "\n\n".join(result), sorted(set(missing))
    raise ValueError(f"Unsupported structured format: {kind}")


def store(row, target, data=None):
    from legalize.fetcher.mx import snapshots

    key = hashlib.sha256(row["url"].encode()).hexdigest()[:24]
    meta = {**row, "id": key, "text_state": "unverified_snapshot"}
    try:
        if data is None:
            data = snapshots.request(row["url"]).content
        kind = row["kind"]
        suffix = ".raw.json" if kind == "json" else "." + kind
        (target / (key + suffix)).write_bytes(data)
        meta.update(
            downloaded=True,
            checksum=hashlib.sha256(data).hexdigest(),
            bytes=len(data),
            original_suffix=suffix,
        )
        text, missing = extract_text(data, kind)
        if not text.strip():
            raise ValueError("No extracted text")
        if missing:
            meta.update(page_coverage="partial", unextracted_members=missing)
        (target / (key + ".md")).write_text(
            f"# {row['title']}\n\nSource: {row['url']}\n\nUnverified source snapshot; not a statement of current law.\n\n"
            + text,
            encoding="utf-8",
        )
        meta["status"] = "extracted"
    except Exception as exc:
        meta.update(
            status="downloaded_only" if meta.get("downloaded") else "failed", error=str(exc)
        )
    snapshots.write_json(target / (key + ".json"), meta)
    return meta
