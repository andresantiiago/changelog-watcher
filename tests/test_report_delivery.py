import asyncio

import httpx

from changelog_watcher import webhooks
from changelog_watcher.config import get_settings
from changelog_watcher.main import create_app


def test_report_delivery_releases_sqlite_write_lock(tmp_path, monkeypatch):
    async def check():
        app = create_app()
        delivery_started = asyncio.Event()
        finish_delivery = asyncio.Event()

        async def slow_webhook(hook, data, markdown, client):
            delivery_started.set()
            await finish_delivery.wait()
            return {"webhook": hook.name, "ok": False, "detail": "delivery failed"}

        monkeypatch.setattr(webhooks, "send_webhook", slow_webhook)
        transport = httpx.ASGITransport(app=app)
        async with (
            app.router.lifespan_context(app),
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

    with monkeypatch.context() as env:
        env.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'reports.db'}")
        get_settings.cache_clear()
        try:
            asyncio.run(check())
        finally:
            get_settings.cache_clear()
