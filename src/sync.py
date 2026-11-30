"""Sync a built site to its R2 bucket, then upload the alias objects.

Standard library only, as the runner's ``python3`` is used as is::

    python3 sync.py

The infrastructure that manages the R2 buckets runs the same sequence for its
own uploads: a change to it goes there too. Configured through the
environment (action.yml sets it):

``RCLONE``
    rclone binary.
``R2_PATH``
    Built site, for example ``_build/html``.
``R2_BUCKET``
    Bucket name.
``R2_ACCOUNT_ID``
    Cloudflare account id, for the S3 endpoint.
``R2_ACCESS_KEY_ID``, ``R2_SECRET_ACCESS_KEY``
    R2 key that can read and write the bucket.
``R2_WORK``
    Work directory. ``norm/`` (normalize.py's output, when it ran) and
    ``exclude-from.txt`` (when there are excludes) are read from it;
    ``stats.jsonl`` is written to it.
``R2_DRY_RUN``
    ``true`` for ``rclone --dry-run``.
``R2_KEY_ATTEMPTS``, ``R2_KEY_DELAY``
    Bucket listings before giving up (default 12) and seconds between them
    (default 5).

The key reaches rclone through its environment only, never its arguments.
When ``RCLONE_CONFIG_R2_TYPE`` is already set, the ``r2`` remote is left as
the caller configured it (the tests point it at a local S3 server).
"""

import json
import os
import subprocess
import sys
import time
from collections.abc import Callable, Mapping
from pathlib import Path

from report import filter_log

REMOTE = "r2"
HTML = "Content-Type: text/html; charset=utf-8"
COMMON = [
    "--s3-no-check-bucket",
    "--checksum",
    "--transfers",
    "16",
    "--use-json-log",
    "--stats",
    "1m",
    "--stats-log-level",
    "NOTICE",
]


class SyncError(Exception):
    """The sync cannot go on."""


def rclone_env(environ: Mapping[str, str]) -> dict[str, str]:
    """Return the environment rclone runs with.

    :param environ: The process environment.
    :raises SyncError: If the remote is not preset and a setting is missing.
    """
    env = dict(environ)
    # Nothing is read from or written to an rclone.conf on the runner.
    env["RCLONE_CONFIG"] = os.devnull
    if env.get("RCLONE_CONFIG_R2_TYPE"):
        return env
    missing = [
        name
        for name in ("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY")
        if not env.get(name)
    ]
    if missing:
        raise SyncError(f"missing {', '.join(missing)}")
    env.update(
        {
            "RCLONE_CONFIG_R2_TYPE": "s3",
            "RCLONE_CONFIG_R2_PROVIDER": "Cloudflare",
            "RCLONE_CONFIG_R2_ENDPOINT": (
                f"https://{env['R2_ACCOUNT_ID']}.r2.cloudflarestorage.com"
            ),
            "RCLONE_CONFIG_R2_ACCESS_KEY_ID": env["R2_ACCESS_KEY_ID"],
            "RCLONE_CONFIG_R2_SECRET_ACCESS_KEY": env["R2_SECRET_ACCESS_KEY"],
        }
    )
    return env


def common_flags(work: Path, dry_run: bool) -> list[str]:
    """Return the flags every sync and copy runs with."""
    flags = list(COMMON)
    excludes = work / "exclude-from.txt"
    if excludes.is_file() and excludes.stat().st_size:
        flags += ["--exclude-from", str(excludes)]
    if dry_run:
        flags.append("--dry-run")
    return flags


def plan(site: str, dest: str, norm: Path) -> list[tuple[str, list[str]]]:
    """Return the rclone commands of a deploy, in order.

    Without aliases, a plain sync. With them, the sync leaves the aliases
    alone (``--filter-from``), so that a page never loses them, and deletes
    the ones that are no longer built, as they are not in excludes.txt any
    more. Then the aliases are uploaded: the ``x/index.html`` ones as they
    are, the extensionless ones pass by pass as ``text/html``.

    :param site: The built site.
    :param dest: The rclone destination, ``r2:<bucket>``.
    :param norm: normalize.py's output directory (it may not exist).
    :returns: ``(label, arguments)`` pairs.
    """
    source = site.rstrip("/") + "/"
    if not norm.is_dir():
        return [("sync", ["sync", source, dest])]
    commands = [
        ("sync", ["sync", source, dest, "--filter-from", str(norm / "excludes.txt")]),
    ]
    if (norm / "index").is_dir():
        commands.append(("aliases: index", ["copy", str(norm / "index"), dest]))
    passes = sorted(
        (d for d in norm.glob("html-*") if d.is_dir() and d.name[5:].isdigit()),
        key=lambda d: int(d.name[5:]),
    )
    for d in passes:
        commands.append((f"aliases: {d.name}", ["copy", str(d), dest, "--header-upload", HTML]))
    return commands


def wait_for_key(
    list_bucket: Callable[[], tuple[bool, str]],
    attempts: int,
    delay: float,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """List the bucket until the key is accepted.

    A new key can be refused (401) for a few seconds after it is created.

    :param list_bucket: Returns ``(ok, error output)`` for one listing.
    :returns: The number of attempts it took.
    :raises SyncError: If the last attempt fails too.
    """
    for attempt in range(1, attempts + 1):
        ok, error = list_bucket()
        if ok:
            return attempt
        if attempt == attempts:
            raise SyncError(f"the key cannot list the bucket after {attempt} attempt(s)\n{error}")
        sleep(delay)
    raise SyncError("no attempts")


def run_rclone(rclone: str, args: list[str], env: Mapping[str, str], stats_file: Path) -> None:
    """Run rclone, show its log as text and append its totals to ``stats_file``.

    :raises SyncError: If rclone fails.
    """
    with subprocess.Popen(
        [rclone, *args],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
    ) as proc:
        assert proc.stdout is not None
        stats = filter_log(proc.stdout, sys.stdout)
    if stats is not None:
        with stats_file.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(stats) + "\n")
    if proc.returncode:
        raise SyncError(f"rclone {args[0]} exited with {proc.returncode}")


def main(environ: Mapping[str, str]) -> int:
    try:
        rclone = environ["RCLONE"]
        site = environ["R2_PATH"]
        bucket = environ["R2_BUCKET"]
        work = Path(environ["R2_WORK"])
    except KeyError as error:
        print(f"::error::{error.args[0]} is not set", file=sys.stderr)
        return 2
    dest = f"{REMOTE}:{bucket}"
    stats_file = work / "stats.jsonl"
    stats_file.write_text("", encoding="utf-8")
    try:
        env = rclone_env(environ)

        def list_bucket() -> tuple[bool, str]:
            result = subprocess.run(
                [rclone, "lsf", "--max-depth", "1", dest],
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True,
            )
            return result.returncode == 0, result.stderr.strip()

        attempts = wait_for_key(
            list_bucket,
            int(environ.get("R2_KEY_ATTEMPTS", "12")),
            float(environ.get("R2_KEY_DELAY", "5")),
        )
        print(f"key check: {attempts} attempt(s)", flush=True)
        flags = common_flags(work, environ.get("R2_DRY_RUN") == "true")
        for label, args in plan(site, dest, work / "norm"):
            if label != "sync":
                print(label, flush=True)
            run_rclone(rclone, args + flags, env, stats_file)
    except SyncError as error:
        print(f"::error::bucket {bucket}: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(os.environ))
