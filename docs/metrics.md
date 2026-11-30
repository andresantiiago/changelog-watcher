# Metrics and Grafana

🇺🇸 English · 🇧🇷 [Português](metrics.pt-BR.md)

[← Documentation](README.md)

## Metrics

All prefixed with `changelog_watcher_`, computed from the database on each scrape:

| Metric | Labels | Description |
|---|---|---|
| `app_info` | project, environment, current_version, latest_version, latest_patch, latest_minor, latest_major, status, version_source | always 1 |
| `app_update_level` | project, environment | -1 unknown, 0 up to date, 1 bugfix, 2 minor, 3 major |
| `app_update_available` | project, environment, type | 1 if an update of the type is available |
| `app_versions_behind` | project, environment, type (`patch`/`minor`/`major`/`total`) | versions behind |
| `app_outdated_days` | project, environment | days since the first newer version |
| `app_libyears` | project, environment | libyears |
| `app_detection_error` | project, environment | 1 if the version detection (Prometheus, Kubernetes API, Argo CD, Flux) failed |
| `environment_apps` | environment, status | deployments by status |
| `environment_apps_pending` | environment, type | deployments with an update of the type (not exclusive) |
| `environment_up_to_date_ratio` | environment | up-to-date fraction |
| `environment_apps_total` | environment | total deployments |
| `environment_libyears_total` | environment | sum of libyears |
| `environment_libyears_avg` | environment | average libyears per deployment (only deployments with libyears computed) |
| `app_eol_level` | project, environment, product, cycle | 0 supported, 1 EOL soon, 2 EOL reached |
| `app_eol_days_left` | project, environment, product, cycle | days until the end of life (negative: already past) |
| `environment_apps_eol` | environment, status (`soon`/`eol`) | deployments with EOL soon/reached |
| `environment_outdated_days_avg` / `_max` | environment | average/maximum delay |
| `environment_versions_behind_total` | environment | sum of versions behind |
| `environment_apps_by_age` | environment, bucket | outdated deployments by delay bucket |
| `environment_pair_different_apps` | source_environment, target_environment | apps with different versions between two environments |
| `project_version_mismatch` / `project_distinct_versions` | project | drift across environments |
| `release_latest_timestamp_seconds` | project, version | publication of the latest version |
| `releases_last_7d` | project | versions published in the week |
| `project_source_error` | project, source_type | 1 if the last fetch failed |
| `last_refresh_timestamp_seconds` / `last_refresh_success` | — | collection health |
| `refresh_duration_seconds`, `refresh_runs_total`, `source_fetches_total`, `prometheus_detections_total` | — | process counters/histogram |

### Grafana

The dashboard is at
[`charts/changelog-watcher/dashboards/changelog-watcher.json`](../charts/changelog-watcher/dashboards/changelog-watcher.json)
(English only; import it in the UI or use `grafana.dashboard.enabled` in Helm). It has environment and application filters and shows: % up to date,
bugfix/minor/major pending, libyears, status per environment, delay buckets, evolution over
time, a version table with the available updates, a version matrix across environments, drift
between environment pairs, status history per application, end of life (EOL), new versions and
collection failures.

To change it, edit the JSON directly (or export it from Grafana after editing there).

The optional `PrometheusRule` brings alerts for a major version pending for more than N days,
end of life soon/reached, detection failure and stalled collection.
