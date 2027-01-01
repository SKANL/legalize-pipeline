import json

from legalize.fetcher.mx import browser, recovery, snapshots


def test_recovery_prioritizes_unattempted_and_does_not_retry_extracted(tmp_path, monkeypatch):
    source = tmp_path / "old" / "yuc_consejo"
    source.mkdir(parents=True)
    rows = [
        {"url": f"https://example.org/{i}.pdf", "title": str(i), "kind": "pdf"} for i in range(3)
    ]
    snapshots.write_json(source / "catalog.json", rows)
    snapshots.write_json(source / "a.json", {**rows[0], "status": "extracted"})
    (source / "a.md").write_text("text")
    snapshots.write_json(source / "b.json", {**rows[1], "status": "failed"})
    attempts = []

    def collect(row, target):
        attempts.append(row)
        return {"status": "extracted"}

    monkeypatch.setattr(recovery.collection, "collect_one", collect)
    result = recovery.run(tmp_path / "old", tmp_path / "new", ["yuc_consejo"], 10, 1)
    assert attempts[0]["url"] == rows[2]["url"]
    assert attempts[0]["preserve_original"]
    assert result[0]["pending"] == 1
    assert json.loads((tmp_path / "new" / "yuc_consejo" / "recovery.json").read_text()) == result[0]


def test_browser_only_official_direct_pdf():
    from types import SimpleNamespace

    response = SimpleNamespace(
        url="https://sjf2.scjn.gob.mx/",
        encoding="utf-8",
        content=b'<a href="/a.pdf">A</a><a href="https://other.example/b.pdf">B</a><a href="/tesis/123">C</a>',
    )
    assert [r["url"] for r in browser.rendered_links("sjf", response)] == [
        "https://sjf2.scjn.gob.mx/a.pdf"
    ]
