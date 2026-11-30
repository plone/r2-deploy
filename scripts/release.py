"""Tag the next release of the action, after checking that it is safe to.

Tags cannot be moved or deleted in this organisation, so a wrong tag is
permanent. This script refuses unless:

* the working tree is clean and on ``main``;
* ``HEAD`` is exactly ``origin/main`` after a fetch;
* the Test workflow's latest push run for that commit succeeded;
* the version is the next one after the latest ``vX.Y.Z`` tag.

Without ``--confirm`` it only prints what it would do::

    python3 scripts/release.py --bump patch|minor|major [--confirm]
    python3 scripts/release.py --version v1.2.3 [--confirm]

With ``--confirm`` it creates a GitHub release, and with it the tag, on the
checked commit (its full SHA, not the branch name).
"""

import argparse
import json
import re
import subprocess
import sys
from collections.abc import Callable, Sequence

BRANCH = "main"
WORKFLOW = "test.yml"
TAG_RE = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")
BUMPS = ("major", "minor", "patch")

Version = tuple[int, int, int]
Runner = Callable[[Sequence[str]], str]


class ReleaseError(Exception):
    """The release cannot go ahead."""


def run(cmd: Sequence[str]) -> str:
    """Run a command and return its output, stripped.

    :raises ReleaseError: If the command fails.
    """
    result = subprocess.run(list(cmd), capture_output=True, text=True)
    if result.returncode:
        raise ReleaseError(f"{' '.join(cmd)} failed:\n{result.stderr.strip()}")
    return result.stdout.strip()


def parse(tag: str) -> Version | None:
    """Return ``(major, minor, patch)`` for a ``vX.Y.Z`` tag, else ``None``."""
    match = TAG_RE.match(tag)
    if not match:
        return None
    major, minor, patch = (int(part) for part in match.groups())
    return major, minor, patch


def fmt(version: Version) -> str:
    return "v{}.{}.{}".format(*version)


def latest(tags: Sequence[str]) -> Version | None:
    """Return the highest ``vX.Y.Z`` among ``tags``; other tags are ignored."""
    versions = [v for v in (parse(t) for t in tags) if v is not None]
    return max(versions) if versions else None


def bump(current: Version | None, part: str) -> Version:
    """Return the version after ``current`` (``v0.0.0`` when there is none)."""
    major, minor, patch = current or (0, 0, 0)
    if part == "major":
        return major + 1, 0, 0
    if part == "minor":
        return major, minor + 1, 0
    if part == "patch":
        return major, minor, patch + 1
    raise ReleaseError(f"unknown bump {part!r}: use one of {', '.join(BUMPS)}")


def choose(current: Version | None, part: str | None, requested: str | None) -> Version:
    """Return the version to release.

    :param current: The latest released version, if any.
    :param part: ``major``, ``minor`` or ``patch``.
    :param requested: An explicit ``vX.Y.Z``, which must be one of the three
        versions that directly follow ``current``.
    :raises ReleaseError: If neither or both are given, or ``requested`` skips
        or repeats a version.
    """
    if (part is None) == (requested is None):
        raise ReleaseError("give either a bump (major, minor, patch) or a version")
    if part is not None:
        return bump(current, part)
    assert requested is not None
    version = parse(requested)
    if version is None:
        raise ReleaseError(f"{requested!r} is not a vX.Y.Z version")
    allowed = {bump(current, p) for p in BUMPS}
    if version not in allowed:
        after = fmt(current) if current else "no release"
        choices = ", ".join(fmt(v) for v in sorted(allowed))
        raise ReleaseError(f"{requested} does not follow {after}: use one of {choices}")
    return version


def check_ci(runs: list[dict], sha: str) -> None:
    """Check that the latest Test run for ``sha`` succeeded.

    :param runs: ``gh run list --json status,conclusion,url`` output, newest first.
    :raises ReleaseError: If there is no run, or it is unfinished or failed.
    """
    if not runs:
        raise ReleaseError(f"no {WORKFLOW} run on push for {sha[:12]}: push it and wait for CI")
    run_ = runs[0]
    if run_.get("status") != "completed":
        raise ReleaseError(
            f"{WORKFLOW} is still {run_.get('status')} for {sha[:12]}: {run_.get('url')}"
        )
    if run_.get("conclusion") != "success":
        raise ReleaseError(
            f"{WORKFLOW} ended with {run_.get('conclusion')} for {sha[:12]}: {run_.get('url')}"
        )


def prepare(runner: Runner, part: str | None, requested: str | None) -> dict:
    """Run every check and return what the release would be.

    :returns: ``{"repo", "sha", "version", "previous", "log"}``.
    :raises ReleaseError: On the first check that fails.
    """
    if runner(["git", "status", "--porcelain"]):
        raise ReleaseError("the working tree has changes: commit or stash them first")
    branch = runner(["git", "rev-parse", "--abbrev-ref", "HEAD"])
    if branch != BRANCH:
        raise ReleaseError(f"on {branch!r}: switch to {BRANCH}")
    runner(["git", "fetch", "--tags", "origin", BRANCH])
    sha = runner(["git", "rev-parse", "HEAD"])
    remote = runner(["git", "rev-parse", f"origin/{BRANCH}"])
    if sha != remote:
        raise ReleaseError(f"HEAD is {sha[:12]} but origin/{BRANCH} is {remote[:12]}: pull or push")
    current = latest(runner(["git", "tag", "--list", "v*"]).splitlines())
    version = choose(current, part, requested)
    repo = runner(["gh", "repo", "view", "--json", "nameWithOwner", "--jq", ".nameWithOwner"])
    runs = json.loads(
        runner(
            [
                "gh",
                "run",
                "list",
                "--repo",
                repo,
                "--workflow",
                WORKFLOW,
                "--commit",
                sha,
                "--event",
                "push",
                "--limit",
                "1",
                "--json",
                "status,conclusion,url",
            ]
        )
        or "[]"
    )
    check_ci(runs, sha)
    since = [f"{fmt(current)}..HEAD"] if current else ["HEAD"]
    log = runner(["git", "log", "--oneline", "--no-decorate", *since])
    return {
        "repo": repo,
        "sha": sha,
        "version": fmt(version),
        "previous": fmt(current) if current else None,
        "log": log,
    }


def release_command(plan: dict) -> list[str]:
    """Return the ``gh release create`` command for a prepared release."""
    return [
        "gh", "release", "create", plan["version"],
        "--repo", plan["repo"],
        "--target", plan["sha"],
        "--title", plan["version"],
        "--generate-notes",
    ]  # fmt: skip


def main(argv: Sequence[str], runner: Runner = run) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--bump", choices=BUMPS)
    parser.add_argument("--version")
    parser.add_argument("--confirm", action="store_true", help="create the release")
    args = parser.parse_args(argv)
    try:
        plan = prepare(runner, args.bump, args.version)
    except ReleaseError as error:
        print(f"release refused: {error}", file=sys.stderr)
        return 1
    print(f"{plan['repo']}: {plan['previous'] or 'first release'} -> {plan['version']}")
    print(f"commit: {plan['sha']}")
    print(f"changes:\n{plan['log']}")
    command = release_command(plan)
    if not args.confirm:
        print(f"\ndry run; to release, run again with CONFIRM=yes:\n  {' '.join(command)}")
        return 0
    print(runner(command))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
