import asyncio
import re

import httpx
import pytest
import respx

from changelog_watcher import prometheus as prom
from changelog_watcher.models import Deployment, Environment, Project


def _project(**kw):
    base = dict(
        name="argocd",
        detection_mode="workload",
        workload_kind="deployment",
        workload_namespace="argocd",
        workload_name="argocd-server",
        container_name="server",
        image_pattern=None,
        promql_query=None,
        image_version_pattern=None,
    )
    base.update(kw)
    return Project(**base)


ENV = Environment(
    name="prod",
    prometheus_url="http://prom:9090",
    prometheus_auth="none",
    prometheus_verify_tls=True,
    prometheus_extra_selector='cluster="prod"',
)


def test_build_query_workload():
    q = prom.build_query(_project(), None, ENV)
    assert q.startswith('kube_pod_container_info{namespace="argocd", pod=~"argocd\\\\-server-')
    assert 'container="server"' in q and 'cluster="prod"' in q


def test_build_query_overrides_and_statefulset():
    dep = Deployment(namespace_override="argo-dev", workload_name_override=None)
    q = prom.build_query(_project(workload_kind="statefulset"), dep, Environment(name="d"))
    assert 'namespace="argo-dev"' in q and '-[0-9]+"' in q


def test_build_query_image():
    q = prom.build_query(
        _project(
            detection_mode="image",
            image_pattern="quay.io/argoproj/argocd",
            workload_namespace=None,
            container_name=None,
        ),
        None,
        Environment(name="d"),
    )
    assert 'image=~"(.*/)?quay\\\\.io/argoproj/argocd(:.*|@.*)?"' in q


def test_pick_version_prefers_majority():
    series = [
        {"metric": {"image": "quay.io/argoproj/argocd:v2.9.3"}},
        {"metric": {"image": "quay.io/argoproj/argocd:v2.9.3"}},
        {"metric": {"image": "quay.io/argoproj/argocd:v2.10.0"}},
    ]
    det = prom.pick_version(series)
    assert det.version == "2.9.3"
    assert det.images["quay.io/argoproj/argocd:v2.10.0"] == 1


def test_pick_version_tie_prefers_image_named_by_release():
    series = [
        {"metric": {"image": "registry.intranet/prometheus/prometheus:v3.8.0"}},
        {"metric": {"image": "registry.intranet/thanosio/thanos:v0.40.1"}},
    ]
    assert prom.pick_version(series).version == "0.40.1"  # no hint: oldest
    assert prom.pick_version(series, prefer="kube-prometheus-stack-prometheus").version == "3.8.0"


@respx.mock
def test_detect_with_bearer(monkeypatch):
    from changelog_watcher.config import Settings

    monkeypatch.setenv("PROM_TOKEN", "s3cr3t")
    config = Settings(outbound_secret_bindings={"prometheus": {"PROM_TOKEN": "https://prom:9090"}})
    monkeypatch.setattr("changelog_watcher.config.get_settings", lambda: config)
    env = Environment(
        name="prod",
        prometheus_url="https://prom:9090",
        prometheus_auth="bearer",
        prometheus_token="${PROM_TOKEN}",
        prometheus_verify_tls=True,
    )
    route = respx.get("https://prom:9090/api/v1/query").mock(
        return_value=httpx.Response(
            200,
            json={
                "status": "success",
                "data": {
                    "resultType": "vector",
                    "result": [{"metric": {"image": "nginx:1.25.3-alpine"}, "value": [0, "1"]}],
                },
            },
        )
    )
    det = asyncio.run(prom.detect(_project(), None, env))
    assert det.version == "1.25.3"
    assert route.calls[0].request.headers["authorization"] == "Bearer s3cr3t"


@respx.mock
def test_detect_no_series():
    respx.get("http://prom:9090/api/v1/query").mock(
        return_value=httpx.Response(200, json={"status": "success", "data": {"result": []}})
    )
    env = Environment(
        name="prod", prometheus_url="http://prom:9090", prometheus_auth="none", prometheus_verify_tls=True
    )
    try:
        asyncio.run(prom.detect(_project(), None, env))
    except prom.PrometheusError as exc:
        assert "no series" in str(exc)
    else:
        raise AssertionError("expected error")


