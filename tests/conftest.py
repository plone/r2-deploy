import json
import os
import re
import shutil
import socket
import subprocess
import sys
from pathlib import Path

import pytest

SRC = Path(__file__).parent.parent / "src"
ACCESS_KEY = "testing"
SECRET_KEY = "testing-secret"


def build(root: Path, files: dict[str, str]) -> Path:
    """Write ``{relative path: content}`` under ``root``."""
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    return root


def tree(root: Path) -> dict[str, str]:
    """Return ``{relative path: content}`` for the files under ``root``."""
    return {
        p.relative_to(root).as_posix(): p.read_text(encoding="utf-8")
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


@pytest.fixture
def site(tmp_path):
    """A small Sphinx-like build with the shapes that 5.docs had."""
    return build(
        tmp_path / "html",
        {
            "index.html": "home",
            "about.html": "about",
            "develop/index.html": "develop",
            "develop/addons.html": "addons",
            "develop/addons/index.html": "addons index",
            "adapt/theming.html": "theming",
            "_static/basic.css": "css",
            "external/plone.api/index.html": "api",
        },
    )


@pytest.fixture
def rclone():
    path = shutil.which("rclone")
    if path is None:
        pytest.skip("rclone is not on PATH")
    return path


class Bucket:
    """A bucket on the moto S3 server."""

    def __init__(self, client, name: str):
        self.client = client
        self.name = name

    def tree(self) -> dict[str, str]:
        """Return ``{key: content}`` for every object."""
        pages = self.client.get_paginator("list_objects_v2").paginate(Bucket=self.name)
        return {
            obj["Key"]: self.get(obj["Key"]) for page in pages for obj in page.get("Contents", [])
        }

    def get(self, key: str) -> str:
        body = self.client.get_object(Bucket=self.name, Key=key)["Body"]
        return body.read().decode("utf-8")

    def content_type(self, key: str) -> str:
        return self.client.head_object(Bucket=self.name, Key=key)["ContentType"]

    def put(self, key: str, content: str) -> None:
        self.client.put_object(Bucket=self.name, Key=key, Body=content.encode("utf-8"))


@pytest.fixture(scope="session")
def s3():
    """An S3 API server (moto) on a free local port.

    Unlike a local directory, it holds keys such as ``x`` and ``x/index.html``
    side by side, as R2 does.
    """
    server_module = pytest.importorskip("moto.server")
    boto3 = pytest.importorskip("boto3")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    server = server_module.ThreadedMotoServer(ip_address="127.0.0.1", port=port, verbose=False)
    server.start()
    endpoint = f"http://127.0.0.1:{port}"
    client = boto3.client(
        "s3",
        endpoint_url=endpoint,
        region_name="us-east-1",
        aws_access_key_id=ACCESS_KEY,
        aws_secret_access_key=SECRET_KEY,
    )
    yield endpoint, client
    server.stop()


@pytest.fixture
def bucket(s3, request):
    _, client = s3
    name = "test-" + re.sub(r"[^a-z0-9]+", "-", request.node.name.lower())[:50].strip("-")
    client.create_bucket(Bucket=name)
    return Bucket(client, name)


@pytest.fixture
def sync(tmp_path, rclone, s3, bucket):
    """Run normalize.py (optionally) and sync.py against the moto bucket.

    :returns: A function ``(site, normalize=True, stubs=None, excludes="",
        dry_run=False, bucket_name=None) -> (CompletedProcess, work dir)``.
    """
    endpoint, _ = s3

    def run(site, normalize=True, stubs=None, excludes="", dry_run=False, bucket_name=None):
        work = tmp_path / "work"
        if work.exists():
            shutil.rmtree(work)
        work.mkdir()
        (work / "exclude-from.txt").write_text(excludes, encoding="utf-8")
        if normalize:
            (work / "stubs.json").write_text(json.dumps(stubs or {}), encoding="utf-8")
            subprocess.run(
                [
                    sys.executable,
                    str(SRC / "normalize.py"),
                    str(site),
                    str(work / "norm"),
                    str(work / "stubs.json"),
                ],
                check=True,
                capture_output=True,
            )
        env = {
            "PATH": os.environ["PATH"],
            "RCLONE": rclone,
            # The test hook of sync.py: a preset remote is used as is.
            "RCLONE_CONFIG_R2_TYPE": "s3",
            "RCLONE_CONFIG_R2_PROVIDER": "Other",
            "RCLONE_CONFIG_R2_ENDPOINT": endpoint,
            "RCLONE_CONFIG_R2_REGION": "us-east-1",
            "RCLONE_CONFIG_R2_ACCESS_KEY_ID": ACCESS_KEY,
            "RCLONE_CONFIG_R2_SECRET_ACCESS_KEY": SECRET_KEY,
            "R2_PATH": str(site),
            "R2_BUCKET": bucket_name or bucket.name,
            "R2_WORK": str(work),
            "R2_DRY_RUN": "true" if dry_run else "false",
            "R2_KEY_ATTEMPTS": "2",
            "R2_KEY_DELAY": "0",
        }
        result = subprocess.run(
            [sys.executable, str(SRC / "sync.py")], env=env, capture_output=True, text=True
        )
        return result, work

    return run
