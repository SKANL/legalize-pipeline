"""Auditable public-source ingestion; snapshots, not legislative history."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import tempfile
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path
from threading import Lock
from urllib.parse import urljoin, urlsplit

import pypdfium2 as pdfium
import requests
from lxml import html

BASE = "https://sidof.segob.gob.mx/dof/sidof/"
YUC = "https://www.congresoyucatan.gob.mx/legislacion/"
REG = "https://www.yucatan.gob.mx/mejora-regulatoria/"
DIARIO = "https://www.yucatan.gob.mx/gobierno/diario_oficial.php"
SAT = "https://www.sat.gob.mx/minisitio/NormatividadRMFyRGCE/"
TFJA = "https://www.tfja.gob.mx/cesmdfa/publicaciones/revista-del-tfja/"
OJN = "https://www.ordenjuridico.gob.mx/"
PJ = "https://www.pjyucatan.gob.mx/"
GAC = "https://merida.gob.mx/municipio/portal/gobierno/gaceta/"
MREG = "https://portalciudadano.merida.gob.mx/regulaciones"
SOURCE_IDS = (
    "diputados",
    "dof",
    "scjn",
    "sjf",
    "scjn_buscador",
    "ojn_federal",
    "sat",
    "tfja",
    "yuc_constitucion",
    "yuc_leyes",
    "yuc_codigos",
    "yuc_reglamentos",
    "yuc_diario",
    "yuc_registro",
    "yuc_tsj",
    "yuc_consejo",
    "merida_registro",
    "merida_gaceta",
    "merida_ojn",
)
CHALLENGE = (
    b"_incapsula_resource",
    b"request unsuccessful",
    b"<title>radware page</title>",
    b"upstream connect error",
    b"cdn.perfdrive.com/aperture/aperture.js",
)
PDF_LOCK = Lock()


def request(url, **kwargs):
    method = kwargs.pop("method", "GET")
    for attempt in range(3):
        time.sleep(0.5 if attempt == 0 else 2**attempt)
        try:
            r = requests.request(
                method,
                url,
                timeout=(12, 45),
                headers={
                    "User-Agent": "Legalize-MX research/0.2",
                    "Accept": "application/json, */*;q=0.8",
                },
                **kwargs,
            )
        except (requests.exceptions.ConnectionError, requests.exceptions.Timeout) as exc:
            if isinstance(exc, requests.exceptions.SSLError) or method != "GET" or attempt == 2:
                raise
            continue
        # Retry only transient safe GETs. Never retry a denial or TLS failure.
        if r.status_code in (502, 503, 504) and method == "GET" and attempt < 2:
            continue
        r.raise_for_status()
        if is_access_challenge(r):
            raise ValueError("Access challenge returned instead of source content")
        return r
    raise RuntimeError("Exhausted source request retries")


def is_access_challenge(response):
    data = response.content
    if data.startswith(b"%PDF-"):
        return False
    markers = [marker for marker in CHALLENGE if marker in data[:30000].lower()]
    if not markers:
        return False
    # The genuine Congress catalogue also loads an Incapsula resource.
    # Accept only a real, source-specific table with document links, never
    # an interstitial or challenge response.
    path = urlsplit(response.url)
    section = path.path.rstrip("/").rsplit("/", 1)[-1]
    if (
        markers == [b"_incapsula_resource"]
        and path.hostname in ("www.congresoyucatan.gob.mx", "congresoyucatan.gob.mx")
        and path.path == "/legislacion/" + section
        and section in ("leyes", "codigos", "reglamentos")
    ):
        doc = tree(response)
        prefix = "/storage/legislacion/" + section + "/"
        if any(
            prefix in a.get("href", "") and a.get("href", "").lower().endswith(".pdf")
            for a in doc.xpath("//tr[td]//a[@href]")
        ):
            return False
    return True


def tree(r):
    return html.fromstring(
        r.content,
        parser=html.HTMLParser(
            encoding=r.encoding if r.encoding and r.encoding.lower() != "iso-8859-1" else "utf-8"
        ),
    )


def clean(s):
    return " ".join(s.split())


def record(url, title, kind="pdf", **extra):
    return {
        "url": url,
        "title": clean(title) or Path(urlsplit(url).path).name,
        "kind": kind,
        **extra,
    }


def links(r, predicate=lambda u: True):
    for a in tree(r).xpath("//a[@href]"):
        u = urljoin(r.url, a.get("href").strip())
        if urlsplit(u).scheme in ("https", "http") and predicate(u):
            row = a.xpath("ancestor::tr[1]")
            title = clean(a.text_content()) or (clean(row[0].text_content()) if row else "")
            yield record(u, title, "pdf" if urlsplit(u).path.lower().endswith(".pdf") else "html")


def pdf_links(r, contains=""):
    return links(
        r, lambda u: urlsplit(u).path.lower().endswith(".pdf") and contains.lower() in u.lower()
    )


def discover(source, args, emit):
    # Every source runs independently; no failure suppresses another source.
    if source == "diputados":
        yield from pdf_links(
            request("https://www.diputados.gob.mx/LeyesBiblio/index.htm"), "/LeyesBiblio/pdf/"
        )
    elif source == "dof":
        day = args.end
        for i in range(args.days):
            d = (day - timedelta(days=i)).strftime("%d-%m-%Y")
            try:
                j = request(BASE + "notas/" + d).json()
                for key, rows in j.items():
                    if key.startswith("Notas") and isinstance(rows, list):
                        for row in rows:
                            if (
                                row.get("titulo")
                                and row.get("codNota")
                                and row.get("existeHtml") == "S"
                            ):
                                yield record(
                                    BASE + "notas/nota/" + str(row["codNota"]),
                                    row["titulo"],
                                    "dof",
                                    publication_date=d,
                                    source_id=row["codNota"],
                                )
            except Exception as e:
                emit(d, e)
    elif source == "scjn":
        # Public open-data export portal; no guessed API credentials or challenge bypass.
        r = request("https://bicentenario.scjn.gob.mx/repositorio-scjn")
        yield from links(
            r, lambda u: urlsplit(u).path.lower().endswith((".pdf", ".csv", ".zip", ".json"))
        )
    elif source == "sjf":
        r = request("https://sjf2.scjn.gob.mx/")
        yield from links(r, lambda u: "/tesis/" in u or urlsplit(u).path.lower().endswith(".pdf"))
    elif source == "scjn_buscador":
        r = request("https://bj.scjn.gob.mx/")
        yield from pdf_links(r, "scjn.gob.mx")
    elif source == "ojn_federal":
        yield from pdf_links(request(OJN + "Constitucion/leyesreg.php"), "/Federal/")
    elif source == "sat":
        for year in args.years:
            try:
                yield from links(
                    request(SAT + f"normatividad_rmf_rgce{year}.html"),
                    lambda u, year=year: (
                        f"documentos{year}/" in u.lower()
                        and urlsplit(u)
                        .path.lower()
                        .endswith((".pdf", ".doc", ".docx", ".xls", ".xlsx"))
                    ),
                )
            except Exception as e:
                emit(str(year), e)
    elif source == "tfja":
        yield from pdf_links(request(TFJA), "rev")
    elif source == "yuc_constitucion":
        yield record(
            "https://www.congresoyucatan.gob.mx/storage/documentos/constitucion.pdf",
            "Constitución Política del Estado de Yucatán",
        )
    elif source in ("yuc_leyes", "yuc_codigos", "yuc_reglamentos"):
        section = source[4:]
        yield from pdf_links(request(YUC + section), f"/storage/legislacion/{section}/")
    elif source == "yuc_diario":
        # Calendar listing links to issue PDFs, not individual provisions.
        for i in range(args.days):
            d = args.end - timedelta(days=i)
            try:
                r = request(DIARIO, params={"f": f"{d.year}-{d.month}-{d.day}"})
                yield from pdf_links(r, f"/docs/diario_oficial/diarios/{d.year}/{d.isoformat()}")
            except Exception as e:
                emit(d.isoformat(), e)
    elif source == "yuc_registro":
        r = request(REG + "regulaciones.php")
        for p in range(1, args.registry_pages + 1):
            if p > 1:
                try:
                    r = request(
                        REG + "busqueda_regulaciones.php",
                        params={"b": "", "c": 0, "t": 0, "o": 0, "a": 0, "p": p},
                    )
                except Exception as e:
                    emit(str(p), e)
                    continue
            for row in links(r, lambda u: "regulacion.php?v=" in u):
                row["kind"] = "regulation"
                yield row
    elif source in ("yuc_tsj", "yuc_consejo"):
        ref = "sentencias_publicas_tsj" if source == "yuc_tsj" else "sentencias_publicas"
        r = request(PJ + "secciones/php/consulta_de_listados/" + ref)
        r = request(
            PJ + "paginas/cargar",
            method="POST",
            data={
                "ruta": "paginas",
                "seccion": "consulta_de_listados",
                "idReferencia": ref,
                "breadcrumbs": "",
            },
            cookies=r.cookies,
        )
        # Only explicit public-judgment paths, never navigation or case listings.
        yield from links(r, lambda u: "sentencia" in u.lower() and u.lower().endswith(".pdf"))
    elif source == "merida_registro":
        r = request(MREG)
        for row in links(r, lambda u: "/detalle-regulacion/" in u.lower()):
            row["kind"] = "regulation"
            yield row
    elif source == "merida_gaceta":
        # An independently referenced official issue as a stable seed.
        yield record(GAC + "doc/2701-2800/gaceta_2715.pdf", "Gaceta Municipal 2715 (2025-12-26)")
        try:
            yield from pdf_links(request(GAC + "ifgaceta.html"), "gaceta")
        except Exception as e:
            emit("official index", e)
    elif source == "merida_ojn":
        r = request("https://compilacion.ordenjuridico.gob.mx/combomun.php", params={"idEdo": 31})
        yield from pdf_links(r, "merida")


def plain_html(data):
    t = html.fromstring(data)
    for n in t.xpath("//script|//style|//nav|//header|//footer"):
        n.drop_tree()
    return "\n".join(clean(x) for x in t.xpath("//body//text()") if clean(x))


def pdf_text(data):
    pages = []
    with PDF_LOCK, pdfium.PdfDocument(data) as doc:
        for i in range(len(doc)):
            page = doc[i]
            tp = page.get_textpage()
            text = tp.get_text_range().strip()
            tp.close()
            page.close()
            pages.append(text)
    return (
        "\n\n".join(f"## PDF page {i + 1}\n\n{p}" for i, p in enumerate(pages) if p),
        len(pages),
        sum(not p for p in pages),
    )


def ocr_pdf(data, page_indices=None, max_pages=25):
    """OCR only when Spanish language data is installed; preserve the original."""
    executable = shutil.which("tesseract")
    if not executable:
        return "", []
    langs = subprocess.run([executable, "--list-langs"], capture_output=True, text=True, timeout=10)
    if "spa" not in langs.stdout.splitlines():
        return "", []
    pages, failed = [], []
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp) / "page.png"
        with PDF_LOCK, pdfium.PdfDocument(data) as document:
            indices = list(range(len(document))) if page_indices is None else page_indices
            failed.extend(index + 1 for index in indices[max_pages:])
            for index in indices[:max_pages]:
                page = document[index]
                bitmap = page.render(scale=2.5)
                bitmap.to_pil().save(path)
                bitmap.close()
                page.close()
                try:
                    result = subprocess.run(
                        [executable, str(path), "stdout", "-l", "spa"],
                        capture_output=True,
                        text=True,
                        timeout=90,
                        check=True,
                    )
                    text = result.stdout.strip()
                    if not text:
                        failed.append(index + 1)
                    else:
                        pages.append(f"## OCR page {index + 1}\n\n{text}")
                except (subprocess.SubprocessError, OSError):
                    failed.append(index + 1)
    return "\n\n".join(pages), failed


def fill_missing_pages(data, text, total):
    """Merge selective OCR with digital text, preserving original page order."""

    def sections(value):
        chunks = re.split(r"(?m)^## (PDF|OCR) page (\d+)\s*\n", value)
        return {
            int(chunks[i + 1]): (chunks[i], chunks[i + 2].strip()) for i in range(1, len(chunks), 3)
        }

    found = sections(text)
    missing = [n for n in range(total) if n + 1 not in found]
    scanned, _ = ocr_pdf(data, missing)
    recovered = sections(scanned)
    found.update(recovered)
    result = "\n\n".join(
        f"## {kind} page {n}\n\n{body}" for n, (kind, body) in sorted(found.items()) if body
    )
    unreadable = [n for n in range(1, total + 1) if n not in found or not found[n][1]]
    return result, unreadable, bool(recovered)


def write_json(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def extract(row, directory):
    key = hashlib.sha256(row["url"].encode()).hexdigest()[:24]
    meta = {**row, "id": key, "text_state": "unverified_snapshot"}
    try:
        r = request(row["url"])
        if row["kind"] == "regulation":
            # Follow the actual published norm, not its descriptive record.
            candidates = list(
                links(r, lambda u: "/docs/regulaciones/" in u and u.lower().endswith(".pdf"))
            )
            if not candidates:
                raise ValueError("Regulation record has no supported direct norm PDF")
            meta["document_url"] = candidates[0]["url"]
            r = request(meta["document_url"])
        data = r.content
        meta["checksum"] = hashlib.sha256(data).hexdigest()
        meta["bytes"] = len(data)
        if data.startswith(b"%PDF-"):
            if row.get("preserve_original"):
                (directory / (key + ".pdf")).write_bytes(data)
            meta["downloaded"] = True
            try:
                text, pages, missing = pdf_text(data)
            except Exception:
                (directory / (key + ".pdf")).write_bytes(data)
                raise
            meta.update(pages=pages, empty_pages=missing)
            if missing:
                # Retain the original if pages are missing, even when some text is present.
                (directory / (key + ".pdf")).write_bytes(data)
            if missing:
                text, unreadable, used_ocr = fill_missing_pages(data, text, pages)
                meta["ocr_unreadable_pages"] = unreadable
                if used_ocr:
                    meta["extraction_method"] = "mixed_ocr_spa" if missing < pages else "ocr_spa"
                    text = "OCR transcription; manually verify against the original PDF.\n\n" + text
                meta["page_coverage"] = "partial" if unreadable else "all_pages_have_text"
            else:
                meta["page_coverage"] = "all_pages_have_text"
        elif row["kind"] == "dof":
            if row.get("preserve_original"):
                (directory / (key + ".raw.json")).write_bytes(data)
            note = r.json()["Nota"]
            data = note.get("cadenaContenido", "")
            if not data:
                raise ValueError("No note content")
            text = plain_html(data)
            meta["downloaded"] = True
        elif row["kind"] == "html":
            # No generic page scraping: navigation is not a legal document.
            raise ValueError("HTML document parser not verified for this source")
        else:
            raise ValueError("Unsupported document format or non-PDF response")
        if not text.strip():
            raise ValueError("No extractable text")
        (directory / (key + ".md")).write_text(
            "# "
            + row["title"].replace("\n", " ")
            + "\n\n"
            + "Source: "
            + row["url"]
            + "\n\n"
            + "Unverified source snapshot; not a statement of current law.\n\n"
            + text,
            encoding="utf-8",
        )
        meta["status"] = "extracted"
    except Exception as e:
        meta.update(status="downloaded_only" if meta.get("downloaded") else "failed", error=str(e))
    write_json(directory / (key + ".json"), meta)
    return meta


def run_source(source, args):
    target = args.out / source
    target.mkdir(parents=True, exist_ok=True)
    errors = []

    def emit(scope, exc):
        errors.append({"scope": scope, "error": str(exc)})

    rows = {}
    try:
        for r in discover(source, args, emit):
            rows.setdefault(r["url"], r)
    except Exception as e:
        emit("discovery", e)
    write_json(target / "catalog.json", list(rows.values()))
    selected = list(rows.values())[: args.limit or None]
    results = [extract(row, target) for row in selected]
    if not rows and not errors:
        emit("discovery", "No matching document links; source-specific discovery needs validation")
    summary = {
        "source": source,
        "discovered": len(rows),
        "attempted": len(results),
        "downloaded": sum(bool(x.get("downloaded")) for x in results),
        "extracted": sum(x["status"] == "extracted" for x in results),
        "statuses": dict(Counter(x["status"] for x in results)),
        "errors": errors,
        "coverage": "unverified",
        "limit": args.limit,
    }
    write_json(target / "summary.json", summary)
    print(json.dumps(summary, ensure_ascii=False), flush=True)
    return summary


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--end", type=date.fromisoformat, required=True)
    p.add_argument("--days", type=int, default=1)
    p.add_argument("--years", type=int, nargs="+", default=[2026])
    p.add_argument("--registry-pages", type=int, default=1)
    p.add_argument(
        "--limit", type=int, default=5, help="Max documents per source; zero for all discovered"
    )
    p.add_argument("--sources", nargs="+", choices=SOURCE_IDS, default=SOURCE_IDS)
    args = p.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=8) as pool:
        summaries = list(pool.map(lambda s: run_source(s, args), args.sources))
    write_json(args.out / "summary.json", summaries)


if __name__ == "__main__":
    main()
