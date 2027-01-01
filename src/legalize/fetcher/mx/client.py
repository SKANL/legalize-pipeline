"""Official PDF connectors for the three jurisdictions in the Mexico pilot."""

from __future__ import annotations

import hashlib
import json
import logging
import re
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from lxml import html

from legalize.fetcher.base import HttpClient

FEDERAL = "https://www.diputados.gob.mx/LeyesBiblio/index.htm"
YUCATAN = "https://www.congresoyucatan.gob.mx/legislacion/codigos"
MERIDA = "https://www.merida.gob.mx/municipio/portal/norma/contenido/pdfs/archivos2015-2018/reg_construcciones.pdf"
YUC_LAWS = "https://www.congresoyucatan.gob.mx/legislacion/leyes"
YUC_REGULATIONS = "https://www.congresoyucatan.gob.mx/legislacion/reglamentos"
logger = logging.getLogger(__name__)
DATE = re.compile(r"\d{2}/\d{2}/\d{4}")
PILOT_IDS = ("MX-CCF", "MX-CCOM", "MX-YUC-622", "MX-YUC-MERIDA-G932-CONSTRUCCIONES")


def clean(node):
    return " ".join(node.text_content().split())


def federal_catalog(data: bytes) -> dict:
    tree = html.fromstring(data, parser=html.HTMLParser(encoding="windows-1252"))
    records = {}
    for key, filename in (("MX-CCF", "CCF.pdf"), ("MX-CCOM", "CCom.pdf")):
        anchor = tree.xpath(f'//a[@href="pdf/{filename}"]')[0]
        cells = anchor.xpath("ancestor::tr[1]/td")
        title = clean(cells[1].xpath(".//a")[0])
        published = DATE.search(clean(cells[1])).group()
        modified = DATE.search(clean(cells[2])).group()
        records[key] = dict(
            title=title,
            publication=published,
            modified=modified,
            url=urljoin(FEDERAL, anchor.get("href")),
            catalog=FEDERAL,
            jurisdiction="",
            department="Cámara de Diputados",
            rank="codigo",
            state="current",
            status_basis="official current-text catalogue",
        )
    return records


def yucatan_catalog(data: bytes) -> dict:
    tree = html.fromstring(data, parser=html.HTMLParser(encoding="utf-8"))
    for row in tree.xpath("//tr"):
        cells = row.xpath("./td")
        if cells and clean(cells[0]) == "622":
            pdf = row.xpath('.//a[contains(@href,".pdf")]')[0]
            return {
                "MX-YUC-622": dict(
                    title=clean(cells[1]),
                    publication=clean(cells[2]),
                    modified=clean(cells[3]),
                    url=urljoin(YUCATAN, pdf.get("href")),
                    jurisdiction="mx-yuc",
                    catalog=YUCATAN,
                    department="Congreso del Estado de Yucatán",
                    rank="codigo",
                    state="current",
                    status_basis="official codes catalogue",
                    decree="622",
                )
            }
    raise ValueError("Yucatan decree 622 not found")


def merida_catalog() -> dict:
    return {
        PILOT_IDS[-1]: dict(
            title="Reglamento de Construcciones del Municipio de Mérida",
            publication="2018-01-05",
            modified="2018-01-05",
            url=MERIDA,
            catalog=MERIDA,
            jurisdiction="mx-yuc-merida",
            department="Ayuntamiento de Mérida",
            rank="reglamento",
            state="as_enacted",
            status_basis="original publication; current validity not verified",
            gazette_issue="932",
        )
    }


def rank_for(title):
    upper = title.upper()
    for prefix, rank in (
        ("CONSTITUCI", "constitucion"),
        ("CÓDIGO", "codigo"),
        ("CODIGO", "codigo"),
        ("REGLAMENTO", "reglamento"),
        ("DECRETO", "decreto"),
        ("ACUERDO", "acuerdo"),
    ):
        if upper.startswith(prefix):
            return rank
    return "ley"


def federal_current(data):
    """Read the current-text index; dates must be explicit and valid."""
    tree = html.fromstring(data, parser=html.HTMLParser(encoding="windows-1252"))
    for row in tree.xpath("//tr[td]"):
        cells = row.xpath("./td")
        links = row.xpath('.//a[starts-with(@href,"pdf/")]')
        if len(cells) != 4 or not links:
            continue
        titles = cells[1].xpath(".//a")
        publication = DATE.search(clean(cells[1]))
        modified = DATE.search(clean(cells[2]))
        if not titles or not publication or not modified:
            continue
        try:
            pub = datetime.strptime(publication.group(), "%d/%m/%Y").date()
            mod = datetime.strptime(modified.group(), "%d/%m/%Y").date()
        except ValueError:
            continue
        if mod < pub:
            continue
        url = urljoin(FEDERAL, links[0].get("href"))
        stem = Path(urlsplit(url).path).stem.upper()
        if not re.fullmatch(r"[A-Z0-9_-]+", stem):
            continue
        identifier = {"CCF": "MX-CCF", "CCOM": "MX-CCOM"}.get(stem, "MX-FED-" + stem)
        title = clean(titles[0])
        yield (
            identifier,
            dict(
                title=title,
                publication=pub.isoformat(),
                modified=mod.isoformat(),
                url=url,
                catalog=FEDERAL,
                jurisdiction="",
                department="Cámara de Diputados",
                rank=rank_for(title),
                state="current",
                status_basis="current-text catalogue listing; legal validity not independently verified",
                scope="current_catalogue",
            ),
        )


