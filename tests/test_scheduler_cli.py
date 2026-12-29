import asyncio
import json
import runpy
from datetime import timedelta

import pytest
import respx
import uvicorn
from sqlalchemy import select

from changelog_watcher import cli, i18n, refresh, scheduler
from changelog_watcher import db as dbmod
from changelog_watcher.config import get_settings
from changelog_watcher.db import Base, session_scope
from changelog_watcher.models import AppSetting, Project, Report, Webhook

HOOK = "https://hooks.example/x"


@pytest.fixture
def env():
    """Set env vars through this; the settings cache is rebuilt from them and cleared afterwards."""
    with pytest.MonkeyPatch.context() as mp:
        for name in (
            "CONFIG_FILE",
            "REPORT_CRON",
            "REFRESH_INTERVAL_MINUTES",
            "REPORT_SEND_ENABLED",
            "HOST",
            "PORT",
            "APP_LANGUAGE",
        ):
            mp.delenv(name, raising=False)
        mp.setenv("DATABASE_URL", "sqlite:///:memory:")  # the CLI must never touch a real DB
        get_settings.cache_clear()
        i18n.reset()
        yield mp
    get_settings.cache_clear()
    i18n.reset()


@pytest.fixture
def db(env):
    engine = dbmod.init_engine("sqlite:///:memory:")
    yield
    Base.metadata.drop_all(engine)


def save_settings(**values):
    with session_scope() as s:
        for key, value in values.items():
            s.merge(AppSetting(key=key, value=value))


@pytest.mark.parametrize("send", [True, False])
def test_scheduled_report_refreshes_saves_and_delivers_if_enabled(db, env, send):
    env.setenv("REPORT_SEND_ENABLED", str(send))
    with session_scope() as s:
        s.add(Webhook(name="hook", url="${HOOK_URL}"))
    env.setenv("HOOK_URL", HOOK)
    env.setenv("OUTBOUND_SECRET_BINDINGS", '{"webhook": {"HOOK_URL": "https://hooks.example"}}')
    reports_at_refresh = []

    async def fake_refresh():
        with session_scope() as s:
            reports_at_refresh.append(len(list(s.scalars(select(Report)))))

    env.setattr(scheduler, "run_refresh", fake_refresh)
    with respx.mock(assert_all_called=False) as mock:
        route = mock.post(HOOK).respond(200)
        asyncio.run(scheduler.scheduled_report())

    assert reports_at_refresh == [0]  # refreshed once, before the report was built
    with session_scope() as s:
        assert [r.trigger for r in s.scalars(select(Report))] == ["schedule"]
    assert route.call_count == int(send)


def test_effective_schedule_prefers_saved_settings_over_env(db, env):
    env.setenv("REFRESH_INTERVAL_MINUTES", "30")
    env.setenv("REPORT_CRON", "0 1 * * *")
    assert scheduler.effective_schedule() == {"refresh_interval_minutes": 30, "report_cron": "0 1 * * *"}
    save_settings(refresh_interval_minutes="15", report_cron="", language="pt-BR")
    assert scheduler.effective_schedule() == {"refresh_interval_minutes": 15, "report_cron": ""}


def test_scheduler_start_reschedule_and_stop(db, env):
    env.setenv("SCHEDULER_ENABLED", "true")
    env.setenv("TZ", "America/Sao_Paulo")

    async def check():
        scheduler.start_scheduler()
        running = scheduler._scheduler
        try:
            assert running.running
            assert running.get_job("refresh").func is scheduler.run_refresh
            assert running.get_job("refresh").trigger.interval == timedelta(minutes=360)
            assert running.get_job("weekly_report").func is scheduler.scheduled_report
            runs = scheduler.next_runs()
            assert set(runs) == {"refresh", "weekly_report"}
            assert runs["weekly_report"].endswith("T09:00:00-03:00")

            save_settings(refresh_interval_minutes="5", report_cron="")
            scheduler.reschedule()
            assert set(scheduler.next_runs()) == {"refresh"}
            assert running.get_job("refresh").trigger.interval == timedelta(minutes=5)

            save_settings(refresh_interval_minutes="0", report_cron="30 8 * * *")
            scheduler.reschedule()
            assert set(scheduler.next_runs()) == {"weekly_report"}

            running.pause_job("weekly_report")
            assert scheduler.next_runs() == {"weekly_report": None}
        finally:
            scheduler.stop_scheduler()
        await asyncio.sleep(0)  # AsyncIOScheduler shuts down on the next loop iteration
        assert not running.running
        assert scheduler._scheduler is None

    asyncio.run(check())


def test_disabled_scheduler_is_never_created(env):
    env.setenv("SCHEDULER_ENABLED", "false")
    scheduler.start_scheduler()
    scheduler.reschedule()
    scheduler.stop_scheduler()
    assert scheduler._scheduler is None
    assert scheduler.next_runs() == {}


@pytest.mark.parametrize(
    ("environ", "argv", "host", "port"),
    [
        ({}, ["serve"], "0.0.0.0", 8080),
        ({"HOST": "127.0.0.1", "PORT": "9000"}, ["serve"], "127.0.0.1", 9000),
        ({"PORT": "9000"}, ["serve", "--host", "::1", "--port", "81"], "::1", 81),
    ],
)
def test_cli_serve(env, environ, argv, host, port):
    for name, value in environ.items():
        env.setenv(name, value)
    calls = []
    env.setattr(uvicorn, "run", lambda app, **kwargs: calls.append((app, kwargs)))
    cli.main(argv)
    expected = {"host": host, "port": port, "proxy_headers": True, "forwarded_allow_ips": "*"}
    assert calls == [("changelog_watcher.main:app", expected)]


def test_cli_run_as_script(env):
    calls = []
    env.setattr(uvicorn, "run", lambda app, **kwargs: calls.append(app))
    env.setattr("sys.argv", ["changelog-watcher", "serve"])
    runpy.run_path(cli.__file__, run_name="__main__")
    assert calls == ["changelog_watcher.main:app"]


@pytest.fixture
def seed_file(env, tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text(
        "projects:\n  - {name: seeded-app, repository: org/seeded-app}\n"
        "webhooks:\n  - {name: hook, url: '${HOOK_URL}'}\n"
    )
    env.setenv("CONFIG_FILE", str(path))
    env.setenv("HOOK_URL", HOOK)
    env.setenv("OUTBOUND_SECRET_BINDINGS", '{"webhook": {"HOOK_URL": "https://hooks.example"}}')


def test_cli_refresh_loads_seed_and_prints_result(env, seed_file, capsys):
    async def fake_refresh():
        with session_scope() as s:
            return {"projects": [p.name for p in s.scalars(select(Project))]}

    env.setattr(refresh, "run_refresh", fake_refresh)
    cli.main(["refresh"])
    assert json.loads(capsys.readouterr().out) == {"projects": ["seeded-app"]}


@pytest.mark.parametrize(("flags", "days", "sent"), [([], 7, 0), (["--days", "3", "--send"], 3, 1)])
def test_cli_report(seed_file, capsys, flags, days, sent):
    with respx.mock(assert_all_called=False) as mock:
        route = mock.post(HOOK).respond(200)
        cli.main(["report", *flags])
    out = capsys.readouterr().out
    assert f"New versions in the last {days} days" in out
    assert route.call_count == sent
    assert ('"webhook": "hook"' in out) == bool(sent)


def test_cli_requires_a_subcommand(capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main([])
    assert exc.value.code == 2
