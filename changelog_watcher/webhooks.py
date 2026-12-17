"""Deliver reports to webhooks (generic JSON, Slack, Microsoft Teams, Discord, Google Chat)."""

from __future__ import annotations

import logging
import re
from datetime import UTC, datetime

import httpx
from sqlalchemy import select

from . import safehttp
from .analysis import release_level
from .config import expand_env, get_settings
from .db import session_scope
from .i18n import _
from .models import Report, Webhook, utcnow
from .report import EOL_ICON, STATUS_ICON, _pct, eol_when, render_markdown
from .versioning import STATUS_UNKNOWN, parse_version

log = logging.getLogger(__name__)

WEBHOOK_KINDS = {
    "generic": "Generic JSON",
    "slack": "Slack",
    "teams": "Microsoft Teams (Workflows / Adaptive Card)",
    "discord": "Discord",
    "google_chat": "Google Chat",
}


def filter_data(data: dict, environment_ids: list[int] | None = None) -> dict:
    report_ids = {e["id"] for e in data["environments"]}
    ids = report_ids.intersection(environment_ids) if environment_ids else report_ids
    narrowed = bool(environment_ids and (not ids or ids != report_ids))
    names = {e["name"] for e in data["environments"] if e["id"] in ids}
    releases = []
    for release in data["new_releases"]:
        original = release["deployed"]
        deployed = {name: value for name, value in original.items() if name in names}
        # Keep release-only projects for a full delivery. Old scoped reports can still
        # contain deployments outside the environments saved with the report.
        if not deployed and (narrowed or original):
            continue
        if deployed != original:
            scheme = release.get("version_scheme")
            # Reuse the normalized release version. Old snapshots lack the scheme;
            # a two-part normalized version identifies major.patch.
            raw = release.get("version") or ""
            two_part = scheme == "major_patch" if scheme else raw.partition("-")[0].count(".") == 1
            version = parse_version(raw, two_part=two_part)
            currents = [parse_version(value, two_part=two_part) for value in deployed.values()]
            level = release_level(version, currents) if version else STATUS_UNKNOWN
            release = {**release, "deployed": deployed, "level": level}
        releases.append(release)
    if not narrowed and releases == data["new_releases"]:
        return data
    out = dict(data)
    out["environments"] = [e for e in data["environments"] if e["id"] in ids]
    out["summaries"] = [s for s in data["summaries"] if s["environment_id"] in ids]
    out["outdated"] = [o for o in data["outdated"] if o["environment_id"] in ids]
    out["new_releases"] = releases
    out["drift"] = []
    for row in data["drift"]:
        environments = {k: v for k, v in row["environments"].items() if int(k) in ids}
        distinct = len({v["version"] for v in environments.values() if v["version"]})
        if distinct > 1:
            out["drift"].append({**row, "environments": environments, "distinct_versions": distinct})
    out["drift_pairs"] = [p for p in data["drift_pairs"] if p["source"] in names and p["target"] in names]
    out["eol"] = [o for o in data.get("eol") or [] if o["environment_id"] in ids]
    return out


