# Version detection

🇺🇸 English · 🇧🇷 [Português](detection.pt-BR.md)

[← Documentation](README.md)

## Version detection via Prometheus

Requires [kube-state-metrics](https://github.com/kubernetes/kube-state-metrics), which
exposes `kube_pod_container_info{namespace, pod, container, image, image_spec}`.

For `tag@digest` references, `image` can be a bare `sha256:...` (or lack the tag). In that
case the declared reference in `image_spec` is used, and the image filter of the `image` and
`helm` modes matches it too. A bare digest is never reported as a version.

| Mode | Configuration | Generated query |
|---|---|---|
| `workload` | kind, namespace, name, container (optional) | `kube_pod_container_info{namespace="argocd", pod=~"argocd-server-[a-z0-9]{1,10}-[a-z0-9]{5}", container="server"}` |
| `helm` | namespace and release name; image (optional) picks which image sets the version (only when chosen explicitly; discovery suggests `workload`) | pods with `app.kubernetes.io/instance=<release>` (`kube_pod_labels`); without that label, `<release>-*` pods |
| `image` | image repository (or regex) and optional namespace | `kube_pod_container_info{image=~"(.*/)?quay\.io/jetstack/cert-manager-controller(:.*\|@.*)?"}` (plus the same on `image_spec` for bare-digest `image`) |
| `query` | free PromQL; the series need the `image` (or `version`) label | `{namespace}` and `{name}` are replaced |

The image tag becomes the version (`quay.io/argoproj/argocd:v2.9.3` → `2.9.3`). During a
rollout the image with more pods wins. Namespace and workload name can be overridden per
environment, and the environment's **extra selector** (e.g. `cluster="prod"`) lets you use a
Thanos/Mimir with several clusters.

The **Test detection** button, on the application page, shows the query and the result
without saving anything.

### Without Prometheus: Kubernetes API, Argo CD and Flux

Per environment, the **Version source** of an application can also be `Kubernetes API`, `Argo CD`
or `Flux`. They read the cluster the app itself runs in (in-cluster ServiceAccount token, read-only),
so they need no Prometheus; the application's **detection mode** must be `workload` (to show the
fields) and its **Namespace**/**name** (overridable per environment) point to the object:

| Version source | Reads | Version |
|---|---|---|
| `kubernetes` | Deployment/StatefulSet/DaemonSet (**Workload type**) | tag of the image of the **Container** (optional when there is only one, or one is named like the workload) |
| `argocd` | `Application` (`argoproj.io/v1alpha1`) | first exact version among the last `status.history` entry (its `revision(s)`, then its `source(s)[].targetRevision`, e.g. a Git tag), or, with no history yet, `spec.source(s)[].targetRevision`, then `status.sync.revision(s)`; Helm chart sources first |
| `flux` | `HelmRelease` (`helm.toolkit.fluxcd.io/v2`) | chart version of the last deployed release (`status.history`), else `spec.chart.spec.version` |

Ranges (`1.2.*`), branches and commits are skipped. The **Version pattern** regex also applies.
A ServiceAccount with read-only RBAC is needed: `rbac.create=true` in the Helm chart (a ClusterRole,
or Roles in the `rbac.namespaces` listed). Prefer listing the namespaces: the ClusterRole lets the
pod read workload specs and Argo CD/Flux Helm values in every namespace, and those often hold
plain-text secrets. Errors (not found, no permission, not in a cluster...) show up as the
deployment's detection error, and **Test detection** works the same way. With NetworkPolicies
enabled, also allow the egress to the API server.

### Helm releases and cluster discovery

Charts that create several Deployments (Argo CD: server, repo-server, controller, redis…)
become **one application** with the `helm` mode: the version is the image used by most pods of
the release, and on a tie the image named after the release (use **Image** to pin which one,
e.g. `quay.io/argoproj/argocd`, when the release runs third-party images or sidecars).

The **Discover in the cluster** screen queries a namespace (or the whole cluster) and shows the
workloads grouped by release:

- releases come from Helm's storage Secrets (`sh.helm.release.v1.<release>.v<rev>`, metric
  `kube_secret_info`, exported by default);
- each pod joins the release through the `app.kubernetes.io/instance` label or, without it,
  through its name prefix. To use the label (and see `helm.sh/chart`), enable in
  kube-state-metrics:
  `--metric-labels-allowlist=pods=[app.kubernetes.io/instance,helm.sh/chart]`;
- each different **image** of the group can be monitored as its own application (e.g. the
  Prometheus StatefulSet of `kube-prometheus-stack` runs `prometheus`,
  `prometheus-config-reloader` and `thanos`): the suggestion uses the `workload` mode with the
  name and kind of the Deployment/StatefulSet/DaemonSet running the image (never the release
  name, which may match neither pod names nor labels), pins **Container** when its pods run
  several containers, and the screen shows which application already monitors each image
  (`helm` projects included). The main image of the group is the one of most pods; on a tie,
  the one named after the release/workload (`kube-prometheus-stack-prometheus` → `prometheus`);
- groups that are not a Helm release, but belong to one, show up right below it as **part of
  &lt;release&gt;**: pods created by an operator with their own instance label
  (`kube-prometheus-stack-prometheus`, `…-alertmanager`) and whose name starts with the
  release, or pods with an `app.kubernetes.io/part-of`/`release` label pointing to it (add
  these labels to the allowlist above to use them). Subchart workloads show their own
  `helm.sh/chart`.

![kube-prometheus-stack discovery: one row per image and the operator releases linked to the Helm release](discover.png)

**Monitor** opens the form already filled in; set where the releases come from: a
GitHub/GitLab repository, a CHANGELOG, a Helm repository or the URL of a **web page**
(`webpage` source: every version found in the text becomes a release; use the **tag pattern**
to ignore versions of other software mentioned on the page and the **CHANGELOG URL** to bring
notes and dates).

Without a repository, the form **suggests the most likely sources** (the **suggest source**
link, automatic when coming from discovery). Click one of them to fill in the form. The
suggestions come, in this order, from:

1. the image's `org.opencontainers.image.source` label, read from the registry with an
   anonymous pull: the official repository, when the image publishes it. Only public
   registries are queried (Docker Hub, ghcr.io, quay.io, gcr.io, registry.k8s.io,
   public.ecr.aws, mcr.microsoft.com, registry.gitlab.com, docker.elastic.co), so the API does
   not reach hosts of the internal network;
2. an internal registry image (e.g. `registry.intranet/nginx:1.30.0`): looks up the public image
   it mirrors, with the same tag (or digest), and uses its label or the Docker Hub / Quay.io / ghcr.io image. Tries,
   in this order: the original registry when it is in the path
   (`harbor.corp/proxy/quay.io/org/app` → `quay.io/org/app`), `ghcr.io` and Docker Hub with the
   last two path segments, and the Docker Hub images with the same name that are official or
   have at least 100k pulls;
3. an image on `ghcr.io` → the GitHub repository with the same name;
4. [Artifact Hub](https://artifacthub.io): Helm repositories with a chart of the same name,
   compared by `appVersion` (official or with at least 5 stars);
5. the image on Docker Hub (`dockerhub` source), quay.io (`quay` source) or ghcr.io (`ghcr`
   source, nested paths such as `org/repo/image` included);
6. a GitHub search for repositories with the same name and at least 50 stars, by stars (use
   `GITHUB_TOKEN` to avoid the limit of 10 unauthenticated searches/min).

Artifact Hub and GitHub are searched by chart name (`helm.sh/chart` label), image name and
application name, in this order: the image name tells what actually runs even when the
workload has another name (`frontend` running `nginx`).

Each lookup is independent and takes at most 15 s: if one fails (no internet, private image,
API limit), fewer suggestions show up, and the failure goes to the logs (WARNING). The API is
`GET /api/suggest-source?name=&image=&chart=`.
