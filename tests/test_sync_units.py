"""sync.py's pieces, without rclone."""

import os

import pytest
from conftest import build

import sync

KEY = {"R2_ACCOUNT_ID": "a" * 32, "R2_ACCESS_KEY_ID": "id", "R2_SECRET_ACCESS_KEY": "secret"}


def test_rclone_env_configures_r2():
    env = sync.rclone_env({"PATH": "/bin", **KEY})
    assert env["PATH"] == "/bin"
    assert env["RCLONE_CONFIG"] == os.devnull
    assert env["RCLONE_CONFIG_R2_TYPE"] == "s3"
    assert env["RCLONE_CONFIG_R2_PROVIDER"] == "Cloudflare"
    assert env["RCLONE_CONFIG_R2_ENDPOINT"] == f"https://{'a' * 32}.r2.cloudflarestorage.com"
    assert env["RCLONE_CONFIG_R2_ACCESS_KEY_ID"] == "id"
    assert env["RCLONE_CONFIG_R2_SECRET_ACCESS_KEY"] == "secret"


def test_rclone_env_keeps_a_preset_remote():
    env = sync.rclone_env({"RCLONE_CONFIG_R2_TYPE": "local"})
    assert env == {"RCLONE_CONFIG_R2_TYPE": "local", "RCLONE_CONFIG": os.devnull}


def test_rclone_env_needs_the_key():
    with pytest.raises(sync.SyncError, match="missing R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY"):
        sync.rclone_env({"R2_ACCOUNT_ID": "a" * 32})


def test_common_flags(tmp_path):
    assert sync.common_flags(tmp_path, dry_run=False) == sync.COMMON
    (tmp_path / "exclude-from.txt").write_text("")
    assert sync.common_flags(tmp_path, dry_run=False) == sync.COMMON
    (tmp_path / "exclude-from.txt").write_text("/keep/**\n")
    assert sync.common_flags(tmp_path, dry_run=True) == [
        *sync.COMMON,
        "--exclude-from",
        str(tmp_path / "exclude-from.txt"),
        "--dry-run",
    ]


def test_plan_without_aliases(tmp_path):
    assert sync.plan("site/", "r2:b", tmp_path / "norm") == [("sync", ["sync", "site/", "r2:b"])]


def test_plan_with_aliases(tmp_path):
    norm = build(
        tmp_path / "norm",
        {
            "excludes.txt": "",
            "index/a/index.html": "",
            "html-1/a": "",
            "html-2/b": "",
            "html-10/c": "",
        },
    )
    (norm / "html-x").mkdir()
    assert sync.plan("site", "r2:b", norm) == [
        ("sync", ["sync", "site/", "r2:b", "--filter-from", str(norm / "excludes.txt")]),
        ("aliases: index", ["copy", str(norm / "index"), "r2:b"]),
        ("aliases: html-1", ["copy", str(norm / "html-1"), "r2:b", "--header-upload", sync.HTML]),
        ("aliases: html-2", ["copy", str(norm / "html-2"), "r2:b", "--header-upload", sync.HTML]),
        # Numeric order: html-10 comes after html-2.
        ("aliases: html-10", ["copy", str(norm / "html-10"), "r2:b", "--header-upload", sync.HTML]),
    ]


def test_wait_for_key():
    results = iter([(False, "401"), (False, "401"), (True, "")])
    sleeps = []
    assert sync.wait_for_key(lambda: next(results), 5, 0.5, sleeps.append) == 3
    assert sleeps == [0.5, 0.5]


def test_wait_for_key_gives_up():
    sleeps = []
    with pytest.raises(sync.SyncError, match="after 3 attempt\\(s\\)\nAccess Denied"):
        sync.wait_for_key(lambda: (False, "Access Denied"), 3, 1, sleeps.append)
    assert sleeps == [1, 1]


def test_main_needs_its_settings(capsys):
    assert sync.main({"RCLONE": "rclone"}) == 2
    assert capsys.readouterr().err == "::error::R2_PATH is not set\n"
