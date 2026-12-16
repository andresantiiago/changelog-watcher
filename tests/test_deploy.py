"""Consistency checks for the deployment artifacts (Grafana dashboard / Helm chart / frontend)."""

import base64
import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
DASH = ROOT / "charts/changelog-watcher/dashboards/changelog-watcher.json"


def test_dashboard_metrics_exist(client, seeded):
    from changelog_watcher.refresh import run_refresh  # noqa: F401  (registers refresh metrics)

    exposed = set(re.findall(r"^# TYPE (\w+) ", client.get("/metrics").text, re.M))
    exposed |= {f"{m}_sum" for m in exposed} | {f"{m}_count" for m in exposed}
    dash = json.loads(DASH.read_text())

    def metrics(panels, acc):
        for p in panels:
            metrics(p.get("panels", []), acc)
            for t in p.get("targets", []):
                acc.update(re.findall(r"changelog_watcher_\w+", t["expr"]))
        return acc

    used = metrics(dash["panels"], set())
    assert used, "no metrics found in dashboard"
    missing = used - exposed
    assert not missing, f"dashboard uses metrics not exposed: {missing}"
    ids = [p["id"] for p in dash["panels"]]
    assert len(ids) == len(set(ids))


def test_example_config_loads(client):
    from changelog_watcher.db import session_scope
    from changelog_watcher.seed import load_seed

    with session_scope() as s:
        stats = load_seed(s, str(ROOT / "config.example.yaml"))
    assert stats == {"environments": 2, "projects": 6, "webhooks": 2}
    projects = {p["name"]: p for p in client.get("/api/projects").json()}
    assert projects["postgres"]["version_scheme"] == "major_patch"
    assert projects["my-api"]["deployments"][0]["manual_version"] == "2.3.1"


def test_frontend_csp_allows_the_inline_scripts():
    """Editing index.html's inline script must update the sha256 in the frontend's CSP."""
    html = (ROOT / "frontend/static/index.html").read_text()
    conf = (ROOT / "frontend/default.conf.template").read_text()
    for script in re.findall(r"<script>(.*?)</script>", html, re.S):
        digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
        assert f"'sha256-{digest}'" in conf


@pytest.mark.skipif(not shutil.which("helm"), reason="helm is not installed")
def test_kind_allows_its_seeded_prometheus_origin():
    values = ROOT / "charts/values-kind.yaml"
    seed_environment = yaml.safe_load(values.read_text())["seed"]["environments"][0]
    rendered = subprocess.run(
        [
            "helm",
            "template",
            "test",
            str(ROOT / "charts/changelog-watcher"),
            "-f",
            str(values),
            "--show-only",
            "templates/workload.yaml",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    workload = yaml.safe_load(rendered.stdout)
    backend = workload["spec"]["template"]["spec"]["containers"][0]
    origins = next(var["value"] for var in backend["env"] if var["name"] == "OUTBOUND_PRIVATE_ORIGINS").split(",")
    assert seed_environment["prometheus_url"] in origins


@pytest.mark.skipif(not shutil.which("helm"), reason="helm is not installed")
def test_helm_frontend_version_and_routes(tmp_path):
    chart = tmp_path / "chart"
    shutil.copytree(ROOT / "charts/changelog-watcher", chart)
    metadata = chart / "Chart.yaml"
    metadata.write_text(re.sub(r"^version: .*$", "version: v2.0.0", metadata.read_text(), flags=re.M))
    rendered = subprocess.run(
        [
            "helm",
            "template",
            "test",
            str(chart),
            "--set",
            "ingress.type=httproute",
            "--set",
            "ingress.httpRoute.parentRefs[0].name=gateway",
            "--set",
            "ingress.hosts[0].host=a.example.com",
            "--set",
            "ingress.hosts[0].paths[0].path=/a",
            "--set",
            "ingress.hosts[0].paths[0].pathType=Prefix",
            "--set",
            "ingress.hosts[1].host=b.example.com",
            "--set",
            "ingress.hosts[1].paths[0].path=/b",
            "--set",
            "ingress.hosts[1].paths[0].pathType=Prefix",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    documents = [doc for doc in yaml.safe_load_all(rendered.stdout) if doc]
    frontend = next(
        doc for doc in documents if doc["kind"] == "Deployment" and doc["metadata"]["name"].endswith("-frontend")
    )
    assert frontend["spec"]["template"]["spec"]["containers"][0]["image"].endswith(":v2.0.0")
    routes = [doc for doc in documents if doc["kind"] == "HTTPRoute"]
    assert {
        route["spec"]["hostnames"][0]: route["spec"]["rules"][0]["matches"][0]["path"]["value"] for route in routes
    } == {"a.example.com": "/a", "b.example.com": "/b"}

    def api_only(*extra):
        args = ["helm", "template", "test", str(chart), "--set", "frontend.enabled=false", *extra]
        return subprocess.run(args, capture_output=True, text=True)

    rendered = api_only("--set", "metrics.token=x")
    assert rendered.returncode == 0, rendered.stderr
    ingress = next(doc for doc in yaml.safe_load_all(rendered.stdout) if doc and doc["kind"] == "Ingress")
    backend = ingress["spec"]["rules"][0]["http"]["paths"][0]["backend"]["service"]["name"]
    assert backend == "test-changelog-watcher"
    # the Ingress would expose the backend's /metrics: refuse it unless a token is set or the Secret isn't ours
    no_token = api_only()
    assert no_token.returncode != 0
    assert "exposes the backend's /metrics" in no_token.stderr
    assert api_only("--set", "secrets.existingSecret=foo").returncode == 0
