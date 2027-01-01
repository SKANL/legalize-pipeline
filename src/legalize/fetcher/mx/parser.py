"""PDF text-layer extraction with source-page provenance, not verified legal text."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import replace
from datetime import date, datetime

import pypdfium2 as pdfium

from legalize.fetcher.base import MetadataParser, TextParser
from legalize.models import Block, NormMetadata, NormStatus, Paragraph, TextState, Version

ARTICLE = re.compile(
    r"^(Art[íi]culo\s+\d+[\w°º.-]*(?:\s+(?:Bis|Ter|Quáter|Quinquies))?)[.\-\s]+(.+)$", re.I
)


def parse_date(value):
    return (
        datetime.strptime(value, "%d/%m/%Y").date() if "/" in value else date.fromisoformat(value)
    )


class MexicoMetadataParser(MetadataParser):
    def parse(self, data, norm_id):
        row = json.loads(data)
        extra = tuple(
            (key, row[key])
            for key in ("catalog", "status_basis", "decree", "gazette_issue")
            if key in row
        )
        return NormMetadata(
            title=row["title"],
            short_title=row["title"],
            identifier=norm_id,
            country="mx",
            rank=row["rank"],
            publication_date=parse_date(row["publication"]),
            last_modified=parse_date(row["modified"]),
            status=NormStatus.IN_FORCE,
            department=row["department"],
            source=row["url"],
            pdf_url=row["url"],
            jurisdiction=row["jurisdiction"] or None,
            text_state=TextState(row["state"]),
            extra=extra
            + (
                ("pilot_only", "false" if row.get("scope") == "current_catalogue" else "true"),
                ("status_verified", "false"),
            ),
        )


class MexicoTextParser(TextParser):
    def parse_text(self, data):
        raise ValueError("Use parse_norm_text with the source metadata")

    def parse_norm_text(self, data, norm_id, metadata):
        blocks = []
        empty = []
        with pdfium.PdfDocument(data) as document:
            for index in range(len(document)):
                page = document[index]
                textpage = page.get_textpage()
                text = textpage.get_text_range()
                textpage.close()
                page.close()
                lines = [line.strip() for line in text.splitlines() if line.strip()]
                if not lines:
                    empty.append(index + 1)
                paragraphs = [Paragraph("h3", f"PDF page {index + 1}")]
                for line in lines:
                    match = ARTICLE.match(line)
                    # Keep the complete original line. A heading is a navigation aid only.
                    paragraphs.append(Paragraph("articulo" if match else "parrafo", line))
                if not lines:
                    paragraphs.append(
                        Paragraph(
                            "parrafo", "[No extractable text on this page; consult source PDF.]"
                        )
                    )
                blocks.append(
                    Block(
                        f"page-{index + 1}",
                        "page",
                        f"PDF page {index + 1}",
                        (
                            Version(
                                norm_id,
                                metadata.last_modified,
                                None,
                                tuple(paragraphs),
                                text_state=metadata.text_state,
                                source=metadata.source,
                            ),
                        ),
                    )
                )
        if not blocks or len(empty) == len(blocks):
            raise ValueError("PDF contains no extractable text")
        extra = metadata.extra + (
            ("sha256", hashlib.sha256(data).hexdigest()),
            ("pdf_pages", str(len(blocks))),
            ("pages_without_text", tuple(empty)),
            (
                "quality_warning",
                "Unverified PDF text layer; consult original for tables, scans, ordering and validity.",
            ),
        )
        return blocks, replace(metadata, extra=extra)
