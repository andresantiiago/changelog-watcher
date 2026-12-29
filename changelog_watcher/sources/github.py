from __future__ import annotations

import asyncio

import httpx

from ..i18n import _
from ..safehttp import origin
from ..versioning import CHART_TAG_RE, parse_version
from .base import ReleaseData, SourceError, get_json, paged, parse_datetime

MAX_TAG_DATE_LOOKUPS = 25  # commits fetched to date unknown tags per run


def _headers(settings, api: str) -> dict:
    """The token only goes to the API the operator configured (GITHUB_API_URL), never to a
    project's ``source_url``: anyone editing a project could point it at their own host."""
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    if settings.github_token and api == settings.github_api_url and (target := origin(api)) and target[0] == "https":
        headers["Authorization"] = f"Bearer {settings.github_token}"
    return headers


def _api(project, settings) -> str:
    return (project.source_url or settings.github_api_url).rstrip("/")


def _repo(project) -> str:
    repo = project.repository.strip()
    for prefix in ("https://github.com/", "http://github.com/", "github.com/"):
        if repo.startswith(prefix):
            repo = repo[len(prefix) :]
    repo = repo.removesuffix(".git").strip("/")
    if repo.count("/") != 1:
        raise SourceError(_("invalid GitHub repository: '{repo}' (use owner/repo)", repo=project.repository))
    return repo


async def fetch_releases(project, client: httpx.AsyncClient, settings) -> list[ReleaseData]:
    api, repo = _api(project, settings), _repo(project)
    return [
        ReleaseData(
            tag=item["tag_name"],
            published_at=parse_datetime(item.get("published_at") or item.get("created_at")),
            title=item.get("name") or item["tag_name"],
            notes=item.get("body") or "",
            url=item.get("html_url"),
            prerelease=bool(item.get("prerelease")),
        )
        async for item in paged(client, f"{api}/repos/{repo}/releases", settings, _headers(settings, api))
        if not item.get("draft")
    ]


async def fetch_tags(
    project, client: httpx.AsyncClient, settings, known_dates: dict | None = None
) -> list[ReleaseData]:
    """Tags have no date in the list endpoint; we look up commit dates for the
    newest tags we don't know yet (bounded by MAX_TAG_DATE_LOOKUPS)."""
    api, repo = _api(project, settings), _repo(project)
    known_dates = known_dates or {}
    tags = [
        ReleaseData(
            tag=item["name"],
            url=f"https://github.com/{repo}/releases/tag/{item['name']}",
            commit_sha=(item.get("commit") or {}).get("sha"),
            published_at=known_dates.get(item["name"]),
        )
        async for item in paged(client, f"{api}/repos/{repo}/tags", settings, _headers(settings, api))
    ]

    missing = [t for t in tags if t.published_at is None and t.commit_sha]
    # Without a tag pattern chart tags are ignored by the analysis, so they are dated last.
    missing.sort(
        key=lambda t: (
            bool(project.tag_pattern) or not CHART_TAG_RE.search(t.tag),
            parse_version(t.tag, project.tag_pattern) or parse_version("0.0.0"),
        ),
        reverse=True,
    )
    missing = missing[:MAX_TAG_DATE_LOOKUPS]
    sem = asyncio.Semaphore(5)

    async def lookup(t: ReleaseData):
        async with sem:
            try:
                resp = await get_json(
                    client, f"{api}/repos/{repo}/commits/{t.commit_sha}", headers=_headers(settings, api)
                )
                commit = resp.json().get("commit", {})
                t.published_at = parse_datetime(
                    (commit.get("committer") or {}).get("date") or (commit.get("author") or {}).get("date")
                )
            except SourceError, httpx.HTTPError:
                pass

    await asyncio.gather(*(lookup(t) for t in missing))
    return tags


async def fetch_file(url: str, client: httpx.AsyncClient, settings) -> str:
    """Fetch a raw file. github.com blob URLs are rewritten to raw URLs."""
    if origin(url) == origin("https://github.com"):
        parsed = httpx.URL(url)
        if "/blob/" in parsed.path:
            url = str(parsed.copy_with(host="raw.githubusercontent.com", path=parsed.path.replace("/blob/", "/", 1)))
    headers = {}
    trusted = {origin("https://raw.githubusercontent.com"), origin(settings.github_api_url)}
    target = origin(url)
    if settings.github_token and target and target[0] == "https" and target in trusted:
        headers["Authorization"] = f"Bearer {settings.github_token}"
    resp = await get_json(client, url, headers=headers)
    return resp.text
