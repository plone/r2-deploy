# r2-deploy

A GitHub Action that deploys a built static site, such as Sphinx HTML, to a
Cloudflare R2 bucket.

It is used by `plone/documentation` (6.docs.plone.org) and `plone/training`
(training.plone.org). It uploads the build with [rclone](https://rclone.org/)
and adds alias objects. The aliases let R2, which serves exact keys only, answer
the URLs that nginx's `try_files` used to answer.

## Usage

```yaml
jobs:
  deploy:
    runs-on: ubuntu-latest
    environment: docs.plone.org
    # Two overlapping syncs to one bucket would delete each other's files.
    concurrency:
      group: r2-${{ vars.R2_BUCKET }}
      cancel-in-progress: false
    steps:
      # ... check out and build the site into _build/html ...
      - uses: plone/r2-deploy@v1.0.0
        with:
          path: _build/html
          bucket: ${{ vars.R2_BUCKET }}
          account-id: ${{ vars.R2_ACCOUNT_ID }}
          access-key-id: ${{ secrets.R2_ACCESS_KEY_ID }}
          secret-access-key: ${{ secrets.R2_SECRET_ACCESS_KEY }}
```

The key should be an R2 API token that can only read and write objects in the
site's own bucket. Store it as **environment** secrets, so that only the deploy
job can read it.

The action runs on Linux runners (x64 and arm64), and needs `bash`, `curl` and
`python3`. GitHub-hosted Ubuntu runners have all of them.

### Inputs

| Input | Required | Default | Description |
|---|---|---|---|
| `path` | yes | | Directory of the built site, for example `_build/html`. |
| `bucket` | yes | | R2 bucket name. |
| `account-id` | yes | | Cloudflare account id; it builds the S3 endpoint. |
| `access-key-id` | yes | | Access key id of the R2 token. |
| `secret-access-key` | yes | | Secret access key of the R2 token. |
| `normalize` | no | `true` | Upload the alias objects described below. |
| `stubs` | no | | JSON object mapping old paths to their new URLs, for example `{"views/old.html": "/develop/new.html"}`. Each one becomes a small redirect page. Needs `normalize`. |
| `excludes` | no | | rclone filter patterns, one per line, relative to `path`. Matching files are neither uploaded nor deleted. |
| `dry-run` | no | `false` | Run rclone with `--dry-run`: list what would change, change nothing. |

### Outputs

| Output | Description |
|---|---|
| `files` | Files in the build (when `normalize` is on). |
| `html-aliases` | Extensionless alias objects. |
| `index-aliases` | `x/index.html` alias objects. |
| `stubs` | Redirect pages. |
| `bytes` | Bytes transferred. |
| `transfers` | Files transferred. |
| `deletes` | Files deleted from the bucket. |

The same numbers are written to the job summary.

## What it does

1. Downloads a pinned rclone release and checks its sha256.
2. With `normalize`, runs `src/normalize.py` to build the alias objects:
   - `x`: a copy of `x/index.html`, or else of `x.html`, uploaded as
     `text/html`. It answers `/x`.
   - `x/index.html`: a copy of `x.html` when the build has no
     `x/index.html`. It answers `/x/`, through the zone's rule that maps `/x/`
     to `x/index.html`.
   - A redirect page for each of the `stubs`.

   An alias never replaces a file of the build.
3. Lists the bucket until the key is accepted, for up to a minute, because a
   new R2 key can be refused for a few seconds.
4. Runs `rclone sync --checksum` from the build to the bucket. The sync leaves
   the current aliases alone, and deletes files and aliases that are no longer
   built. Only files whose MD5 changed are uploaded.
5. Uploads the aliases. Keys such as `x` and `x/y` cannot both be files on
   disk, so they are uploaded in several passes.
6. Writes the job summary.

The deploy is not atomic. New files are uploaded before stale ones are deleted,
but a page can briefly lack its aliases between steps 4 and 5.

## Development

```shell
make install   # uv sync: pytest, ruff, moto
make test      # the sync tests need rclone on PATH
make lint      # ruff, actionlint, zizmor
make format
```

The sync tests run `src/sync.py` against [moto](https://docs.getmoto.org/)'s
S3 server. Like R2, it keeps keys such as `x` and `x/index.html` side by side.
A local directory cannot do that.

The infrastructure that manages the buckets keeps its own copies of
`src/normalize.py` and of the sync sequence in `src/sync.py`. A change to
either goes to both.

### Updating rclone

Dependabot cannot follow the rclone download, so
`.github/workflows/update-rclone.yml` does that job instead. Every Monday it
moves the pin in `src/install_rclone.py` to rclone's latest release. It checks
that rclone's `SHA256SUMS` and GitHub's asset digests agree, installs the new
binary, runs the tests and opens a pull request. You can also run it by hand
from the Actions tab, with a specific version. Locally:

```shell
make update-rclone                  # the latest release
make update-rclone VERSION=v1.76.0  # a given release
```

The workflow opens its pull requests with the workflow's own token, so they
do not start the Test workflow. Close and reopen the pull request to run it.
The repository must allow GitHub Actions to create pull requests (Settings →
Actions → General).

### End-to-end test

The `end-to-end` job of the Test workflow deploys a small site to a real
bucket and checks the result. It needs these settings:

- Repository variables `R2_TEST_BUCKET` and `R2_ACCOUNT_ID`. The job is skipped
  while `R2_TEST_BUCKET` is unset. Its `if:` is evaluated before the job's
  environment applies, so these cannot be environment variables.
- Secrets `R2_TEST_ACCESS_KEY_ID` and `R2_TEST_SECRET_ACCESS_KEY` in an
  environment named `test`, for a key limited to that bucket.

The job does not run for pull requests from forks, which get no secrets.

### Releasing

Releases are `vX.Y.Z` tags; callers pin one and Dependabot moves them on.
Tags in this organisation cannot be moved or deleted, so `make release`
checks before it tags:

```shell
make release BUMP=patch            # dry run: what would be tagged
make release BUMP=patch CONFIRM=yes
make release VERSION=v1.0.0        # an explicit version (the first one)
```

It refuses unless the tree is clean and on `main`, `HEAD` is `origin/main`
after a fetch, the Test workflow passed for that commit, and the version
directly follows the latest tag. It then creates a GitHub release, with
generated notes, on that commit's full SHA.