def chat_lines(data: dict, max_items: int = 25) -> list[str]:
    """Compact, table-free text used by chat integrations (standard markdown)."""
    lines = [
        _("**📦 Update report – {start} → {end}**", start=data["period_start"][:10], end=data["period_end"][:10]),
        "",
    ]
    for s in data["summaries"]:
        c = s["counts"]
        lines.append(
            _(
                "**{env}**: {pct} up to date · {total} apps · pending: ",
                env=s["environment"],
                pct=_pct(s["up_to_date_ratio"]),
                total=s["total"],
            )
            + f"🟡 {s['patch_pending']} {_('bugfix')} · 🟠 {s['minor_pending']} minor · 🔴 {s['major_pending']} major"
            + (_(" · 🔵 {n} within tolerance", n=c["tolerated"]) if c.get("tolerated") else "")
            + (_(" · ⚪ {n} without version", n=c["unknown"]) if c["unknown"] else "")
            + (
                _(" · {n} libyears on average", n=f"{s['libyears_avg']:.2f}")
                if s.get("libyears_avg") is not None
                else ""
            )
        )
    releases = data["new_releases"]
    lines += ["", _("**New versions ({n})**", n=len(releases))]
    for r in releases[:max_items]:
        tag = f"[{r['tag']}]({r['url']})" if r.get("url") else r["tag"]
        lines.append(f"• {STATUS_ICON.get(r['level'], '•')} {r['project']} {tag}")
    if len(releases) > max_items:
        lines.append(_("• … and {n} more", n=len(releases) - max_items))
    outdated = [o for o in data["outdated"] if o["status"] != "unknown"]
    lines += ["", _("**Outdated ({n})**", n=len(outdated))]
    for o in outdated[:max_items]:
        avail = " / ".join(
            f"{k} {o[f'latest_{k}']}" for k in ("patch", "minor", "major") if o.get(f"latest_{k}")
        ).replace("patch", _("bugfix"))
        lines.append(
            f"• {STATUS_ICON[o['status']]} {o['environment']} · {o['project']} {o['current_version']} → {avail} "
            f"({o['outdated_days']:.0f}d)"
        )
    if len(outdated) > max_items:
        lines.append(_("• … and {n} more", n=len(outdated) - max_items))
    eol = data.get("eol") or []
    if eol:
        lines += ["", _("**End of life (EOL) ({n})**", n=len(eol))]
        for o in eol[:max_items]:
            lines.append(
                f"• {EOL_ICON[o['eol_status']]} {o['environment']} · {o['project']} {o['current_version']} "
                f"({o['eol_product']} {o['eol_cycle']}): {eol_when(o)}"
            )
        if len(eol) > max_items:
            lines.append(_("• … and {n} more", n=len(eol) - max_items))
    if data["drift"]:
        env_names = {str(e["id"]): e["name"] for e in data["environments"]}
        lines += ["", _("**Differences between environments ({n})**", n=len(data["drift"]))]
        for row in data["drift"][:max_items]:
            vs = ", ".join(f"{env_names.get(k, k)}={v['version'] or '?'}" for k, v in row["environments"].items())
            lines.append(f"• {row['project']}: {vs}")
    if data.get("public_url"):
        lines += ["", f"🔗 {data['public_url']}"]
    return lines


def to_slack(text: str) -> str:
    text = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r"<\2|\1>", text)
    return re.sub(r"\*\*(.+?)\*\*", r"*\1*", text)


def build_payloads(kind: str, data: dict, markdown: str) -> list[dict]:
    if kind in CHAT_KINDS:
        return chat_payloads(kind, chat_lines(data))
    return [{"event": "changelog_watcher.report", "markdown": markdown, "report": data}]


CHAT_KINDS = ("slack", "google_chat", "discord", "teams")


def chat_payloads(kind: str, lines: list[str]) -> list[dict]:
    """Chat message(s) for ``kind`` from markdown lines; the first line is the title."""
    if kind == "slack":
        return [{"text": to_slack("\n".join(lines)), "mrkdwn": True}]
    if kind == "google_chat":
        return [{"text": to_slack("\n".join(lines))}]
    if kind == "discord":
        chunks, current = [], ""
        for line in lines:
            if len(current) + len(line) + 1 > 1900:
                chunks.append(current)
                current = ""
            current += line + "\n"
        if current.strip():
            chunks.append(current)
        return [{"content": c, "allowed_mentions": {"parse": []}} for c in chunks]
    if kind == "teams":
        body = [
            {
                "type": "TextBlock",
                "text": line or " ",
                "wrap": True,
                **({"weight": "Bolder", "size": "Medium"} if i == 0 else {}),
            }
            for i, line in enumerate(lines)
        ]
        return [
            {
                "type": "message",
                "attachments": [
                    {
                        "contentType": "application/vnd.microsoft.card.adaptive",
                        "content": {
                            "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
                            "type": "AdaptiveCard",
                            "version": "1.4",
                            "msteams": {"width": "Full"},
                            "body": body,
                        },
                    }
                ],
            }
        ]
    raise ValueError(kind)


