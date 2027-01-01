from unittest.mock import Mock

from scripts.mx_pending import federal_catalog, municipal_ficha


def response(body, url):
    return Mock(content=('<meta charset="utf-8">' + body).encode(), url=url, encoding="utf-8")


def test_ojn_federal_public_modal_links():
    r = response(
        '<html><a class="basic" id=".././Documentos/Federal/wo56.doc">Código Fiscal</a>'
        '<a class="basic" id=".././Federal/Combo/pdf/wo70.pdf">Reglamento</a>'
        '<a class="basic" id="bad.doc">Not a document</a></html>',
        "https://www.ordenjuridico.gob.mx/leyes.php",
    )
    rows = list(federal_catalog(r))
    assert len(rows) == 2
    assert rows[0]["url"].endswith("/Documentos/Federal/pdf/wo56.pdf")
    assert rows[1]["url"].endswith("/Federal/Combo/pdf/wo70.pdf")
    assert rows[0]["title"] == "Código Fiscal"


def test_ojn_municipal_reference():
    r = response(
        '<html><a href="http://www.ordenjuridico.gob.mx/./Documentos/Estatal/wo10.doc">'
        'Descargar</a><a href="https://example.com/Documentos/wo10.doc">Other</a></html>',
        "https://www.ordenjuridico.gob.mx/fichaOrdenamiento.php?idArchivo=10",
    )
    rows = list(municipal_ficha(r, "Reglamento"))
    assert len(rows) == 1
    assert rows[0]["kind"] == "word"
    assert rows[0]["url"].startswith("https://www.ordenjuridico.gob.mx/")
    assert rows[0]["catalogue_url"] == r.url
