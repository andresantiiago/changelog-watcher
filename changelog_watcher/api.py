from __future__ import annotations

import asyncio
from datetime import timedelta
from itertools import islice

import httpx
from apscheduler.triggers.cron import CronTrigger
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from . import eol, i18n, kube, logstore, safehttp
from . import prometheus as prom
from .analysis import (
    AGE_BUCKETS,
    TOLERANCE_KEYS,
    _iso,
    changelog_between,
    compare_environments,
    compute_statuses,
    drift_pairs,
    global_tolerance,
    load_environments,
    project_versions,
    recent_releases,
    release_dict,
    summaries_by_environment,
    summarize,
    version_matrix,
)
from .config import SECRET_MASK, get_settings, mask_secret
from .db import get_db
from .i18n import _
from .models import (
    SNAPSHOT_FIELDS,
    AppSetting,
    Deployment,
    Environment,
    Project,
    Release,
    Report,
    Snapshot,
    Webhook,
    utcnow,
)
from .refresh import STATE, run_refresh
from .report import create_report, render_markdown
from .scheduler import effective_schedule, next_runs, reschedule
from .schemas import (
    DETECTION_MODES,
    EnvironmentIn,
    EnvironmentOut,
    ProjectIn,
    ProjectOut,
    RefreshRequest,
    ReportRequest,
    WebhookIn,
    WebhookOut,
)
from .sources import SOURCE_TYPES, SourceError
from .suggest import suggest_sources
from .versioning import STATUS_OUTDATED
from .webhooks import WEBHOOK_KINDS, deliver_report, filter_data, record_status, send_webhook

router = APIRouter(prefix="/api")
_background: set[asyncio.Task] = set()


def _spawn(coro) -> None:
    task = asyncio.create_task(coro)
    _background.add(task)
    task.add_done_callback(_background.discard)


def _get(session: Session, model, obj_id: int):
    obj = session.get(model, obj_id)
    if obj is None:
        raise HTTPException(404, _("{model} {id} not found", model=model.__name__, id=obj_id))
    return obj


def _commit(session: Session):
    try:
        session.flush()
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(409, _("a record with this name already exists")) from exc


# ------------------------------------------------------------------- meta
@router.get("/meta")
def meta(db: Session = Depends(get_db)):
    s = get_settings()
    sch = effective_schedule()
    return {
        "language": i18n.get_language(),
        "languages": i18n.LANGUAGES,
        "source_types": {k: _(v) for k, v in SOURCE_TYPES.items()},
        "webhook_kinds": {k: _(v) for k, v in WEBHOOK_KINDS.items()},
        "detection_modes": {k: _(v) for k, v in DETECTION_MODES.items()},
        "age_buckets": [b[0] for b in AGE_BUCKETS],
        "schedule": {
            "refresh_interval_minutes": sch["refresh_interval_minutes"],
            "report_cron": sch["report_cron"],
            "timezone": s.timezone,
            "next_runs": next_runs(),
        },
        "github_token": bool(s.github_token),
        "eol": {"enabled": s.eol_enabled, "warning_days": s.eol_warning_days, "auto_match": s.eol_auto_match},
        "tolerance": global_tolerance(db),
        "public_url": s.public_url,
    }


@router.get("/me")
def me(request: Request):
    """Who is logged in and whether they may edit (no user: authentication disabled)."""
    user = getattr(request.state, "user", None) or {"name": None, "edit": True, "auth": None}
    return {"name": user["name"], "can_edit": user["edit"], "auth": user["auth"]}


# ----------------------------------------------------------- environments
def _env_out(env: Environment) -> dict:
    data = EnvironmentOut.model_validate(env).model_dump()
    data["prometheus_token"] = mask_secret(env.prometheus_token)
    data["prometheus_password"] = mask_secret(env.prometheus_password)
    return data


def _apply_body(obj, body: BaseModel, secrets: tuple[str, ...], url_field: str | None = None) -> None:
    data = body.model_dump()
    # A kept (masked) secret stays bound to its URL: otherwise pointing the URL at another host
    # would send it the stored token/password.
    url_changed = url_field and getattr(obj, url_field, None) not in (None, data.get(url_field))
    for key, value in data.items():
        if key in secrets and value == SECRET_MASK:
            if url_changed:
                raise HTTPException(422, _("enter {key} again when changing {url_field}", key=key, url_field=url_field))
            continue  # unchanged secret
        setattr(obj, key, value)


ENV_SECRETS = ("prometheus_token", "prometheus_password")


@router.get("/environments")
def list_environments(db: Session = Depends(get_db)):
    return [_env_out(e) for e in load_environments(db)]


