"""Read public, rendered catalogue links without circumventing access controls."""

from __future__ import annotations

import re
from types import SimpleNamespace
from urllib.parse import urlsplit

from legalize.fetcher.mx import expanded, snapshots

PORTALS = {
    "scjn": ("https://bicentenario.scjn.gob.mx/repositorio-scjn",),
    "sjf": ("https://sjf2.scjn.gob.mx/",),
    "scjn_buscador": ("https://bj.scjn.gob.mx/",),
    **expanded.PAGES,
}


def rendered_links(source, response):
    if source in expanded.PAGES:
        yield from expanded.document_links(response, source)
    else:
        # Direct official PDF links only; an SPA route is not the text of a thesis.
        yield from snapshots.links(
            response,
            lambda url: (
                expanded.same_host(url, response.url)
                and urlsplit(url).path.lower().endswith(".pdf")
            ),
        )


def apply_search_steps(page, steps, root):
    """Operator-supplied public query selectors; no automatic authentication."""
    for step in steps:
        locator = page.locator(step["selector"])
        if locator.count() != 1:
            raise ValueError("Public search selector must match exactly one element")
        action = step["action"]
        if action == "fill":
            locator.fill(str(step["value"]))
        elif action == "select":
            locator.select_option(str(step["value"]))
        elif action == "click":
            locator.click(timeout=10000)
        else:
            raise ValueError("Unsupported public search action")
        page.wait_for_timeout(1000)
        if not expanded.same_host(root, page.url):
            raise ValueError("Unexpected search navigation")
        if re.search(r"captcha|verifica que eres humano|verify you are human", page.title(), re.I):
            raise ValueError("Access challenge; authorized export required")


def discover(source, emit, max_pages=20, profile=None):
    if source not in PORTALS:
        return
    from playwright.sync_api import sync_playwright

    with sync_playwright() as engine:
        browser = engine.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            pending = list(PORTALS[source])
            visited = set()
            while pending and len(visited) < max_pages:
                url = pending.pop(0)
                if url in visited:
                    continue
                visited.add(url)
                try:
                    response = page.goto(url, wait_until="domcontentloaded", timeout=30000)
                    if response is None or response.status >= 400:
                        raise ValueError(
                            f"Public page unavailable: {response.status if response else 'no response'}"
                        )
                    page.wait_for_timeout(1500)
                    if not expanded.same_host(url, page.url):
                        raise ValueError("Unexpected cross-host navigation")
                    rendered = SimpleNamespace(
                        content=page.content().encode(), url=page.url, encoding="utf-8"
                    )
                    if snapshots.is_access_challenge(rendered) or re.search(
                        r"captcha|verifica que eres humano|verify you are human", page.title(), re.I
                    ):
                        raise ValueError("Access challenge; authorized export required")
                    if profile and profile.get("steps") and url in PORTALS[source]:
                        apply_search_steps(page, profile["steps"], url)
                        rendered = SimpleNamespace(
                            content=page.content().encode(), url=page.url, encoding="utf-8"
                        )
                        if snapshots.is_access_challenge(rendered):
                            raise ValueError("Access challenge; authorized export required")
                    yield from rendered_links(source, rendered)
                    if profile and profile.get("next_selector"):
                        for _ in range(
                            min(max_pages, int(profile.get("max_result_pages", 10))) - 1
                        ):
                            next_page = page.locator(profile["next_selector"])
                            if next_page.count() != 1 or not next_page.is_enabled():
                                break
                            old = page.content()
                            apply_search_steps(
                                page,
                                [{"action": "click", "selector": profile["next_selector"]}],
                                url,
                            )
                            if page.content() == old:
                                break
                            rendered = SimpleNamespace(
                                content=page.content().encode(), url=page.url, encoding="utf-8"
                            )
                            if snapshots.is_access_challenge(rendered):
                                raise ValueError("Access challenge; authorized export required")
                            yield from rendered_links(source, rendered)
                    if source in expanded.PAGES:
                        pending.extend(
                            u for u in expanded.navigation(rendered, source) if u not in visited
                        )
                except Exception as exc:
                    emit(url, exc)
            if pending:
                emit("browser", "Rendered catalogue page budget reached")
        finally:
            browser.close()
