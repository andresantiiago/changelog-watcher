import logging

from changelog_watcher.db import session_scope
from changelog_watcher.models import Environment


def test_log_inside_open_transaction_does_not_touch_it(client):
    """Logging while a session is mid-transaction must not commit/roll back its work."""
    try:
        with session_scope() as s:
            s.add(Environment(name="not-committed"))
            s.flush()
            logging.getLogger("changelog_watcher.test").warning("during the transaction")
            raise RuntimeError("roll back the transaction")
    except RuntimeError:
        pass
    assert "not-committed" not in [e["name"] for e in client.get("/api/environments").json()]
    logs = client.get("/api/logs?q=DURING&level=warning").json()
    assert logs[0]["message"] == "during the transaction"
    assert logs[0]["created_at"].endswith("+00:00")  # UTC offset: the browser shows local time correctly