@router.post("/environments", status_code=201)
def create_environment(body: EnvironmentIn, db: Session = Depends(get_db)):
    env = Environment()
    _apply_body(env, body, ENV_SECRETS, "prometheus_url")
    db.add(env)
    _commit(db)
    return _env_out(env)


@router.put("/environments/{env_id}")
def update_environment(env_id: int, body: EnvironmentIn, db: Session = Depends(get_db)):
    env = _get(db, Environment, env_id)
    _apply_body(env, body, ENV_SECRETS, "prometheus_url")
    _commit(db)
    return _env_out(env)


@router.delete("/environments/{env_id}", status_code=204)
def delete_environment(env_id: int, db: Session = Depends(get_db)):
    db.delete(_get(db, Environment, env_id))
    return Response(status_code=204)


@router.post("/environments/{env_id}/test")
async def test_environment(env_id: int, db: Session = Depends(get_db)):
    env = _get(db, Environment, env_id)
    try:
        return await prom.test_connection(env)
    except prom.PrometheusError as exc:
        return {"ok": False, "error": str(exc)}


@router.get("/environments/{env_id}/discover")
async def discover_environment(env_id: int, namespace: str | None = None, db: Session = Depends(get_db)):
    """Workloads of a namespace grouped by Helm release, one component per image, with the project tracking each."""
    env = _get(db, Environment, env_id)
    try:
        groups = await prom.discover(env, (namespace or "").strip() or None, db.scalars(select(Project)).all())
    except prom.PrometheusError as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": True, "groups": groups}


@router.get("/suggest-source")
async def suggest_source(name: str | None = None, image: str | None = None, chart: str | None = None):
    """Likely release sources for an app (image label, Artifact Hub, Docker Hub, GitHub search)."""
    s = get_settings()
    async with safehttp.client(
        timeout=s.http_timeout, follow_redirects=True, headers={"User-Agent": "changelog-watcher"}
    ) as client:
        return {"candidates": await suggest_sources(client, s, name=name, image=image, chart=chart)}


@router.get("/eol/products")
async def eol_products(project_id: int | None = None, db: Session = Depends(get_db)):
    """endoflife.date products (for the form's autocomplete) and, with ``project_id``, its automatic match."""
    s = get_settings()
    if not s.eol_enabled:
        return {"enabled": False, "products": [], "suggested": None, "error": None}
    async with safehttp.client(
        timeout=s.http_timeout, follow_redirects=True, headers={"User-Agent": "changelog-watcher"}
    ) as client:
        try:
            products = await eol.fetch_products(client, s)
        except (SourceError, httpx.HTTPError, ValueError) as exc:
            return {
                "enabled": True,
                "products": [],
                "suggested": None,
                "error": _("endoflife.date unavailable: {error}", error=exc),
            }
    suggested = None
    if project_id is not None:
        suggested = eol.auto_match(_get(db, Project, project_id), products)
    return {"enabled": True, "products": products, "suggested": suggested, "error": None}


# --------------------------------------------------------------- projects
def _project_out(p: Project, release_count: int = 0) -> dict:
    return ProjectOut.model_validate(p).model_dump() | {"release_count": release_count}


def _release_counts(db: Session) -> dict[int, int]:
    return dict(db.execute(select(Release.project_id, func.count()).group_by(Release.project_id)).all())


def _apply_project(db: Session, project: Project, body: ProjectIn) -> None:
    data = body.model_dump(exclude={"deployments"})
    for key, value in data.items():
        if isinstance(value, str):
            value = value.strip() or None
            if key in ("name", "repository") and value is None:
                raise HTTPException(422, _("{key} is required", key=key))
        setattr(project, key, value)
    if body.deployments is None:
        return
    _commit(db)  # project.id is needed below; duplicate names become a 409
    env_ids = {e.id for e in db.scalars(select(Environment))}
    existing = {d.environment_id: d for d in project.deployments}
    for env_id, dep_in in body.deployments.items():
        if env_id not in env_ids:
            raise HTTPException(422, _("environment {id} does not exist", id=env_id))
        dep = existing.pop(env_id, None)
        if dep is None:
            dep = Deployment(project_id=project.id, environment_id=env_id)
            project.deployments.append(dep)
        _apply_deployment(dep, dep_in)
    for dep in existing.values():
        project.deployments.remove(dep)


def _apply_deployment(dep: Deployment, dep_in) -> None:
    old = dep.current_version
    for key, value in dep_in.model_dump().items():
        if isinstance(value, str):
            value = value.strip() or None
        setattr(dep, key, value)
    if dep.current_version != old:
        dep.version_changed_at = utcnow()


