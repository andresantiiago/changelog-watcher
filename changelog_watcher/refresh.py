"""Refresh pipeline: fetch releases, detect running versions, store snapshots."""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime

import httpx
from prometheus_client import Counter, Histogram
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from . import kube, safehttp
from . import prometheus as prom
from .alerts import send_alerts
from .analysis import compute_statuses, load_environments, pv, summarize
from .config import get_settings
from .db import session_scope
from .eol import refresh_eol
from .i18n import _
from .models import SNAPSHOT_FIELDS, Deployment, Project, Release, Snapshot, utcnow
from .sources import SourceError, fetch_releases

log = logging.getLogger(__name__)

REFRESH_TOTAL = Counter("changelog_watcher_refresh_runs", "Refresh runs", ["result"])
SOURCE_FETCH = Counter("changelog_watcher_source_fetches", "Release source fetches", ["source_type", "result"])
DETECTIONS = Counter(
    "changelog_watcher_prometheus_detections",
    "Version detections (Prometheus, Kubernetes API, Argo CD, Flux)",
    ["environment", "result"],
)
REFRESH_DURATION = Histogram(
    "changelog_watcher_refresh_duration_seconds", "Duration of a refresh run", buckets=(1, 5, 15, 30, 60, 120, 300, 600)
)


@dataclass
class RefreshState:
    running: bool = False
    started_at: datetime | None = None
    finished_at: datetime | None = None
    duration_seconds: float | None = None
    success: bool | None = None
    fatal: bool = False  # the run itself crashed (per-project/detection errors are only warnings)
    projects_ok: int = 0
    projects_failed: int = 0
    detections_ok: int = 0
    detections_failed: int = 0
    new_releases: int = 0
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        out = {k: v.isoformat() if isinstance(v, datetime) else v for k, v in asdict(self).items()}
        return out | {"errors": self.errors[-50:]}


STATE = RefreshState()
_LOCK = asyncio.Lock()


async def refresh_project_releases(project_id: int, client: httpx.AsyncClient) -> int:
    """Fetch releases of one project and upsert them. Returns # of new releases."""
    settings = get_settings()
    with session_scope() as s:
        project = s.get(Project, project_id)
        if project is None:  # deleted while the refresh was running
            return 0
        known = {r.tag: r.published_at for r in project.releases}
        hints = [d.current_version for d in project.deployments if d.current_version]
        s.expunge(project)
    try:
        data = await fetch_releases(project, client, settings, known_dates=known, hints=hints)
    except Exception as exc:  # anything (bad JSON, unexpected payload...) must show up as the project's error
        SOURCE_FETCH.labels(project.source_type, "error").inc()
        with session_scope() as s:
            p = s.get(Project, project_id)
            if p is not None:
                p.last_error = str(exc) or exc.__class__.__name__
                p.last_checked_at = utcnow()
        raise SourceError(f"{project.name}: {exc}") from exc

    SOURCE_FETCH.labels(project.source_type, "ok").inc()
    new = 0
    with session_scope() as s:
        p = s.get(Project, project_id)
        if p is None:
            return 0
        existing = {r.tag: r for r in s.scalars(select(Release).where(Release.project_id == project_id))}
        for item in data:
            parsed = pv(p, item.tag, use_pattern=True)
            rel = existing.get(item.tag)
            if rel is None:
                rel = Release(project_id=project_id, tag=item.tag)
                s.add(rel)
                existing[item.tag] = rel
                new += 1
            rel.version = str(parsed) if parsed else None
            rel.title = item.title or rel.title
            rel.prerelease = item.prerelease
            rel.published_at = item.published_at or rel.published_at
            # only http(s): the UI renders it as a link (javascript: from a crafted Helm index, GitLab...)
            rel.url = next(
                (u for u in (item.url, rel.url) if u and u.lower().startswith(("https://", "http://"))), None
            )
            if item.notes:
                rel.notes = item.notes
        p.last_error = None
        p.last_checked_at = utcnow()
    return new


