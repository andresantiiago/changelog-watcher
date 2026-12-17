"""Tags of a public ghcr.io image (OCI distribution API, anonymous pull token)."""

from __future__ import annotations

import asyncio
import logging
import re

import httpx

from ..analysis import pv
from ..i18n import _
from ..versioning import image_repository, parse_version
from .base import MANIFEST_TYPES, ReleaseData, SourceError, image_config, parse_datetime
from .dockerhub import collect_tags
from .github import MAX_TAG_DATE_LOOKUPS

log = logging.getLogger(__name__)

HOST = "https://ghcr.io"
# The registry lists tags roughly oldest first and can't filter them, so MAX_RELEASE_PAGES
# would cut off the newest versions: read everything, up to this many pages of 1000.
MAX_TAG_PAGES = 30
# OCI repository name with at least two parts: no "..", query or fragment.
_PART = r"[a-z0-9]+(?:(?:\.|__?|-+)[a-z0-9]+)*"
_REPO = re.compile(rf"{_PART}(?:/{_PART})+")


def _repo(project) -> str:
    repo = image_repository(project.repository.strip().lower().removeprefix("ghcr.io/")) or ""
    if not _REPO.fullmatch(repo):
        raise SourceError(_("invalid ghcr.io image: '{repo}'", repo=project.repository))
    return repo


async def fetch_tags(
    project, client: httpx.AsyncClient, settings, known_dates: dict | None = None
) -> list[ReleaseData]:
    """All the image's tags; the newest unknown versions are dated by their config's ``created``."""
    repo = _repo(project)
    known_dates = known_dates or {}
    headers: dict = {}  # never GITHUB_TOKEN: only the anonymous pull token, only to ghcr.io

    async def get(url: str, **kwargs) -> httpx.Response:
        resp = await client.get(url, headers=headers, **kwargs)
        if resp.status_code in (401, 403, 404):
            raise SourceError(_("ghcr.io image not found or private: '{repo}'", repo=repo))
        return resp.raise_for_status()

    token = (await get(f"{HOST}/token", params={"scope": f"repository:{repo}:pull"})).json()["token"]
    headers["Authorization"] = f"Bearer {token}"
    headers["Accept"] = MANIFEST_TYPES  # only matters for the manifests

    async def pages(line: str | None):
        url = httpx.URL(f"{HOST}/v2/{repo}/tags/list?n=1000")
        names: list[str] = []
        for _page in range(MAX_TAG_PAGES):
            resp = await get(url)
            names += resp.json().get("tags") or []
            link = resp.links.get("next", {}).get("url")
            if not link:
                break
            url = url.join(link)
            if (url.scheme, url.host) != ("https", "ghcr.io"):  # the token stays on ghcr.io
                log.warning("ghcr.io %s: tag list truncated, next page on another host", repo)
                break
        else:
            log.warning(
                "ghcr.io %s: tag list truncated at %d pages, newer versions may be missing", repo, MAX_TAG_PAGES
            )
        yield [(name, known_dates.get(name)) for name in names]

    tags = await collect_tags(project, settings, pages, lambda name: f"{HOST}/{repo}")

    missing = [t for t in tags if t.published_at is None]
    missing.sort(key=lambda t: pv(project, t.tag) or parse_version("0.0.0"), reverse=True)
    sem = asyncio.Semaphore(5)

    async def lookup(t: ReleaseData):
        async with sem:
            try:
                created = parse_datetime((await image_config(get, f"{HOST}/v2/{repo}", t.tag)).get("created"))
                # Reproducible builds write the epoch (or year 1) instead of a real date.
                if created and created.year > 2000:
                    t.published_at = created
            except Exception as exc:  # best effort: a missing date never fails the fetch
                log.debug("ghcr.io %s:%s: no date: %r", repo, t.tag, exc)

    await asyncio.gather(*(lookup(t) for t in missing[:MAX_TAG_DATE_LOOKUPS]))
    return tags
