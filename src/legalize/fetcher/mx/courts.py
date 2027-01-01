"""Public judgments from Yucatan's official Sentencias Publicas query service."""

from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path

from legalize.fetcher.mx.snapshots import PJ, record, request, extract, write_json


def court_rows(payload):
    """Extract the public DataTables JSON array, without evaluating remote JavaScript."""
    from lxml import html

    for script in html.fromstring(payload["html"]).xpath("//script/text()"):
        if "var dataSet" not in script:
            continue
        raw = script.split("var dataSet", 1)[1].split("=", 1)[1].lstrip()
        rows, _ = json.JSONDecoder().raw_decode(raw)
        for row in rows:
            identifier = str(row["id_sentencia"])
            yield record(
                row.get("url_archivo") or PJ + f"sentencias_publicas/abrir_archivo/{identifier}/0",
                f"Versión pública de sentencia {identifier}",
                source_id=identifier,
                publication_date=row.get("fechaSesion"),
                court=row.get("dependencia"),
            )


def discover(inst, matter, start, end):
    response = request(
        PJ + "sentencias_publicas/consultarWS",
        method="POST",
        data={
            "fncAccion": "consultaSentencias",
            "id_materia": matter,
            "id_dependencia": 0,
            "id_delito": 0,
            "id_instancia": inst,
            "fecha_inicio": start.isoformat(),
            "fecha_final": end.isoformat(),
            "no_gestion": 0,
            "anio_gestion": 0,
            "delito": "",
            "idtipoFiltroSent": "por_fecha",
        },
    )
    return list(court_rows(response.json()))


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--start", type=date.fromisoformat, required=True)
    p.add_argument("--end", type=date.fromisoformat, required=True)
    p.add_argument("--matters", nargs="+", type=int, default=list(range(1, 9)))
    p.add_argument("--limit", type=int, default=0)
    args = p.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    summaries = []
    for inst, source in [(1, "yuc_consejo"), (2, "yuc_tsj")]:
        directory = args.out / source
        directory.mkdir(exist_ok=True)
        rows, errors = {}, []
        for matter in args.matters:
            try:
                for r in discover(inst, matter, args.start, args.end):
                    rows.setdefault(r["source_id"], r)
            except Exception as e:
                errors.append({"matter": matter, "error": str(e)})
        write_json(directory / "catalog.json", list(rows.values()))
        results = [extract(r, directory) for r in list(rows.values())[: args.limit or None]]
        summary = {
            "source": source,
            "discovered": len(rows),
            "attempted": len(results),
            "extracted": sum(r["status"] == "extracted" for r in results),
            "errors": errors,
        }
        write_json(directory / "summary.json", summary)
        summaries.append(summary)
        print(summary, flush=True)
    write_json(args.out / "summary.json", summaries)


if __name__ == "__main__":
    main()
