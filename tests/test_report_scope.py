import json

import httpx
import respx

from changelog_watcher.db import session_scope
from changelog_watcher.models import Deployment, Project, Release, utcnow
from changelog_watcher.report import create_report


@respx.mock
def test_manual_report_and_webhook_apply_environment_intersection(client, seeded):
    respx.route(host="testserver").pass_through()
    both = respx.post("https://hooks.example/both").mock(return_value=httpx.Response(200))
    disjoint = respx.post("https://hooks.example/disjoint").mock(return_value=httpx.Response(200))
    prod, dev = seeded["prod"]["id"], seeded["dev"]["id"]
    staging = client.post("/api/environments", json={"name": "staging"}).json()["id"]

    with session_scope() as session:
        for name, versions in [
            ("prod-only", {prod: "1.0.0"}),
            ("dev-and-prod", {dev: "2.0.0", prod: "1.0.0"}),
            ("staging-only", {staging: "1.0.0"}),
            ("release-only", {}),
        ]:
            session.add(
                Project(
                    name=name,
                    repository=f"org/{name}",
                    deployments=[Deployment(environment_id=env, manual_version=v) for env, v in versions.items()],
                    releases=[Release(tag="2.0.0", published_at=utcnow())],
                )
            )

    def hook(name, environment_ids):
        response = client.post(
            "/api/webhooks",
            json={"name": name, "url": f"https://hooks.example/{name}", "environment_ids": environment_ids},
        )
        assert response.status_code == 201

    hook("both", [dev, staging])
    hook("disjoint", [staging])
    response = client.post("/api/reports", json={"environment_ids": [dev, prod], "send": True})
    assert response.status_code == 201
    report = response.json()
    items = {item["project"]: item for item in report["data"]["new_releases"]}
    assert "staging-only" not in items and "staging-only" not in report["markdown"]
    assert "release-only" not in items
    assert items["dev-and-prod"]["level"] == "major"
    assert "prod-only" in items

    payload = json.loads(both.calls[0].request.content)
    assert "prod-only" not in payload["markdown"] and "staging-only" not in payload["markdown"]
    assert [e["id"] for e in payload["report"]["environments"]] == [dev]
    filtered = {item["project"]: item for item in payload["report"]["new_releases"]}
    assert "prod-only" not in filtered and "staging-only" not in filtered
    assert filtered["dev-and-prod"]["deployed"] == {seeded["dev"]["name"]: "2.0.0"}
    assert filtered["dev-and-prod"]["level"] == "up_to_date"

    empty = json.loads(disjoint.calls[0].request.content)["report"]
    assert empty["environments"] == [] and empty["new_releases"] == []


@respx.mock
def test_full_reports_and_webhooks_keep_release_only_projects(client, seeded):
    respx.route(host="testserver").pass_through()
    unfiltered = respx.post("https://hooks.example/all").mock(return_value=httpx.Response(200))
    explicit = respx.post("https://hooks.example/selected-all").mock(return_value=httpx.Response(200))
    all_ids = [seeded["prod"]["id"], seeded["dev"]["id"]]
    with session_scope() as session:
        session.add(
            Project(
                name="release-only",
                repository="org/release-only",
                releases=[Release(tag="1.0.0", published_at=utcnow())],
            )
        )
    for name, ids in [("all", []), ("selected-all", all_ids)]:
        response = client.post(
            "/api/webhooks", json={"name": name, "url": f"https://hooks.example/{name}", "environment_ids": ids}
        )
        assert response.status_code == 201

    for body in [{"send": True}, {"environment_ids": all_ids, "send": True}]:
        report = client.post("/api/reports", json=body).json()
        assert "release-only" in report["markdown"]
        item = next(r for r in report["data"]["new_releases"] if r["project"] == "release-only")
        assert item["deployed"] == {} and item["level"] == "unknown"
    for route in [unfiltered, explicit]:
        for call in route.calls:
            payload = json.loads(call.request.content)
            assert "release-only" in payload["markdown"]
            assert any(r["project"] == "release-only" for r in payload["report"]["new_releases"])


def test_saved_legacy_report_reads_as_generated(client, seeded):
    with session_scope() as session:
        session.add(
            Project(
                name="release-only",
                repository="org/release-only",
                releases=[Release(tag="1.0.0", published_at=utcnow())],
            )
        )
        report = create_report(session)
        original = report.data | {
            "new_releases": [
                {key: value for key, value in release.items() if key != "version_scheme"}
                for release in report.data["new_releases"]
            ]
        }
        report.data = original
        original_markdown = report.markdown
        report_id = report.id

    summary = client.get("/api/reports").json()[0]
    assert summary["new_releases"] == len(original["new_releases"])
    saved = client.get(f"/api/reports/{report_id}").json()
    assert saved["data"] == original and saved["markdown"] == original_markdown
    assert client.get(f"/api/reports/{report_id}/markdown").text == original_markdown
