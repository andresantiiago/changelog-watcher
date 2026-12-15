"""Runtime settings, read from environment variables."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from functools import lru_cache

import httpx


def _bool(value: str | None, default: bool = False) -> bool:
    if value is None or value == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _limit(value: str | None, default: int) -> int | None:
    """Empty = default, "off" = criterion disabled (Helm renders an unquoted `off` as "false")."""
    if value is None or value.strip() == "":
        return default
    return None if value.strip().lower() in {"off", "false", "no", "none"} else int(value)


def _list(value: str | None) -> tuple[str, ...]:
    return tuple(x.strip() for x in (value or "").split(",") if x.strip())


def _secret_bindings(value: str) -> dict[str, dict[str, str]]:
    from .safehttp import origin

    if not value:
        return {}
    try:
        bindings = json.loads(value)
    except json.JSONDecodeError as exc:
        raise ValueError(f"OUTBOUND_SECRET_BINDINGS is invalid JSON at line {exc.lineno}, column {exc.colno}") from None
    if not isinstance(bindings, dict):
        raise ValueError("OUTBOUND_SECRET_BINDINGS must be a JSON object keyed by integration type")
    for kind, entries in bindings.items():
        if kind not in {"prometheus", "prometheus_url", "webhook"} or not isinstance(entries, dict):
            raise ValueError("OUTBOUND_SECRET_BINDINGS must map integration types to objects")
        for name, value in entries.items():
            if not _ENV_NAME.fullmatch(name):
                raise ValueError("OUTBOUND_SECRET_BINDINGS keys must be valid environment variable names")
            target = origin(value) if isinstance(value, str) else None
            if target and target[0] == "https" and 0 < target[2] <= 65535:
                url = httpx.URL(value)
                if url.raw_path in (b"", b"/") and not url.fragment:
                    continue
            raise ValueError(
                f"OUTBOUND_SECRET_BINDINGS requires an HTTPS origin without a path, query or fragment for {name}"
            )
    return bindings


@dataclass
class Settings:
    database_url: str = "sqlite:///./data/changelog-watcher.db"
    config_file: str | None = None
    seed_overwrite: bool = False
    github_token: str | None = None
    github_api_url: str = "https://api.github.com"
    gitlab_token: str | None = None
    gitlab_url: str = "https://gitlab.com"
    http_timeout: float = 20.0
    outbound_private_origins: tuple[str, ...] = ()
    outbound_secret_bindings: dict[str, dict[str, str]] = field(default_factory=dict)
    max_release_pages: int = 3
    refresh_interval_minutes: int = 360
    refresh_on_startup: bool = True
    report_cron: str = "0 9 * * mon"
    report_days: int = 7
    report_send_enabled: bool = True
    timezone: str = "UTC"
    public_url: str = ""
    auth_username: str | None = None
    auth_password: str | None = None
    auth_disabled: bool = False
    # OIDC login (enabled when any OIDC_* below is set; see auth.check_config)
    oidc_issuer_url: str = ""
    oidc_client_id: str = ""
    oidc_client_secret: str = ""
    oidc_scopes: str = "openid email profile groups"
    oidc_editor_groups: tuple[str, ...] = ()
    oidc_viewer_groups: tuple[str, ...] = ()
    session_secret: str = ""
    session_max_age_hours: float = 12.0
    metrics_token: str | None = None
    scheduler_enabled: bool = True
    metrics_cache_seconds: int = 30
    log_level: str = "INFO"
    language: str = "en"  # en | pt-BR (overridden by the Settings page)
    eol_enabled: bool = True
    eol_api_url: str = "https://endoflife.date/api"
    eol_warning_days: int = 90
    eol_auto_match: bool = True
    # Outdated tolerance (None = criterion disabled), overridden by the Settings page / per project.
    tolerance_days: int | None = 60
    tolerance_minors: int | None = 1
    tolerance_bugfixes: int | None = 3

    @classmethod
    def from_env(cls) -> Settings:
        e = os.environ.get  # empty counts as unset: Helm renders a null value as ""
        return cls(
            database_url=e("DATABASE_URL", cls.database_url),
            config_file=e("CONFIG_FILE") or None,
            seed_overwrite=_bool(e("SEED_OVERWRITE"), False),
            github_token=e("GITHUB_TOKEN") or None,
            github_api_url=e("GITHUB_API_URL", cls.github_api_url).rstrip("/"),
            gitlab_token=e("GITLAB_TOKEN") or None,
            gitlab_url=e("GITLAB_URL", cls.gitlab_url).rstrip("/"),
            http_timeout=float(e("HTTP_TIMEOUT") or cls.http_timeout),
            outbound_private_origins=_list(e("OUTBOUND_PRIVATE_ORIGINS")),
            outbound_secret_bindings=_secret_bindings(e("OUTBOUND_SECRET_BINDINGS") or ""),
            max_release_pages=int(e("MAX_RELEASE_PAGES") or cls.max_release_pages),
            refresh_interval_minutes=int(e("REFRESH_INTERVAL_MINUTES") or cls.refresh_interval_minutes),
            refresh_on_startup=_bool(e("REFRESH_ON_STARTUP"), cls.refresh_on_startup),
            report_cron=e("REPORT_CRON", cls.report_cron),
            report_days=int(e("REPORT_DAYS") or cls.report_days),
            report_send_enabled=_bool(e("REPORT_SEND_ENABLED"), cls.report_send_enabled),
            timezone=e("TZ") or cls.timezone,
            public_url=(e("PUBLIC_URL", "") or "").rstrip("/"),
            auth_username=e("AUTH_USERNAME") or None,
            auth_password=e("AUTH_PASSWORD") or None,
            auth_disabled=_bool(e("AUTH_DISABLED"), False),
            oidc_issuer_url=e("OIDC_ISSUER_URL") or "",
            oidc_client_id=e("OIDC_CLIENT_ID") or "",
            oidc_client_secret=e("OIDC_CLIENT_SECRET") or "",
            oidc_scopes=e("OIDC_SCOPES") or cls.oidc_scopes,
            oidc_editor_groups=_list(e("OIDC_EDITOR_GROUPS")),
            oidc_viewer_groups=_list(e("OIDC_VIEWER_GROUPS")),
            session_secret=e("SESSION_SECRET") or "",
            session_max_age_hours=float(e("SESSION_MAX_AGE_HOURS") or cls.session_max_age_hours),
            metrics_token=e("METRICS_TOKEN") or None,
            scheduler_enabled=_bool(e("SCHEDULER_ENABLED"), cls.scheduler_enabled),
            metrics_cache_seconds=int(e("METRICS_CACHE_SECONDS") or cls.metrics_cache_seconds),
            log_level=e("LOG_LEVEL") or cls.log_level,
            language=e("APP_LANGUAGE") or cls.language,
            eol_enabled=_bool(e("EOL_ENABLED"), cls.eol_enabled),
            eol_api_url=(e("EOL_API_URL") or cls.eol_api_url).rstrip("/"),
            eol_warning_days=int(e("EOL_WARNING_DAYS") or cls.eol_warning_days),
            eol_auto_match=_bool(e("EOL_AUTO_MATCH"), cls.eol_auto_match),
            tolerance_days=_limit(e("TOLERANCE_DAYS"), cls.tolerance_days),
            tolerance_minors=_limit(e("TOLERANCE_MINORS"), cls.tolerance_minors),
            tolerance_bugfixes=_limit(e("TOLERANCE_BUGFIXES"), cls.tolerance_bugfixes),
        )


@lru_cache
def get_settings() -> Settings:
    return Settings.from_env()


_ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_PLACEHOLDER = re.compile(rf"\$\{{({_ENV_NAME.pattern})(?::-([^}}]*))?\}}")


# The app's own credentials: a placeholder must never resolve to them, or anyone able to edit
# an environment/webhook could send them to a host of their choice.
_APP_SECRETS = frozenset(
    {
        "AUTH_USERNAME",
        "AUTH_PASSWORD",
        "GITHUB_TOKEN",
        "GITLAB_TOKEN",
        "METRICS_TOKEN",
        "DATABASE_URL",
        "OIDC_CLIENT_SECRET",
        "SESSION_SECRET",
    }
)


class UnapprovedOutboundSecret(ValueError):
    pass


def expand_env(value: str | None, integration: str, destination: str | None = None) -> str | None:
    """Resolve a whole-field secret reference only for its approved integration and HTTPS origin."""
    from .safehttp import origin

    m = _PLACEHOLDER.fullmatch((value or "").strip())
    if not m:
        return value
    name, fallback = m.groups()
    approved = get_settings().outbound_secret_bindings.get(integration, {}).get(name)
    expected = origin(approved) if approved else None
    if name in _APP_SECRETS or expected is None or expected[0] != "https":
        raise UnapprovedOutboundSecret(name)
    secret = os.environ.get(name, fallback or "")
    if not secret:
        return ""
    actual = origin(destination if destination is not None else secret)
    if actual != expected:
        raise UnapprovedOutboundSecret(name)
    return secret


SECRET_MASK = "********"


def mask_secret(value: str | None) -> str | None:
    """Hide secret values and inline defaults in API responses."""
    reference = _PLACEHOLDER.fullmatch((value or "").strip())
    return value if not value or (reference and reference.group(2) is None) else SECRET_MASK
