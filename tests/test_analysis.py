from datetime import UTC

from changelog_watcher.analysis import compute_statuses
from changelog_watcher.db import session_scope


def test_compute_statuses_environment_filter(client, seeded):
    prod = seeded["prod"]["id"]
    with session_scope() as s:
        assert len(compute_statuses(s)) == 5
        assert compute_statuses(s, []) == []  # empty filter = no environment, not "all"
        assert {st.environment_id for st in compute_statuses(s, [prod])} == {prod}
    assert len(client.get("/api/status").json()) == 5  # no query param still means all


def test_old_higher_versions_are_ignored():
    from datetime import datetime
    from types import SimpleNamespace

    from changelog_watcher.analysis import project_versions
    from changelog_watcher.models import Release

    def rel(tag, year, month=1):
        return Release(tag=tag, published_at=datetime(year, month, 1, tzinfo=UTC), prerelease=False)

    proj = SimpleNamespace(tag_pattern=None, version_scheme="semver", include_prerelease=False)
    coredns = [rel("v11.0.0", 2016), rel("v10.0.0", 2016), rel("v1.14.0", 2026), rel("v1.15.0", 2026, 10)]
    assert sorted(str(v) for v in project_versions(proj, coredns)) == ["1.14.0", "1.15.0"]
    # Old line still maintained (13.x after 14.0): kept, since newer higher versions exist.
    pg = [rel("13.0.0", 2020), rel("14.0.0", 2021), rel("13.22.0", 2025), rel("18.0.0", 2025, 9)]
    assert len(project_versions(proj, pg)) == 4
    # Major abandoned 2+ years ago while the previous one goes on: ignored.
    assert "3.0.0" not in {str(v) for v in project_versions(proj, [rel("3.0.0", 2020), rel("2.9.0", 2025)])}


def test_chart_tags_do_not_compete_with_app_tags():
    from types import SimpleNamespace

    from changelog_watcher.analysis import project_versions
    from changelog_watcher.models import Release

    def versions(tags, tag_pattern=None):
        proj = SimpleNamespace(tag_pattern=tag_pattern, version_scheme="semver", include_prerelease=False)
        return sorted(str(v) for v in project_versions(proj, [Release(tag=t, prerelease=False) for t in tags]))

    assert versions(["controller-v1.15.1", "helm-chart-4.15.1"]) == ["1.15.1"]
    assert versions(["v0.24.0", "external-dns-Helm-Chart-1.24.0", "charts-2.0.0"]) == ["0.24.0"]
    assert versions(["chartmuseum-0.16.3", "v0.16.2"]) == ["0.16.2", "0.16.3"]
    # Chart-only repo (or no other tag that is a version): nothing is filtered.
    assert versions(["cluster-autoscaler-chart-9.61.0", "latest"]) == ["9.61.0"]
    # An explicit tag pattern wins.
    assert versions(["controller-v1.15.1", "helm-chart-4.15.1"], r"helm-chart-(.+)") == ["4.15.1"]