async def detect_versions(project_ids: list[int] | None = None) -> tuple[int, int, list[str]]:
    ok = failed = 0
    errors: list[str] = []
    with session_scope() as s:
        stmt = (
            select(Deployment)
            .options(selectinload(Deployment.project), selectinload(Deployment.environment))
            .where(Deployment.version_source != "manual")
        )
        deps = [d for d in s.scalars(stmt) if d.project.enabled and (not project_ids or d.project_id in project_ids)]
        for d in deps:
            s.expunge(d)

    sem = asyncio.Semaphore(8)

    async def one(dep: Deployment):
        async with sem:
            try:
                det = await kube.detect(dep.project, dep, dep.environment)
                return dep.id, det, None
            except prom.PrometheusError as exc:
                return dep.id, None, str(exc)
            except Exception as exc:  # pragma: no cover - defensive
                log.exception("detection failed")
                return dep.id, None, _("unexpected error: {error}", error=exc)

    results = await asyncio.gather(*(one(d) for d in deps))
    env_names = {d.id: d.environment.name for d in deps}
    names = {d.id: f"{d.project.name}@{d.environment.name}" for d in deps}
    with session_scope() as s:
        for dep_id, det, err in results:
            dep = s.get(Deployment, dep_id)
            if dep is None:
                continue
            dep.detected_at = utcnow()
            if det:
                if det.version != dep.detected_version:
                    dep.version_changed_at = utcnow()
                dep.detected_version = det.version
                dep.detected_image = det.image
                dep.detection_error = None
                ok += 1
                DETECTIONS.labels(env_names[dep_id], "ok").inc()
            else:
                dep.detection_error = err
                failed += 1
                errors.append(f"{names[dep_id]}: {err}")
                log.warning("detection failed: %s: %s", names[dep_id], err)
                DETECTIONS.labels(env_names[dep_id], "error").inc()
    return ok, failed, errors


def store_snapshots() -> None:
    today = datetime.now(UTC).date()
    with session_scope() as s:
        statuses = compute_statuses(s)
        for env in load_environments(s):
            summary = summarize([st for st in statuses if st.environment_id == env.id])
            snap = s.scalar(select(Snapshot).where(Snapshot.environment_id == env.id, Snapshot.day == today))
            if snap is None:
                snap = Snapshot(environment_id=env.id, day=today)
                s.add(snap)
            values = summary | summary["counts"]
            for key in SNAPSHOT_FIELDS:
                setattr(snap, key, values[key])
            snap.updated_at = utcnow()


async def run_refresh(project_ids: list[int] | None = None, detect: bool = True) -> dict:
    """Run a full (or partial) refresh. Concurrent calls wait for the running one."""
    if _LOCK.locked() and project_ids is None:
        return {**STATE.to_dict(), "message": _("refresh already running")}
    async with _LOCK:
        settings = get_settings()
        STATE.running = True
        STATE.started_at = utcnow()
        STATE.errors = []
        STATE.fatal = False
        STATE.projects_ok = STATE.projects_failed = STATE.new_releases = 0
        STATE.detections_ok = STATE.detections_failed = 0
        t0 = time.monotonic()
        try:
            # Detect first: the running versions are hints for some release sources.
            if detect:
                ok, failed, errors = await detect_versions(project_ids)
                STATE.detections_ok, STATE.detections_failed = ok, failed
                STATE.errors.extend(errors)
            with session_scope() as s:
                stmt = select(Project.id).where(Project.enabled.is_(True))
                if project_ids:
                    stmt = stmt.where(Project.id.in_(project_ids))
                ids = list(s.scalars(stmt))
            sem = asyncio.Semaphore(6)
            async with safehttp.client(
                timeout=settings.http_timeout,
                follow_redirects=True,
                headers={"User-Agent": "changelog-watcher"},
            ) as client:

                async def one(pid: int):
                    async with sem:
                        try:
                            n = await refresh_project_releases(pid, client)
                            STATE.projects_ok += 1
                            STATE.new_releases += n
                        except Exception as exc:
                            STATE.projects_failed += 1
                            STATE.errors.append(str(exc))
                            log.warning("release fetch failed: %s", exc)

                await asyncio.gather(*(one(pid) for pid in ids))
                if settings.eol_enabled and ids:
                    try:
                        STATE.errors.extend(await refresh_eol(ids, client))
                    except Exception as exc:  # EOL is best effort: never fails the refresh
                        log.exception("EOL refresh failed")
                        STATE.errors.append(f"EOL: {exc}")
            store_snapshots()
            try:
                with session_scope() as s:
                    for r in await send_alerts(s):
                        if not r["ok"]:
                            STATE.errors.append(
                                _("alerts to {webhook}: {detail}", webhook=r["webhook"], detail=r["detail"])
                            )
            except Exception as exc:  # alerts are best effort: never fail the refresh
                log.exception("alerts failed")
                STATE.errors.append(_("alerts: {error}", error=exc))
            STATE.success = STATE.projects_failed == 0 and STATE.detections_failed == 0
            log.info(
                "refresh finished: %s project(s) ok, %s failed, %s new versions",
                STATE.projects_ok,
                STATE.projects_failed,
                STATE.new_releases,
            )
            REFRESH_TOTAL.labels("ok" if STATE.success else "partial").inc()
        except Exception as exc:
            log.exception("refresh failed")
            STATE.success = False
            STATE.fatal = True
            STATE.errors.append(_("general failure: {error}", error=exc))
            REFRESH_TOTAL.labels("error").inc()
        finally:
            STATE.running = False
            STATE.finished_at = utcnow()
            STATE.duration_seconds = round(time.monotonic() - t0, 2)
            REFRESH_DURATION.observe(STATE.duration_seconds)
        return STATE.to_dict()
