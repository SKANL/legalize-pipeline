"""Additional official publication channels for Mexico; no access-challenge bypass."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit
from zipfile import ZipFile

from lxml import etree, html

from legalize.fetcher.mx.snapshots import (
    OJN,
    clean,
    extract,
    links,
    pdf_links,
    record,
    request,
    write_json,
)

SCJN = "https://www.scjn.gob.mx/primera-sala/sentencias-relevantes"
SJF = "https://www.scjn.gob.mx/coordinacion/gaceta"
REG = "https://portalciudadano.merida.gob.mx/RegulacionesEnLinea/detalle-regulacion/"
GAC = "https://www.merida.gob.mx/gaceta/doc/"
REGISTRY_LINKS = {
    25: "2601-2700/gaceta_2603.pdf",
    168: "2001-2100/gaceta_2066bis.pdf",
    138: "901-1000/gaceta_968.pdf",
    208: "2501-2600/gaceta_2515.pdf",
    97: "2901-3000/gaceta_2913.pdf",
}


def federal_catalog(response):
    """Resolve the PDF paths exactly as the site's public basic.js does."""
    for anchor in html.fromstring(response.content).xpath('//a[@class="basic"][@id]'):
        path = anchor.get("id")
        name = Path(path).name
        if not re.fullmatch(r"wo\d+\.(doc|pdf)", name, re.I):
            continue
        if name.lower().endswith(".doc"):
            url = OJN + "Documentos/Federal/pdf/" + Path(name).stem + ".pdf"
        else:
            url = urljoin(response.url, path)
        yield record(url, anchor.text_content(), catalogue_url=response.url, source_path=path)


def municipal_ficha(response, title):
    for anchor in html.fromstring(response.content).xpath("//a[@href]"):
        url = urljoin(response.url, anchor.get("href"))
        if (
            urlsplit(url).hostname == "www.ordenjuridico.gob.mx"
            and "/Documentos/" in url
            and urlsplit(url).path.lower().endswith((".doc", ".pdf", ".docx"))
        ):
            yield record(
                url.replace("http://", "https://", 1),
                title,
                {"doc": "word", "docx": "docx", "pdf": "pdf"}[url.rsplit(".", 1)[-1].lower()],
                catalogue_url=response.url,
            )


def discover(source, emit):
    if source == "ojn_federal":
        yield from federal_catalog(request(OJN + "leyes.php"))
    elif source == "scjn_sentencias":
        for row in links(
            request(SCJN),
            lambda u: "/primera-sala/sentencias/" in u and u.lower().endswith(".docx"),
        ):
            yield record(
                row["url"],
                unquote(Path(urlsplit(row["url"]).path).stem),
                "docx",
                catalogue_url=SCJN,
            )
    elif source == "sjf_gaceta":
        for row in pdf_links(request(SJF), "/gaceta/"):
            yield {**row, "catalogue_url": SJF, "unit": "monthly issue"}
    elif source == "merida_ojn":
        # Public ficha references indexed by the official site; not a complete catalogue.
        for number in (107364, 107379, 107382, 107374, 107368):
            try:
                r = request(OJN + f"fichaOrdenamiento.php?ambito=&idArchivo={number}")
                title = clean(html.fromstring(r.content).xpath("//tr")[0].text_content())
                if "mérida" in title.casefold() or "merida" in title.casefold():
                    yield from municipal_ficha(r, title)
            except Exception as e:
                emit(f"Ficha {number}: {e}")
    elif source == "merida_registro":
        # Indexed links in the municipal registry, pointing to official gazette issues.
        # Store the issue, not a purported extraction of the registry entry itself.
        for number, path in REGISTRY_LINKS.items():
            yield record(
                GAC + path,
                "Gaceta Municipal " + Path(path).stem.removeprefix("gaceta_"),
                catalogue_url=REG + str(number),
                unit="gazette issue",
            )


def docx_text(data):
    namespace = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    with ZipFile(BytesIO(data)) as archive:
        document = etree.fromstring(
            archive.read("word/document.xml"),
            parser=etree.XMLParser(resolve_entities=False, no_network=True),
        )
    return "\n".join(
        "".join(p.xpath(".//w:t/text()", namespaces=namespace))
        for p in document.xpath("//w:p", namespaces=namespace)
    )


def collect(row, target):
    if row["kind"] not in ("word", "docx"):
        return extract(row, target)
    key = hashlib.sha256(row["url"].encode()).hexdigest()[:24]
    result = {**row, "id": key, "text_state": "unverified_snapshot"}
    try:
        data = request(row["url"]).content
        if row["kind"] == "docx":
            text = docx_text(data)
            path = target / (key + ".docx")
        else:
            if not data.startswith(bytes.fromhex("d0cf11e0a1b11ae1")):
                raise ValueError("Not a legacy Word compound document")
            path = target / (key + ".doc")
        path.write_bytes(data)
        result.update(downloaded=True, checksum=hashlib.sha256(data).hexdigest(), bytes=len(data))
        if row["kind"] == "word":
            if not shutil.which("antiword"):
                raise ValueError("antiword unavailable; original Word file saved")
            text = subprocess.run(
                ["antiword", "-m", "UTF-8.txt", str(path)],
                check=True,
                capture_output=True,
                timeout=90,
            ).stdout.decode("utf-8")
        if not text.strip():
            raise ValueError("Empty Word extraction")
        (target / (key + ".md")).write_text(
            f"# {row['title']}\n\nSource: {row['url']}\n\n"
            "Unverified source snapshot; not a statement of current law.\n\n" + text,
            encoding="utf-8",
        )
        result["status"] = "extracted"
    except Exception as e:
        result.update(
            status="downloaded_only" if result.get("downloaded") else "failed", error=str(e)
        )
    write_json(target / (key + ".json"), result)
    return result


def run(source, out, limit):
    target = out / source
    target.mkdir(parents=True, exist_ok=True)
    rows = {}
    errors = []
    try:
        for row in discover(source, errors.append):
            rows.setdefault(row["url"], row)
    except Exception as e:
        errors.append(str(e))
    write_json(target / "catalog.json", list(rows.values()))
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(
            pool.map(lambda row: collect(row, target), list(rows.values())[: limit or None])
        )
    summary = {
        "source": source,
        "discovered": len(rows),
        "attempted": len(results),
        "downloaded": sum(bool(r.get("downloaded")) for r in results),
        "extracted": sum(r["status"] == "extracted" for r in results),
        "errors": errors,
        "coverage": "unverified",
    }
    write_json(target / "summary.json", summary)
    print(json.dumps(summary, ensure_ascii=False), flush=True)
    return summary


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--limit", type=int, default=0)
    p.add_argument(
        "--sources",
        nargs="+",
        default=["ojn_federal", "merida_ojn", "merida_registro", "sjf_gaceta", "scjn_sentencias"],
    )
    args = p.parse_args()
    args.out.mkdir(exist_ok=True, parents=True)
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda source: run(source, args.out, args.limit), args.sources))
    write_json(args.out / "summary.json", results)


if __name__ == "__main__":
    main()
