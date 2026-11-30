"""install_rclone.py, without the network."""

import hashlib
import os
import stat
import zipfile

import pytest

import install_rclone


@pytest.mark.parametrize(
    "system,machine,expected",
    [
        ("Linux", "X64", "linux-amd64"),
        ("Linux", "x86_64", "linux-amd64"),
        ("Linux", "ARM64", "linux-arm64"),
        ("Linux", "aarch64", "linux-arm64"),
    ],
)
def test_target(system, machine, expected):
    assert install_rclone.target(system, machine) == expected


@pytest.mark.parametrize(
    "system,machine,message",
    [
        ("macOS", "ARM64", "Linux runners only"),
        ("Windows", "X64", "Linux runners only"),
        ("Linux", "ARM", "no rclone checksum for ARM"),
    ],
)
def test_target_refuses(system, machine, message):
    with pytest.raises(install_rclone.InstallError, match=message):
        install_rclone.target(system, machine)


def test_every_platform_has_a_checksum():
    for machine in install_rclone.ARCHES:
        assert install_rclone.target("Linux", machine) in install_rclone.SHA256
    for sha256 in install_rclone.SHA256.values():
        assert len(sha256) == 64 and int(sha256, 16) >= 0


def make_zip(path, names):
    with zipfile.ZipFile(path, "w") as z:
        for name in names:
            z.writestr(name, b"#!/bin/sh\necho rclone\n")
    return str(path)


def test_verify(tmp_path):
    path = tmp_path / "file"
    path.write_bytes(b"content")
    install_rclone.verify(str(path), hashlib.sha256(b"content").hexdigest())
    with pytest.raises(install_rclone.InstallError, match="sha256 is"):
        install_rclone.verify(str(path), "0" * 64)


def test_extract(tmp_path):
    archive = make_zip(
        tmp_path / "r.zip", ["rclone-v1-linux-amd64/README.txt", "rclone-v1-linux-amd64/rclone"]
    )
    binary = install_rclone.extract(archive, str(tmp_path / "bin"))
    assert binary == str(tmp_path / "bin" / "rclone")
    assert os.stat(binary).st_mode & stat.S_IXUSR


def test_extract_needs_the_binary(tmp_path):
    archive = make_zip(tmp_path / "r.zip", ["rclone-v1-linux-amd64/README.txt"])
    with pytest.raises(install_rclone.InstallError, match="no rclone binary"):
        install_rclone.extract(archive, str(tmp_path / "bin"))


def test_install_refuses_a_bad_download(tmp_path, monkeypatch):
    def fake_download(url, dest):
        assert url.endswith(
            f"/{install_rclone.VERSION}/rclone-{install_rclone.VERSION}-linux-arm64.zip"
        )
        make_zip(dest, ["x/rclone"])

    monkeypatch.setattr(install_rclone, "download", fake_download)
    with pytest.raises(install_rclone.InstallError, match="expected"):
        install_rclone.install(str(tmp_path / "bin"), "Linux", "ARM64")
    assert not (tmp_path / "bin").exists()


def test_main_reports_errors(monkeypatch, capsys):
    monkeypatch.setenv("RUNNER_OS", "Windows")
    monkeypatch.setenv("RUNNER_ARCH", "X64")
    assert install_rclone.main(["bin"]) == 1
    assert (
        capsys.readouterr().err
        == "::error::r2-deploy runs on Linux runners only (this one is Windows)\n"
    )
    assert install_rclone.main([]) == 2
