"""Move the rclone pin in src/install_rclone.py to a new release.

Dependabot cannot follow a download URL, so this script does its job::

    python3 scripts/update_rclone.py [<version>]

Without a version, the latest release of rclone/rclone on GitHub is used. The
checksums are read from rclone's SHA256SUMS and must match the digests GitHub
records for the same release assets: two independent sources that must agree.
When ``$GITHUB_OUTPUT`` is set, ``version``, ``previous`` and ``changed``
(``true``/``false``) are written to it.
"""

import json
import os
import re
import sys
import urllib.request
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "src" / "install_rclone.py"
PLATFORMS = ("linux-amd64", "linux-arm64")
RELEASES = "https://api.github.com/repos/rclone/rclone/releases"
SUMS = "https://downloads.rclone.org/{version}/SHA256SUMS"
VERSION_RE = re.compile(r"^v\d+\.\d+\.\d+$")


def fetch(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "r2-deploy-updater"})
    token = os.environ.get("GITHUB_TOKEN")
    if token and url.startswith("https://api.github.com/"):
        request.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read()


def release(version: str | None) -> dict:
    """Return the GitHub release JSON for ``version``, or the latest."""
    url = f"{RELEASES}/tags/{version}" if version else f"{RELEASES}/latest"
    return json.loads(fetch(url))


def checksums(version: str, sums: str, assets: list[dict]) -> dict[str, str]:
    """Return ``{platform: sha256}`` for each platform zip.

    :param version: Release tag, for example ``v1.75.2``.
    :param sums: Text of rclone's SHA256SUMS for that release.
    :param assets: The release's ``assets`` from the GitHub API.
    :raises ValueError: If a zip is missing or the two sources disagree.
    """
    listed = {}
    for line in sums.splitlines():
        parts = line.split()
        if len(parts) == 2 and re.fullmatch(r"[0-9a-f]{64}", parts[0]):
            listed[parts[1].lstrip("*")] = parts[0]
    digests = {a["name"]: (a.get("digest") or "") for a in assets}
    result = {}
    for platform in PLATFORMS:
        name = f"rclone-{version}-{platform}.zip"
        if name not in listed:
            raise ValueError(f"{name} is not in SHA256SUMS")
        if digests.get(name) != f"sha256:{listed[name]}":
            raise ValueError(
                f"{name}: SHA256SUMS says {listed[name]}, GitHub says {digests.get(name)!r}"
            )
        result[platform] = listed[name]
    return result


def current(text: str) -> str:
    """Return the version pinned in install_rclone.py."""
    match = re.search(r'^VERSION = "(v[^"]+)"$', text, re.MULTILINE)
    if not match:
        raise ValueError("no VERSION line in install_rclone.py")
    return match.group(1)


def rewrite(text: str, version: str, sums: dict[str, str]) -> str:
    """Return install_rclone.py with the new pin.

    :param sums: ``{platform: sha256}``, as :func:`checksums` returns it.
    :raises ValueError: If a line to replace is missing or repeated.
    """
    lines = {"VERSION": (r'^VERSION = "[^"]*"$', f'VERSION = "{version}"')}
    for platform, sha256 in sums.items():
        pattern = rf'^    "{re.escape(platform)}": "[0-9a-f]*",$'
        lines[platform] = (pattern, f'    "{platform}": "{sha256}",')
    for name, (pattern, line) in lines.items():
        text, count = re.subn(pattern, lambda _, line=line: line, text, flags=re.MULTILINE)
        if count != 1:
            raise ValueError(f"expected one {name} line in install_rclone.py, found {count}")
    return text


def main(argv: list[str]) -> int:
    data = release(argv[0] if argv else None)
    version = data["tag_name"]
    if not VERSION_RE.match(version):
        raise ValueError(f"unexpected rclone tag {version!r}")
    text = SCRIPT.read_text(encoding="utf-8")
    previous = current(text)
    sums = checksums(version, fetch(SUMS.format(version=version)).decode(), data["assets"])
    new = rewrite(text, version, sums)
    changed = new != text
    if changed:
        SCRIPT.write_text(new, encoding="utf-8")
        print(f"rclone {previous} -> {version}")
    else:
        print(f"rclone {version} is already pinned")
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as fh:
            fh.write(f"version={version}\nprevious={previous}\nchanged={str(changed).lower()}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
