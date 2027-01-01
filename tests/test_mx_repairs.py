from unittest.mock import Mock

from legalize.fetcher.mx import platiica, snapshots


def test_real_congress_table_with_incapsula_is_not_challenge():
    url = "https://www.congresoyucatan.gob.mx/legislacion/codigos"
    response = Mock(
        url=url,
        encoding="utf-8",
        content=b'<script src="/_Incapsula_Resource"></script><table><tr><td>'
        b'<a href="/storage/legislacion/codigos/a.pdf">PDF</a></td></tr></table>',
    )
    assert not snapshots.is_access_challenge(response)
    response.content = b'<script src="/_Incapsula_Resource"></script>'
    assert snapshots.is_access_challenge(response)


def test_platiica_maps_only_official_linked_documents():
    post = {
        "id": 123,
        "title": {"rendered": "NOM-001-ABC-2026"},
        "content": {
            "rendered": '<div><a href="https://dof.gob.mx/nota_detalle.php?codigo=12345">DOF</a>'
            '<a href="https://platiica.economia.gob.mx/wp-content/uploads/a.pdf">PDF</a>'
            '<a href="https://example.org/a.pdf">Unrelated</a></div>'
        },
    }
    rows = list(platiica.document_links(post))
    assert len(rows) == 2
    assert rows[0]["url"] == snapshots.BASE + "notas/nota/12345"
    assert rows[0]["kind"] == "dof"
    assert rows[1]["kind"] == "pdf"
    assert all(r["catalogue_url"] == platiica.ROOT + "/123" for r in rows)


def test_platiica_pagination(monkeypatch):
    calls = []

    def get(_url, params):
        calls.append(params["page"])
        return Mock(json=lambda: [], headers={"X-WP-TotalPages": "3"})

    monkeypatch.setattr(platiica, "request", get)
    errors = []
    assert list(platiica.discover(lambda *args: errors.append(args), 2)) == []
    assert calls == [1, 2]
    assert "1 pages not visited" in errors[0][1]


def test_senado_official_issue_and_attachment():
    from legalize.fetcher.mx import senado

    issue = "https://www.senado.gob.mx/66/gaceta_del_senado/2025_12_22/3754"
    doc = "https://www.senado.gob.mx/66/gaceta_comision_permanente/documento/155917"
    response = Mock(
        encoding="utf-8",
        url=issue,
        content=f'<a href="{doc}">Convocatoria</a><a href="{doc}">Duplicado</a>'.encode(),
    )
    assert senado.valid_senate_link(issue, senado.ISSUE)
    assert list(senado.issue_documents(response)) == [(doc, "Convocatoria")]
    response.url = doc
    response.content = b'<a href="https://infosen.senado.gob.mx/sgsp/gaceta/a.pdf">PDF</a><a href="https://example.org/a.pdf">Outside</a>'
    result = list(senado.attachments(response, issue, "Convocatoria"))
    assert len(result) == 1
    assert result[0]["catalogue_url"] == issue