def test_build_query_helm_label_with_prefix_fallback():
    q = prom.build_query(
        _project(
            detection_mode="helm", workload_name="argocd", container_name=None, image_pattern="quay.io/argoproj/argocd"
        ),
        None,
        Environment(name="d"),
    )
    label, _, fallback = q.partition(") or ((")
    assert 'label_app_kubernetes_io_instance="argocd"' in label and "group_left()" in label
    assert 'pod=~"argocd-.+"' in fallback and "unless on()" in fallback
    assert q.count('image=~"(.*/)?quay') == 3  # the image filter applies to every branch


@respx.mock
def test_discover_groups_by_helm_release():
    def answer(request):
        q = request.url.params["query"]
        by_metric = {
            "kube_pod_container_info": [
                {
                    "namespace": "argocd",
                    "pod": "argocd-server-5d9c7b-abcde",
                    "container": "server",
                    "image": "quay.io/argoproj/argocd:v2.9.3",
                },
                {
                    "namespace": "argocd",
                    "pod": "argocd-repo-server-7f8-xyz12",
                    "container": "repo",
                    "image": "quay.io/argoproj/argocd:v2.9.3",
                },
                {"namespace": "argocd", "pod": "argocd-redis-66b-qwert", "container": "redis", "image": "redis:7.0.14"},
                {
                    "namespace": "argocd",
                    "pod": "argocd-image-updater-6c-zxcvb",
                    "container": "updater",
                    "image": "ghcr.io/argoproj-labs/argocd-image-updater:v0.12.2",
                },
                {"namespace": "argocd", "pod": "tools-0", "container": "tools", "image": "busybox:1.36"},
            ],
            "kube_pod_owner": [
                {
                    "namespace": "argocd",
                    "pod": "argocd-server-5d9c7b-abcde",
                    "owner_kind": "ReplicaSet",
                    "owner_name": "argocd-server-5d9c7b",
                },
                {
                    "namespace": "argocd",
                    "pod": "argocd-repo-server-7f8-xyz12",
                    "owner_kind": "ReplicaSet",
                    "owner_name": "argocd-repo-server-7f8",
                },
                {
                    "namespace": "argocd",
                    "pod": "argocd-redis-66b-qwert",
                    "owner_kind": "ReplicaSet",
                    "owner_name": "argocd-redis-66b",
                },
                {
                    "namespace": "argocd",
                    "pod": "argocd-image-updater-6c-zxcvb",
                    "owner_kind": "ReplicaSet",
                    "owner_name": "argocd-image-updater-6c",
                },
                {"namespace": "argocd", "pod": "tools-0", "owner_kind": "StatefulSet", "owner_name": "tools"},
            ],
            # Only the image-updater exports its instance label.
            "kube_pod_labels": [
                {
                    "namespace": "argocd",
                    "pod": "argocd-image-updater-6c-zxcvb",
                    "label_app_kubernetes_io_instance": "argocd-image-updater",
                },
            ],
            "kube_secret_info": [
                {"namespace": "argocd", "secret": "sh.helm.release.v1.argocd.v1"},
                {"namespace": "argocd", "secret": "sh.helm.release.v1.argocd.v7"},
                {"namespace": "argocd", "secret": "sh.helm.release.v1.argocd-image-updater.v2"},
            ],
        }[q.split("{", 1)[0]]
        return httpx.Response(
            200, json={"status": "success", "data": {"result": [{"metric": m, "value": [0, "1"]} for m in by_metric]}}
        )

    respx.get("http://prom:9090/api/v1/query").mock(side_effect=answer)
    env = Environment(
        name="prod", prometheus_url="http://prom:9090", prometheus_auth="none", prometheus_verify_tls=True
    )
    groups = {g["release"] or g["workloads"][0]["name"]: g for g in asyncio.run(prom.discover(env, "argocd"))}

    assert set(groups) == {"argocd", "argocd-image-updater", "tools"}
    argo = groups["argocd"]
    assert argo["helm"] and argo["revision"] == 7
    assert [w["name"] for w in argo["workloads"]] == ["argocd-redis", "argocd-repo-server", "argocd-server"]
    assert argo["version"] == "2.9.3"  # majority image wins over redis
    # Two images (argocd + redis): one component each, named after its own Deployment.
    assert argo["components"][0]["suggestion"] == {
        "name": "argocd-server",
        "detection_mode": "workload",
        "workload_kind": "deployment",
        "workload_name": "argocd-server",
        "workload_namespace": "argocd",
        "source_type": "github_releases",
        "repository": "",
    }
    assert [c["repository"] for c in argo["components"]] == ["quay.io/argoproj/argocd", "redis"]
    redis = argo["components"][1]["suggestion"]
    assert redis["name"] == redis["workload_name"] == "argocd-redis" and redis["detection_mode"] == "workload"
    assert groups["argocd-image-updater"]["parent"] is None  # a Helm release of its own
    updater = groups["argocd-image-updater"]["components"][0]
    assert updater["suggestion"]["repository"] == "argoproj-labs/argocd-image-updater"
    tools = groups["tools"]
    (comp,) = tools["components"]
    assert not tools["helm"] and comp["suggestion"]["detection_mode"] == "workload"
    assert comp["suggestion"]["workload_kind"] == "statefulset"
    assert "image_pattern" not in comp["suggestion"]


