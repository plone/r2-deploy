"""Read rclone's JSON log and report what the deploy did.

Standard library only, as the runner's ``python3`` is used as is::

    python3 report.py <normalize.log> <stats.jsonl> <bucket> <dry-run>

sync.py shows rclone's log as text with :func:`filter_log`, and appends the
totals of each rclone command to ``<stats.jsonl>``. This script adds them up,
reads the counts from normalize.py's ``normalize:`` line, and writes them to
``$GITHUB_OUTPUT`` and a table to ``$GITHUB_STEP_SUMMARY`` (each skipped when
its variable is unset).
"""

import json
import os
import re
import sys

NORMALIZE = re.compile(
    r"normalize: (?P<files>\d+) files, (?P<html_aliases>\d+) html aliases in "
    r"(?P<passes>\d+) pass\(es\), (?P<index_aliases>\d+) index aliases, "
    r"(?P<stubs>\d+) stubs"
)
NORMALIZE_KEYS = ("files", "html_aliases", "passes", "index_aliases", "stubs")
STATS_KEYS = ("bytes", "transfers", "deletes", "checks", "errors")


def filter_log(lines, out):
    """Echo rclone's JSON log lines as text and return the last stats.

    :param lines: Lines of rclone output (``--use-json-log``).
    :param out: Text stream the messages are written to.
    :returns: The last ``stats`` object seen, or ``None``.
    """
    stats = None
    for line in lines:
        line = line.rstrip("\n")
        try:
            entry = json.loads(line)
        except ValueError:
            entry = None
        if not isinstance(entry, dict):
            # Not a log entry (rclone prints some errors before logging starts).
            out.write(line + "\n")
            continue
        if isinstance(entry.get("stats"), dict):
            stats = entry["stats"]
        level = entry.get("level", "")
        msg = str(entry.get("msg", "")).strip("\n")
        prefix = f"{level.upper()}: " if level in ("error", "critical", "warning") else ""
        obj = entry.get("object")
        where = f"{obj}: " if obj else ""
        out.write(f"{prefix}{where}{msg}\n")
    out.flush()
    return stats


def read_normalize(text):
    """Return the counts from normalize.py's ``normalize:`` line.

    :param text: Output of normalize.py, or an empty string when it did not run.
    :returns: ``{key: int}`` for :data:`NORMALIZE_KEYS`; empty without the line.
    """
    match = NORMALIZE.search(text)
    if not match:
        return {}
    return {key: int(value) for key, value in match.groupdict().items()}


def read_stats(text):
    """Add up the stats objects that sync.py wrote.

    :param text: One JSON object per line.
    :returns: ``{key: int}`` for :data:`STATS_KEYS`.
    """
    totals = dict.fromkeys(STATS_KEYS, 0)
    for line in text.splitlines():
        if not line.strip():
            continue
        stats = json.loads(line)
        for key in STATS_KEYS:
            totals[key] += int(stats.get(key) or 0)
    return totals


def human(size):
    """Format a byte count with binary units, as rclone does."""
    value = float(size)
    for unit in ("B", "KiB", "MiB"):
        if value < 1024:
            return f"{int(value)} B" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} GiB"


def outputs(counts, totals):
    """Return the action's outputs as ``name=value`` lines."""
    values = {key.replace("_", "-"): counts.get(key, 0) for key in NORMALIZE_KEYS}
    values.update(totals)
    return "".join(f"{name}={value}\n" for name, value in values.items())


def markdown(bucket, dry_run, counts, totals):
    """Return the job summary as a Markdown table."""
    title = f"R2 deploy to `{bucket}`" + (" (dry run)" if dry_run else "")
    rows = [
        ("Transferred", f"{human(totals['bytes'])} in {totals['transfers']} file(s)"),
        ("Deleted", f"{totals['deletes']} file(s)"),
        ("Unchanged", f"{totals['checks']} file(s)"),
    ]
    if counts:
        rows += [
            ("Files in the build", f"{counts['files']}"),
            (
                "Extensionless aliases",
                f"{counts['html_aliases']} in {counts['passes']} pass(es)",
            ),
            ("`index.html` aliases", f"{counts['index_aliases']}"),
            ("Redirect stubs", f"{counts['stubs']}"),
        ]
    if totals["errors"]:
        rows.append(("Errors", f"{totals['errors']}"))
    table = "".join(f"| {name} | {value} |\n" for name, value in rows)
    return f"### {title}\n\n| | |\n|---|---|\n{table}"


def append(variable, text):
    """Append ``text`` to the file a GitHub Actions variable names."""
    path = os.environ.get(variable)
    if path:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(text)


def summary(normalize_log, stats_file, bucket, dry_run):
    counts = {}
    if os.path.exists(normalize_log):
        with open(normalize_log, encoding="utf-8") as fh:
            counts = read_normalize(fh.read())
    text = ""
    if os.path.exists(stats_file):
        with open(stats_file, encoding="utf-8") as fh:
            text = fh.read()
    totals = read_stats(text)
    append("GITHUB_OUTPUT", outputs(counts, totals))
    report = markdown(bucket, dry_run, counts, totals)
    append("GITHUB_STEP_SUMMARY", report)
    sys.stdout.write(report)


def main(argv):
    if len(argv) == 4:
        summary(argv[0], argv[1], argv[2], argv[3] == "true")
        return 0
    sys.stderr.write(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
