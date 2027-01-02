"""Import authorized local official PDF/DOCX/HTML exports with provenance.

Browser downloads or institutional bulk exports can enter the same snapshot
corpus without treating an access challenge or catalogue page as a legal text.
"""

from __future__ import annotations

import hashlib
import json
from urllib.parse import urlsplit

from lxml import html

from legalize.fetcher.mx import formats, publications, snapshots


def digest(data):
    return hashlib.sha256(data).hexdigest()


def ingest(manifest, out, source_ids):
    results = []
    root = manifest.parent.resolve()
    for item in json.loads(manifest.read_text(encoding="utf-8")):
        source = item["source"]
        if source not in source_ids:
            raise ValueError(f"Unknown source: {source}")
        url = item["url"]
        hostname = urlsplit(url).hostname or ""
        if urlsplit(url).scheme != "https" or not (
            hostname.endswith(".gob.mx")
            or hostname.endswith(".scjn.gob.mx")
            or hostname == "gob.mx"
            or hostname.endswith(".org.mx")
        ):
            raise ValueError("Expected official HTTPS provenance")
        path = (root / item["file"]).resolve()
        if not path.is_relative_to(root):
            raise ValueError("Export must reside inside the manifest directory")
        data = path.read_bytes()
        if digest(data) != item["sha256"]:
            raise ValueError(f"Export checksum mismatch: {path.name}")
        key = digest(url.encode())[:24]
        target = out / source / "authorized-imports"
        target.mkdir(parents=True, exist_ok=True)
        kind = item["kind"]
        meta = {
            "url": url,
            "title": item["title"],
            "id": key,
            "channel": "authorized_export",
            "text_state": "unverified_snapshot",
            "checksum": digest(data),
            "bytes": len(data),
        }
        if kind in formats.KINDS.values():
            results.append(formats.store({**meta, "kind": kind}, target, data))
            continue
        if kind == "pdf" and data.startswith(b"%PDF-"):
            text, pages, missing = snapshots.pdf_text(data)
            meta.update(pages=pages, empty_pages=missing)
            if missing:
                text, unreadable, _ = snapshots.fill_missing_pages(data, text, pages)
                meta.update(
                    ocr_unreadable_pages=unreadable,
                    page_coverage="partial" if unreadable else "all_pages_have_text",
                )
            ext = ".pdf"
        elif kind == "docx":
            text = publications.docx_text(data)
            ext = ".docx"
        elif kind == "html":
            # Explicit content selector, not all browser chrome or portal navigation.
            if any(marker in data[:30000].lower() for marker in snapshots.CHALLENGE):
                raise ValueError("Export contains access-challenge markers")
            node = html.fromstring(data)
            selected = node.xpath(item["content_xpath"])
            if len(selected) != 1 or not isinstance(selected[0], html.HtmlElement):
                raise ValueError("Exact single document content element required")
            text = selected[0].text_content().strip()
            ext = ".html"
        else:
            raise ValueError("Unsupported authorized export format")
        (target / (key + ext)).write_bytes(data)
        meta["downloaded"] = True
        if text.strip():
            (target / (key + ".md")).write_text(
                f"# {item['title']}\n\nSource: {url}\n\n"
                "Authorized local export; legal currency and transcription unverified.\n\n" + text,
                encoding="utf-8",
            )
            meta["status"] = "extracted"
        else:
            meta["status"] = "downloaded_only"
        snapshots.write_json(target / (key + ".json"), meta)
        results.append(meta)
    return results
