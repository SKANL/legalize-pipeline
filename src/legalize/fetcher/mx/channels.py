"""Discover additional official catalogue channels with explicit source boundaries.

Generic protocols are adapters, not evidence that a given institution exposes them.
"""

from __future__ import annotations

import re
from collections import deque
from urllib.parse import urldefrag, urljoin, urlsplit
from urllib.robotparser import RobotFileParser

from lxml import html
from requests import HTTPError

from legalize.fetcher.mx import browser, expanded, formats, snapshots

ROOTS = {
    **browser.PORTALS,
    "diputados": ("https://www.diputados.gob.mx/LeyesBiblio/index.htm",),
    "dof": ("https://dof.gob.mx/",),
    "ojn_federal": ("https://www.ordenjuridico.gob.mx/leyes.php",),
    "sat": (snapshots.SAT,),
    "tfja": (snapshots.TFJA,),
    "yuc_constitucion": (snapshots.YUC,),
    "yuc_leyes": (snapshots.YUC + "leyes",),
    "yuc_codigos": (snapshots.YUC + "codigos",),
    "yuc_reglamentos": (snapshots.YUC + "reglamentos",),
    "yuc_diario": (snapshots.DIARIO,),
    "yuc_registro": (snapshots.REG + "regulaciones.php",),
    "yuc_tsj": (snapshots.PJ + "secciones/php/consulta_de_listados/sentencias_publicas_tsj",),
    "yuc_consejo": (snapshots.PJ + "secciones/php/consulta_de_listados/sentencias_publicas",),
    "merida_registro": (snapshots.MREG,),
    "merida_gaceta": (snapshots.GAC,),
    "merida_ojn": ("https://compilacion.ordenjuridico.gob.mx/combomun.php?idEdo=31",),
    "scjn_sentencias": ("https://www.scjn.gob.mx/primera-sala/sentencias-relevantes",),
    "sjf_gaceta": ("https://www.scjn.gob.mx/coordinacion/gaceta",),
}
RULES = {
    **expanded.RULES,
    "diputados": r"/leyesbiblio/",
    "dof": r"/nota_detalle.php|/dof/",
    "ojn_federal": r"/documentos/federal/",
    "sat": r"/minisitio/normatividadrmfyrgce/",
    "tfja": r"/revista|/publicaciones/",
    "yuc_constitucion": r"/constitucion\.pdf$",
    "yuc_leyes": r"/storage/legislacion/leyes/",
    "yuc_codigos": r"/storage/legislacion/codigos/",
    "yuc_reglamentos": r"/storage/legislacion/reglamentos/",
    "yuc_diario": r"/docs/diario_oficial/",
    "yuc_registro": r"/docs/regulaciones/",
    "yuc_tsj": r"/sentencias_publicas/",
    "yuc_consejo": r"/sentencias_publicas/",
    "merida_registro": r"/regulaciones/",
    "merida_gaceta": r"/gaceta/doc/",
    "merida_ojn": r"merida|mérida",
    "scjn": r"/repositorio-scjn/",
    "sjf": r"/tesis/",
    "scjn_buscador": r"/sentencia|/tesis/",
    "scjn_sentencias": r"/primera-sala/sentencias/",
    "sjf_gaceta": r"/gaceta/",
}


def safe_url(url, roots):
    parts = urlsplit(url)
    return (
        parts.scheme == "https"
        and not parts.username
        and not parts.password
        and any(expanded.same_host(url, r) for r in roots)
    )


def document(source, url, roots, title="", **meta):
    url = urldefrag(url)[0]
    if not safe_url(url, roots) or not re.search(RULES[source], url + " " + title, re.I):
        return
    suffix = urlsplit(url).path.lower()
    kind = formats.kind_for(url)
    if suffix.endswith(".pdf"):
        kind = "pdf"
    elif suffix.endswith(".doc"):
        kind = "word"
    elif suffix.endswith(".docx"):
        kind = "docx"
    # A sitemap URL for a search page or thesis SPA route is not a document.
    if kind:
        return snapshots.record(url, title, kind, **meta)


def xml_urls(raw):
    """Sitemap and RSS/Atom link parser; distinguishes child sitemaps."""
    root = formats.xml_root(raw)
    name = root.tag.rsplit("}", 1)[-1]
    if name == "sitemapindex":
        return [(u.strip(), "", True) for u in root.xpath("//*[local-name()='loc']/text()")]
    if name == "urlset":
        return [(u.strip(), "", False) for u in root.xpath("//*[local-name()='loc']/text()")]
    if name in ("rss", "feed", "RDF"):
        rows = []
        for node in root.xpath("//*[local-name()='item' or local-name()='entry']"):
            title = "".join(node.xpath("./*[local-name()='title']/text()")).strip()
            links = node.xpath(
                "./*[local-name()='link']/text()|./*[local-name()='link'][not(@rel) or @rel='alternate' or @rel='enclosure']/@href|./*[local-name()='enclosure']/@url"
            )
            rows.extend((u.strip(), title, False) for u in links)
        return rows
    raise ValueError("Not a recognized sitemap or publication feed")


