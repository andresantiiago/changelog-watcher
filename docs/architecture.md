# Architecture

🇺🇸 English · 🇧🇷 [Português](architecture.pt-BR.md)

[← Documentation](README.md)

## Architecture

```
changelog_watcher/
  sources/      release sources (github, gitlab, helm, dockerhub, quay, ghcr, changelog, web page)
  prometheus.py detection of the version in use via kube_pod_container_info
  kube.py       detection via the Kubernetes API (workload image, Argo CD, Flux)
  versioning.py version parsing and bugfix/minor/major classification
  analysis.py   status per deployment, summaries, environment comparison
  refresh.py    pipeline: detection → releases → EOL → daily snapshot → alerts
  eol.py        end of life from endoflife.date
  report.py     report (data + Markdown)
  i18n.py       language (English/Portuguese) and backend message catalog
  webhooks.py   Slack/Teams/Discord/Google Chat/generic formats
  alerts.py     immediate alerts after each refresh (major, security, delay)
  metrics.py    Prometheus collector
  auth.py       Basic Auth, OIDC login and session cookie
  api.py        REST API (FastAPI)
frontend/       nginx image serving the UI and proxying the API
  static/       UI (HTML/JS/CSS, no build step; texts in i18n.js)
charts/
  changelog-watcher/        Helm chart (Grafana dashboard in dashboards/)
```

A daily snapshot per environment feeds the UI's evolution charts; in Grafana the history comes
from Prometheus itself.

## Known limitations

- **Docker Hub** and **Quay.io** do not tell the original publication date of a tag, only the
  last push — rebuilt images (e.g. CVE fixes) may have newer dates. Without `tag_pattern`, only
  "pure" version tags are considered (variants like `-alpine` are ignored; the version in use
  `1.25.3-alpine` becomes `1.25.3`).
- Only public **Quay.io** repositories are supported (no token).
- **ghcr.io** (`ghcr` source): only public images (anonymous pull; `GITHUB_TOKEN` is not sent).
  `repository` is `org/app` or nested (`org/repo/image`), with or without `ghcr.io/`. The registry
  has no tag dates nor a newest-first order: all tags are read (up to 30 pages of 1000, not
  `MAX_RELEASE_PAGES`; truncation is logged as a WARNING), and each refresh dates up to 25 of the
  newest undated versions by the image's `created` field (reproducible builds may have none).
  Without `tag_pattern`, only "pure" version tags are considered, as above.
- The GitHub API without a token allows 60 requests/hour — set `GITHUB_TOKEN`.
- Paginated sources (`MAX_RELEASE_PAGES`) only look at the N×100 most recent versions. Very old
  versions in use may have no date (libyears not computed).
- Database migrations only add new columns; there is no removal/renaming.