@router.get("/projects")
def list_projects(db: Session = Depends(get_db)):
    counts = _release_counts(db)
    projects = db.scalars(select(Project).options(selectinload(Project.deployments)).order_by(Project.name))
    return [_project_out(p, counts.get(p.id, 0)) for p in projects]


@router.get("/projects/{project_id}")
def get_project(project_id: int, db: Session = Depends(get_db)):
    p = _get(db, Project, project_id)
    return _project_out(p, _release_counts(db).get(p.id, 0))


@router.post("/projects", status_code=201)
async def create_project(body: ProjectIn, refresh: bool = True, db: Session = Depends(get_db)):
    project = Project(deployments=[])
    db.add(project)
    _apply_project(db, project, body)
    _commit(db)
    out = _project_out(project)
    db.commit()
    if refresh:
        _spawn(run_refresh(project_ids=[project.id]))
    return out


@router.put("/projects/{project_id}")
async def update_project(project_id: int, body: ProjectIn, refresh: bool = True, db: Session = Depends(get_db)):
    project = _get(db, Project, project_id)
    _apply_project(db, project, body)
    _commit(db)
    out = _project_out(project, _release_counts(db).get(project.id, 0))
    db.commit()
    if refresh:
        _spawn(run_refresh(project_ids=[project.id]))
    return out


@router.delete("/projects/{project_id}", status_code=204)
def delete_project(project_id: int, db: Session = Depends(get_db)):
    db.delete(_get(db, Project, project_id))
    return Response(status_code=204)


@router.get("/projects/{project_id}/releases")
def project_releases(project_id: int, limit: int = 100, db: Session = Depends(get_db)):
    project = _get(db, Project, project_id)
    versions = project_versions(project)
    ordered = sorted(versions, reverse=True)[:limit]
    return [release_dict(versions[v].release, v) for v in ordered]


@router.get("/projects/{project_id}/changelog")
def project_changelog(
    project_id: int,
    from_version: str | None = Query(None, alias="from"),
    to_version: str | None = Query(None, alias="to"),
    db: Session = Depends(get_db),
):
    project = _get(db, Project, project_id)
    return changelog_between(project, from_version, to_version)


@router.post("/projects/{project_id}/detect")
async def preview_detection(project_id: int, environment_id: int, db: Session = Depends(get_db)):
    """Run the version detection (Prometheus, Kubernetes API, Argo CD or Flux) once without saving (used by the UI 'testar' button)."""
    project = _get(db, Project, project_id)
    env = _get(db, Environment, environment_id)
    dep = db.scalar(
        select(Deployment).where(Deployment.project_id == project_id, Deployment.environment_id == environment_id)
    )
    try:
        det = await kube.detect(project, dep, env)
        return {"ok": True, "query": det.query, "image": det.image, "version": det.version, "images": det.images}
    except prom.PrometheusError as exc:
        query = None
        if not dep or dep.version_source not in kube.KUBE_SOURCES:
            try:
                query = prom.build_query(project, dep, env)
            except prom.PrometheusError:
                pass
        return {"ok": False, "error": str(exc), "query": query}


# ----------------------------------------------------------------- status
@router.get("/status")
def status(environment_id: list[int] | None = Query(None), db: Session = Depends(get_db)):
    return [s.to_dict() for s in compute_statuses(db, environment_id)]


@router.get("/dashboard")
def dashboard(
    environment_id: list[int] | None = Query(None), namespace: str | None = None, db: Session = Depends(get_db)
):
    envs = [e for e in load_environments(db) if not environment_id or e.id in environment_id]
    statuses = compute_statuses(db, [e.id for e in envs])
    namespaces = sorted({st.namespace for st in statuses if st.namespace})
    if namespace:
        statuses = [st for st in statuses if st.namespace == namespace]
    overall = summarize(statuses)
    most_outdated = sorted(
        (s for s in statuses if s.status in STATUS_OUTDATED),
        key=lambda s: (-s.outdated_days, -s.level),
    )[:15]
    counts_projects = db.scalar(select(func.count()).select_from(Project))
    return {
        "namespaces": namespaces,
        "overall": overall,
        "environments": summaries_by_environment(statuses, envs),
        "most_outdated": [s.to_dict() for s in most_outdated],
        "eol": [
            s.to_dict()
            for s in sorted(
                (s for s in statuses if s.eol_status in ("eol", "soon")),
                key=lambda s: (s.eol_status != "eol", s.eol_days_left if s.eol_days_left is not None else -(10**6)),
            )[:15]
        ],
        "drift_pairs": drift_pairs(statuses, envs),
        "drift_count": sum(1 for r in version_matrix(statuses) if r["drift"]),
        "projects": counts_projects,
        "refresh": STATE.to_dict(),
    }