async def send_webhook(webhook: Webhook, data: dict, markdown: str, client: httpx.AsyncClient) -> dict:
    scoped = filter_data(data, webhook.environment_ids)
    if scoped is not data:
        markdown = render_markdown(scoped)
    data = scoped
    if webhook.only_outdated and not data.get("eol") and not any(o["status"] != "unknown" for o in data["outdated"]):
        return {"webhook": webhook.name, "ok": True, "skipped": True, "detail": _("nothing outdated")}
    url = webhook.url
    if not url:
        return {"webhook": webhook.name, "ok": False, "detail": _("empty URL")}
    return await post_payloads(webhook.name, url, build_payloads(webhook.kind, data, markdown), client)


async def post_payloads(name: str, url: str, payloads: list[dict], client: httpx.AsyncClient) -> dict:
    from .config import UnapprovedOutboundSecret

    try:
        destination = expand_env(url, "webhook")
    except UnapprovedOutboundSecret:
        return {"webhook": name, "ok": False, "detail": _("no approved outbound secret for this integration")}
    if not destination:
        return {"webhook": name, "ok": False, "detail": _("empty URL")}
    target = safehttp.origin(destination)
    if target is None or target[0] != "https":
        return {"webhook": name, "ok": False, "detail": _("webhook URL must use HTTPS")}
    try:
        for payload in payloads:
            resp = await client.post(destination, json=payload, follow_redirects=False)
            if resp.status_code >= 300:
                return {"webhook": name, "ok": False, "detail": f"HTTP {resp.status_code}"}  # no body: SSRF read
        return {"webhook": name, "ok": True, "detail": _("{n} message(s) sent", n=len(payloads))}
    except (httpx.HTTPError, httpx.InvalidURL) as exc:  # exceptions can contain the secret URL
        return {"webhook": name, "ok": False, "detail": _("webhook request failed: {error}", error=type(exc).__name__)}


def record_status(webhook: Webhook, result: dict, suffix: str = "") -> None:
    webhook.last_sent_at = utcnow()
    webhook.last_status = ("OK" if result["ok"] else _("ERROR")) + f": {result.get('detail', '')}{suffix}"


async def deliver_report(report: Report, webhook_ids: list[int] | None = None) -> list[dict]:
    with session_scope() as session:
        stmt = select(Webhook).where(Webhook.enabled.is_(True))
        if webhook_ids:
            stmt = stmt.where(Webhook.id.in_(webhook_ids))
        webhooks = list(session.scalars(stmt))

    results = []
    async with safehttp.client(timeout=get_settings().http_timeout) as client:
        for wh in webhooks:
            result = await send_webhook(wh, report.data, report.markdown, client)
            sent_at = datetime.now(UTC)
            result["sent_at"] = sent_at.isoformat()
            with session_scope() as session:
                # Serialize read-modify-write across the server and CLI, after the network call.
                session.connection().exec_driver_sql("BEGIN IMMEDIATE")
                # SQLite can reuse an ID when a row is deleted during delivery.
                stored_report = session.scalar(
                    select(Report).where(Report.id == report.id, Report.created_at == report.created_at)
                )
                if stored_report is not None:
                    stored_report.delivery = [*(stored_report.delivery or []), result]
                stored_hook = session.scalar(
                    select(Webhook).where(Webhook.id == wh.id, Webhook.created_at == wh.created_at)
                )
                if stored_hook is not None:
                    record_status(stored_hook, result)
            results.append(result)
            if not result["ok"]:
                log.warning("webhook %s failed: %s", wh.name, result.get("detail"))
    return results