def _answer(by_metric):
    def answer(request):
        series = by_metric.get(request.url.params["query"].split("{", 1)[0], [])
        return httpx.Response(
            200, json={"status": "success", "data": {"result": [{"metric": m, "value": [0, "1"]} for m in series]}}
        )

    return answer


@respx.mock
def test_discover_splits_images_and_links_operator_pods_to_release():
    ns = "kube-monitoring"
    pod = "prometheus-kube-prometheus-stack-prometheus-0"
    op = "kube-prometheus-stack-operator-5d9c7b-abcde"
    respx.get("http://prom:9090/api/v1/query").mock(
        side_effect=_answer(
            {
                "kube_pod_container_info": [
                    {
                        "namespace": ns,
                        "pod": pod,
                        "container": "prometheus",
                        "image": "registry.intranet/prometheus/prometheus:v3.8.0",
                    },
                    {
                        "namespace": ns,
                        "pod": pod,
                        "container": "config-reloader",
                        "image": "registry.intranet/prometheus-operator/prometheus-config-reloader:v0.87.1",
                    },
                    {
                        "namespace": ns,
                        "pod": pod,
                        "container": "thanos-sidecar",
                        "image": "registry.intranet/thanosio/thanos:v0.40.1",
                    },
                    {
                        "namespace": ns,
                        "pod": op,
                        "container": "operator",
                        "image": "registry.intranet/prometheus-operator/prometheus-operator:v0.87.1",
                    },
                ],
                "kube_pod_owner": [
                    {
                        "namespace": ns,
                        "pod": pod,
                        "owner_kind": "StatefulSet",
                        "owner_name": "prometheus-kube-prometheus-stack-prometheus",
                    },
                    {
                        "namespace": ns,
                        "pod": op,
                        "owner_kind": "ReplicaSet",
                        "owner_name": "kube-prometheus-stack-operator-5d9c7b",
                    },
                ],
                # The operator labels the Prometheus pods with the Prometheus CR name, not the Helm release.
                "kube_pod_labels": [
                    {
                        "namespace": ns,
                        "pod": pod,
                        "label_app_kubernetes_io_instance": "kube-prometheus-stack-prometheus",
                    },
                    {
                        "namespace": ns,
                        "pod": op,
                        "label_app_kubernetes_io_instance": "kube-prometheus-stack",
                        "label_helm_sh_chart": "kube-prometheus-stack-79.0.0",
                    },
                ],
                "kube_secret_info": [{"namespace": ns, "secret": "sh.helm.release.v1.kube-prometheus-stack.v3"}],
            }
        )
    )
    env = Environment(
        name="prod", prometheus_url="http://prom:9090", prometheus_auth="none", prometheus_verify_tls=True
    )
    projects = [
        # Already tracked: the thanos sidecar, pinned by image; and an older unpinned project (picks the main image).
        Project(
            id=1,
            name="thanos",
            detection_mode="helm",
            workload_namespace=ns,
            workload_name="kube-prometheus-stack-prometheus",
            image_pattern="registry.intranet/thanosio/thanos",
        ),
        Project(
            id=2,
            name="prometheus",
            detection_mode="helm",
            workload_namespace=ns,
            workload_name="kube-prometheus-stack-prometheus",
        ),
    ]
    out = asyncio.run(prom.discover(env, ns, projects))

    assert [g["release"] for g in out] == ["kube-prometheus-stack", "kube-prometheus-stack-prometheus"]
    stack, prom_group = out
    assert stack["helm"] and stack["parent"] is None and stack["chart"] == "kube-prometheus-stack-79.0.0"
    assert not prom_group["helm"] and prom_group["parent"] == "kube-prometheus-stack"
    comps = {c["repository"].rsplit("/", 1)[-1]: c for c in prom_group["components"]}
    assert prom_group["components"][0] is comps["prometheus"]  # named after the group, not the oldest tag
    assert prom_group["version"] == "3.8.0"
    assert comps["prometheus"]["suggestion"]["name"] == "prometheus-kube-prometheus-stack-prometheus"
    assert comps["thanos"]["suggestion"] == {
        "name": "prometheus-kube-prometheus-stack-prometheus (thanos)",
        "detection_mode": "workload",
        "workload_kind": "statefulset",
        "workload_name": "prometheus-kube-prometheus-stack-prometheus",
        "container_name": "thanos-sidecar",
        "workload_namespace": ns,
        "source_type": "github_releases",
        "repository": "",
    }
    assert comps["thanos"]["version"] == "0.40.1"
    assert comps["thanos"]["containers"] == [
        {
            "kind": "statefulset",
            "workload": "prometheus-kube-prometheus-stack-prometheus",
            "container": "thanos-sidecar",
        }
    ]
    assert comps["thanos"]["project"] == {"id": 1, "name": "thanos"}
    assert comps["prometheus"]["project"] == {"id": 2, "name": "prometheus"}
    assert comps["prometheus-config-reloader"]["project"] is None
    assert prom_group["components"][0]["project"] == {"id": 2, "name": "prometheus"}


