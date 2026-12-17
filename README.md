# Changelog Watcher

🇺🇸 English · 🇧🇷 [Português](README.pt-BR.md)

> [!NOTE]
> **Built entirely by AI.** Changelog Watcher was created entirely by an AI, [Claude](https://claude.ai)
> (Anthropic): code, tests, Helm chart, Grafana dashboard and documentation. Keep that in mind
> when using it, and review it before running it in production.

Tracks the changelogs/releases of a list of applications, compares them with the version
running in each environment and tells you what needs updating.

- **Release sources**: GitHub Releases/Tags, GitLab Releases/Tags, Helm repositories
  (`index.yaml`), Docker Hub, Quay.io and ghcr.io (public repositories), `CHANGELOG.md` files or any
  **web page** that lists the versions.
- **Version in use** set manually or **discovered through Prometheus**
  (Deployment/StatefulSet/DaemonSet image via kube-state-metrics), including grouping
  **every workload of a Helm release** as a single application.
- **Cluster discovery**: lists what runs in a namespace grouped by Helm release (with the
  releases created by operators linked to the parent release) and creates one application
  per image in one click (`workload` mode, named after its Deployment/StatefulSet/DaemonSet),
  pointing to the repository or releases site.
- **Several environments** (dev, staging, production…), each with its own Prometheus, and
  **version comparison across environments**.
- For each application/environment: the latest **bugfix** of the line in use (I run 1.1.3
  and 1.1.7 exists), the latest **minor** and **major**.
- **Web dashboard**: % of the environment up to date, how many applications are behind by
  bugfix/minor/major, for how long, libyears and the evolution over time.
- **End of life (EOL)** of the cycle in use, looked up on [endoflife.date](https://endoflife.date),
  with a warning when it gets close (90 days by default).
- **Weekly report** sent by webhook (Slack, Microsoft Teams, Discord, Google Chat or
  generic JSON), plus **immediate alerts** for a new major, a security fix or a long delay.
- **Prometheus metrics** on `/metrics`, a **Grafana dashboard** and a **Helm chart**
  included.
- Interface, reports and webhooks in **English** (default) or **Portuguese** (see
  [Language](docs/configuration.md#language)).

![Dashboard: % up to date, bugfix/minor/major pending, delay and evolution per environment](docs/dashboard.png)

## Quickstart

**Kubernetes (Helm)**, with the chart in [`charts/changelog-watcher`](charts/changelog-watcher):

```bash
helm install changelog-watcher charts/changelog-watcher -n changelog-watcher --create-namespace -f my-values.yaml
```

The `helm install` notes show the URL and how to read the generated Basic Auth password. Without
an Ingress, port-forward the frontend:
`kubectl -n changelog-watcher port-forward svc/changelog-watcher-frontend 8080:80`. See
[Installation](docs/installation.md#kubernetes-helm) for a full `my-values.yaml`.

**Docker Compose** (UI at http://localhost:8080, backend directly at http://localhost:8081):

```bash
AUTH_PASSWORD=change-me docker compose up --build   # user admin
```

## Documentation

The full documentation (installation, configuration, detection, versioning, webhooks, metrics,
authentication, architecture, development) is in [`docs/`](docs/README.md).
