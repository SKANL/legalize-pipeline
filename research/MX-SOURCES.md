# Mexico multi-source collection

Run `python scripts/mx_sources.py --out corpus/multi-source/probe --end 2026-12-31 --limit 3`.
The workflow runs a bounded probe and a follow-up crawl of newly requested sources.
`--limit 0` means all discovered URLs, not all documents ever published.
Gazette issues are counted as issues, DOF notes as notes, fiscal and legislative PDFs as files.
The original legislative catalogue remains in the mx-corpus branch; avoid double-counting its documents.
Every source has a separate catalogue, per-document source URL and hash, and summary. The Markdown is an unverified snapshot, not a Legalize legislative-history commit. PDF text layer extraction does not provide OCR or guarantee ordering and fidelity. The SCJN portals and the municipal registry may return access challenges; no circumvention is attempted. The SCJN export and judicial result interfaces require further validation before they are production connectors. Unsupported office files are reported rather than claimed as extracted.