def state_current(data, catalogue):
    """Reject explicitly repealed or undated state entries."""
    tree = html.fromstring(data, parser=html.HTMLParser(encoding="utf-8"))
    for row in tree.xpath("//tr[td]"):
        cells = row.xpath("./td")
        links = row.xpath('.//a[contains(translate(@href,"PDF","pdf"),".pdf")]')
        if len(cells) < 5 or not links:
            continue
        title = clean(cells[1])
        status = clean(cells[4]).upper() if len(cells) == 6 else ""
        if "ABROGAD" in title.upper() or (len(cells) == 6 and status != "VIGENTE"):
            continue
        try:
            pub = date.fromisoformat(clean(cells[2]))
            mod = date.fromisoformat(clean(cells[3]))
        except ValueError:
            continue
        if mod < pub:
            continue
        decree = clean(cells[0])
        if not re.fullmatch(r"[0-9]+", decree):
            continue
        identifier = (
            "MX-YUC-622"
            if decree == "622" and catalogue == YUCATAN
            else "MX-YUC-"
            + decree
            + "-"
            + hashlib.sha256(title.casefold().encode()).hexdigest()[:10]
        )
        jurisdiction = (
            "mx-yuc-merida"
            if re.search(r"MUNICIPIO\s+(?:DE\s+)?M[ÉE]RIDA\b", title, re.I)
            else "mx-yuc"
        )
        yield (
            identifier,
            dict(
                title=title,
                publication=pub.isoformat(),
                modified=mod.isoformat(),
                url=urljoin(catalogue, links[0].get("href")),
                catalog=catalogue,
                jurisdiction=jurisdiction,
                department="Congreso del Estado de Yucatán",
                rank=rank_for(title),
                state="current",
                status_basis="catalogue listing; legal validity not independently verified",
                decree=decree,
                scope="current_catalogue",
            ),
        )


class MexicoClient(HttpClient):
    """Current-catalogue ingestion; historical completeness remains unverified."""

    @classmethod
    def create(cls, country_config):
        source = country_config.source
        client = cls(
            request_timeout=source.get("request_timeout", 60),
            requests_per_second=source.get("requests_per_second", 1.0),
            max_retries=3,
        )
        client.raw_dir = Path(country_config.data_dir) / "raw"
        client.catalog_path = Path(country_config.data_dir) / "mx-current-catalog.json"
        return client

    def discover_metadata(self):
        """Publish a cached discovery manifest and explicit source failure audit."""
        records = {}
        errors = []
        seen = set()
        sources = [
            (FEDERAL, federal_current),
            (YUCATAN, lambda raw: state_current(raw, YUCATAN)),
            (YUC_LAWS, lambda raw: state_current(raw, YUC_LAWS)),
            (YUC_REGULATIONS, lambda raw: state_current(raw, YUC_REGULATIONS)),
        ]
        for url, parser in sources:
            try:
                found = list(parser(self._get(url)))
                if not found:
                    raise ValueError("No supported dated catalogue entries")
                for identifier, row in found:
                    if row["url"] not in seen:
                        records.setdefault(identifier, row)
                        seen.add(row["url"])
            except Exception as e:
                logger.warning("Mexico catalogue %s: %s", url, e)
                errors.append({"url": url, "error": str(e)})
        records.update(merida_catalog())
        self.catalog_path.parent.mkdir(parents=True, exist_ok=True)
        self.catalog_path.write_text(
            json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        self.catalog_path.with_name("mx-current-catalog-audit.json").write_text(
            json.dumps(
                {"entries": len(records), "errors": errors, "coverage": "unverified"},
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        return records

    def get_metadata(self, norm_id: str) -> bytes:
        if norm_id in PILOT_IDS[:2]:
            record = federal_catalog(self._get(FEDERAL))[norm_id]
        elif norm_id == PILOT_IDS[2]:
            record = yucatan_catalog(self._get(YUCATAN))[norm_id]
        elif norm_id == PILOT_IDS[3]:
            record = merida_catalog()[norm_id]
        else:
            if self.catalog_path.exists():
                records = json.loads(self.catalog_path.read_text(encoding="utf-8"))
            else:
                records = self.discover_metadata()
            if norm_id not in records:
                raise ValueError(f"Unknown current-catalogue ID: {norm_id}")
            record = records[norm_id]
        return json.dumps(record, ensure_ascii=False).encode("utf-8")

    def get_text(self, norm_id: str, meta_data: bytes | None = None) -> bytes:
        record = json.loads(meta_data or self.get_metadata(norm_id))
        raw = self._get(record["url"])
        if not raw.startswith(b"%PDF-"):
            raise ValueError(f"Expected PDF for {norm_id}")
        self.raw_dir.mkdir(parents=True, exist_ok=True)
        (self.raw_dir / f"{norm_id}.pdf").write_bytes(raw)
        return raw

    def get_reforms(self, norm_id: str, meta_data: bytes):
        from legalize.fetcher.mx.parser import parse_date
        from legalize.models import Reform

        row = json.loads(meta_data)
        # A catalogue's last-reform date is not proof of the snapshot's publication.
        return [
            Reform(
                date=parse_date(row["modified"]),
                norm_id=norm_id,
                affected_blocks=(),
                has_source_date=row["state"] == "as_enacted",
            )
        ]
