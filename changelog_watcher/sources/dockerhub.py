from __future__ import annotations

import re

import httpx

from ..i18n import _
from ..versioning import parse_version
from .base import ReleaseData, SourceError, get_json, parse_datetime

HUB = "https://hub.docker.com/v2"
# Without an explicit tag_pattern only plain version tags are kept: variants
# ("1.27.3-alpine") and floating tags ("latest", "1") would pollute the list.
DEFAULT_TAG = re.compile(r"^v?\d+\.\d+(\.\d+)?([-.]?(rc|beta|alpha)[.-]?\d*)?$", re.IGNORECASE)
_TWO_PARTS = re.compile(r"^v?(\d+)\.(\d+)$")


def _repo(project) -> str:
    repo = project.repository.strip()
    for prefix in ("docker.io/", "index.docker.io/", "registry-1.docker.io/"):
        repo = repo.removeprefix(prefix)
    repo = repo.split(":", 1)[0]
    if "/" not in repo:
        repo = f"library/{repo}"
    if repo.count("/") != 1:
        raise SourceError(_("invalid Docker Hub image: '{repo}'", repo=project.repository))
    return repo


async def collect_tags(project, settings, pages, tag_url, hints: list[str] | None = None) -> list[ReleaseData]:
    """Filtering shared by the image registries (Docker Hub, Quay.io, ghcr.io).

    ``pages(line)`` yields each page of the tag listing as ``(name, published_at)`` pairs,
    narrowed to tags containing ``line`` when given. The listing is capped
    (MAX_RELEASE_PAGES), so for every version currently deployed (``hints``) we also
    query its ``major.minor`` line explicitly – otherwise old release lines would be
    missing their bugfix versions.
    """
    out: dict[str, ReleaseData] = {}

    async def read(line: str | None):
        page_n = 0
        async for items in pages(line):
            for name, published_at in items:
                if project.tag_pattern:
                    if not re.search(project.tag_pattern, name):
                        continue
                elif not DEFAULT_TAG.match(name):
                    continue
                out[name] = ReleaseData(tag=name, published_at=published_at, url=tag_url(name))
            page_n += 1
            if page_n >= settings.max_release_pages:
                break

    await read(None)

    lines = set()
    for hint in hints or []:
        v = parse_version(hint)
        if v:
            # major_patch (postgres 16.2): the release line is the major ("16." substring filter).
            lines.add(f"{v.major}." if project.version_scheme == "major_patch" else f"{v.major}.{v.minor}")
    for line in sorted(lines):
        try:
            await read(line)
        except SourceError, httpx.HTTPError:
            continue

    # "1.27" is usually a floating alias of the newest 1.27.x: drop X.Y tags
    # when an X.Y.Z exists (projects like postgres only publish X.Y).
    full_lines = set()
    for name in out:
        v = parse_version(name)
        if v and not _TWO_PARTS.match(name):
            full_lines.add((v.major, v.minor))
    return [
        r
        for name, r in out.items()
        if not ((m := _TWO_PARTS.match(name)) and (int(m.group(1)), int(m.group(2))) in full_lines)
    ]


async def fetch_tags(project, client: httpx.AsyncClient, settings, hints: list[str] | None = None) -> list[ReleaseData]:
    """Docker Hub tags ordered by push date."""
    repo = _repo(project)

    async def pages(line: str | None):
        url: str | None = f"{HUB}/repositories/{repo}/tags"
        params: dict | None = {"page_size": 100, "ordering": "last_updated"}
        if line:
            params["name"] = line
        while url:
            body = (await get_json(client, url, params=params)).json()
            yield [
                (i["name"], parse_datetime(i.get("tag_last_pushed") or i.get("last_updated")))
                for i in body.get("results", [])
            ]
            url, params = body.get("next"), None

    def tag_url(name: str) -> str:
        return f"https://hub.docker.com/r/{repo.removeprefix('library/')}/tags?name={name}"

    return await collect_tags(project, settings, pages, tag_url, hints)