@respx.mock
def test_discovered_suggestion_detects_where_the_helm_release_query_finds_nothing():
    """Release "prod-myapp" runs "myapp-api-*" pods and the instance-label join returns nothing at
    query time (e.g. Thanos): the release name selects no series, the Deployment name does."""
    ns, pod = "apps", "myapp-api-5d9c7b-abcde"
    series = [{"namespace": ns, "pod": pod, "container": "api", "image": "ghcr.io/acme/myapp:1.4.0"}]
    discovery = _answer(
        {
            "kube_pod_container_info": series,
            "kube_pod_owner": [
                {"namespace": ns, "pod": pod, "owner_kind": "ReplicaSet", "owner_name": "myapp-api-5d9c7b"}
            ],
            "kube_pod_labels": [{"namespace": ns, "pod": pod, "label_app_kubernetes_io_instance": "prod-myapp"}],
            "kube_secret_info": [{"namespace": ns, "secret": "sh.helm.release.v1.prod-myapp.v1"}],
        }
    )

    def answer(request):
        q = request.url.params["query"]
        if not (m := re.search(r'pod=~"(.+?)"', q)):
            return discovery(request)
        rx = m.group(1).replace("\\\\", "\\")  # only the pod regex selects (the join finds nothing)
        hits = [s for s in series if re.fullmatch(rx, s["pod"])]
        return httpx.Response(
            200, json={"status": "success", "data": {"result": [{"metric": s, "value": [0, "1"]} for s in hits]}}
        )

    respx.get("http://prom:9090/api/v1/query").mock(side_effect=answer)
    env = Environment(
        name="prod", prometheus_url="http://prom:9090", prometheus_auth="none", prometheus_verify_tls=True
    )
    (g,) = asyncio.run(prom.discover(env, ns))
    assert g["release"] == "prod-myapp"
    sg = g["components"][0]["suggestion"]
    assert (sg["name"], sg["detection_mode"], sg["workload_kind"], sg["workload_name"]) == (
        "myapp-api",
        "workload",
        "deployment",
        "myapp-api",
    )

    helm = Project(name="prod-myapp", detection_mode="helm", workload_namespace=ns, workload_name="prod-myapp")
    with pytest.raises(prom.PrometheusError, match="no series"):
        asyncio.run(prom.detect(helm, None, env))
    fields = {k: v for k, v in sg.items() if k not in ("source_type", "repository")}
    assert asyncio.run(prom.detect(Project(**fields), None, env)).version == "1.4.0"


