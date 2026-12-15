"""Tags of a public quay.io repository (anonymous API)."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from itertools import count

import httpx

from ..i18n import _
from .base import ReleaseData, SourceError, get_json
from .dockerhub import collect_tags

API = "https://quay.io/api/v1/repository"
# namespace/repository only: each part starts with a letter, digit or "_", so no "..", query or fragment.
_REPO = re.compile(r"[A-Za-z0-9_][\w.-]*/[A-Za-z0-9_][\w.-]*", re.ASCII)


def _repo(project) -> str:
    repo = project.repository.strip().removeprefix("quay.io/").split(":", 1)[0]
    if not _REPO.fullmatch(repo):
        raise SourceError(_("invalid Quay.io repository: '{repo}'", repo=project.repository))
    return repo


async def fetch_tags(project, client: httpx.AsyncClient, settings, hints: list[str] | None = None) -> list[ReleaseData]:
    """Active quay.io tags, newest first."""
    repo = _repo(project)

    async def pages(line: str | None):
        params: dict = {"limit": 100, "onlyActiveTags": "true"}
        if line:
            params["filter_tag_name"] = f"like:{line}"
        for page in count(1):
            body = (await get_json(client, f"{API}/{repo}/tag/", params={**params, "page": page})).json()
            yield [
                (t["name"], datetime.fromtimestamp(t["start_ts"], UTC) if t.get("start_ts") else None)
                for t in body.get("tags", [])
            ]
            if not body.get("has_additional"):
                return

    def tag_url(name: str) -> str:
        return f"https://quay.io/repository/{repo}?tab=tags&tag={name}"

    return await collect_tags(project, settings, pages, tag_url, hints)
