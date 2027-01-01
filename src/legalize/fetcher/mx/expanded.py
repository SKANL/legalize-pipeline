"""Public catalogue adapters for additional Mexican legal publication channels.

Discovery is deliberately bounded to explicit official document links and
catalogue navigation. An empty result is not evidence of a complete catalogue.
"""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import unquote, urldefrag, urljoin, urlsplit

from lxml import html

from legalize.fetcher.mx.snapshots import clean, record, request

# Explicit publication pages: never crawl an entire government website.
PAGES = {
    "cjf": ("https://sise.cjf.gob.mx/consultasvp/default.aspx",),
    "tepjf": ("https://www.te.gob.mx/buscador/", "https://www.te.gob.mx/JusticiaElectoralDigital/"),
    "sre": (
        "https://cja.sre.gob.mx/tratadosmexico/buscador",
        "https://cja.sre.gob.mx/tratadosmexico/index.php",
    ),
    "platiica": ("https://platiica.economia.gob.mx/normalizacion/normas-oficiales-mexicanas/",),
    "agrarios": ("https://www.tribunalesagrarios.gob.mx/ta/?page_id=1027",),
    "tfca": ("https://tfca.gob.mx/", "https://www.tfca.gob.mx/"),
    "prodecon": ("https://www.prodecon.gob.mx/buscadorcriterios/informacion-comite",),
    "banxico": ("https://www.banxico.org.mx/marco-normativo/normativa-agrupada-por-tema-a.html",),
    "cnbv": (
        "https://www.cnbv.gob.mx/Paginas/Normatividad.aspx?op=2",
        "https://cnbv.gob.mx/Paginas/NORMATIVIDAD.aspx",
        "https://www.gob.mx/cnbv/acciones-y-programas/normatividad-103922",
    ),
    "senado": (
        "https://www.senado.gob.mx/66/gaceta_del_senado",
        "https://transparenciaparlamentaria.senado.gob.mx/transparencia_parlamentaria/?a=data&c=gaceta",
    ),
    "gaceta_diputados": (
        "https://gaceta.diputados.gob.mx/gp_hoy.html",
        "https://gaceta.diputados.gob.mx/gp_indice.html",
    ),
    "yuc_tja": (
        "https://tjay.org.mx/acuerdos-del-tribunal/",
        "https://tjay.org.mx/consulta-boletin/",
    ),
    "yuc_teey": ("https://www.teey.org.mx/sentencias",),
    "yuc_iepac": tuple(
        "https://www.iepac.mx/index.php/marco-normativo/" + s
        for s in ("leyes", "reglamentos", "lineamientos", "otra-normatividad")
    ),
    "yuc_aafy": ("https://aafy.yucatan.gob.mx/legislacion.php",),
    "merida_tcamm": (
        "https://tcamm.gob.mx/es/acuerdo-gaceta-no-2006-8-12-2022/",
        "https://tcamm.gob.mx/es/",
    ),
    "merida_cabildo": (
        "https://merida.gob.mx/gobierno/cabildo/actas-sesiones/actas-sesiones.php",
        "https://merida.gob.mx/gobierno/cabildo/historial/sesiones-2025.php",
        "https://www.merida.gob.mx/municipio/portal/gobierno/cabildo/historial/sesiones-2025.php",
    ),
}

# Official independently indexed documents; these are bounded seeds, not catalogues.
SEEDS = {
    "cjf": (
        (
            "https://sise.cjf.gob.mx/SVP/word1.aspx?arch=0422000027251926027.pdf&sec=Rosa_Margarita_Alcocer_D%C3%ADaz&svp=1",
            "Juicio de amparo 1048/2021-III-A",
            "public judgment",
        ),
    ),
    "gaceta_diputados": (
        (
            "https://gaceta.diputados.gob.mx/PDF/65/2024/abr/20240408-A.pdf",
            "Gaceta Parlamentaria 8 abril 2024",
            "gazette issue",
        ),
    ),
    "tfca": (
        (
            "https://tfca.gob.mx/work/models/TFCA/laudos19/9070-19.pdf",
            "Laudo 9070/19",
            "public judgment",
        ),
    ),
    "sre": (
        (
            "https://cja.sre.gob.mx/tratadosmexico/ver/archivo/eyJpdiI6IlBYSGxESzc1T0FibjdLdnFiOEF0Znc9PSIsInZhbHVlIjoiT0FPUmxLbEtJWEpxS2lpVCtvc1lnQT09IiwibWFjIjoiMjI1NzUxMDM0OTFiYWMzOGZiNGE1ODRhNGQyYjAyZmYyYzFjZGI0NmFkYTY1OGY5MDJhOGU0NGVkYTU4ZjA3ZiJ9",
            "Tratado de cooperación sobre recuperación de bienes arqueológicos",
            "treaty",
        ),
    ),
    "tepjf": (
        (
            "https://www.te.gob.mx/portal/media/SentenciasN/pdf/Superior/SUP-JDC-0603-2026.pdf",
            "SUP-JDC-0603-2026",
            "judgment",
        ),
    ),
    "agrarios": (
        (
            "https://www.tribunalesagrarios.gob.mx/ta/docs/pub/bol/367.pdf",
            "Boletín Judicial Agrario 367",
            "gazette issue",
        ),
    ),
    "prodecon": (
        (
            "https://www.prodecon.gob.mx/documentos/CriteriosNSAJ/compilacion_criterios_sustantivos_sasen_actualizada.pdf",
            "Compilación de criterios sustantivos",
            "criteria compilation",
        ),
    ),
    "merida_cabildo": (
        (
            "https://www.merida.gob.mx/gobierno/cabildo/ordendeldia/2026/septiembre/03sep26.pdf",
            "Convocatoria de Cabildo 3 septiembre 2026",
            "agenda",
        ),
        (
            "https://www.merida.gob.mx/filesystem/Cabildo/Cabildo_0223261771874484_742.pdf",
            "Convocatoria de Cabildo 20 febrero 2026",
            "agenda",
        ),
    ),
}

