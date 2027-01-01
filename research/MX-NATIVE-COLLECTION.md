# Mexico native source collection

The installed package exposes `legalize mx-collect` for all 38 source IDs.
This is a snapshot acquisition path: it deliberately does not write fictional
legislative amendment commits or mark a current PDF as a verified historical
version. `legalize fetch -c mx --all` now reads dated federal and state current
catalogue entries through the native Mexico client, keeping the original pilot
identifiers. Its metadata and discovery audit are cached in the data directory.
Historical/daily amendment discovery is still not implemented.

## Reproduce

```sh
legalize mx-collect --out corpus/native/probe --end 2026-12-31 --limit 2 --pages 3
legalize mx-collect --out corpus/native/bulk --end 2026-12-31 --days 365 --limit 0 --pages 0
```

The second command attempts all discovered document links in the requested
calendar window. It does not claim historical completeness. Each source has a
catalogue, per-document evidence, and a summary with download and extraction
counts; API challenges, unsupported interfaces, scanned pages and other errors
remain visible. Spanish OCR is optional when Tesseract and its Spanish language
data are installed. Original PDFs are retained when the text layer is incomplete.
Snapshot extraction is not independent validation of legal currency, OCR accuracy,
page ordering, or article hierarchy.

The added publication channels include source-specific listing links, bounded
catalogue traversal and explicitly identified official seed documents, not an
exhaustive crawler of every institutional website. Interactive search interfaces
without a functioning public document catalogue must still be implemented and
validated. Gazette issues, agendas, agreements, judgment summaries and full
judgments remain distinct publication units. Never sum source totals as unique
laws. The prior standalone scripts remain for reproducibility of already-running
workflows; the new packaged command does not depend on them.

The GitHub Actions matrix runs collection independently by group so that a
source failure cannot erase other documents. Green code CI validates software,
not 100% legal corpus coverage.
