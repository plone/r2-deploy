"""sync.py against an S3 API server (skipped without rclone)."""

import json

from conftest import build, tree

HTML = "text/html; charset=utf-8"


def stats(work):
    lines = (work / "stats.jsonl").read_text().splitlines()
    return [json.loads(line) for line in lines]


def test_sync_with_aliases(site, sync, bucket):
    result, work = sync(site, stubs={"old/page.html": "/develop/"})
    assert result.returncode == 0, result.stdout + result.stderr
    assert "key check: 1 attempt(s)" in result.stdout
    assert "aliases: index" in result.stdout
    assert "aliases: html-3" in result.stdout
    content = bucket.tree()
    # Every file of the build, plus every alias, side by side.
    assert set(tree(site).items()) <= set(content.items())
    assert content["about"] == "about"
    assert content["about/index.html"] == "about"
    assert content["develop"] == "develop"
    assert content["develop/addons"] == "addons index"
    assert 'url=/develop/"' in content["old/page.html"]
    # Extensionless aliases are served as HTML.
    assert bucket.content_type("about") == HTML
    assert bucket.content_type("develop") == HTML
    # One sync and four copies (index, html-1 to html-3).
    assert len(stats(work)) == 5


def test_resync_deletes_stale_files_and_aliases(site, sync, bucket):
    sync(site)
    (site / "about.html").unlink()
    (site / "_static/basic.css").write_text("css v2")
    result, work = sync(site)
    assert result.returncode == 0, result.stdout + result.stderr
    content = bucket.tree()
    assert "about.html" not in content
    assert "about" not in content
    assert "about/index.html" not in content
    assert content["_static/basic.css"] == "css v2"
    # Aliases that are still built survive the sync, unchanged.
    assert content["develop"] == "develop"
    assert bucket.content_type("develop") == HTML
    assert sum(s.get("deletes", 0) for s in stats(work)) == 3
    # Only the changed file is uploaded again.
    assert sum(s.get("transfers", 0) for s in stats(work)) == 1


def test_excludes_are_neither_uploaded_nor_deleted(site, sync, bucket):
    bucket.put("keep/me.txt", "kept")
    build(site, {"keep/new.txt": "new"})
    result, _ = sync(site, excludes="/keep/**\n")
    assert result.returncode == 0, result.stdout + result.stderr
    content = bucket.tree()
    assert content["keep/me.txt"] == "kept"
    assert "keep/new.txt" not in content


def test_without_normalize(site, sync, bucket):
    result, work = sync(site, normalize=False)
    assert result.returncode == 0, result.stdout + result.stderr
    assert bucket.tree() == tree(site)
    assert len(stats(work)) == 1


def test_dry_run_changes_nothing(site, sync, bucket):
    bucket.put("stale.html", "stale")
    result, work = sync(site, dry_run=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert bucket.tree() == {"stale.html": "stale"}
    # rclone still counts what it would have done.
    assert sum(s.get("deletes", 0) for s in stats(work)) == 1


def test_unreachable_bucket_fails(site, sync):
    result, work = sync(site, bucket_name="no-such-bucket")
    assert result.returncode == 1
    assert (
        "bucket no-such-bucket: the key cannot list the bucket after 2 attempt(s)" in result.stderr
    )
    assert stats(work) == []
