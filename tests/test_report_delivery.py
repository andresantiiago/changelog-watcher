import asyncio

import httpx
import pytest

from changelog_watcher import webhooks
from changelog_watcher.config import get_settings
from changelog_watcher.main import create_app


@pytest.fixture
def sqlite_app(tmp_path, monkeypatch):
    with monkeypatch.context() as env:
        env.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'reports.db'}")
        get_settings.cache_clear()
        try:
            yield create_app()
        finally:
            get_settings.cache_clear()


def test_report_delivery_releases_sqlite_write_lock(sqlite_app, monkeypatch):
    async def check():
        delivery_started = asyncio.Event()
        finish_delivery = asyncio.Event()

        async def slow_webhook(hook, data, markdown, client):
            delivery_started.set()
            await finish_delivery.wait()
            return {"webhook": hook.name, "ok": False, "detail": "delivery failed"}

        monkeypatch.setattr(webhooks, "send_webhook", slow_webhook)
        transport = httpx.ASGITransport(app=sqlite_app)
        async with (
            sqlite_app.router.lifespan_context(sqlite_app),
            httpx.AsyncClient(transport=transport, base_url="http://testserver") as client,
        ):
            hook = await client.post("/api/webhooks", json={"name": "stub", "url": "https://hooks.example/"})
            assert hook.status_code == 201
            report = asyncio.create_task(client.post("/api/reports", json={"send": True}))
            try:
                await asyncio.wait_for(delivery_started.wait(), timeout=2)
                history = (await client.get("/api/reports")).json()
                assert len(history) == 1 and history[0]["delivery"] == []
                async with asyncio.timeout(2):
                    response = await client.post("/api/environments", json={"name": "test"})
                assert response.status_code == 201
            finally:
                finish_delivery.set()
                response = await report
            assert response.status_code == 201
            stored = (await client.get(f"/api/reports/{response.json()['id']}")).json()
            assert stored["delivery"] == response.json()["delivery"]
            assert stored["delivery"][0]["ok"] is False

    asyncio.run(check())


@pytest.mark.parametrize("replace", ["report", "webhook"])
def test_report_delivery_does_not_update_reused_sqlite_ids(sqlite_app, monkeypatch, replace):
    async def check():
        delivery_started = asyncio.Event()
        finish_delivery = asyncio.Event()

        async def slow_webhook(hook, data, markdown, client):
            delivery_started.set()
            await finish_delivery.wait()
            return {"webhook": hook.name, "ok": True, "detail": "sent"}

        monkeypatch.setattr(webhooks, "send_webhook", slow_webhook)
        transport = httpx.ASGITransport(app=sqlite_app)
        async with (
            sqlite_app.router.lifespan_context(sqlite_app),
            httpx.AsyncClient(transport=transport, base_url="http://testserver") as client,
        ):
            hook = await client.post(
                "/api/webhooks", json={"name": "original", "url": "https://hooks.example/original"}
            )
            assert hook.status_code == 201
            report = await client.post("/api/reports")
            assert report.status_code == 201
            hook_id, report_id = hook.json()["id"], report.json()["id"]
            delivery = asyncio.create_task(client.post(f"/api/reports/{report_id}/send"))
            try:
                await asyncio.wait_for(delivery_started.wait(), timeout=2)
                if replace == "report":
                    assert (await client.delete(f"/api/reports/{report_id}")).status_code == 204
                    replacement = await client.post("/api/reports")
                    assert replacement.status_code == 201 and replacement.json()["id"] == report_id
                else:
                    assert (await client.delete(f"/api/webhooks/{hook_id}")).status_code == 204
                    replacement = await client.post(
                        "/api/webhooks", json={"name": "replacement", "url": "https://hooks.example/replacement"}
                    )
                    assert replacement.status_code == 201 and replacement.json()["id"] == hook_id
            finally:
                finish_delivery.set()
                response = await delivery

            assert response.status_code == 200
            [result] = response.json()["delivery"]
            assert result["ok"] and result["webhook"] == "original"
            saved_report = (await client.get(f"/api/reports/{report_id}")).json()
            assert saved_report["delivery"] == ([] if replace == "report" else [result])
            [saved_hook] = (await client.get("/api/webhooks")).json()
            assert saved_hook["last_status"] == (None if replace == "webhook" else "OK: sent")

    asyncio.run(check())
