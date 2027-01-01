import json
from unittest.mock import Mock

from legalize.fetcher.mx import hybrid, inventory


def test_treaty_mirror_preserves_provenance():
    response = Mock(
        url=hybrid.TREATIES,
        encoding="utf-8",
        content=b'<a href="TratInt/TratadosC/TIC1.pdf">Treaty</a>'
        b'<a href="https://example.org/TratInt/a.pdf">Untrusted</a>',
    )
    records = list(hybrid.treaty_links(response))
    assert len(records) == 1
    assert records[0]["channel"] == "official_alternative"
    assert records[0]["alternative_channel"] == "ojn"


def test_alternatives_are_not_primary_coverage(tmp_path):
    p = tmp_path / "sre" / "alternatives"
    p.mkdir(parents=True)
    row = {
        "url": "https://example.org/a.pdf",
        "status": "extracted",
        "channel": "official_alternative",
    }
    (p / "a.json").write_text(json.dumps(row))
    (p / "a.md").write_text("text")
    result = next(x for x in inventory.inventory(tmp_path)["sources"] if x["source"] == "sre")
    assert result["extracted"] == 0
    assert result["alternative_extracted"] == 1
    assert result["coverage"] == "unverified"


def test_dof_filter_does_not_relabel_unrelated_publication():
    assert hybrid.dof_match(
        {"title": "Sentencia dictada por el Pleno de la Suprema Corte de Justicia de la Nación"},
        "scjn",
    )
    assert not hybrid.dof_match({"title": "Sentencia dictada por otra autoridad"}, "scjn")


def test_authorized_import_checks_checksum(tmp_path):
    import hashlib

    import pytest

    from legalize.fetcher.mx import imports

    content = b'<html><article id="decision">Official text</article></html>'
    (tmp_path / "doc.html").write_bytes(content)
    item = {
        "source": "sjf",
        "url": "https://sjf2.scjn.gob.mx/detalle/tesis/1",
        "title": "Tesis",
        "file": "doc.html",
        "kind": "html",
        "content_xpath": "//article",
        "sha256": hashlib.sha256(content).hexdigest(),
    }
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps([item]))
    records = imports.ingest(manifest, tmp_path / "out", ("sjf",))
    assert records[0]["status"] == "extracted"
    assert records[0]["channel"] == "authorized_export"
    item["sha256"] = "bad"
    manifest.write_text(json.dumps([item]))
    with pytest.raises(ValueError, match="checksum mismatch"):
        imports.ingest(manifest, tmp_path / "out", ("sjf",))


def test_mixed_pdf_ocr_only_missing_pages(monkeypatch):
    from legalize.fetcher.mx import snapshots

    def fake_ocr(data, indices):
        assert indices == [1]
        return "## OCR page 2\n\nScanned text", []

    monkeypatch.setattr(snapshots, "ocr_pdf", fake_ocr)
    text, pending, used = snapshots.fill_missing_pages(
        b"%PDF", "## PDF page 1\n\nFirst\n\n## PDF page 3\n\nLast", 3
    )
    assert text.index("First") < text.index("Scanned text") < text.index("Last")
    assert pending == [] and used
