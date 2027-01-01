from scripts.mx_courts import court_rows


def test_public_dataset_and_official_download():
    rows = list(
        court_rows(
            {
                "html": '<script>var dataSet = [{"id_sentencia":"42","url_archivo":"","fechaSesion":"1/01/2026","dependencia":"SALA"}];</script>'
            }
        )
    )
    assert len(rows) == 1
    assert rows[0]["url"].endswith("/sentencias_publicas/abrir_archivo/42/0")
    assert rows[0]["source_id"] == "42"


def test_empty_court_result():
    assert list(court_rows({"html": "<p>No se encontraron sentencias.</p>"})) == []
