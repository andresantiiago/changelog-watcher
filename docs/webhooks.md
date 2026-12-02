# Webhooks, alerts and report

🇺🇸 English · 🇧🇷 [Português](webhooks.pt-BR.md)

[← Documentation](README.md)

## Webhooks

| Kind | Payload sent |
|---|---|
| `slack` | `{"text": …}` with mrkdwn |
| `teams` | Adaptive Card (Workflows / Power Automate) |
| `discord` | `{"content": …}`, split into messages of up to 2000 characters |
| `google_chat` | `{"text": …}` |
| `generic` | `{"event": "changelog_watcher.report", "markdown": …, "report": {…}}` with all the data |

Each webhook can be limited to some environments and set to send only when there are outdated
applications. The report contains: a summary per environment, the week's new versions (marked by
their impact on what is deployed), outdated applications with the available
bugfix/minor/major, the end of life (EOL) section, applications without an identified version
and differences between environments. Reports are saved and can be downloaded as Markdown.

### Immediate alerts

Besides the weekly report, each webhook can turn on alerts checked at the end of every refresh
(all off by default):

| Field | Alert when |
|---|---|
| `alert_major` | a new major version exists for what is deployed |
| `alert_security` | a version newer than the deployed one mentions `security`, `CVE-…` or `vulnerab…` in its title or notes |
| `alert_overdue_days` | the application is outdated (bugfix/minor/major, not within tolerance) for more than N days |

Each alert is sent once per webhook, deployment (application × environment) and version: a new
major or a newer latest version alerts again. Alerts found in the same refresh go in a single
message; a failed delivery is retried on the next refresh. The `generic` kind receives
`{"event": "changelog_watcher.alert", "markdown": …, "alerts": [{"rule", "project", "environment",
"current_version", "version", "url", …}]}`. The security rule is a keyword match on the release
notes, so it depends on the project writing them.