def ckan_documents(endpoint, roots, source, query, emit, max_pages=10):
    for page in range(max_pages):
        data = snapshots.request(
            endpoint, params={"q": query, "rows": 100, "start": page * 100}
        ).json()
        if not data.get("success"):
            raise ValueError("CKAN package_search failed")
        result = data["result"]
        for package in result["results"]:
            for item in package.get("resources", []):
                row = document(
                    source,
                    item["url"],
                    roots,
                    item.get("name", package.get("title", "")),
                    acquisition_method="ckan",
                    catalogue_url=endpoint,
                )
                if row:
                    yield row
        if (page + 1) * 100 >= result["count"]:
            return
    emit(endpoint, "CKAN page budget reached")


def oai_documents(endpoint, roots, source, emit, max_pages=10):
    token = None
    for _ in range(max_pages):
        params = (
            {"verb": "ListRecords", "resumptionToken": token}
            if token
            else {"verb": "ListRecords", "metadataPrefix": "oai_dc"}
        )
        root = formats.xml_root(snapshots.request(endpoint, params=params).content)
        if root.xpath("//*[local-name()='error']"):
            raise ValueError("OAI-PMH error")
        for item in root.xpath("//*[local-name()='record']"):
            title = "".join(item.xpath(".//*[local-name()='title']/text()"))
            for url in item.xpath(".//*[local-name()='identifier']/text()"):
                row = document(
                    source, url, roots, title, acquisition_method="oai_pmh", catalogue_url=endpoint
                )
                if row:
                    yield row
        token = "".join(root.xpath("//*[local-name()='resumptionToken']/text()")).strip()
        if not token:
            return
    emit(endpoint, "OAI-PMH page budget reached")


def discover(source, emit, max_pages=12, profile=None):
    """Use advertised robots sitemaps, feed links and scoped catalogue navigation."""
    roots = ROOTS[source]
    profile = profile or {}
    queues = deque()
    policies = {}
    for seed in roots:
        origin = urlsplit(seed)
        robots = f"{origin.scheme}://{origin.netloc}/robots.txt"
        if origin.netloc not in policies:
            policy = RobotFileParser()
            try:
                response = snapshots.request(robots)
                policy.parse(response.text.splitlines())
                for sitemap in policy.site_maps() or []:
                    if safe_url(sitemap, roots):
                        queues.append((sitemap, "sitemap"))
            except HTTPError as exc:
                if exc.response is not None and exc.response.status_code in (404, 410):
                    # An absent robots.txt is distinct from a denial or service failure.
                    policy.parse(["User-agent: *", "Disallow:"])
                else:
                    emit(robots, exc)
                    policy = None
            except Exception as exc:
                emit(robots, exc)
                policy = None
            policies[origin.netloc] = policy
        queues.append((seed, "crawl"))
    for link in profile.get("feeds", []):
        if safe_url(link, roots):
            queues.append((link, "feed"))
    seen = set()
    while queues and len(seen) < max_pages:
        url, method = queues.popleft()
        if url in seen or not safe_url(url, roots):
            continue
        seen.add(url)
        policy = policies.get(urlsplit(url).netloc)
        if policy is None or not policy.can_fetch("Legalize-MX", url):
            emit(url, "Robots policy unavailable or disallows this automated path")
            continue
        try:
            r = snapshots.request(url)
            if not safe_url(r.url, roots):
                raise ValueError("Unexpected cross-host response")
            if method in ("sitemap", "feed"):
                for link, title, child in xml_urls(r.content):
                    if child and safe_url(link, roots):
                        queues.append((link, "sitemap"))
                    else:
                        row = document(
                            source, link, roots, title, acquisition_method=method, catalogue_url=url
                        )
                        if row:
                            yield row
                        elif safe_url(link, roots) and re.search(
                            RULES[source], link + " " + title, re.I
                        ):
                            queues.append((link, "crawl"))
            else:
                page = html.fromstring(r.content)
                for node in page.xpath("//link[@href][@type]"):
                    if node.get("type") in ("application/rss+xml", "application/atom+xml"):
                        queues.append((urljoin(r.url, node.get("href")), "feed"))
                for node in page.xpath("//a[@href]"):
                    link = urljoin(r.url, node.get("href"))
                    row = document(
                        source,
                        link,
                        roots,
                        snapshots.clean(node.text_content()),
                        acquisition_method="crawl",
                        catalogue_url=url,
                    )
                    if row:
                        yield row
                if source in expanded.PAGES:
                    queues.extend((u, "crawl") for u in expanded.navigation(r, source))
        except Exception as exc:
            emit(url, exc)
    if queues:
        emit("discovery", "Channel page budget reached; catalogue is not exhaustive")
    for method, handler in (("ckan", ckan_documents), ("oai", oai_documents)):
        for endpoint in profile.get(method, []):
            if not safe_url(endpoint, roots):
                emit(endpoint, "Endpoint not in verified source host scope")
                continue
            try:
                if method == "ckan":
                    yield from handler(endpoint, roots, source, profile.get("query", ""), emit)
                else:
                    yield from handler(endpoint, roots, source, emit)
            except Exception as exc:
                emit(endpoint, exc)