@router.get("/history")
def history(days: int = 90, environment_id: list[int] | None = Query(None), db: Session = Depends(get_db)):
    since = utcnow().date() - timedelta(days=days)  # snapshots are keyed by UTC day
    stmt = select(Snapshot, Environment.name).join(Environment).where(Snapshot.day >= since)
    if environment_id:
        stmt = stmt.where(Snapshot.environment_id.in_(environment_id))
    out = []
    for snap, env_name in db.execute(stmt.order_by(Snapshot.day)):
        row = {
            "environment_id": snap.environment_id,
            "environment": env_name,
            "day": snap.day.isoformat(),
            **{k: getattr(snap, k) for k in SNAPSHOT_FIELDS},
        }
        if row["libyears_avg"] is None and snap.libyears:
            # Snapshots from before libyears_avg existed: approximate it from the sum.
            known = (snap.total or 0) - (snap.unknown or 0)
            if known > 0 and snap.libyears is not None:
                row["libyears_avg"] = round(snap.libyears / known, 3)
        out.append(row)
    return out


@router.get("/matrix")
def matrix(db: Session = Depends(get_db)):
    envs = load_environments(db)
    statuses = compute_statuses(db)
    return {"environments": [{"id": e.id, "name": e.name} for e in envs], "rows": version_matrix(statuses)}


@router.get("/compare")
def compare(source: int, target: int, only_differences: bool = False, db: Session = Depends(get_db)):
    _get(db, Environment, source)
    _get(db, Environment, target)
    return compare_environments(db, source, target, only_differences)


@router.get("/releases/recent")
def releases_recent(days: int = 7, db: Session = Depends(get_db)):
    return recent_releases(db, days=days)


# ---------------------------------------------------------------- refresh
@router.post("/refresh")
async def refresh(body: RefreshRequest | None = None):
    body = body or RefreshRequest()
    if body.wait:
        return await run_refresh(body.project_ids, detect=body.detect)
    if STATE.running:
        return {**STATE.to_dict(), "message": _("refresh already running")}
    _spawn(run_refresh(body.project_ids, detect=body.detect))
    await asyncio.sleep(0)
    return {**STATE.to_dict(), "running": True, "message": _("refresh started")}


@router.get("/refresh/status")
def refresh_status():
    return STATE.to_dict()


# ---------------------------------------------------------------- reports
def _report_summary(r: Report) -> dict:
    data = filter_data(r.data)
    return {
        "id": r.id,
        "created_at": _iso(r.created_at),
        "trigger": r.trigger,
        "period_start": r.period_start.isoformat(),
        "period_end": r.period_end.isoformat(),
        "delivery": r.delivery,
        "new_releases": len(data.get("new_releases", [])),
        "outdated": sum(1 for o in data.get("outdated", []) if o["status"] != "unknown"),
    }


@router.get("/reports")
def list_reports(limit: int = 50, db: Session = Depends(get_db)):
    return [_report_summary(r) for r in db.scalars(select(Report).order_by(Report.created_at.desc()).limit(limit))]


@router.get("/reports/{report_id}")
def get_report(report_id: int, db: Session = Depends(get_db)):
    r = _get(db, Report, report_id)
    data = filter_data(r.data)
    return {**_report_summary(r), "markdown": r.markdown if data is r.data else render_markdown(data), "data": data}


@router.get("/reports/{report_id}/markdown")
def get_report_markdown(report_id: int, db: Session = Depends(get_db)):
    r = _get(db, Report, report_id)
    data = filter_data(r.data)
    return Response(
        r.markdown if data is r.data else render_markdown(data),
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="relatorio-{r.id}.md"'},
    )


@router.post("/reports", status_code=201)
async def generate_report(body: ReportRequest | None = None, db: Session = Depends(get_db)):
    body = body or ReportRequest()
    report = create_report(db, trigger="manual", days=body.days, environment_ids=body.environment_ids)
    if body.send:
        await deliver_report(db, report, _hooks(db, body.webhook_ids))
    db.flush()
    return {**_report_summary(report), "markdown": report.markdown, "data": report.data}


@router.post("/reports/{report_id}/send")
async def send_report(report_id: int, webhook_ids: list[int] | None = None, db: Session = Depends(get_db)):
    report = _get(db, Report, report_id)
    results = await deliver_report(db, report, _hooks(db, webhook_ids))
    return {"delivery": results}


