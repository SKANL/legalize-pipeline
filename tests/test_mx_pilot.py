"""Mexico pilot boundaries and source identification."""

import json
from datetime import date

import pytest

from legalize.countries import get_client_class, get_metadata_parser
from legalize.fetcher.mx.client import (
    MexicoClient,
    PILOT_IDS,
    federal_catalog,
    merida_catalog,
    yucatan_catalog,
)
from legalize.fetcher.mx.discovery import MexicoDiscovery
from legalize.models import TextState


def test_federal_catalog():
    data = b"""<table>
    <tr><td>2</td><td><a href="ref/ccf.htm">Codigo civil</a> DOF 26/05/1928</td>
    <td>DOF 14/11/2025</td><td><a href="pdf/CCF.pdf">PDF</a></td></tr>
    <tr><td>3</td><td><a href="ref/ccom.htm">Codigo comercio</a> DOF 07/10/1889</td>
    <td>DOF 18/02/2026</td><td><a href="pdf/CCom.pdf">PDF</a></td></tr></table>"""
    records = federal_catalog(data)
    meta = get_metadata_parser("mx").parse(json.dumps(records["MX-CCF"]).encode(), "MX-CCF")
    assert meta.publication_date == date(1928, 5, 26)
    assert meta.last_modified == date(2025, 11, 14)
    assert meta.text_state == TextState.CURRENT
    assert meta.source.endswith("/pdf/CCF.pdf")


def test_yucatan_catalog():
    data = """<table><tr><td>622</td><td>CÓDIGO CIVIL</td><td>1993-12-31</td>
    <td>2022-06-07</td><td><a href="/storage/codigo.pdf">PDF</a></td></tr></table>""".encode()
    rec = yucatan_catalog(data)["MX-YUC-622"]
    assert rec["jurisdiction"] == "mx-yuc"
    assert rec["url"].endswith("/storage/codigo.pdf")


def test_merida_as_enacted():
    key = PILOT_IDS[-1]
    meta = get_metadata_parser("mx").parse(json.dumps(merida_catalog()[key]).encode(), key)
    assert meta.text_state == TextState.AS_ENACTED
    assert meta.jurisdiction == "mx-yuc-merida"
    assert dict(meta.extra)["status_verified"] == "false"


def test_pilot_is_bounded():
    assert get_client_class("mx") is MexicoClient
    assert tuple(MexicoDiscovery().discover_all(None)) == PILOT_IDS
    with pytest.raises(NotImplementedError):
        list(MexicoDiscovery().discover_daily(None, date(2026, 1, 1)))