@respx.mock
def test_discover_workload_with_sidecars_pins_container():
    respx.get("http://prom:9090/api/v1/query").mock(
        side_effect=_answer(
            {
                "kube_pod_container_info": [
                    {
                        "namespace": "apps",
                        "pod": "api-7f8-xyz12",
                        "container": "api",
                        "image": "ghcr.io/acme/api:1.4.0",
                    },
                    {
                        "namespace": "apps",
                        "pod": "api-7f8-xyz12",
                        "container": "proxy",
                        "image": "envoyproxy/envoy:v1.31.0",
                    },
                ],
                "kube_pod_owner": [
                    {"namespace": "apps", "pod": "api-7f8-xyz12", "owner_kind": "ReplicaSet", "owner_name": "api-7f8"}
                ],
            }
        )
    )
    env = Environment(
        name="prod", prometheus_url="http://prom:9090", prometheus_auth="none", prometheus_verify_tls=True
    )
    projects = [
        Project(
            id=5,
            name="api",
            detection_mode="workload",
            workload_kind="deployment",
            workload_namespace="apps",
            workload_name="api",
            container_name="proxy",
        )
    ]
    (g,) = asyncio.run(prom.discover(env, "apps", projects))
    api, envoy = g["components"]
    assert api["repository"] == "ghcr.io/acme/api" and api["suggestion"]["container_name"] == "api"
    assert api["suggestion"]["repository"] == "acme/api" and api["project"] is None
    assert envoy["suggestion"]["container_name"] == "proxy" and envoy["suggestion"]["name"] == "api (envoy)"
    assert envoy["project"] == {"id": 5, "name": "api"}


@respx.mock
def test_instant_query_non_json_is_prometheus_error():
    respx.get("http://prom:9090/api/v1/query").mock(return_value=httpx.Response(200, text="<html>login</html>"))
    env = Environment(
        name="prod", prometheus_url="http://prom:9090", prometheus_auth="none", prometheus_verify_tls=True
    )
    try:
        asyncio.run(prom.instant_query(env, "up"))
    except prom.PrometheusError as exc:
        assert "invalid" in str(exc)
    else:
        raise AssertionError("expected error")


def test_suggest_picks_the_same_workload_whatever_the_series_order():
    workloads = [
        {"kind": "pod", "name": "debug", "containers": ["argocd"]},
        {"kind": "deployment", "name": "argocd-repo-server", "containers": ["repo-server"]},
        {"kind": "deployment", "name": "argocd-server", "containers": ["server"]},
    ]
    refs = [{"kind": w["kind"], "workload": w["name"], "container": w["containers"][0]} for w in workloads]
    group = {"namespace": "argocd", "release": "argocd", "workloads": workloads}
    for containers in (refs, refs[::-1]):
        sg = prom._suggest(group, {"repository": "quay.io/argoproj/argocd", "containers": containers})
        assert (sg["detection_mode"], sg["workload_kind"], sg["workload_name"]) == (
            "workload",
            "deployment",
            "argocd-server",
        )


