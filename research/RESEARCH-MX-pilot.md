# Mexico exploratory pilot (not production onboarding)

Scope: selected official PDFs for federal Mexico, Yucatan and Merida. Federal
catalogue https://www.diputados.gob.mx/LeyesBiblio/index.htm has PDF and DOC
links and a reform index per statute. Yucatan's official codes catalogue
https://www.congresoyucatan.gob.mx/legislacion/codigos provides decree number,
title, publication and last reform dates plus PDF/DOC links. Merida's
citizen regulations portal returned HTTP 403 in this environment; its official
municipal website supplies an as-enacted construction regulation PDF (Gazette
932, 2018-01-05). The pilot uses the standalone publication, not a purported
consolidated municipal version. No authentication was needed for the PDFs.

Federal and state catalogues provide latest consolidated PDFs, not verified
point-in-time versions; the federal reform index lists amendments, not
necessarily consolidated snapshots. Dated historical versions have not been
reconstructed or validated. Current snapshots are labelled `current`; original
municipal publication is `as_enacted`. A historical reconstruction, source
census and legal status validation remain prerequisites to production.

PDF text is extracted page-by-page. Original PDFs are preserved; page markers
and SHA-256 allow text to be checked. PDF typography, tables, scan-only pages,
article boundaries and appendix layout are not guaranteed. The pilot does not
claim format coverage or the five-law fidelity gate. DOC/DOCX and OCR support,
full catalogue discovery, and historical/day-by-day updates are deliberately
out of scope. No automated production jobs or public corpus are enabled.

## Repeat the local pilot

Install the repository dependencies, then from its root, with no existing
`../countries/mx-pilot` output repo:

```bash
PYTHONPATH=src python scripts/mx_pilot.py
```

The runner downloads the live PDFs, saves their unmodified bytes, invokes the
existing generic fetch and commit functions, checks the generated Markdown and
counts Git commits. `../countries/data-mx-pilot/pilot-report.json` contains page
counts, checksums and extraction metrics. The four local sample commits are
not a validated publication history; the upstream generic bootstrap subject's
"original version" phrasing must not be interpreted as proof of historical text.
The `mx-pilot` branch is experimental, not a publication-ready country registry.
