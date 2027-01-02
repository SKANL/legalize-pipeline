# Mexican multi-channel collection

The 38 official source scopes are registered in `channels.ROOTS`. The native
connectors continue to be the primary method. Discovery can additionally read
advertised robots sitemaps, RSS/Atom feeds and source-specific navigation:

    python -m legalize.fetcher.mx.recovery --root corpus --out corpus/probe --source platiica --extra-channels --budget 600

CKAN and OAI-PMH require a verified source endpoint and optional per-source JSON
profile (`--channel-profile`). Browser search profiles may specify explicit
`steps` (fill/select/click), `next_selector`, and `max_result_pages`; they
must be validated against the public search UI before production use. No
authentication or access-challenge circumvention is supported.

Structured extraction supports CSV/TSV, XML, JSON, XLSX, XLS (LibreOffice), ZIP
with member-level failure evidence, and the existing PDF/Word/HTML paths.
Originals are retained and hashed. Supplemental table extraction and resumable
OCR word confidence evidence are provided by `python -m
legalize.fetcher.mx.quality`. This does not certify handwritten transcription.

Institutional transfer is explicit: `python -m legalize.fetcher.mx.transfers`
takes a manifest with source, official HTTPS provenance URL, transfer URL,
transport (HTTPS/FTPS/SFTP), kind, title and SHA-256. Credentials are referenced
by environment variable names; SFTP requires a trusted host key. No current
institutional credentials or verified transfer endpoints are assumed.

`python -m legalize.fetcher.mx.archives` accepts scoped official search index
URLs or exact public historical PDF capture requests. Archive captures are
counted separately, not as primary source coverage. These adapters need input
manifests; no external export or archived coverage is invented.

Coverage remains unverified until authoritative catalogue identity and
document fidelity are reconciled. A passing software test is not a coverage
certificate.
