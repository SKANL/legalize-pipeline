from types import SimpleNamespace
from unittest.mock import patch

from scripts import mx_sources as mx


def test_dof_records_only_titled_public_notes():
    response = SimpleNamespace(
        json=lambda: {
            "NotasMatutinas": [
                {"codNota": 12, "titulo": "Decreto", "existeHtml": "S"},
                {"codNota": 13, "existeHtml": "S"},
                {"codNota": 14, "titulo": "No text", "existeHtml": "N"},
            ]
        }
    )
    with patch.object(mx, "request", return_value=response):
        rows = list(
            mx.discover("dof", SimpleNamespace(end=mx.date(2026, 12, 31), days=1), lambda *_: None)
        )
    assert len(rows) == 1
    assert rows[0]["source_id"] == 12


def test_declared_sources_unique():
    assert len(mx.SOURCE_IDS) == len(set(mx.SOURCE_IDS)) == 19


def test_html_text():
    assert "legal text" in mx.plain_html("<html><body><p>legal text</p></body></html>")
    assert "bad" not in mx.plain_html("<html><body><script>bad</script><p>ok</p></body></html>")
