"""scripts/release.py, with git and gh replaced by a fake runner."""

import json

import pytest
import release

SHA = "0123456789abcdef0123456789abcdef01234567"
OK_RUN = [{"status": "completed", "conclusion": "success", "url": "https://ci/1"}]


class Fake:
    """Answers commands by their first words; records every call."""

    def __init__(self, **overrides):
        self.answers = {
            "git status": "",
            "git rev-parse --abbrev-ref": "main",
            "git fetch": "",
            "git rev-parse HEAD": SHA,
            "git rev-parse origin/main": SHA,
            "git tag": "v1.0.0\nv1.2.0\nv1.10.1\nlatest\nv2-beta",
            "gh repo": "plone/r2-deploy",
            "gh run": json.dumps(OK_RUN),
            "git log": "abc1234 Fix the thing",
            "gh release": "https://github.com/plone/r2-deploy/releases/tag/v1.10.2",
        }
        self.answers.update(overrides)
        self.calls = []

    def __call__(self, cmd):
        self.calls.append(list(cmd))
        line = " ".join(cmd)
        for prefix in sorted(self.answers, key=len, reverse=True):
            if line.startswith(prefix):
                return self.answers[prefix]
        raise AssertionError(f"unexpected command: {line}")


@pytest.mark.parametrize(
    "tags,expected",
    [
        (["v1.0.0", "v1.10.1", "v1.9.9"], (1, 10, 1)),
        (["latest", "v1", "v1.0", "1.0.0"], None),
        ([], None),
    ],
)
def test_latest(tags, expected):
    assert release.latest(tags) == expected


@pytest.mark.parametrize(
    "current,part,expected",
    [
        (None, "major", (1, 0, 0)),
        (None, "minor", (0, 1, 0)),
        ((1, 2, 3), "patch", (1, 2, 4)),
        ((1, 2, 3), "minor", (1, 3, 0)),
        ((1, 2, 3), "major", (2, 0, 0)),
    ],
)
def test_bump(current, part, expected):
    assert release.bump(current, part) == expected


def test_choose_an_explicit_version():
    assert release.choose(None, None, "v1.0.0") == (1, 0, 0)
    assert release.choose((1, 2, 3), None, "v1.3.0") == (1, 3, 0)


@pytest.mark.parametrize(
    "current,part,requested,message",
    [
        ((1, 2, 3), None, None, "either a bump"),
        ((1, 2, 3), "patch", "v1.2.4", "either a bump"),
        ((1, 2, 3), None, "1.2.4", "not a vX.Y.Z"),
        ((1, 2, 3), None, "v1.2.3", "does not follow v1.2.3: use one of v1.2.4, v1.3.0, v2.0.0"),
        ((1, 2, 3), None, "v1.2.5", "does not follow"),
        (None, None, "v2.0.0", "does not follow no release"),
    ],
)
def test_choose_refuses(current, part, requested, message):
    with pytest.raises(release.ReleaseError, match=message):
        release.choose(current, part, requested)


@pytest.mark.parametrize(
    "runs,message",
    [
        ([], "no test.yml run"),
        ([{"status": "in_progress", "conclusion": "", "url": "u"}], "still in_progress"),
        ([{"status": "completed", "conclusion": "failure", "url": "u"}], "ended with failure"),
    ],
)
def test_check_ci_refuses(runs, message):
    with pytest.raises(release.ReleaseError, match=message):
        release.check_ci(runs, SHA)


def test_dry_run_creates_nothing(capsys):
    fake = Fake()
    assert release.main(["--bump", "patch"], fake) == 0
    out = capsys.readouterr().out
    assert "plone/r2-deploy: v1.10.1 -> v1.10.2" in out
    assert f"commit: {SHA}" in out
    assert "abc1234 Fix the thing" in out
    assert "dry run" in out
    assert not any(call[:2] == ["gh", "release"] for call in fake.calls)
    # The CI check is for this commit, on push, and the log starts at the last tag.
    gh_run = next(call for call in fake.calls if call[:2] == ["gh", "run"])
    assert gh_run[gh_run.index("--commit") + 1] == SHA
    assert gh_run[gh_run.index("--event") + 1] == "push"
    assert ["git", "log", "--oneline", "--no-decorate", "v1.10.1..HEAD"] in fake.calls


def test_confirm_releases_the_checked_commit():
    fake = Fake()
    assert release.main(["--bump", "patch", "--confirm"], fake) == 0
    assert fake.calls[-1] == [
        "gh", "release", "create", "v1.10.2",
        "--repo", "plone/r2-deploy",
        "--target", SHA,
        "--title", "v1.10.2",
        "--generate-notes",
    ]  # fmt: skip


def test_first_release():
    fake = Fake(**{"git tag": ""})
    assert release.main(["--version", "v1.0.0", "--confirm"], fake) == 0
    assert ["git", "log", "--oneline", "--no-decorate", "HEAD"] in fake.calls
    assert fake.calls[-1][3] == "v1.0.0"


@pytest.mark.parametrize(
    "overrides,message",
    [
        ({"git status": " M action.yml"}, "working tree has changes"),
        ({"git rev-parse --abbrev-ref": "feature"}, "on 'feature': switch to main"),
        ({"git rev-parse origin/main": "f" * 40}, "pull or push"),
        ({"gh run": "[]"}, "no test.yml run"),
        (
            {"gh run": json.dumps([{"status": "completed", "conclusion": "failure", "url": "u"}])},
            "ended with failure",
        ),
    ],
)
def test_refusals_create_nothing(overrides, message, capsys):
    fake = Fake(**overrides)
    assert release.main(["--bump", "patch", "--confirm"], fake) == 1
    assert message in capsys.readouterr().err
    assert not any(call[:2] == ["gh", "release"] for call in fake.calls)


def test_a_failing_command_refuses(monkeypatch, capsys):
    def fail(cmd):
        raise release.ReleaseError("git fetch --tags origin main failed:\nno network")

    assert release.main(["--bump", "patch"], fail) == 1
    assert "no network" in capsys.readouterr().err
