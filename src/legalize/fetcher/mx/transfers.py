"""Explicit, checksum-verified transfer of authorized institutional exports.

Never guess credentials, connect to unconfigured servers, or disable certificate
or SSH host-key verification. The manifest contains only official provenance.
"""

from __future__ import annotations

import argparse
import ftplib
import hashlib
import json
import os
import ssl
from io import BytesIO
from pathlib import Path
from urllib.parse import urlsplit

from legalize.fetcher.mx import collection, imports, snapshots


def download(item):
    transport = item["transport"]
    address = urlsplit(item["transfer_url"])
    if address.username or address.password or not address.hostname:
        raise ValueError("Credentials must not be stored in a transfer URL")
    if transport == "https" and address.scheme == "https":
        return snapshots.request(item["transfer_url"]).content
    username = os.environ[item["username_env"]]
    password = os.environ[item["password_env"]] if item.get("password_env") else None
    if transport == "ftps" and address.scheme == "ftps":
        with ftplib.FTP_TLS(context=ssl.create_default_context(), timeout=60) as client:
            client.connect(address.hostname, address.port or 21)
            client.login(username, password or "")
            client.prot_p()
            stream = BytesIO()
            client.retrbinary("RETR " + address.path, stream.write)
            return stream.getvalue()
    if transport == "sftp" and address.scheme == "sftp":
        import paramiko

        with paramiko.SSHClient() as client:
            client.load_system_host_keys()
            if item.get("known_hosts"):
                client.load_host_keys(item["known_hosts"])
            client.set_missing_host_key_policy(paramiko.RejectPolicy())
            client.connect(
                address.hostname,
                port=address.port or 22,
                username=username,
                password=password,
                timeout=60,
            )
            with client.open_sftp() as sftp, sftp.open(address.path, "rb") as stream:
                return stream.read()
    raise ValueError("Unsupported or insecure transfer protocol")


def ingest(manifest, out, staging):
    staging.mkdir(parents=True, exist_ok=True)
    rows = []
    for index, item in enumerate(json.loads(manifest.read_text())):
        if item["source"] not in collection.SOURCE_IDS:
            raise ValueError("Unknown institutional source")
        data = download(item)
        if hashlib.sha256(data).hexdigest() != item["sha256"]:
            raise ValueError("Institutional export checksum mismatch")
        name = f"export-{index:06d}"
        (staging / name).write_bytes(data)
        rows.append(
            {
                key: item[key]
                for key in ("source", "url", "title", "kind", "sha256", "content_xpath")
                if key in item
            }
            | {"file": name}
        )
    local_manifest = staging / "manifest.json"
    snapshots.write_json(local_manifest, rows)
    return imports.ingest(local_manifest, out, collection.SOURCE_IDS)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--manifest", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--staging", type=Path, required=True)
    a = p.parse_args()
    print(json.dumps(ingest(a.manifest, a.out, a.staging), ensure_ascii=False))


if __name__ == "__main__":
    main()
