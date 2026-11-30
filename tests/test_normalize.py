"""normalize.py: the alias objects that stand in for nginx's try_files."""

import pytest
from conftest import build, tree

import normalize

# The stubs that 5.docs.plone.org uses.
STUBS_5_DOCS = {
    "5": "https://5.docs.plone.org/",
    "5/en": "https://5.docs.plone.org/",
    "5/en/develop/index.html": "https://5.docs.plone.org/develop/index.html",
    "4": "https://4.docs.plone.org/",
    "3": "https://3.docs.plone.org/",
    "reference_manuals/external/plone.api": "https://6.docs.plone.org/plone.api/index.html",
}


@pytest.fixture
def out(tmp_path):
    return tmp_path / "norm"


def test_scan_skips_broken_symlinks(tmp_path):
    root = build(tmp_path / "html", {"a.html": "a"})
    (root / "gone.html").symlink_to(root / "missing.html")
    assert normalize.scan(str(root)) == {"a.html"}


@pytest.mark.parametrize(
    "files,html,index",
    [
        # /x -> x.html, /x/ -> x/index.html -> x.html
        ({"x.html"}, {"x": "x.html"}, {"x/index.html": "x.html"}),
        # /x -> x/index.html; every page.html also answers /page and /page/
        (
            {"x/index.html"},
            {"x": "x/index.html", "x/index": "x/index.html"},
            {"x/index/index.html": "x/index.html"},
        ),
        # x/index.html wins over x.html, as in nginx
        (
            {"x.html", "x/index.html"},
            {"x": "x/index.html", "x/index": "x/index.html"},
            {"x/index/index.html": "x/index.html"},
        ),
        # The root index.html is a page like the others
        ({"index.html"}, {"index": "index.html"}, {"index/index.html": "index.html"}),
        # Other files get none
        ({"_static/basic.css"}, {}, {}),
    ],
)
def test_aliases(files, html, index):
    assert normalize.aliases(files) == (html, index)


def test_aliases_never_replace_a_file():
    # "x" is a file in the build, so it is not an alias for x.html.
    html, index = normalize.aliases({"x", "x.html"})
    assert "x" not in html
    assert index == {"x/index.html": "x.html"}


def test_passes_split_nested_keys():
    assert normalize.passes({"a", "a/b", "a/b/c", "d"}) == [["a/b/c", "d"], ["a/b"], ["a"]]


def test_passes_empty():
    assert normalize.passes(set()) == []


@pytest.mark.parametrize(
    "key,expected",
    [
        ("plain/key", "/plain/key"),
        ("a*b?[c]{d}", "/a\\*b\\?\\[c\\]\\{d\\}"),
        ("back\\slash", "/back\\\\slash"),
    ],
)
def test_escape(key, expected):
    assert normalize.escape(key) == expected


def test_stub_keys():
    html, index = normalize.stub_keys(
        {"/5/en/": "https://example.org/", "old.html": "/new.html"}, set()
    )
    assert html == {"5/en": "https://example.org/"}
    assert index == {"5/en/index.html": "https://example.org/", "old.html": "/new.html"}


def test_stub_keys_keep_dotted_directories():
    # Not split as an extension: "plone.api" is a directory name.
    html, _ = normalize.stub_keys({"external/plone.api": "/api/"}, set())
    assert html == {"external/plone.api": "/api/"}


def test_stub_keys_refuse_to_replace_a_key():
    with pytest.raises(ValueError, match="would replace"):
        normalize.stub_keys({"develop": "/x/"}, {"develop"})


def test_main(site, out, capsys):
    normalize.main(str(site), str(out), {"old/page.html": "/develop/?a=1&b=<2>"})
    result = tree(out)
    excludes = result.pop("excludes.txt").splitlines()
    stub = result.pop("index/old/page.html")
    assert 'href="/develop/?a=1&amp;b=&lt;2&gt;"' in stub
    assert 'content="0; url=/develop/?a=1&amp;b=&lt;2&gt;"' in stub
    assert result == {
        # x.html and x/index.html both answer /x; x/index.html wins.
        "html-1/about": "about",
        "html-1/adapt/theming": "theming",
        "html-2/develop/addons": "addons index",
        "html-2/external/plone.api": "api",
        "html-3/develop": "develop",
        # Every page answers without .html, index.html included.
        "html-1/index": "home",
        "html-1/develop/index": "develop",
        "html-1/develop/addons/index": "addons index",
        "html-1/external/plone.api/index": "api",
        # /x/ for x.html.
        "index/about/index.html": "about",
        "index/adapt/theming/index.html": "theming",
        "index/index/index.html": "home",
        "index/develop/index/index.html": "develop",
        "index/develop/addons/index/index.html": "addons index",
        "index/external/plone.api/index/index.html": "api",
    }
    # Each alias, and nothing else, is kept out of the docroot sync.
    keys = {key.split("/", 1)[1] for key in result} | {"old/page.html"}
    assert excludes == ["- /" + key for key in sorted(keys)]
    assert capsys.readouterr().out == (
        "normalize: 8 files, 9 html aliases in 3 pass(es), 6 index aliases, 1 stubs\n"
    )


def test_main_with_the_5_docs_stubs(tmp_path, out, capsys):
    root = build(
        tmp_path / "html",
        {
            "index.html": "home",
            "develop/index.html": "develop",
            "external/plone.app.robotframework/docs/source/index.html": "robot",
        },
    )
    normalize.main(str(root), str(out), STUBS_5_DOCS)
    result = tree(out)
    # "5" and "5/en" are both keys, so they land in different passes.
    assert "https://5.docs.plone.org/" in result["html-1/5/en"]
    assert "https://5.docs.plone.org/" in result["html-2/5"]
    assert "https://5.docs.plone.org/develop/index.html" in result["index/5/en/develop/index.html"]
    assert (
        "https://6.docs.plone.org/plone.api/index.html"
        in result["html-1/reference_manuals/external/plone.api"]
    )
    assert "index/reference_manuals/external/plone.api/index.html" in result
    assert "- /5/en/index.html" in result["excludes.txt"].splitlines()
    assert capsys.readouterr().out.startswith("normalize: 3 files, ")


def test_main_refuses_a_stub_over_a_page(site, out):
    with pytest.raises(ValueError):
        normalize.main(str(site), str(out), {"develop/addons": "/elsewhere/"})
