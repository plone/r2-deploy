# The infrastructure that manages the R2 buckets keeps a copy of this script
# for its own uploads. A change here goes to that copy too.
"""Build the alias objects that reproduce nginx's fallbacks on R2.

Python 3.6+, standard library only. Run by action.yml when the
``normalize`` input is on::

    python3 normalize.py <docroot> <out> [<stubs.json>]

The old nginx vhosts answered a request for ``/x`` or ``/x/`` with, in
order: ``x/index.html``, then ``x.html``. R2 serves exact keys only, plus the
zone rule that maps ``/x/`` to ``x/index.html``. So for every path that nginx
resolved this way, an alias object is written under ``<out>``:

* ``x``            copy of ``x/index.html``, or else of ``x.html``
                   (uploaded with ``Content-Type: text/html``)
* ``x/index.html`` copy of ``x.html`` when ``x/index.html`` does not exist

An alias is never written over a file that exists in the docroot. Keys like
``x`` and ``x/y`` cannot both be files on disk, so the ``x`` aliases are
split into passes (``<out>/html-1``, ``<out>/html-2``, ...) in which no key
is a directory of another. ``<out>/index`` holds the ``x/index.html``
aliases, and ``<out>/excludes.txt`` lists every alias as an rclone
``--filter-from`` rule, so the sync of the docroot leaves them alone.

``<stubs.json>`` maps paths that nginx redirected to their targets
(``{"views/old.html": "/develop/new.html"}``). R2 cannot answer with a
redirect, so each gets a small HTML page that sends the browser on
(meta refresh, canonical link). A path ending in ``.html`` or ``.htm``
becomes that key only; any other (``5/en``) becomes both ``5/en`` and
``5/en/index.html``, as the other aliases do. Stubs go through the same
passes and excludes, and never replace a docroot file or another alias.
"""

import html as htmllib
import json
import os
import shutil
import sys

STUB = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="robots" content="noindex">
<link rel="canonical" href="{url}">
<meta http-equiv="refresh" content="0; url={url}">
<title>Moved</title>
</head>
<body><p>This page has moved to <a href="{url}">{url}</a>.</p></body>
</html>
"""

GLOB_CHARS = "\\*?[]{}"


def scan(root):
    """Return the relative paths of the regular files under ``root``."""
    files = set()
    for dirpath, _, names in os.walk(root):
        for name in names:
            path = os.path.join(dirpath, name)
            # Broken symlinks are listed by os.walk but cannot be served.
            if os.path.isfile(path):
                files.add(os.path.relpath(path, root))
    return files


def aliases(files):
    """Map each alias key to the docroot file it copies.

    :returns: ``(html, index)``: extensionless aliases and ``x/index.html``
        aliases, both as ``{key: source}``.
    """
    html = {}
    index = {}
    for path in sorted(files):
        if os.path.basename(path) == "index.html":
            base = os.path.dirname(path)
            if base and base not in files:
                html[base] = path  # x/index.html wins over x.html, as in nginx
    for path in sorted(files):
        if not path.endswith(".html"):
            continue
        base = path[: -len(".html")]
        if base not in files and base not in html:
            html[base] = path
        target = base + "/index.html"
        if target not in files:
            index[target] = path
    return html, index


def stub_keys(stubs, taken):
    """Map each stub key to its target URL.

    :param stubs: ``{path: target}`` as read from ``<stubs.json>``.
    :param taken: Keys that already exist (docroot files and aliases).
    :returns: ``(html, index)``: extensionless keys and keys with an
        extension, both as ``{key: target}``.
    :raises ValueError: If a stub would replace an existing key.
    """
    html = {}
    index = {}
    for path, target in sorted(stubs.items()):
        path = path.strip("/")
        # Not os.path.splitext: "external/plone.api" is a directory path.
        if path.endswith((".html", ".htm")):
            keys = {path: index}
        else:
            keys = {path: html, path + "/index.html": index}
        for key, group in keys.items():
            if key in taken:
                raise ValueError("stub %r would replace %r" % (path, key))
            group[key] = target
    return html, index


def passes(keys):
    """Split keys into groups in which no key is a directory of another."""
    remaining = set(keys)
    groups = []
    while remaining:
        dirs = set()
        for key in remaining:
            parts = key.split("/")
            for i in range(1, len(parts)):
                dirs.add("/".join(parts[:i]))
        group = sorted(k for k in remaining if k not in dirs)
        groups.append(group)
        remaining -= set(group)
    return groups


def escape(key):
    """Escape a key for an anchored rclone filter line."""
    for char in GLOB_CHARS:
        key = key.replace(char, "\\" + char)
    return "/" + key


def copy(root, out, key, source):
    dest = os.path.join(out, key)
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    shutil.copyfile(os.path.join(root, source), dest)


def write_stub(out, key, target):
    dest = os.path.join(out, key)
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    with open(dest, "w", encoding="utf-8") as fh:
        fh.write(STUB.format(url=htmllib.escape(target, quote=True)))


def main(root, out, stubs=None):
    os.makedirs(out, exist_ok=True)
    files = scan(root)
    html, index = aliases(files)
    stub_html, stub_index = stub_keys(stubs or {}, files | set(html) | set(index))
    for key, source in index.items():
        copy(root, os.path.join(out, "index"), key, source)
    for key, target in stub_index.items():
        write_stub(os.path.join(out, "index"), key, target)
    groups = passes(set(html) | set(stub_html))
    for n, group in enumerate(groups, start=1):
        for key in group:
            dest = os.path.join(out, "html-%d" % n)
            if key in html:
                copy(root, dest, key, html[key])
            else:
                write_stub(dest, key, stub_html[key])
    keys = set(html) | set(index) | set(stub_html) | set(stub_index)
    with open(os.path.join(out, "excludes.txt"), "w", encoding="utf-8") as fh:
        for key in sorted(keys):
            fh.write("- %s\n" % escape(key))
    print(
        "normalize: %d files, %d html aliases in %d pass(es), %d index aliases, %d stubs"
        % (len(files), len(html), len(groups), len(index), len(stub_html) + len(stub_index))
    )


if __name__ == "__main__":
    STUBS = {}
    if len(sys.argv) > 3:
        with open(sys.argv[3], encoding="utf-8") as fh:
            STUBS = json.load(fh)
    main(sys.argv[1].rstrip("/"), sys.argv[2], STUBS)
