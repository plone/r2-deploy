"""Download the pinned rclone release, check its sha256 and install it.

Standard library only, as the runner's ``python3`` is used as is::

    python3 install_rclone.py <dir>

installs ``<dir>/rclone``. Linux only, x64 and arm64, as ``RUNNER_OS`` and
``RUNNER_ARCH`` report them; outside a runner, the platform module decides.
The checksums come from rclone's SHA256SUMS for the release, and
``scripts/update_rclone.py`` moves the pin.
"""

import hashlib
import os
import platform
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile

VERSION = "v1.76.0"
SHA256 = {
    "linux-amd64": "b00f00b3266c3764413afe599d3ec316f6f43b3e0ea8a0bc1d186d2133e46df7",
    "linux-arm64": "ee169016675e23a69d77240565133ff7dbc9b33d16fa8f7053d4af39f1eaeb78",
}
URL = "https://downloads.rclone.org/{version}/rclone-{version}-{platform}.zip"
ARCHES = {
    "X64": "amd64",
    "x86_64": "amd64",
    "amd64": "amd64",
    "ARM64": "arm64",
    "aarch64": "arm64",
    "arm64": "arm64",
}


class InstallError(Exception):
    """The download cannot be installed."""


def target(system: str, machine: str) -> str:
    """Return rclone's platform name, for example ``linux-amd64``.

    :param system: ``RUNNER_OS`` (``Linux``) or :func:`platform.system`.
    :param machine: ``RUNNER_ARCH`` (``X64``) or :func:`platform.machine`.
    :raises InstallError: On anything but Linux x64 or arm64.
    """
    if system != "Linux":
        raise InstallError(f"r2-deploy runs on Linux runners only (this one is {system})")
    arch = ARCHES.get(machine)
    if arch is None:
        raise InstallError(f"r2-deploy has no rclone checksum for {machine} runners")
    return f"linux-{arch}"


def download(url: str, dest: str, attempts: int = 3) -> None:
    """Save ``url`` to ``dest``, retrying a failed download."""
    for attempt in range(1, attempts + 1):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": "r2-deploy"})
            with urllib.request.urlopen(request, timeout=60) as response:
                with open(dest, "wb") as fh:
                    while chunk := response.read(1 << 20):
                        fh.write(chunk)
            return
        except OSError:
            if attempt == attempts:
                raise
            time.sleep(2 * attempt)


def verify(path: str, expected: str) -> None:
    """Check the sha256 of ``path``.

    :raises InstallError: If it differs from ``expected``.
    """
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    if digest.hexdigest() != expected:
        raise InstallError(
            f"{os.path.basename(path)}: sha256 is {digest.hexdigest()}, expected {expected}"
        )


def extract(archive: str, dest: str) -> str:
    """Write the ``rclone`` binary of ``archive`` to ``dest``/rclone.

    :returns: The path of the binary.
    :raises InstallError: If the archive has no rclone binary.
    """
    with zipfile.ZipFile(archive) as z:
        names = [n for n in z.namelist() if n.endswith("/rclone")]
        if not names:
            raise InstallError(f"{os.path.basename(archive)} has no rclone binary")
        os.makedirs(dest, exist_ok=True)
        binary = os.path.join(dest, "rclone")
        with open(binary, "wb") as fh:
            fh.write(z.read(names[0]))
    os.chmod(binary, 0o755)
    return binary


def install(dest: str, system: str, machine: str) -> str:
    """Download, check and install the pinned rclone.

    :returns: The path of the binary.
    """
    name = target(system, machine)
    url = URL.format(version=VERSION, platform=name)
    with tempfile.TemporaryDirectory() as work:
        archive = os.path.join(work, os.path.basename(url))
        download(url, archive)
        verify(archive, SHA256[name])
        print(f"{os.path.basename(archive)}: OK")
        return extract(archive, dest)


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        sys.stderr.write("usage: install_rclone.py <dir>\n")
        return 2
    system = os.environ.get("RUNNER_OS") or platform.system()
    machine = os.environ.get("RUNNER_ARCH") or platform.machine()
    try:
        binary = install(argv[0], system, machine)
    except InstallError as error:
        print(f"::error::{error}", file=sys.stderr)
        return 1
    version = subprocess.run([binary, "version"], capture_output=True, text=True, check=True)
    print(version.stdout.splitlines()[0])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
