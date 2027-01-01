"""Official SCJN open repository API; never treats a blocked page as a document."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import zipfile
from pathlib import Path
from urllib.parse import quote

from lxml import etree

from legalize.fetcher.mx.snapshots import request, write_json

API = "https://bicentenario.scjn.gob.mx/repositorio-scjn/api/v1/"


def ids(payload):
    if isinstance(payload, dict):
        payload = next(
            (
                payload[k]
                for k in ("data", "ids", "results", "items", "resultados")
                if isinstance(payload.get(k), list)
            ),
            None,
        )
    if not isinstance(payload, list):
        raise ValueError("Unrecognized API ID list")
    return [str(x) for x in payload if isinstance(x, (str, int))]


def docx_text(raw):
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        root = etree.fromstring(archive.read("word/document.xml"))
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    return "\n".join(
        "".join(p.xpath(".//w:t/text()", namespaces=ns)) for p in root.xpath("//w:p", namespaces=ns)
    )


def fetch_document(collection, identifier, directory):
    url = API + collection + "/" + quote(identifier, safe="")
    meta = {"source": url, "id": identifier, "collection": collection}
    file_id = hashlib.sha256(url.encode()).hexdigest()[:24]
    try:
        response = request(url)
        payload = response.json()
        write_json(directory / (file_id + ".source.json"), payload)
        if collection == "tesis":
            title = str(payload.get("rubro") or identifier)
            text = str(payload.get("texto") or "")
            if payload.get("precedentes"):
                text += "\n\n" + str(payload["precedentes"])
        else:
            title = str(payload.get("tema") or identifier)
            link = payload.get("urlInternet")
            if not link:
                raise ValueError("Engrose record does not link a full document")
            raw = request(link).content
            text = docx_text(raw)
            meta["document_url"] = link
        if not text.strip():
            raise ValueError("No full text returned")
        (directory / (file_id + ".md")).write_text(
            f"# {title}\n\nSource: {url}\n\nUnverified source snapshot.\n\n{text}", encoding="utf-8"
        )
        meta["status"] = "extracted"
    except Exception as e:
        meta.update(status="failed", error=str(e))
    write_json(directory / (file_id + ".json"), meta)
    return meta


def collect(collection, directory, pages, limit):
    directory.mkdir(parents=True, exist_ok=True)
    discovered, errors = {}, []
    count = None
    try:
        count = request(API + collection + "/count").json()
    except Exception as e:
        errors.append({"scope": "count", "error": str(e)})
    try:
        for page in range(1, pages + 1):
            batch = ids(request(API + collection + "/ids", params={"page": page}).json())
            if not batch:
                break
            for item in batch:
                discovered[item] = None
    except Exception as e:
        errors.append({"scope": "ids", "error": str(e)})
    write_json(directory / "catalog.json", list(discovered))
    results = [fetch_document(collection, i, directory) for i in list(discovered)[: limit or None]]
    result = {
        "collection": collection,
        "reported_total": count,
        "discovered": len(discovered),
        "extracted": sum(r["status"] == "extracted" for r in results),
        "errors": errors,
    }
    write_json(directory / "summary.json", result)
    return result


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--pages", type=int, default=1)
    p.add_argument("--limit", type=int, default=3)
    a = p.parse_args()
    rows = [collect(c, a.out / c, a.pages, a.limit) for c in ("tesis", "engroses")]
    write_json(a.out / "summary.json", rows)
    print(json.dumps(rows, ensure_ascii=False))


if __name__ == "__main__":
    main()
