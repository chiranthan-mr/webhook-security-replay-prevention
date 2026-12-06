import hashlib
import hmac
import json
import time

import pytest

from app import create_app
from webhook_security import (
    calculate_webhook_signature,
    verify_webhook_signature,
)


TEST_SECRET = "parity-test-secret"


@pytest.mark.parametrize(
    ("timestamp", "raw_body"),
    [
        ("1735689600", b'{"event_id":"evt_1","value":1}'),
        ("1762041600", b'{ "event_id" : "evt_2", "message" : "raw bytes matter" }'),
        ("0012345678", b""),
    ],
)
def test_signature_helper_matches_existing_webhook_hmac_algorithm(
    timestamp, raw_body
):
    signed_payload = timestamp.encode("utf-8") + b"." + raw_body
    existing_algorithm_signature = hmac.new(
        TEST_SECRET.encode("utf-8"), signed_payload, hashlib.sha256
    ).hexdigest()

    assert (
        calculate_webhook_signature(TEST_SECRET, timestamp, raw_body)
        == existing_algorithm_signature
    )
    assert verify_webhook_signature(
        TEST_SECRET, timestamp, raw_body, existing_algorithm_signature
    )
    assert not verify_webhook_signature(
        TEST_SECRET, timestamp, raw_body, "0" * 64
    )


def test_unchanged_webhook_route_accepts_signature_from_shared_helper(
    monkeypatch, tmp_path
):
    monkeypatch.setenv("WEBHOOK_SECRET", TEST_SECRET)
    app = create_app(
        {
            "TESTING": True,
            "DATABASE": str(tmp_path / "parity.sqlite3"),
        }
    )
    timestamp = str(int(time.time()))
    raw_body = json.dumps(
        {"event_id": "evt_shared_hmac_parity"}, separators=(",", ":")
    ).encode("utf-8")
    signature = calculate_webhook_signature(TEST_SECRET, timestamp, raw_body)

    response = app.test_client().post(
        "/webhook",
        data=raw_body,
        content_type="application/json",
        headers={
            "X-Webhook-Timestamp": timestamp,
            "X-Webhook-Signature": signature,
        },
    )

    assert response.status_code == 200
