"""scripts/update_rclone.py, without the network."""

import pytest
import update_rclone

A = "a" * 64
B = "b" * 64
SUMS = f"""-----BEGIN PGP SIGNED MESSAGE-----
Hash: SHA1

{A}  rclone-v1.80.0-linux-amd64.zip
{B}  rclone-v1.80.0-linux-arm64.zip
{"c" * 64}  rclone-v1.80.0-osx-arm64.zip
"""
ASSETS = [
    {"name": "rclone-v1.80.0-linux-amd64.zip", "digest": f"sha256:{A}"},
    {"name": "rclone-v1.80.0-linux-arm64.zip", "digest": f"sha256:{B}"},
]


def test_checksums():
    assert update_rclone.checksums("v1.80.0", SUMS, ASSETS) == {
        "linux-amd64": A,
        "linux-arm64": B,
    }


def test_checksums_must_agree():
    assets = [dict(ASSETS[0]), {**ASSETS[1], "digest": "sha256:" + "d" * 64}]
    with pytest.raises(ValueError, match="GitHub says"):
        update_rclone.checksums("v1.80.0", SUMS, assets)


def test_checksums_need_every_platform():
    with pytest.raises(ValueError, match="linux-arm64.zip is not in SHA256SUMS"):
        update_rclone.checksums("v1.80.0", SUMS.replace("linux-arm64", "linux-arm"), ASSETS)


def test_rewrite_the_real_script(tmp_path, monkeypatch):
    text = update_rclone.SCRIPT.read_text()
    new = update_rclone.rewrite(text, "v1.80.0", {"linux-amd64": A, "linux-arm64": B})
    assert update_rclone.current(new) == "v1.80.0"
    # Nothing else moves.
    assert len(new.splitlines()) == len(text.splitlines())
    assert sum(a != b for a, b in zip(text.splitlines(), new.splitlines(), strict=True)) == 3
    # The rewritten module still loads, with the new pin.
    module = tmp_path / "pinned.py"
    module.write_text(new)
    monkeypatch.syspath_prepend(str(tmp_path))
    import pinned

    assert pinned.VERSION == "v1.80.0"
    assert pinned.SHA256 == {"linux-amd64": A, "linux-arm64": B}


def test_rewrite_refuses_a_missing_line():
    text = 'VERSION = "v1"\nSHA256 = {\n    "linux-amd64": "x",\n}\n'
    with pytest.raises(ValueError, match="linux-arm64"):
        update_rclone.rewrite(text, "v2", {"linux-arm64": B})
