# Configuration

🇺🇸 English · 🇧🇷 [Português](configuration.pt-BR.md)

[← Documentation](README.md)

Everything can be managed from the interface. The seed YAML file
([`config.example.yaml`](../config.example.yaml)) is optional and meant for GitOps: by default it
only creates what does not exist yet; with `SEED_OVERWRITE=true` it overwrites the fields it
declares.

### Outbound integrations

Keep secrets in environment variables and use `${VARIABLE_NAME}` as the whole field in the UI or
seed. The operator must bind each reference to an integration and an HTTPS origin (scheme, host,
and port). Use `prometheus` for its token, username or password, `prometheus_url` for its URL,
and `webhook` for webhook URLs. Set each referenced environment variable explicitly.

On upgrade, keep your existing `${VARIABLE_NAME}` references and add their bindings to
`OUTBOUND_SECRET_BINDINGS`. The `${VAR:-default}` form also requires a binding. Put sensitive
values in environment variables or Kubernetes Secrets and keep inline defaults non-secret.
In Helm, use the values below.

```yaml
config:
  outboundSecretBindings:
    prometheus:
      PROM_PROD_TOKEN: https://thanos.example.com
    webhook:
      SLACK_WEBHOOK_URL: https://hooks.slack.com
  outboundPrivateOrigins:
    - http://prometheus-dev.monitoring:9090
    - https://thanos.example.com
```

Add approved private origins to `OUTBOUND_PRIVATE_ORIGINS` using exact origins. The backend resolves
and validates addresses when establishing each connection, including after redirects. Loopback,
link-local and other special-purpose addresses are blocked. These clients connect directly even
when proxy environment variables are set. Webhooks and authenticated Prometheus requests require
HTTPS, and authenticated Prometheus requests always verify TLS certificates. Provide your internal CA
with `SSL_CERT_FILE` or `SSL_CERT_DIR` when needed. When changing a Prometheus URL in the UI, re-enter
any directly stored masked token or password.

| Variable | Default | Description |
|---|---|---|
| `DATABASE_URL` | `sqlite:///./data/changelog-watcher.db` | SQLite database (the only one supported); `sqlite:///:memory:` = in memory, data lost on restart |
| `CONFIG_FILE` | — | seed YAML |
| `SEED_OVERWRITE` | `false` | the seed overwrites changes made in the UI |
| `OUTBOUND_PRIVATE_ORIGINS` | — | comma-separated HTTP(S) origins allowed to connect to private addresses |
| `OUTBOUND_SECRET_BINDINGS` | — | JSON object mapping each integration type to its allowed variables and HTTPS origins |
| `GITHUB_TOKEN` / `GITHUB_API_URL` | — / `https://api.github.com` | token and API (GitHub Enterprise); the token is only sent to that API (and to `raw.githubusercontent.com`), never to an application's `source_url` |
| `GITLAB_TOKEN` / `GITLAB_URL` | — / `https://gitlab.com` | GitLab token and URL; the token is only sent to that URL |
| `REFRESH_INTERVAL_MINUTES` | `360` | interval of the automatic refresh (0 disables it); default, editable on the Settings page |
| `REFRESH_ON_STARTUP` | `true` | refresh on start |
| `REPORT_CRON` | `0 9 * * mon` | cron of the weekly report; default, editable on the Settings page |
| `REPORT_DAYS` | `7` | "new versions" window of the report |
| `REPORT_SEND_ENABLED` | `true` | sends the scheduled report to the webhooks |
| `TZ` | `UTC` | scheduler time zone |
| `PUBLIC_URL` | — | link to the UI included in the report; with OIDC, base of the redirect URI (required, `https` except on localhost) |
| `APP_LANGUAGE` | `en` | interface, report and webhook language (`en` or `pt-BR`); default, editable on the Settings page |
| `MAX_RELEASE_PAGES` | `3` | pages of 100 releases/tags fetched per source |
| `EOL_ENABLED` | `true` | looks up the end of life (EOL) on endoflife.date on every refresh |
| `EOL_API_URL` | `https://endoflife.date/api` | endoflife.date API (or a mirror) |
| `EOL_WARNING_DAYS` | `90` | warns "EOL soon" when at most N days are left |
| `EOL_AUTO_MATCH` | `true` | without a product set, looks the application's name/repository up |
| `TOLERANCE_DAYS` / `TOLERANCE_MINORS` / `TOLERANCE_BUGFIXES` | `60` / `1` / `3` | [outdated tolerance](versioning.md#outdated-tolerance); `off` disables the criterion; editable on the Settings page |
| `AUTH_USERNAME` / `AUTH_PASSWORD` | — | basic auth on the UI/API (`/healthz` and `/readyz` stay open); without them and without OIDC the application does not start |
| `AUTH_DISABLED` | `false` | `true` runs without authentication when neither Basic Auth nor OIDC is set (local tests only) |
| `OIDC_ISSUER_URL` | — | [SSO login](authentication.md#sso-login-oidc--dex): issuer of the OIDC provider, exactly as in its discovery document (`https`); setting any `OIDC_*` enables OIDC and makes the ones below required |
| `OIDC_CLIENT_ID` / `OIDC_CLIENT_SECRET` | — | OIDC client registered in the provider |
| `OIDC_SCOPES` | `openid email profile groups` | scopes requested, `openid` required (Dex only sends `groups` when asked) |
| `OIDC_EDITOR_GROUPS` / `OIDC_VIEWER_GROUPS` | — | comma-separated groups (`groups` claim) that can edit / only read; at least one of them is required, users in neither get 403 |
| `SESSION_SECRET` | — | key (≥ 32 characters) that signs the session cookie; required with OIDC |
| `SESSION_MAX_AGE_HOURS` | `12` | session lifetime; groups are read again at the next login |
| `METRICS_TOKEN` | — | bearer token required on `/metrics`; empty = open |
| `SCHEDULER_ENABLED` | `true` | disables the internal scheduler |
| `METRICS_CACHE_SECONDS` | `30` | cache of the computed metrics |

## Language

The interface, the weekly report, the webhook messages and the API error messages are
available in **English** (default) and **Brazilian Portuguese**:

- installation default: the `APP_LANGUAGE` variable (`en` or `pt-BR`; in Helm, `config.language`);
- the **Settings** page lets you change the language from the UI (the value is saved in the
  database and takes precedence over the variable).

The Helm chart's own texts (Grafana dashboard, `helm install` notes and PrometheusRule alerts)
are English only. Reports already generated keep the language they were created in; logs and
metric descriptions are always in English.
