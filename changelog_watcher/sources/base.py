from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import httpx

from ..i18n import _
from ..models import aware

MANIFEST_TYPES = ", ".join(
    (
        "application/vnd.oci.image.index.v1+json",
        "application/vnd.docker.distribution.manifest.list.v2+json",
        "application/vnd.oci.image.manifest.v1+json",
        "application/vnd.docker.distribution.manifest.v2+json",
    )
)


class SourceError(RuntimeError):
    pass


@dataclass
class ReleaseData:
    tag: str
    published_at: datetime | None = None
    title: str | None = None
    notes: str | None = None
    url: str | None = None
    prerelease: bool = False
    commit_sha: str | None = None


def parse_datetime(value) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return aware(value)
    text = str(value).strip()
    try:  # 3.11+ handles "Z" and Helm's nanoseconds (2024-01-02T10:11:12.123456789Z)
        dt = datetime.fromisoformat(text)
    except ValueError:
        try:
            dt = datetime.strptime(text[:10], "%Y-%m-%d")
        except ValueError:
            return None
    return aware(dt)


async def get_json(client: httpx.AsyncClient, url: str, **kwargs):
    resp = await client.get(url, **kwargs)
    if resp.status_code == 404:
        raise SourceError(_("not found: {url}", url=url))
    if resp.status_code in (401, 403):
        detail = resp.headers.get("x-ratelimit-remaining")
        if detail == "0":
            raise SourceError(_("API rate limit reached (configure a token)"))
        raise SourceError(_("access denied ({status}) at {url}", status=resp.status_code, url=url))
    resp.raise_for_status()
    return resp


async def image_config(get, base: str, ref: str) -> dict:
    """Config of an image in a registry: manifest (or one platform of a multi-arch index) -> config blob.

    ``get(url)`` does the authenticated request (with the manifest Accept types)."""
    manifest = (await get(f"{base}/manifests/{ref}")).json()
    if "manifests" in manifest:  # multi-arch index: any platform carries the same labels
        items = [m for m in manifest["manifests"] if m.get("platform", {}).get("os") != "unknown"]  # no attestations
        pick = next((m for m in items if m.get("platform", {}).get("architecture") == "amd64"), items[0])
        manifest = (await get(f"{base}/manifests/{pick['digest']}")).json()
    return (await get(f"{base}/blobs/{manifest['config']['digest']}")).json()


async def paged(client: httpx.AsyncClient, url: str, settings, headers: dict | None = None):
    """Items of a page-numbered API (per_page=100), up to MAX_RELEASE_PAGES or the first short page."""
    for page in range(1, settings.max_release_pages + 1):
        items = (await get_json(client, url, params={"per_page": 100, "page": page}, headers=headers)).json()
        for item in items:
            yield item
        if len(items) < 100:
            return