CILIUM = "quay.io/cilium/cilium:v1.19.5@sha256:20fbb000"


@pytest.mark.parametrize("image", ["sha256:20fbb000", "quay.io/cilium/cilium@sha256:20fbb000", None])
def test_pick_version_takes_tag_from_image_spec(image):
    det = prom.pick_version([{"metric": {"image": image, "image_spec": CILIUM}}])
    assert (det.image, det.version) == (CILIUM, "1.19.5")


def test_pick_version_keeps_tagged_image_over_image_spec():
    det = prom.pick_version([{"metric": {"image": "nginx:1.25.0", "image_spec": "nginx:1.24.0"}}])
    assert det.version == "1.25.0"


def test_pick_version_never_reports_a_bare_digest():
    det = prom.pick_version([{"metric": {"image": "sha256:20fbb000"}}])
    assert (det.image, det.version, det.images) == (None, None, {})


def test_image_matchers_also_match_image_spec_of_a_bare_digest():
    spec = 'image=~"sha256:.*", image_spec=~"(.*/)?quay\\\\.io/cilium/cilium(:.*|@.*)?"'
    kw = dict(image_pattern="quay.io/cilium/cilium", container_name=None, workload_name="cilium")
    image = prom.build_query(_project(detection_mode="image", **kw), None, Environment(name="d"))
    first, _, second = image.partition(" or ")
    assert spec not in first and spec in second and 'namespace="argocd"' in second
    helm = prom.build_query(_project(detection_mode="helm", **kw), None, Environment(name="d"))
    assert helm.count(spec) == 3
    # "or" binds looser than "*" and "unless": each pair of selectors must be parenthesised
    assert helm.startswith("((kube_pod_container_info{")
    assert re.search(r"\}\) \* on\(namespace, pod\) group_left\(\)", helm)
    assert re.search(r"\}\) unless on\(\) \(kube_pod_container_info", helm)


@respx.mock
def test_discover_takes_image_from_image_spec_and_skips_bare_digests():
    ns = "kube-system"
    series = [
        {
            "namespace": ns,
            "pod": "cilium-abcde",
            "container": "agent",
            "image": "sha256:20fbb000",
            "image_spec": CILIUM,
        },
        {"namespace": ns, "pod": "ghost-abcde", "container": "ghost", "image": "sha256:dead"},
    ]
    respx.get("http://prom:9090/api/v1/query").mock(side_effect=_answer({"kube_pod_container_info": series}))
    tracked = _project(
        id=1, detection_mode="image", image_pattern="quay.io/cilium/cilium", workload_namespace=ns, container_name=None
    )
    (group,) = asyncio.run(prom.discover(ENV, projects=[tracked]))
    assert (group["image"], group["version"]) == (CILIUM, "1.19.5")
    assert group["components"][0]["project"] == {"id": 1, "name": "argocd"}


@respx.mock
def test_discover_links_project_by_image_when_the_tag_comes_from_image_spec():
    # containerd normalizes the name in ``image``; ``image_spec`` keeps the short one from the manifest
    series = [
        {
            "namespace": "web",
            "pod": "nginx-0",
            "container": "nginx",
            "image": "docker.io/library/nginx@sha256:20fbb000",
            "image_spec": "nginx:1.25.3@sha256:20fbb000",
        }
    ]
    respx.get("http://prom:9090/api/v1/query").mock(side_effect=_answer({"kube_pod_container_info": series}))
    tracked = _project(
        id=1,
        detection_mode="image",
        image_pattern="docker.io/library/nginx",
        workload_namespace="web",
        container_name=None,
    )
    (group,) = asyncio.run(prom.discover(ENV, projects=[tracked]))
    assert group["version"] == "1.25.3"
    assert group["components"][0]["project"] == {"id": 1, "name": "argocd"}
