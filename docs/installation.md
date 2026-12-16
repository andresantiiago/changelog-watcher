# Installation

🇺🇸 English · 🇧🇷 [Português](installation.pt-BR.md)

[← Documentation](README.md)

## Upgrading to v1.3.1

**Breaking change for outbound integrations.** Before upgrading, allowlist any private origins
your installation uses and bind each secret reference to its HTTPS origin. Webhooks and
authenticated Prometheus endpoints require HTTPS. Authenticated Prometheus connections also
verify the server certificate. [Outbound configuration](configuration.md#outbound-integrations)

## Locally

Requires Python 3.15+.

```bash
pip install -e ".[dev]"
```

```bash
AUTH_USERNAME=admin AUTH_PASSWORD=change-me CONFIG_FILE=config.example.yaml changelog-watcher serve
```

This runs the backend only: the API at http://localhost:8080 and its documentation at `/docs`.
The UI lives in the frontend image (nginx, `frontend/`), which proxies the API to the backend.

Backend and UI with Docker (UI at http://localhost:8080, backend directly at
http://localhost:8081):

```bash
AUTH_PASSWORD=change-me docker compose up --build   # user admin
```

One-off commands (useful in CronJobs):

```bash
changelog-watcher refresh
```

```bash
changelog-watcher report --send
```

## Kubernetes (Helm)

```bash
helm install changelog-watcher charts/changelog-watcher -n changelog-watcher --create-namespace -f my-values.yaml
```

Example `my-values.yaml`:

```yaml
config:
  language: en                       # or pt-BR
  publicUrl: https://changelog-watcher.example.com
  reportCron: "0 9 * * mon"
  timezone: America/Sao_Paulo
  outboundPrivateOrigins: [http://prometheus-dev.monitoring:9090]
  outboundSecretBindings:
    prometheus:
      PROM_PROD_TOKEN: https://thanos.example.com
    webhook:
      SLACK_WEBHOOK_URL: https://hooks.slack.com

ingress:
  enabled: true
  className: nginx
  hosts:
    - host: changelog-watcher.example.com
      paths: [{path: /, pathType: Prefix}]

secrets:
  values:
    GITHUB_TOKEN: ghp_xxx              # avoids the GitHub API limit of 60 req/h
    PROM_PROD_TOKEN: xxx
    SLACK_WEBHOOK_URL: https://hooks.slack.com/services/...

metrics:
  serviceMonitor: {enabled: true, labels: {release: kube-prometheus-stack}}
  prometheusRule: {enabled: true}

grafana:
  dashboard: {enabled: true}           # ConfigMap for the Grafana sidecar

seed:
  environments:
    - name: development
      prometheus_url: http://prometheus-dev.monitoring:9090
    - name: production
      prometheus_url: https://thanos.example.com
      prometheus_auth: bearer
      prometheus_token: ${PROM_PROD_TOKEN}
  projects:
    - name: argo-cd
      repository: argoproj/argo-cd
      detection_mode: workload
      workload_namespace: argocd
      workload_name: argocd-server
      deployments: {development: {}, production: {}}
  webhooks:
    - name: slack
      kind: slack
      url: ${SLACK_WEBHOOK_URL}
```

The chart creates the workload (StatefulSet or Deployment, see below), Service, Secret, the
seed ConfigMap, the [frontend](#frontend-ui-in-its-own-deployment) and the Ingress (both on by
default) and, optionally, ServiceMonitor, PrometheusRule, NetworkPolicies and the dashboard
ConfigMap.

The UI/API requires Basic Auth by default (`auth.enabled: true`). Without `auth.password` or
`auth.existingSecret`, the chart generates a random password in the Secret (kept across
upgrades); the command to read it shows up in the `helm install` notes. Use TLS on the Ingress
(`ingress.tls`, `ingress.ingressRoute.tls` or the Gateway's HTTPS listener): the password goes in
every request. For SSO, see [SSO login (OIDC / Dex)](authentication.md#sso-login-oidc--dex) (`auth.oidc`).

### Ingress, IngressRoute or HTTPRoute

`ingress.type` picks how the UI is exposed (with `ingress.enabled: true`); `ingress.hosts`
(`Prefix` or `Exact` paths) and `ingress.annotations` apply to all three:

| `ingress.type` | Resource | Specific values |
|---|---|---|
| `ingress` (default) | `networking.k8s.io/v1` Ingress | `ingress.className`, `ingress.tls` |
| `ingressroute` | Traefik `traefik.io/v1alpha1` IngressRoute | `ingress.ingressRoute.entryPoints`, `.middlewares`, `.tls` (e.g. `{secretName: cw-tls}` or `{certResolver: letsencrypt}`) |
| `httproute` | Gateway API `gateway.networking.k8s.io/v1` HTTPRoute | `ingress.httpRoute.parentRefs` (required; TLS is set on the Gateway listener) |

```yaml
ingress:
  enabled: true
  type: httproute
  hosts:
    - host: changelog-watcher.example.com
      paths: [{path: /, pathType: Prefix}]
  httpRoute:
    parentRefs: [{name: public, namespace: gateway-system, sectionName: https}]
```

- Ingress controller annotations (`traefik.ingress.kubernetes.io/*`, `cert-manager.io/*`) don't
  apply to IngressRoute or HTTPRoute: set entry points, TLS and middlewares in
  `ingress.ingressRoute`, and TLS on the Gateway.
- IngressRoute: set `entryPoints` (e.g. `[websecure]`) with `tls`; empty means every Traefik entry
  point, plain HTTP included. Traefik's `PathPrefix` is a string prefix (`/api` also matches
  `/apiary`).
- HTTPRoute: point `sectionName` (or `port`) at the HTTPS listener, otherwise the route also binds
  to HTTP listeners. Each host gets its own HTTPRoute with its paths.
- Both accept only `Prefix`/`Exact` paths, and hosts/paths can't contain backticks.

### NetworkPolicies

For clusters that block traffic by default, there are three independent flags (all off
by default):

| Flag | Allows |
|---|---|
| `networkPolicy.frontend.enabled` | frontend <-> backend: backend ingress from the frontend pods and frontend egress to the backend (needs `frontend.enabled`) |
| `networkPolicy.prometheus.enabled` | ingress from the Prometheus namespace (`/metrics` scrape) and egress to it (queries, port `9090` by default) |
| `networkPolicy.internet.enabled` | egress to the public internet (`0.0.0.0/0` minus the private networks (RFC 1918) and link-local/cloud metadata `169.254.0.0/16` in `except`): release sources, webhooks and external Prometheus/Thanos |

> **The chart does not allow DNS.** All three flags restrict egress: with any of them on, another
> policy of your cluster must allow DNS, otherwise names do not resolve (with `frontend` on, its
> nginx does not even start). **Upgrading with any of them already on:** earlier charts allowed
> port 53, so make sure that policy exists first.

```yaml
networkPolicy:
  frontend:
    enabled: true
  prometheus:
    enabled: true
    namespaceSelector: {matchLabels: {kubernetes.io/metadata.name: monitoring}}
    allowIngressFrom:                  # who else reaches the UI, e.g. the ingress controller
      - namespaceSelector: {matchLabels: {kubernetes.io/metadata.name: ingress-nginx}}
  internet:
    enabled: true
```

> With `networkPolicy.prometheus` on, the backend pod only accepts connections from Prometheus, the
> frontend pods and `allowIngressFrom`: with `frontend.enabled=false`, without the ingress
> controller there, the API is unreachable through the Ingress.
>
> `networkPolicy.frontend` also restricts the backend's ingress: on its own, a direct Prometheus
> scrape of `/metrics` and any other direct access to the backend (e.g. an Ingress of yours
> pointing at it) are blocked unless `networkPolicy.prometheus` or another policy allows them.

The database is always SQLite (external databases are not supported) and the mode is chosen in
`persistence.type`:

| `persistence.type` | Workload | Data when the pod restarts |
|---|---|---|
| `pvc` (default) | StatefulSet with a PVC on `/data` (`1Gi`, StorageClass `gp3`) | **kept** |
| `inMemory` | Deployment without a volume | **lost**: the state goes back to the `seed` only; what was done in the UI, history and reports are gone |

Use `inMemory` for tests only (it is what `values-kind.yaml` uses). The PVC survives a
`helm uninstall`; its size/StorageClass cannot change once created (the StatefulSet's
`volumeClaimTemplates` is immutable), so edit the PVC directly to grow it. To use an existing
PVC, set `persistence.existingClaim`.

> The scheduler (refresh and report) and SQLite run inside the process, so the chart always
> creates **1 replica**.

### Frontend (UI in its own Deployment)

The UI runs in its own Deployment (`<release>-frontend`, unprivileged nginx, image
`ghcr.io/andresantiiago/changelog-watcher-frontend`), so a UI-only change does not restart the
backend (scheduler and SQLite). It is on by default; the backend serves only `/api`, `/auth`,
`/metrics` and `/docs`, so `frontend.enabled: false` leaves the API without a UI. With the Ingress
on, it then also needs `metrics.token`, since the backend's `/metrics` would be behind the Ingress.

```yaml
frontend:
  enabled: true
  replicas: 1
```

- nginx serves `/` and `/static/` and proxies **every other path** (`/api`, `/docs`,
  `/openapi.json`, `/healthz`...) to the backend Service, except `/metrics` (404: the
  ServiceMonitor scrapes the backend directly). The Ingress points at the
  frontend Service, and a port-forward to it is enough without an Ingress:
  `kubectl -n changelog-watcher port-forward svc/changelog-watcher-frontend 8080:80`. The UI
  calls the API on its own origin, so there is no CORS.
- The UI asks for the same Basic Auth as the API: nginx checks each request against the backend
  (`auth_request`) before serving the files.
- Headers: `Content-Security-Policy` (UI only), `X-Content-Type-Options`, `X-Frame-Options`
  and `Referrer-Policy: same-origin` on every response; the UI files are revalidated on every
  load (`no-cache` + ETag, since the file names carry no hash). Probes use `/frontend-healthz`,
  answered by nginx alone.
- The frontend image is released with the chart: its default tag is the chart version
  (`frontend.image.tag`), see [Versioning and releases](development.md#versioning-and-releases).
- The chart does not restrict ingress to the frontend: any pod can reach the UI/API through it
  (still authenticated). With `networkPolicy.frontend` or `networkPolicy.prometheus` on, the chart
  lets the frontend pods reach the backend, so the ingress controller only needs to reach the
  frontend. Under a default-deny egress, turn on `networkPolicy.frontend` (and allow DNS with your
  own policy); under a default-deny ingress, add your own policy for the traffic to the frontend.

### Images, pod labels and annotations

Both images come from `global.image` (`ghcr.io` + `andresantiiago/changelog-watcher`; the
frontend adds `-frontend`). `image.registry`/`image.repository` (backend) and
`frontend.image.registry`/`frontend.image.repository` override them; tags default to the
chart's `appVersion` (backend) and `version` (frontend). Pod labels and annotations go in
`global.*` (every pod) and `backend.*`/`frontend.*`; the component wins on the same key, and the
selector labels (`app.kubernetes.io/name`, `app.kubernetes.io/instance`) are never overridden.
**Breaking (upgrades):** the root `podLabels`/`podAnnotations` no longer exist (use `backend.*`),
`image.repository` no longer includes the registry (move it to `image.registry`), `frontend` and
`ingress` are on by default, and an Ingress needs authentication. Old keys, a registry inside
`image.repository` and an Ingress without auth fail the render with a message.

```yaml
global:
  image:
    registry: registry.example.com       # mirror of both images
  podLabels: {team: platform}
backend:
  podAnnotations: {backup.velero.io/backup-volumes: data}
frontend:
  podLabels: {tier: web}
```

## Local kind cluster (local image)

Builds both images, loads them into the kind node and installs with
[`charts/values-kind.yaml`](../charts/values-kind.yaml) (the cluster's own Prometheus, local
images, `pullPolicy: Never`, Ingress via Traefik):

```bash
make build kind-load KIND_CLUSTER=lab   # your kind cluster name
helm upgrade --install changelog-watcher charts/changelog-watcher \
  -n changelog-watcher --create-namespace -f charts/values-kind.yaml
kubectl -n changelog-watcher port-forward svc/changelog-watcher-frontend 8080:80   # http://localhost:8080
```

After changing the code: rerun `make build kind-load`, and restart with
`kubectl -n changelog-watcher rollout restart deploy/changelog-watcher` (backend) or
`deploy/changelog-watcher-frontend` (UI).
