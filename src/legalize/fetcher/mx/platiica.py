"""Public WordPress catalogue of Mexican official standards and linked legal texts."""

from __future__ import annotations

import re
from urllib.parse import parse_qs, urldefrag, urlsplit

from lxml import html

from legalize.fetcher.mx.snapshots import BASE, clean, record, request

ROOT = "https://platiica.economia.gob.mx/normalizacion/wp-json/wp/v2/posts"


def document_links(post):
    title = clean(html.fromstring("<div>" + post["title"]["rendered"] + "</div>").text_content())
    if not re.match(r"^(?:PROY-)?NOM[-– ]", title, re.I):
        return
    page = html.fromstring(post["content"]["rendered"])
    catalogue_url = ROOT + "/" + str(int(post["id"]))
    for anchor in page.xpath("//a[@href]"):
        url = urldefrag(anchor.get("href"))[0]
        parts = urlsplit(url)
        label = clean(anchor.text_content())
        parent = anchor.xpath("ancestor::li[1]")
        if parent:
            label = clean(parent[0].text_content())
        if parts.scheme != "https":
            continue
        if (
            parts.hostname == "platiica.economia.gob.mx"
            and parts.path.startswith("/wp-content/uploads/")
            and parts.path.lower().endswith(".pdf")
        ):
            yield record(
                url, f"{title} — {label}", catalogue_url=catalogue_url, unit="linked standard PDF"
            )
        elif (
            parts.hostname in ("dof.gob.mx", "www.dof.gob.mx") and parts.path == "/nota_detalle.php"
        ):
            code = parse_qs(parts.query).get("codigo", [""])[0]
            if code.isdecimal():
                yield record(
                    BASE + "notas/nota/" + code,
                    f"{title} — {label}",
                    "dof",
                    catalogue_url=catalogue_url,
                    publication_url=url,
                    unit="linked official publication",
                )


def discover(emit, max_pages=0):
    page = 1
    total_pages = None
    while total_pages is None or page <= total_pages:
        if max_pages and page > max_pages:
            emit("catalogue", f"Page budget reached; {total_pages - page + 1} pages not visited")
            return
        try:
            response = request(
                ROOT,
                params={
                    "search": "NOM-",
                    "per_page": 100,
                    "page": page,
                    "_fields": "id,title,content",
                },
            )
            posts = response.json()
            if not isinstance(posts, list):
                raise ValueError("Expected public post list")
            total_pages = int(response.headers["X-WP-TotalPages"])
            for post in posts:
                try:
                    yield from document_links(post)
                except (KeyError, TypeError, ValueError) as exc:
                    emit(f"post {post.get('id', '?')}", exc)
        except Exception as exc:
            emit(f"catalogue page {page}", exc)
            return
        page += 1
