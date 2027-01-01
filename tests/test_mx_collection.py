from datetime import date
from types import SimpleNamespace
from unittest.mock import Mock

from legalize.fetcher.mx import collection, expanded


def response(body, url):
    return Mock(content=body.encode(), url=url)


def test_source_inventory():
    assert len(collection.SOURCE_IDS) == len(set(collection.SOURCE_IDS)) == 38


def test_teey_documents_and_year_navigation():
    r = response(
        '<html><a href="/img/pdf/sentencias/one.pdf">Ver PDF</a>'
        '<a href="/img/pdf/organigrama.pdf">Organigrama</a>'
        '<a href="https://other.example/img/pdf/sentencias/two.pdf">Other</a>'
        '<a href="/sentencias?year=2025">2025</a></html>',
        "https://www.teey.org.mx/sentencias",
    )
    docs = list(expanded.document_links(r, "yuc_teey"))
    assert len(docs) == 1
    assert docs[0]["url"].endswith("/one.pdf")
    assert docs[0]["catalogue_url"] == r.url
    assert list(expanded.navigation(r, "yuc_teey")) == [
        "https://www.teey.org.mx/sentencias?year=2025"
    ]


def test_pagination_budget_records_incomplete_catalogue(monkeypatch):
    r = response(
        '<html><a href="/sentencias?year=2025">2025</a></html>',
        "https://www.teey.org.mx/sentencias",
    )
    monkeypatch.setattr(expanded, "request", lambda url: r)
    errors = []
    assert list(expanded.discover("yuc_teey", lambda *e: errors.append(e), 1)) == []
    assert "Page budget" in errors[0][1]


def test_blocked_catalogue_is_not_success(monkeypatch, tmp_path):
    def fail(*_args):
        raise ValueError("Access challenge")

    monkeypatch.setattr(collection, "discover", fail)
    args = SimpleNamespace(out=tmp_path, end=date(2026, 12, 31), limit=0)
    summary = collection.collect_source("cjf", args)
    assert summary["extracted"] == summary["downloaded"] == 0
    assert summary["errors"]
    assert summary["coverage"] == "unverified"
    assert (tmp_path / "cjf" / "summary.json").exists()


def test_source_counts_are_not_catalog_size(monkeypatch, tmp_path):
    rows = [
        {"url": "https://example.org/a.pdf", "kind": "pdf"},
        {"url": "https://example.org/b.pdf", "kind": "pdf"},
    ]
    monkeypatch.setattr(collection, "discover", lambda *_: iter(rows))
    monkeypatch.setattr(
        collection, "collect_one", lambda *_: {"status": "extracted", "downloaded": True}
    )
    args = SimpleNamespace(out=tmp_path, limit=1)
    summary = collection.collect_source("diputados", args)
    assert summary["discovered"] == 2
    assert summary["extracted"] == 1
    assert summary["coverage"] == "unverified"


def test_native_current_catalogue_requires_two_valid_dates():
    from legalize.fetcher.mx.client import federal_current

    data = b"""<table>
      <tr><td>1</td><td><a href="ref/c.htm">CONSTITUCION</a> 05/02/1917</td>
      <td>07/10/2026</td><td><a href="pdf/CPEUM.pdf">PDF</a></td></tr>
      <tr><td>2</td><td><a href="ref/x.htm">Unknown date</a> 01/01/2020</td>
      <td>Unknown</td><td><a href="pdf/X.pdf">PDF</a></td></tr>
    </table>"""
    rows = dict(federal_current(data))
    assert list(rows) == ["MX-FED-CPEUM"]
    assert rows["MX-FED-CPEUM"]["publication"] == "1917-02-05"
    assert rows["MX-FED-CPEUM"]["rank"] == "constitucion"


def test_native_state_catalogue_excludes_explicit_repeal():
    from legalize.fetcher.mx.client import YUC_LAWS, state_current

    data = b"""<table>
      <tr><td>1</td><td>LEY</td><td>2000-01-01</td><td>2024-01-01</td><td>VIGENTE</td><td><a href="/a.pdf">PDF</a></td></tr>
      <tr><td>2</td><td>LEY ABROGADA</td><td>2000-01-01</td><td>2024-01-01</td><td>ABROGADA</td><td><a href="/b.pdf">PDF</a></td></tr>
    </table>"""
    rows = dict(state_current(data, YUC_LAWS))
    assert len(rows) == 1


def test_pdf_only_preserves_original(monkeypatch, tmp_path):
    from legalize.fetcher.mx import snapshots

    raw = b"%PDF-1.7 mock"
    monkeypatch.setattr(snapshots, "request", lambda *_: Mock(content=raw))
    monkeypatch.setattr(snapshots, "pdf_text", lambda *_: ("", 1, 1))
    monkeypatch.setattr(snapshots, "ocr_pdf", lambda *_: ("", []))
    result = snapshots.extract(
        {"url": "https://example.org/x.pdf", "title": "X", "kind": "pdf"}, tmp_path
    )
    assert result["status"] == "downloaded_only"
    assert (tmp_path / (result["id"] + ".pdf")).read_bytes() == raw
