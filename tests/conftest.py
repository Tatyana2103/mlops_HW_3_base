"""Общие фикстуры: отдельная БД не нужна — используем основную, но чистим."""
import os
import pytest
import httpx


@pytest.fixture(autouse=True)
def clean_state():
    """Перед каждым тестом чистим диалоги/запросы/память/предложения."""
    from nimbus.storage.db import connect
    try:
        with connect() as conn, conn.cursor() as cur:
            for t in ("request_sources", "tool_calls", "request_stages",
                      "agent_requests", "proposals", "messages",
                      "dialogs", "memory_index", "memory_facts"):
                cur.execute(f"DELETE FROM {t}")
            cur.execute("DELETE FROM domain.tickets WHERE ticket_id NOT IN ('T100','T101','T200')")
            conn.commit()
    except Exception:
        pass
    yield
    
@pytest.fixture(autouse=True)
def reset_faults():
    try:
        httpx.post("http://domain:8100/faults/lost-write-once",
                   params={"enabled": False}, timeout=5.0)
    except Exception:
        pass
    yield