@router.delete("/reports/{report_id}", status_code=204)
def delete_report(report_id: int, db: Session = Depends(get_db)):
    db.delete(_get(db, Report, report_id))
    return Response(status_code=204)


def _hooks(db: Session, ids: list[int] | None) -> list[Webhook]:
    stmt = select(Webhook).where(Webhook.enabled.is_(True))
    if ids:
        stmt = stmt.where(Webhook.id.in_(ids))
    return list(db.scalars(stmt))


# --------------------------------------------------------------- webhooks
def _hook_out(w: Webhook) -> dict:
    data = WebhookOut.model_validate(w).model_dump()
    data["url"] = mask_secret(w.url)
    return data


@router.get("/webhooks")
def list_webhooks(db: Session = Depends(get_db)):
    return [_hook_out(w) for w in db.scalars(select(Webhook).order_by(Webhook.name))]


@router.post("/webhooks", status_code=201)
def create_webhook(body: WebhookIn, db: Session = Depends(get_db)):
    if body.url == SECRET_MASK:
        raise HTTPException(422, _("enter the URL"))
    w = Webhook()
    _apply_body(w, body, ("url",))
    db.add(w)
    _commit(db)
    return _hook_out(w)


@router.put("/webhooks/{hook_id}")
def update_webhook(hook_id: int, body: WebhookIn, db: Session = Depends(get_db)):
    w = _get(db, Webhook, hook_id)
    _apply_body(w, body, ("url",))
    _commit(db)
    return _hook_out(w)


@router.delete("/webhooks/{hook_id}", status_code=204)
def delete_webhook(hook_id: int, db: Session = Depends(get_db)):
    db.delete(_get(db, Webhook, hook_id))
    return Response(status_code=204)


@router.post("/webhooks/{hook_id}/test")
async def test_webhook(hook_id: int, db: Session = Depends(get_db)):
    from .report import build_report_data, render_markdown

    w = _get(db, Webhook, hook_id)
    data = build_report_data(db)
    async with safehttp.client(timeout=get_settings().http_timeout) as client:
        result = await send_webhook(w, data, render_markdown(data), client)
    record_status(w, result, _(" (test)"))
    return result


# --------------------------------------------------------------- settings
class SettingsIn(BaseModel):
    report_cron: str = Field(min_length=1)
    # upper bound: an overflowing interval is saved, then breaks the scheduler on every startup
    refresh_interval_minutes: int = Field(ge=0, le=1_000_000)
    language: str | None = None  # omitted: unchanged
    # Outdated tolerance: null disables the criterion; omitted: unchanged.
    tolerance_days: int | None = Field(None, ge=0)
    tolerance_minors: int | None = Field(None, ge=0)
    tolerance_bugfixes: int | None = Field(None, ge=0)


def _settings_out(db: Session) -> dict:
    return {
        **effective_schedule(),
        "timezone": get_settings().timezone,
        "next_runs": next_runs(),
        "language": i18n.get_language(),
        "languages": i18n.LANGUAGES,
        **global_tolerance(db),
    }


@router.get("/settings")
def get_app_settings(db: Session = Depends(get_db)):
    return _settings_out(db)


@router.put("/settings")
def update_app_settings(body: SettingsIn, db: Session = Depends(get_db)):
    cron = body.report_cron.strip()
    try:
        CronTrigger.from_crontab(cron)
    except ValueError as exc:
        raise HTTPException(422, _("invalid cron expression: {error}", error=exc)) from exc
    values = [("report_cron", cron), ("refresh_interval_minutes", str(body.refresh_interval_minutes))]
    if body.language is not None:
        if body.language not in i18n.LANGUAGES:
            raise HTTPException(422, _("unsupported language: {value}", value=body.language))
        values.append(("language", body.language))
    values += [
        (k, "" if getattr(body, k) is None else str(getattr(body, k)))
        for k in TOLERANCE_KEYS
        if k in body.model_fields_set
    ]
    for key, value in values:
        row = db.get(AppSetting, key) or AppSetting(key=key, value=value)
        row.value = value
        db.add(row)
    db.commit()
    if body.language is not None:
        i18n.set_language(body.language)
    reschedule()
    return _settings_out(db)


# ------------------------------------------------------------------- logs
@router.get("/logs")
def list_logs(level: str | None = None, q: str | None = None, limit: int = Query(300, le=1000)):
    level, q = (level or "").upper(), (q or "").lower()
    rows = reversed(logstore.RECORDS.copy())  # copy: other threads append while we iterate
    return list(islice((e for e in rows if (not level or e["level"] == level) and q in e["message"].lower()), limit))
