# Development

🇺🇸 English · 🇧🇷 [Português](development.pt-BR.md)

[← Documentation](README.md)

```bash
pytest -q
pytest -q --cov    # tests with coverage (minimum in pyproject.toml)
ruff check . && ruff format --check . && mypy
```

```bash
helm lint charts/changelog-watcher
```

New user-facing text goes in English, with its pt-BR translation: in the backend, wrap it in
`_()` and add it to `changelog_watcher/i18n.py`; in the UI, use `t()` and add it to
`frontend/static/i18n.js` (`tests/test_i18n.py` checks both catalogs). Documentation is
kept in both languages (`README.md`/`README.pt-BR.md` and `docs/*.md`/`docs/*.pt-BR.md`).

### Versioning and releases

The application image and the Helm chart have **separate versions**, each with its own tag
pattern:

| Component | Changes when you change | Tag and release | Files updated |
|---|---|---|---|
| Image | `changelog_watcher/`, `Dockerfile`, `.dockerignore`, `pyproject.toml` | `vX.Y.Z` + image on GHCR | `version` in `pyproject.toml`, `appVersion` in `Chart.yaml` |
| Helm chart + frontend | `charts/changelog-watcher/`, `frontend/` (with the UI) | `chart-vX.Y.Z` + frontend image `vX.Y.Z` on GHCR | `version` in `Chart.yaml` |

A new image changes `appVersion` (the chart's default image), so it also produces a chart
version: a patch, if the chart itself did not change. The UI goes out with the chart, in the
frontend image tagged with the chart version: a UI-only change produces a chart version and a
frontend image, never a backend image, so upgrading the chart rolls only the frontend pods.
Documentation, tests and CI **do not produce a version**: changes to the READMEs and `docs/` wait for the next image or chart release
and go into its notes. The `vX.Y.Z` tags before the split applied to both; the chart starts from
them until the first `chart-vX.Y.Z` exists.

Versions use `vX.Y.Z` (with `v`) in `Chart.yaml`, tags, the image and the release.
`pyproject.toml` follows the pip standard, without `v` (`X.Y.Z`, rc as `X.Y.ZrcN`).

Every PR runs the `ci` workflow (tests, dashboard and Helm); the result of each test shows up in
the run summary on GitHub Actions and in a PR comment (updated on every push). Each merge into
`main` runs the `release` workflow, which first runs `ci` and only then, for each component
changed since its last tag:

1. the Copilot CLI reads the component's changes (commits, files and diff, plus the READMEs and
   `docs/`) and writes up to 3 topics describing what changed (the release notes);
2. the version comes from the **name of the PR's branch**:
   - `release-vX.Y.Z` (e.g. `release-v1.2.0`): the release is `vX.Y.Z` for the image and
     `chart-vX.Y.Z` for the chart. The workflow fails if `vX.Y.Z` is not higher than the image's
     last tag; if the chart is already at or past it, the chart gets a patch instead;
   - any other branch (or a direct push) is a **bugfix**: the last tag gets a patch bump, unless
     the component's file (`pyproject.toml`/`appVersion` for the image, `version` in `Chart.yaml`
     for the chart) or, for the image only, a `vX.Y.Z-rcN` tag holds a higher version (the highest
     wins, always without the `-rcN` suffix: `v0.2.0-rc3` → `v0.2.0`);
3. if `pyproject.toml` or `Chart.yaml` are out of date, the workflow commits the fix
   (`chore(release): vX.Y.Z, chart-vX.Y.Z [skip ci]`);
4. creates the tags; for the image it publishes `ghcr.io/andresantiiago/changelog-watcher` with
   the `vX.Y.Z`, `vX.Y`, `latest` and `sha-<commit>` tags; for the chart it publishes
   `ghcr.io/andresantiiago/changelog-watcher-frontend` with the chart version (without `chart-`)
   and `latest`; and creates the GitHub releases with
   Copilot's description (or the subjects of the component's commits since its last tag, if
   Copilot fails). The chart release is not marked as "Latest".

During development, creating a `vX.Y.Z-rcN` tag (e.g. `git tag v0.2.0-rc1 && git push origin v0.2.0-rc1`)
publishes the `vX.Y.Z-rcN` image (without touching `latest`) and a GitHub pre-release, with no
commit on `main`. On the next merge the release comes out as `vX.Y.Z`. An rc tag publishes no
frontend image.

The chart uses `appVersion` as the image tag, so each chart version points to the latest image
at the date of its release. The workflow uses the `GH_TOKEN` secret: a fine-grained token with
**Contents** (write, for the commit and the tags) and **Copilot Requests**. The first push of
`ghcr.io/andresantiiago/changelog-watcher-frontend` creates a private package: once, make it
public and link it to the repository (package settings on GitHub).
