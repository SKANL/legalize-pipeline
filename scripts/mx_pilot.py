"""Run the real generic fetch/commit pipeline on a bounded Mexico sample."""
import argparse
import json
from pathlib import Path
import subprocess

from legalize.config import load_config
from legalize.fetcher.mx.client import PILOT_IDS
from legalize.pipeline import commit_one, generic_fetch_one
from legalize.transformer.slug import norm_to_filepath


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="config.yaml")
    args = parser.parse_args()
    config = load_config(args.config)
    cc = config.get_country("mx")
    repo = Path(cc.repo_path)
    if repo.exists() and any(repo.iterdir()):
        raise SystemExit("Use a fresh local pilot repo; do not rewrite existing history")
    reports = []
    for norm_id in PILOT_IDS:
        norm = generic_fetch_one(config, "mx", norm_id, force=True)
        if norm is None or not norm.blocks:
            raise SystemExit(f"FAIL: {norm_id}")
        commits = commit_one(config, "mx", norm_id)
        path = repo / norm_to_filepath(norm.metadata)
        if commits != 1 or not path.is_file() or path.stat().st_size == 0:
            raise SystemExit(f"FAIL: missing commit or Markdown for {norm_id}")
        meta = dict(norm.metadata.extra)
        report = dict(id=norm_id, source=norm.metadata.source, pages=len(norm.blocks),
                      pages_without_text=list(meta["pages_without_text"]),
                      pdf_sha256=meta["sha256"], markdown_bytes=path.stat().st_size,
                      text_state=norm.metadata.text_state.value, commits=commits)
        reports.append(report)
        print(f"PASS {norm_id} | {report['pages']} pages | {report['markdown_bytes']} Markdown bytes | {commits} commit", flush=True)
    count = int(subprocess.check_output(["git", "-C", str(repo), "rev-list", "--count", "HEAD"], text=True))
    if count != len(PILOT_IDS):
        raise SystemExit(f"FAIL: expected {len(PILOT_IDS)} commits, got {count}")
    (Path(cc.data_dir) / "pilot-report.json").write_text(json.dumps(reports, indent=2), encoding="utf-8")
    print(f"PIPELINE PILOT PASS: {len(reports)}/{len(PILOT_IDS)} documents, {count} commits, {sum(r['pages'] for r in reports)} PDF pages")
    print("Extraction only; historical versions, legal validity and fidelity are not certified.")


if __name__ == "__main__":
    main()
