import hashlib
import hmac
import json
import sqlite3
import time

import pytest

from app import create_app
from dashboard_data import get_dashboard_data


SECRET = "test-secret-for-signature-checks"
TIMESTAMP = str(int(time.time()))
BODY = b'{"event_id":"evt_001","event":"payment.succeeded","payment_id":"pay_123","amount":2500}'


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("WEBHOOK_SECRET", SECRET)
    app = create_app(
        {
            "TESTING": True,
            "DATABASE": str(tmp_path / "processed_events.sqlite3"),
        }
    )
    return app.test_client()


def sign_body(body, timestamp=TIMESTAMP):
    signed_payload = timestamp.encode("utf-8") + b"." + body
    return hmac.new(SECRET.encode("utf-8"), signed_payload, hashlib.sha256).hexdigest()


def send_webhook(client, body=BODY, timestamp=TIMESTAMP, signature=None):
    return client.post(
        "/webhook",
        data=body,
        content_type="application/json",
        headers={
            "X-Webhook-Timestamp": timestamp,
            "X-Webhook-Signature": signature or sign_body(body, timestamp),
        },
    )


def make_event_body(event_id):
    return json.dumps(
        {"event_id": event_id, "event": "payment.succeeded"}, separators=(",", ":")
    ).encode("utf-8")


def stored_event_ids(client):
    with sqlite3.connect(client.application.config["DATABASE"]) as connection:
        rows = connection.execute("SELECT event_id FROM processed_events").fetchall()
    return {row[0] for row in rows}


def test_health_endpoint_returns_json_status(client):
    response = client.get("/health")

    assert response.status_code == 200
    assert response.get_json() == {"status": "ok"}


def test_webhook_accepts_valid_signature(client):
    response = send_webhook(client)

    assert response.status_code == 200
    assert response.get_json()["status"] == "success"


def test_webhook_rejects_invalid_signature(client):
    response = send_webhook(client, signature="not-a-valid-signature")

    assert response.status_code == 401


def test_webhook_rejects_missing_signature(client):
    response = client.post(
        "/webhook",
        data=BODY,
        content_type="application/json",
        headers={"X-Webhook-Timestamp": TIMESTAMP},
    )

    assert response.status_code == 401


def test_valid_new_event_is_accepted(client):
    body = make_event_body("evt_new")

    response = send_webhook(client, body=body)

    assert response.status_code == 200
    assert "evt_new" in stored_event_ids(client)


def test_same_event_submitted_twice_is_rejected(client):
    body = make_event_body("evt_duplicate")

    first_response = send_webhook(client, body=body)
    second_response = send_webhook(client, body=body)

    assert first_response.status_code == 200
    assert second_response.status_code == 409


def test_expired_timestamp_is_rejected(client):
    timestamp = str(int(time.time()) - 301)
    body = make_event_body("evt_expired")

    response = send_webhook(client, body=body, timestamp=timestamp)

    assert response.status_code == 401
    assert "evt_expired" not in stored_event_ids(client)


def test_future_timestamp_is_rejected(client):
    timestamp = str(int(time.time()) + 301)
    body = make_event_body("evt_future")

    response = send_webhook(client, body=body, timestamp=timestamp)

    assert response.status_code == 401
    assert "evt_future" not in stored_event_ids(client)


def test_invalid_signature_is_not_stored(client):
    body = make_event_body("evt_invalid_signature")

    response = send_webhook(client, body=body, signature="not-a-valid-signature")

    assert response.status_code == 401
    assert "evt_invalid_signature" not in stored_event_ids(client)


def test_different_event_ids_are_accepted(client):
    first_body = make_event_body("evt_first")
    second_body = make_event_body("evt_second")

    first_response = send_webhook(client, body=first_body)
    second_response = send_webhook(client, body=second_body)

    assert first_response.status_code == 200
    assert second_response.status_code == 200
    assert stored_event_ids(client) == {"evt_first", "evt_second"}


def test_duplicate_protection_persists_after_database_reconnection(client):
    body = make_event_body("evt_persistent")
    first_response = send_webhook(client, body=body)
    database_path = client.application.config["DATABASE"]

    reconnected_app = create_app(
        {"TESTING": True, "DATABASE": database_path}
    )
    second_response = send_webhook(reconnected_app.test_client(), body=body)

    assert first_response.status_code == 200
    assert second_response.status_code == 409


def test_dashboard_reads_request_decisions_without_payload_details(client):
    body = json.dumps(
        {
            "event_id": "evt_dashboard",
            "message": "Payment for invoice INV-8841 was completed successfully.",
            "amount": 2750,
        },
        separators=(",", ":"),
    ).encode("utf-8")

    accepted_response = send_webhook(client, body=body)
    duplicate_response = send_webhook(client, body=body)
    rejected_response = send_webhook(
        client,
        body=make_event_body("evt_untrusted"),
        signature="invalid-signature",
    )

    dashboard = get_dashboard_data(client.application.config["DATABASE"])

    assert accepted_response.status_code == 200
    assert duplicate_response.status_code == 409
    assert rejected_response.status_code == 401
    assert dashboard["summary"]["total_requests"] == 3
    assert dashboard["summary"]["accepted_requests"] == 1
    assert dashboard["summary"]["duplicate_attempts"] == 1
    assert dashboard["summary"]["rejected_requests"] == 1
    assert all(
        set(event)
        == {
            "received_at",
            "event_id",
            "security_decision",
            "nlp_prediction",
            "normal_probability",
            "suspicious_probability",
        }
        for event in dashboard["events"]
    )