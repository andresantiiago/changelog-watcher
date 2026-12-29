import asyncio
from types import SimpleNamespace

import httpx
import respx

from changelog_watcher.config import get_settings
from changelog_watcher.sources import github


@respx.mock
def test_chart_tags_do_not_use_up_the_date_lookups(monkeypatch):
    monkeypatch.setattr(github, "MAX_TAG_DATE_LOOKUPS", 1)
    api = get_settings().github_api_url
    tags = [{"name": n, "commit": {"sha": n}} for n in ("helm-chart-4.15.1", "controller-v1.15.1")]
    respx.get(url__startswith=f"{api}/repos/org/app/tags").respond(json=tags)
    respx.get(url__startswith=f"{api}/repos/org/app/commits/").respond(
        json={"commit": {"committer": {"date": "2026-01-01T00:00:00Z"}}}
    )
    project = SimpleNamespace(repository="org/app", source_url=None, tag_pattern=None)

    async def fetch():
        async with httpx.AsyncClient() as client:
            return await github.fetch_tags(project, client, get_settings())

    releases = asyncio.run(fetch())
    assert [r.tag for r in releases if r.published_at] == ["controller-v1.15.1"]