# Rules based on the actual document path or link title (not arbitrary attachments).
RULES = {
    "cjf": r"sentencia|version.publica|/svp/word1\.aspx",
    "tepjf": r"sentenciasn|jurisprudencia|tesis",
    "sre": r"/tratadosmexico/ver/archivo/",
    "platiica": r"/nom[-_/]|norma.oficial|/dof/",
    "agrarios": r"/docs/pub/bol/|jurisprudencia|sentencia",
    "tfca": r"laudo|sentencia|jurisprudencia",
    "prodecon": r"criterio|acuerdo.general",
    "banxico": r"/marco-normativo/",
    "cnbv": r"normatividad|disposiciones|circulares",
    "senado": r"gaceta|iniciativa|dictamen",
    "gaceta_diputados": r"/gaceta/|/pdf/\d{2}/|iniciativa|dictamen",
    "yuc_tja": r"/download/.*acuerdo|sentencia|boletin",
    "yuc_teey": r"/img/pdf/sentencias/",
    "yuc_iepac": r"reglamento|lineamiento|/acuerdos/|normatividad|/leyes/|codigo-de-etica",
    "yuc_aafy": r"/legislaciones/",
    "merida_tcamm": r"circular.gaceta|sentencia|acuerdo|resoluci",
    "merida_cabildo": r"/cabildo/(?:acta|ordendeldia)|/filesystem/cabildo/|acta.de.sesi|orden.del.d[ií]a",
}


def same_host(url, root):
    return (urlsplit(url).hostname or "").removeprefix("www.") == (
        urlsplit(root).hostname or ""
    ).removeprefix("www.")


def document_links(response, source):
    page = html.fromstring(response.content)
    for a in page.xpath("//a[@href]"):
        url = urldefrag(urljoin(response.url, a.get("href")))[0]
        if urlsplit(url).scheme not in ("http", "https"):
            continue
        if not same_host(url, response.url):
            continue
        title = clean(a.text_content())
        if not re.search(RULES[source], unquote(url) + " " + title, re.I):
            continue
        suffix = Path(urlsplit(url).path).suffix.lower()
        if (
            suffix not in (".pdf", ".doc", ".docx")
            and not (source == "sre" and "/ver/archivo/" in url)
            and not (
                source == "cjf" and "/svp/word1.aspx" in url.lower() and "arch=" in url.lower()
            )
        ):
            continue
        if not title or title.casefold() in ("pdf", "ver pdf", "descargar"):
            row = a.xpath("ancestor::tr[1]")
            title = clean(row[0].text_content()) if row else unquote(Path(urlsplit(url).path).stem)
        kind = {".doc": "word", ".docx": "docx"}.get(suffix, "pdf")
        yield record(url, title, kind, catalogue_url=response.url)


def navigation(response, source):
    """Follow only observed catalogue subpages, never guessed numeric IDs."""
    page = html.fromstring(response.content)
    for a in page.xpath("//a[@href]"):
        url = urldefrag(urljoin(response.url, a.get("href")))[0]
        if not same_host(url, response.url) or url == response.url:
            continue
        path = urlsplit(url).path
        if source == "yuc_teey" and path.endswith("/sentencias") and "year=" in url:
            yield url
        elif (
            source == "banxico"
            and "/normativa-emitida-por-el-banco-de-mexico/" in path
            and path.endswith(".html")
        ):
            yield url
        elif source == "merida_cabildo" and (
            re.search(r"/cabildo/historial/sesiones-\d{4}\.php$", path)
            or ("/cabildo/actas-sesiones/" in path and path.endswith(".php"))
        ):
            yield url
        elif source == "gaceta_diputados" and re.fullmatch(
            r"/(?:Gaceta/\d{2}/\d{4}/[a-z]+/[^/]+\.html?|gp_[a-z_]+\.html)", path, re.I
        ):
            yield url
        elif source == "sre" and "/tratadosmexico/ver/" in path and "/archivo/" not in path:
            yield url


def discover(source, emit, max_pages=0):
    for url, title, unit in SEEDS.get(source, ()):
        yield record(url, title, catalogue_url=PAGES[source][0], unit=unit)
    queue = list(PAGES[source])
    seen = set()
    while queue and (not max_pages or len(seen) < max_pages):
        url = queue.pop(0)
        if url in seen:
            continue
        seen.add(url)
        try:
            response = request(url)
            yield from document_links(response, source)
            queue.extend(u for u in navigation(response, source) if u not in seen)
        except Exception as e:
            emit(url, e)
    if queue:
        emit("catalogue", f"Page budget reached; {len(set(queue) - seen)} links not visited")
