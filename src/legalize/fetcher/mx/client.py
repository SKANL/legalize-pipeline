"""Official PDF connectors for the three jurisdictions in the Mexico pilot."""

from __future__ import annotations

import json
import re
from pathlib import Path
from urllib.parse import urljoin

from lxml import html

from legalize.fetcher.base import HttpClient

FEDERAL = "https://www.diputados.gob.mx/LeyesBiblio/index.htm"
YUCATAN = "https://www.congresoyucatan.gob.mx/legislacion/codigos"
MERIDA = "https://www.merida.gob.mx/municipio/portal/norma/contenido/pdfs/archivos2015-2018/reg_construcciones.pdf"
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


class MexicoClient(HttpClient):
    """Conservative, explicitly bounded pilot; only selected documents are discovered."""

    @classmethod
    def create(cls, country_config):
        source = country_config.source
        client = cls(
            request_timeout=source.get("request_timeout", 60),
            requests_per_second=source.get("requests_per_second", 1.0),
            max_retries=3,
        )
        client.raw_dir = Path(country_config.data_dir) / "raw"
        return client

    def get_metadata(self, norm_id: str) -> bytes:
        if norm_id in PILOT_IDS[:2]:
            record = federal_catalog(self._get(FEDERAL))[norm_id]
        elif norm_id == PILOT_IDS[2]:
            record = yucatan_catalog(self._get(YUCATAN))[norm_id]
        elif norm_id == PILOT_IDS[3]:
            record = merida_catalog()[norm_id]
        else:
            raise ValueError(f"Not a pilot ID: {norm_id}")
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
