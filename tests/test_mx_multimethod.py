import io
import json
from zipfile import ZipFile

import pytest

from legalize.fetcher.mx import archives, channels, formats, inventory, recovery


def test_all_sources_have_scope():
    assert set(channels.ROOTS) == set(recovery.collection.SOURCE_IDS)
    assert set(channels.ROOTS) == set(channels.RULES)


def test_sitemap_and_feed():
    assert channels.xml_urls(
        b'<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><sitemap><loc>https://site.mx/a.xml</loc></sitemap></sitemapindex>'
    ) == [("https://site.mx/a.xml", "", True)]
    assert channels.xml_urls(
        b"<rss><channel><item><title>Law</title><link>https://site.mx/a.pdf</link></item></channel></rss>"
    ) == [("https://site.mx/a.pdf", "Law", False)]


def test_scoped_index():
    links = [
        {"url": "https://www.diputados.gob.mx/LeyesBiblio/pdf/L.pdf"},
        {"url": "https://other.example/LeyesBiblio/pdf/L.pdf"},
        {"url": "https://www.diputados.gob.mx/noticias/a.pdf"},
    ]
    assert len(list(archives.indexed_rows("diputados", links))) == 1


def test_csv_xml_and_json():
    text, missing = formats.extract_text(b"Name;Amount\nA;100", "csv")
    assert "| A | 100 |" in text and not missing
    assert formats.extract_text(b"<law><art>Article one</art></law>", "xml")[0] == "Article one"
    assert '"a": 1' in formats.extract_text(b'{"a":1}', "json")[0]
    with pytest.raises(ValueError):
        formats.extract_text(
            b'<!DOCTYPE a [<!ENTITY x SYSTEM "file:///etc/passwd">]><a>&x;</a>', "xml"
        )


def test_xlsx_and_zip():
    stream = io.BytesIO()
    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    with ZipFile(stream, "w") as z:
        z.writestr("xl/workbook.xml", f'<workbook xmlns="{ns}"/>')
        z.writestr(
            "xl/worksheets/sheet1.xml",
            f'<worksheet xmlns="{ns}"><sheetData><row><c r="A1" t="inlineStr"><is><t>Law</t></is></c><c r="C1"><v>3</v></c></row></sheetData></worksheet>',
        )
    assert "| Law |  | 3 |" in formats.xlsx_text(stream.getvalue())
    stream = io.BytesIO()
    with ZipFile(stream, "w") as z:
        z.writestr("laws.csv", "A,B\n1,2")
        z.writestr("unknown.bin", b"x")
    text, missing = formats.extract_text(stream.getvalue(), "zip")
    assert "| 1 | 2 |" in text and missing == ["unknown.bin"]
    stream = io.BytesIO()
    with ZipFile(stream, "w") as z:
        z.writestr("../evil.csv", "a,b")
    with pytest.raises(ValueError):
        formats.extract_text(stream.getvalue(), "zip")


def test_structured_store_and_archive_inventory(tmp_path):
    target = tmp_path / "diputados"
    target.mkdir()
    row = {
        "url": "https://www.diputados.gob.mx/LeyesBiblio/a.csv",
        "title": "Public dataset",
        "kind": "csv",
    }
    meta = formats.store(row, target, b"A,B\n1,2")
    assert meta["status"] == "extracted"
    assert (target / (meta["id"] + ".csv")).exists()
    (target / "archived.json").write_text(
        json.dumps(
            {
                "url": "https://web.archive.org/web/123/a.pdf",
                "status": "extracted",
                "channel": "archived_copy",
                "downloaded": True,
            }
        )
    )
    (target / "archived.md").write_text("archive")
    result = inventory.inventory(tmp_path)["sources"][0]
    assert result["extracted"] == 1 and result["historical_archive_extracted"] == 1
