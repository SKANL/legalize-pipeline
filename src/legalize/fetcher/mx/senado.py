"""Senate transparency JSON catalogue and official gazette document attachments."""

from __future__ import annotations

import re
from urllib.parse import urldefrag, urljoin, urlsplit

from legalize.fetcher.mx.snapshots import clean, record, request, tree

CATALOGUE = (
    "https://transparenciaparlamentaria.senado.gob.mx/transparencia_parlamentaria/?a=data&c=gaceta"
)
DATA = "https://transparenciaparlamentaria.senado.gob.mx/transparencia_parlamentaria/json/Gaceta/gaceta_"
ISSUE = re.compile(r"/\d+/gaceta_(?:del_senado|comision_permanente)/\d{4}_\d{2}_\d{2}/\d+/?$")
DOCUMENT = re.compile(r"/\d+/gaceta_(?:del_senado|comision_permanente)/documento/\d+/?$")


def valid_senate_link(url, pattern):
    parts = urlsplit(url)
    return (
        parts.scheme == "https"
        and parts.hostname in ("www.senado.gob.mx", "senado.gob.mx")
        and bool(pattern.fullmatch(parts.path))
    )


def issue_documents(response):
    seen = set()
    for a in tree(response).xpath("//a[@href]"):
        url = urldefrag(urljoin(response.url, a.get("href")))[0]
        if valid_senate_link(url, DOCUMENT) and url not in seen:
            seen.add(url)
            yield url, clean(a.text_content())


def attachments(response, issue, title):
    for a in tree(response).xpath("//a[@href]"):
        url = urldefrag(urljoin(response.url, a.get("href")))[0]
        parts = urlsplit(url)
        if (
            parts.scheme == "https"
            and parts.hostname == "infosen.senado.gob.mx"
            and parts.path.startswith("/sgsp/gaceta/")
            and parts.path.lower().endswith((".pdf", ".doc", ".docx"))
        ):
            yield record(
                url,
                clean(a.text_content()) or title,
                catalogue_url=issue,
                document_page=response.url,
                unit="gazette attachment",
            )


def discover(emit, max_pages=0):
    try:
        response = request(CATALOGUE)
        years = [
            int(x)
            for x in tree(response).xpath('//select[@id="slt_ejercicio"]/option/@value')
            if x.isdecimal()
        ]
        if not years:
            raise ValueError("No official year options")
    except Exception as exc:
        emit("catalogue", exc)
        return
    count = 0
    seen = set()
    for year in sorted(set(years), reverse=True):
        url = DATA + str(year) + ".json"
        try:
            data = request(url, method="POST").json()["data"]
            if not isinstance(data, list):
                raise ValueError("Expected gazette issue records")
        except Exception as exc:
            emit(url, exc)
            continue
        for row in data:
            issue = row.get("url", "")
            if not valid_senate_link(issue, ISSUE) or issue in seen:
                continue
            seen.add(issue)
            if max_pages and count >= max_pages:
                emit("catalogue", "Issue page budget reached; archive not exhausted")
                return
            count += 1
            try:
                listing = request(issue)
                for doc, title in issue_documents(listing):
                    try:
                        yield from attachments(request(doc), issue, title)
                    except Exception as exc:
                        emit(doc, exc)
            except Exception as exc:
                emit(issue, exc)
