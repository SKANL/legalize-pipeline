import json
from zipfile import ZipFile

from legalize.fetcher.mx.inventory import inventory


def test_inventory_deduplicates_and_requires_text(tmp_path):
    doc = {"url": "https://example.org/1", "status": "extracted", "downloaded": True}
    source = tmp_path / "diputados"
    source.mkdir()
    (source / "a.json").write_text(json.dumps(doc))
    (source / "b.json").write_text(json.dumps({**doc, "url": "https://example.org/2"}))
    (source / "b.md").write_text("text")
    with ZipFile(tmp_path / "probe.zip", "w") as archive:
        archive.writestr("diputados/a.json", json.dumps(doc))
        archive.writestr("diputados/a.md", "text")
    result = inventory(tmp_path)
    row = next(r for r in result["sources"] if r["source"] == "diputados")
    assert row["downloaded"] == row["extracted"] == 2
    assert row["coverage"] == "unverified"
