# Version classification

🇺🇸 English · 🇧🇷 [Português](versioning.pt-BR.md)

[← Documentation](README.md)

## How versions are classified

For each deployment (application × environment) the watcher takes every published version
(pre-releases ignored unless enabled) and computes:

| Field | Meaning | Example (1.1.3 in use) |
|---|---|---|
| **bugfix** | highest version with the same `major.minor` | 1.1.7 |
| **minor** | highest version with the same `major` and a higher `minor` | 1.3.1 |
| **major** | highest version with a higher `major` | 2.0.0 |
| **status** | the largest jump available: `up_to_date`, `tolerated`, `patch`, `minor`, `major` or `unknown` | `major` |
| **outdated for** | days since the first version newer than the one in use was published | 200 days |
| **libyears** | years between the publication of the version in use and of the latest one ([libyear](https://libyear.com)) | 1.1 |

Per environment, the dashboard, the report and Grafana show the **average** libyears per
deployment (only those with libyears computed), so that environments with more applications
do not look older just because they have more items. The sum is still exposed in
`environment_libyears_total`.

Higher versions much older than a lower one are ignored (everywhere: status, metrics,
environment comparison and version list): a version is dropped when every version equal to or
higher than it was published more than 2 years before some lower version. E.g. CoreDNS has a
`11.0.0` tag from 2016, while the current line is 1.15 (2026); it does not show up as a
major. Old lines still maintained (PostgreSQL 13 with patches after 14.0) still count,
because there are recent higher versions.

The status is exclusive (each deployment counts once, by its largest jump), but the
dashboard also shows how many deployments have *some* bugfix/minor/major pending — an app in
`major` may also have a bugfix in its line.

Tags like `v1.2.3`, `release-1.2.3`, `chart-1.2.3` and images like `1.25.3-alpine` are
normalized. A single number with a leading zero (`v011`, `007`) is not a version: it is a build
counter (CoreDNS's 2016 tags) and would be read as major 11. Use a **tag pattern** (regex) to
filter monorepo tags and the **`major.bugfix` version scheme** for projects like PostgreSQL,
where `16.2 → 16.9` is a bugfix.

Without a tag pattern, tags that name a Helm chart (`helm-chart-4.15.1`) are ignored when the
repository also has other version tags (`controller-v1.15.1`); a chart-only repository keeps them.

### Outdated tolerance

Keeping everything on the latest version is rarely realistic. A deployment behind only by a
bugfix or a minor, and inside **every** limit that is set, gets the status `tolerated` ("within
tolerance") and is not counted as outdated (dashboard, report, webhooks, outdated delay
metrics). A pending major is always outdated. Each criterion is optional (`off` in the env var, or an
empty field on the Settings page, disables it):

| Criterion | Compared with | Env var | Default |
|---|---|---|---|
| max. days outdated | days since the first newer version | `TOLERANCE_DAYS` | `60` |
| max. minors behind | newer minor lines on the same major (`1.1 → 1.3` = 2) | `TOLERANCE_MINORS` | `1` |
| max. bugfixes behind | newer bugfix versions on the same `major.minor` | `TOLERANCE_BUGFIXES` | `3` |

The env vars are the default, editable on the Settings page (Helm: `config.tolerance`). Each
application can set its own limits; an empty field uses the global value. With no criterion set
the tolerance is off. `app_update_level` keeps the pending update (1 bugfix, 2 minor), while
`app_info{status="tolerated"}` and `environment_apps{status="tolerated"}` mark the tolerated
ones; `environment_up_to_date_ratio` still counts only `up_to_date`.

## End of life (EOL)

On every refresh the watcher looks up [endoflife.date](https://endoflife.date) and warns when
the cycle of the version in use has already lost support (**EOL reached**) or loses it within
`EOL_WARNING_DAYS` days (**EOL soon**, 90 by default ≈ 3 months).

- **Product**: the application's *Product on endoflife.date* field (`eol_product` in the seed),
  the identifier used in the site's URL (`postgresql`, `kubernetes`, `redis`, `nodejs`…). Empty,
  with `EOL_AUTO_MATCH=true`, the application's name and the repository/image/chart name are
  looked up in the product list (with a few aliases: `postgres` → `postgresql`, `node` →
  `nodejs`, `k8s` → `kubernetes`…). `none` disables the check for the application.
- **Cycle**: the most specific cycle that is a prefix of the version in use (`1.29.3` → `1.29`,
  PostgreSQL `13.4` → `13`). A version with no matching cycle has no EOL information.
- `helm_index` sources without *Compare by appVersion* are left out of the automatic lookup: the
  chart version is not the product's (set the product only if the versions match).
- Where it shows up: the "End of life (EOL)" table on the dashboard, an **EOL soon/reached**
  badge in the application list (with a filter), an "End of life" line in the detail, a section
  in the weekly report and in the webhook messages (which then count as "something outdated"
  for `only_outdated`), the `app_eol_*` / `environment_apps_eol` metrics, a Grafana panel and
  the `ChangelogWatcherEndOfLifeSoon` / `ChangelogWatcherEndOfLifeReached` alerts in the
  PrometheusRule.

With NetworkPolicies, endoflife.date needs egress to the internet
(`networkPolicy.internet.enabled`); without access, the application keeps working and the error
shows up in the application detail.
