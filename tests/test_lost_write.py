"""Воспроизведение потери ответа после записи."""
import httpx
from nimbus.storage.db import connect

DOMAIN_URL = "http://domain:8100"


def _set_fault(enabled: bool):
    httpx.post(f"{DOMAIN_URL}/faults/lost-write-once",
               params={"enabled": enabled}, timeout=10.0)


def test_lost_write_response_once():
    _set_fault(True)
    try:
        with connect() as conn, conn.cursor() as cur:
            cur.execute(
                "INSERT INTO proposals (user_id, text, status) VALUES ('alice', 'Сбой записи', 'pending') RETURNING proposal_id"
            )
            pid = str(cur.fetchone()[0])
            conn.commit()

        headers = {"Authorization": "Bearer alice-token-dev"}
        r1 = httpx.post(f"http://127.0.0.1:8000/proposals/{pid}/confirm",
                        headers=headers,
                        json={"proposal_id": pid, "idempotency_key": "lost-key-1"})
        assert r1.status_code in (502, 503)

        r2 = httpx.post(f"http://127.0.0.1:8000/proposals/{pid}/confirm",
                        headers=headers,
                        json={"proposal_id": pid, "idempotency_key": "lost-key-1"})
        assert r2.status_code == 200

        with connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM domain.tickets WHERE idempotency_key = 'lost-key-1'")
            assert cur.fetchone()[0] == 1
    finally:
        _set_fault(False)