"""report.py: rclone's log as text, outputs and the job summary."""

import io
import json

import report

LOG = [
    '{"level":"notice","msg":"Config file not found","source":"config.go"}\n',
    '{"level":"error","msg":"Failed to copy: 403","object":"a.html","source":"x"}\n',
    "not json\n",
    '{"level":"notice","msg":"\\nTransferred: 1 B\\n","stats":{"bytes":1,"transfers":1}}\n',
    '{"level":"notice","msg":"\\nTransferred: 6 B\\n","stats":{"bytes":6,"transfers":2,'
    '"deletes":1,"checks":3,"errors":0}}\n',
]


def test_filter_log():
    out = io.StringIO()
    stats = report.filter_log(LOG, out)
    assert stats == {"bytes": 6, "transfers": 2, "deletes": 1, "checks": 3, "errors": 0}
    assert out.getvalue().splitlines() == [
        "Config file not found",
        "ERROR: a.html: Failed to copy: 403",
        "not json",
        "Transferred: 1 B",
        "Transferred: 6 B",
    ]


def test_filter_log_without_stats():
    assert report.filter_log(["plain\n"], io.StringIO()) is None


def test_read_normalize():
    text = "normalize: 120 files, 40 html aliases in 3 pass(es), 35 index aliases, 2 stubs\n"
    assert report.read_normalize(text) == {
        "files": 120,
        "html_aliases": 40,
        "passes": 3,
        "index_aliases": 35,
        "stubs": 2,
    }
    assert report.read_normalize("") == {}


def test_read_stats_adds_up():
    text = (
        json.dumps({"bytes": 5, "transfers": 1})
        + "\n\n"
        + json.dumps({"bytes": 7, "deletes": 2, "checks": 4, "errors": None})
    )
    assert report.read_stats(text) == {
        "bytes": 12,
        "transfers": 1,
        "deletes": 2,
        "checks": 4,
        "errors": 0,
    }


def test_human():
    assert report.human(0) == "0 B"
    assert report.human(1023) == "1023 B"
    assert report.human(1536) == "1.5 KiB"
    assert report.human(150 * 1024 * 1024) == "150.0 MiB"
    assert report.human(5 * 1024**4) == "5120.0 GiB"


def test_summary_writes_outputs_and_markdown(tmp_path, monkeypatch, capsys):
    normalize_log = tmp_path / "normalize.log"
    normalize_log.write_text(
        "normalize: 10 files, 4 html aliases in 2 pass(es), 3 index aliases, 1 stubs\n"
    )
    stats = tmp_path / "stats.jsonl"
    stats.write_text(json.dumps({"bytes": 2048, "transfers": 3, "deletes": 1, "checks": 7}) + "\n")
    output = tmp_path / "output"
    step_summary = tmp_path / "summary"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(step_summary))

    assert report.main([str(normalize_log), str(stats), "6-docs-plone-org", "true"]) == 0

    assert output.read_text().splitlines() == [
        "files=10",
        "html-aliases=4",
        "passes=2",
        "index-aliases=3",
        "stubs=1",
        "bytes=2048",
        "transfers=3",
        "deletes=1",
        "checks=7",
        "errors=0",
    ]
    markdown = step_summary.read_text()
    assert markdown.startswith("### R2 deploy to `6-docs-plone-org` (dry run)\n")
    assert "| Transferred | 2.0 KiB in 3 file(s) |" in markdown
    assert "| Extensionless aliases | 4 in 2 pass(es) |" in markdown
    assert "Errors" not in markdown
    assert capsys.readouterr().out == markdown


def test_summary_without_normalize_or_stats(tmp_path, monkeypatch):
    output = tmp_path / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    report.main([str(tmp_path / "none"), str(tmp_path / "none"), "b", "false"])
    assert "files=0\n" in output.read_text()
    assert "bytes=0\n" in output.read_text()


def test_usage(capsys):
    assert report.main(["bogus"]) == 2
    assert "report.py <normalize.log>" in capsys.readouterr().err
