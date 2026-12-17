# Authentication

🇺🇸 English · 🇧🇷 [Português](authentication.pt-BR.md)

[← Documentation](README.md)

## SSO login (OIDC / Dex)

Besides Basic Auth, the UI can sign users in through an OIDC provider (Authorization Code with
PKCE). Tested against [Dex](https://dexidp.io); any provider with
`/.well-known/openid-configuration` should work.

- Opening the UI without a session redirects to the provider; API calls without a session get
  `401` (no redirect). The session is a signed cookie (`HttpOnly`, `Secure`, `SameSite=Lax`)
  valid for `SESSION_MAX_AGE_HOURS`, so the UI must be served over HTTPS.
- Members of `OIDC_EDITOR_GROUPS` can change everything; members of `OIDC_VIEWER_GROUPS` only
  read (any method other than `GET`/`HEAD`/`OPTIONS` gets `403`, and the UI hides the editing
  buttons). Anyone else is refused after the login.
- *Sign out* (top bar) ends the local session and, if the provider publishes an
  `end_session_endpoint`, its session too (Dex has none: only the local session ends). That
  redirect sends `client_id`, not `id_token_hint` (providers that require it keep their session).
- The session is a stateless signed cookie: signing out does not revoke copies already issued,
  they last until `SESSION_MAX_AGE_HOURS`. Rotating `SESSION_SECRET` ends every session.
- Basic Auth keeps working alongside OIDC for scripts and API clients (send the credentials
  directly: with OIDC on there is no Basic challenge). `/healthz`, `/readyz` and `/metrics`
  behave as before (`/metrics` only checks `METRICS_TOKEN`).

Static client in the Dex config (`redirectURIs` = `PUBLIC_URL` + `/auth/callback`):

```yaml
staticClients:
  - id: changelog-watcher
    name: Changelog Watcher
    secret: <long random secret>        # also in OIDC_CLIENT_SECRET
    redirectURIs:
      - https://changelog.example.com/auth/callback
```

Groups come from the Dex connector (e.g. GitHub `org:team`, LDAP groups); Dex's static
passwords have no groups. With Helm, Basic Auth stays the default and `values.yaml` ships the
`auth.oidc` block commented out: uncomment it and fill in:

```yaml
config:
  publicUrl: https://changelog.example.com
auth:
  enabled: false                 # true keeps Basic Auth too (for API clients)
  oidc:
    enabled: true
    issuerUrl: https://dex.example.com/dex
    clientId: changelog-watcher
    existingSecret: changelog-watcher-oidc   # keys OIDC_CLIENT_SECRET and SESSION_SECRET
    editorGroups: ["my-org:platform"]
    viewerGroups: ["my-org:developers"]
```

Without `existingSecret`, set `auth.oidc.clientSecret`; the chart then stores it in its Secret
and generates `SESSION_SECRET` (kept across upgrades by `lookup`). With Argo CD/GitOps or
`helm template`, `lookup` is empty and that `SESSION_SECRET` changes on every sync (logging
everyone out): use `existingSecret`, which is also required with `secrets.create=false` or
`secrets.existingSecret`. The pod must reach `issuerUrl`: with `networkPolicy.internet` on, an
in-cluster Dex (private IP) is blocked.

## Creating the tokens

Supply token values through environment variables or a Kubernetes Secret. For a Prometheus token
used as `${NAME}` in the UI or seed, bind that variable to the Prometheus HTTPS origin.
[Outbound configuration](configuration.md#outbound-integrations)

**`GITHUB_TOKEN`** — avoids the API limit of 60 requests/hour and allows reading private
repositories.

1. GitHub → *Settings* → *Developer settings* → *Personal access tokens* → *Fine-grained tokens* → *Generate new token*.
2. Set an expiration and, under *Repository access*, choose *Public repositories (read-only)*.
   For private repositories, select them and grant the *Contents: Read-only* permission.
3. Copy the token (`github_pat_…`) and export `GITHUB_TOKEN`. A *classic* token without any
   scope also works for public repositories (for private ones, use the `repo` scope).
4. GitHub Enterprise: generate the token on your instance and also set `GITHUB_API_URL` (the
   token only goes to that URL; an application's `source_url` never receives it).

**`GITLAB_TOKEN`** — GitLab → *Preferences* → *Access Tokens* (or *Settings → Access Tokens* of
a project/group) with the `read_api` scope. For self-managed installations, set `GITLAB_URL`.

**Prometheus token** (*token* field of an environment with `bearer` authentication) — only
needed if Prometheus/Thanos is behind authentication. Use a read token of your infrastructure,
for example:

- Prometheus exposed through a proxy with a ServiceAccount (OpenShift, oauth2-proxy):
  `kubectl create token <serviceaccount> -n <namespace> --duration=8760h`, with read/query
  permission only.
- Managed services (Grafana Cloud, Thanos/Mimir with a gateway): the service's own read API token.

A Prometheus without authentication (e.g. kube-prometheus-stack reached inside the cluster) uses
`none` and needs no token.
