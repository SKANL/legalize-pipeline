"""Official alternative publication channels, with explicit provenance.

Alternatives are relevant records, not proof that the primary portal is covered.
No access controls, certificates or authentication requirements are bypassed.
"""

from __future__ import annotations

import re
from urllib.parse import urlsplit

from legalize.fetcher.mx import publications, snapshots

TREATIES = "https://ordenjuridico.gob.mx/tratadosinter.php"
ALTERNATE_SOURCES = frozenset({"sre", "cnbv", "agrarios", "tfca", "scjn", "sjf", "scjn_buscador"})
# Independently indexed official publications, not guessed document identifiers.
SEEDS = {
    "cnbv": (
        (
            snapshots.BASE + "notas/nota/5783301",
            "Resolución que modifica las disposiciones aplicables a instituciones de crédito",
            "dof",
            "CNBV resolution promulgated in DOF",
        ),
    ),
    "agrarios": (
        (
            "https://dof.gob.mx/2026/TSA/16Modifica12-25Comp.Ord.-TransitoriaTSA-4-08-2026.pdf",
            "Acuerdo general del Tribunal Superior Agrario",
            "pdf",
            "published general agreement, not a judicial bulletin",
        ),
    ),
    "tfca": (
        (
            "https://dof.gob.mx/2024/TFCA/Manualesdeorganizacion.pdf",
            "Manuales de organización del TFCA",
            "pdf",
            "published organizational manual, not a judgment",
        ),
    ),
}


def alternate(row, source, channel, unit):
    return {
        **row,
        "channel": "official_alternative",
        "primary_source": source,
        "alternative_channel": channel,
        "unit": unit,
    }


def treaty_links(response):
    for row in snapshots.pdf_links(response, "/TratInt/"):
        parts = urlsplit(row["url"])
        if parts.scheme == "https" and parts.hostname in (
            "ordenjuridico.gob.mx",
            "www.ordenjuridico.gob.mx",
        ):
            yield alternate(
                {**row, "catalogue_url": response.url}, "sre", "ojn", "published treaty instrument"
            )


def dof_match(row, source):
    title = row["title"]
    if source == "scjn":
        return bool(re.search(r"sentencia dictada.*suprema corte de justicia", title, re.I))
    if source == "sre":
        return bool(
            re.search(r"decreto promulgatorio.*(?:acuerdo|tratado|convenio|protocolo)", title, re.I)
        )
    if source == "agrarios":
        return bool(re.search(r"tribunal(?:es)? (?:superior )?agrario", title, re.I))
    if source == "tfca":
        return "tribunal federal de conciliación y arbitraje" in title.casefold()
    if source == "cnbv":
        return "comisión nacional bancaria y de valores" in title.casefold()
    return False


def discover(source, args, emit):
    if source not in ALTERNATE_SOURCES:
        return
    for url, title, kind, unit in SEEDS.get(source, ()):
        yield alternate(snapshots.record(url, title, kind), source, "dof", unit)
    if source == "sre":
        try:
            yield from treaty_links(snapshots.request(TREATIES))
        except Exception as exc:
            emit("alternative OJN", exc)
    if source in ("sjf", "scjn_buscador"):
        # A published SJF issue contains legal texts, not the searchable
        # catalogue itself. Preserve the distinction in all records.
        alternative_source = "sjf_gaceta" if source == "sjf" else "scjn_sentencias"
        try:
            for row in publications.discover(
                alternative_source, lambda exc: emit("alternative SCJN", exc)
            ):
                yield alternate(row, source, alternative_source, "related official publication")
        except Exception as exc:
            emit("alternative SCJN", exc)
        return
    for row in snapshots.discover(
        "dof", args, lambda scope, exc: emit(f"alternative DOF {scope}", exc)
    ):
        if dof_match(row, source):
            yield alternate(row, source, "dof", "official published instrument")
