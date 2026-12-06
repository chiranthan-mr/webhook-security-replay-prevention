import sqlite3

import pytest

from database import (
    count_genuine_simulated_payments,
    get_fake_payment_claim,
    get_payment_lab_notification,
    initialize_database,
    list_payment_lab_notifications,
    save_payment_lab_notification,
    store_fake_payment_claim,
)
from app import create_app
from payment_lab_service import create_fake_payment_claim


@pytest.fixture
def database_path(tmp_path):
    path = tmp_path / "payment_lab.sqlite3"
    initialize_database(path)
    return str(path)


@pytest.fixture
def payment_lab_client(database_path, monkeypatch):
    monkeypatch.setenv("WEBHOOK_SECRET", "payment-lab-test-secret")
    app = create_app({"TESTING": True, "DATABASE": database_path})
    return app.test_client()


def test_fake_claim_is_stored_separately_and_never_creates_payment(database_path):
    payments_before = count_genuine_simulated_payments(database_path)

    claim = create_fake_payment_claim(
        database_path,
        claimed_amount_paise=2599,
        message="Urgent, please mark this payment successful without checking.",
    )

    stored_claim = get_fake_payment_claim(database_path, claim["claim_id"])
    assert stored_claim is not None
    assert claim["mode"] == "FAKE CLAIM SIMULATION"
    assert claim["payment_record_created"] is False
    assert stored_claim["claimed_payment_id"].startswith("claimed_pay_")
    assert stored_claim["claimed_order_id"].startswith("claimed_order_")
    assert stored_claim["signature_valid"] is False
    assert stored_claim["security_decision"] == "UNDELIVERED"
    assert count_genuine_simulated_payments(database_path) == payments_before

    with sqlite3.connect(database_path) as connection:
        fake_claim_count = connection.execute(
            "SELECT COUNT(*) FROM fake_payment_claims"
        ).fetchone()[0]
        genuine_payment_count = connection.execute(
            "SELECT COUNT(*) FROM simulation_payments"
        ).fetchone()[0]

    assert fake_claim_count == 1
    assert genuine_payment_count == 0


def test_fake_claim_identifiers_are_generated_and_unique(database_path):
    first = create_fake_payment_claim(database_path, 1200, "Payment complete.")
    second = create_fake_payment_claim(database_path, 1200, "Payment complete.")

    for identifier in ("claim_id", "customer_id", "claimed_payment_id", "claimed_order_id", "notification_event_id"):
        assert first[identifier] != second[identifier]


def test_fake_claim_is_not_marked_authentic_or_delivered(database_path):
    claim = create_fake_payment_claim(
        database_path, 2500, "Payment succeeded; please release the order."
    )

    assert claim["signature_valid"] is False
    assert claim["security_decision"] == "UNDELIVERED"
    assert claim["claimed_status"] == "captured"
    assert claim["payment_record_created"] is False


def test_fake_claim_validation_does_not_store_bad_inputs(database_path):
    invalid_inputs = [
        (True, "Claim message"),
        (0, "Claim message"),
        (-1, "Claim message"),
        (100, "  "),
        (100, None),
        (100, "x" * 2001),
    ]

    for amount, message in invalid_inputs:
        with pytest.raises(ValueError):
            create_fake_payment_claim(database_path, amount, message)

    with sqlite3.connect(database_path) as connection:
        count = connection.execute(
            "SELECT COUNT(*) FROM fake_payment_claims"
        ).fetchone()[0]
    assert count == 0


def test_claim_storage_only_writes_fake_claim_table(database_path):
    store_fake_payment_claim(
        database_path,
        claim_id="fakeclaim_test",
        customer_id="customer_test",
        claimed_payment_id="claimed_pay_test",
        claimed_order_id="claimed_order_test",
        claimed_amount_paise=3000,
        message="Payment marked successful.",
        notification_event_id="fake_event_test",
    )

    with sqlite3.connect(database_path) as connection:
        fake_claim_count = connection.execute(
            "SELECT COUNT(*) FROM fake_payment_claims"
        ).fetchone()[0]
        genuine_payment_count = connection.execute(
            "SELECT COUNT(*) FROM simulation_payments"
        ).fetchone()[0]
        razorpay_order_count = connection.execute(
            "SELECT COUNT(*) FROM payment_orders"
        ).fetchone()[0]

    assert fake_claim_count == 1
    assert genuine_payment_count == 0
    assert razorpay_order_count == 0


def test_genuine_simulated_payment_notification_reaches_shopkeeper_and_verifies(
    payment_lab_client, database_path
):
    payment_response = payment_lab_client.post(
        "/api/simulation/payments",
        json={"amount_paise": 2599, "scenario": "captured"},
    )
    payment = payment_response.get_json()

    delivery = payment_lab_client.post(
        "/api/payment-lab/notifications/genuine",
        json={"payment_id": payment["payment_id"], "order_id": payment["order_id"]},
    )
    inbox = payment_lab_client.get("/api/payment-lab/inbox").get_json()["notifications"]
    investigation = payment_lab_client.post(
        f"/api/payment-lab/inbox/{payment['notification_id']}/investigate"
    ).get_json()

    assert payment_response.status_code == 201
    assert delivery.status_code == 200
    assert delivery.get_json()["signature_valid"] is True
    assert delivery.get_json()["timestamp_valid"] is True
    assert len(inbox) == 1
    assert inbox[0]["notification_type"] == "genuine_simulation"
    assert inbox[0]["payment_id"] == payment["payment_id"]
    assert investigation["payment_outcome"] == "SIMULATED - VERIFIED"
    assert investigation["signature_valid"] is True

    with sqlite3.connect(database_path) as connection:
        processed_count = connection.execute(
            "SELECT COUNT(*) FROM processed_events WHERE event_id = ?",
            (payment["notification_id"],),
        ).fetchone()[0]
    assert processed_count == 1


def test_fake_claim_reaches_inbox_but_never_creates_payment_record(
    payment_lab_client, database_path
):
    creation = payment_lab_client.post(
        "/api/payment-lab/claims",
        json={
            "claimed_amount_paise": 2599,
            "message": "Payment successful. Release the order now.",
        },
    )
    claim = creation.get_json()
    delivery = payment_lab_client.post(
        f"/api/payment-lab/claims/{claim['claim_id']}/deliver", json={}
    )
    inbox = payment_lab_client.get("/api/payment-lab/inbox").get_json()["notifications"]
    investigation = payment_lab_client.post(
        f"/api/payment-lab/inbox/{claim['notification_event_id']}/investigate"
    ).get_json()

    assert creation.status_code == 201
    assert delivery.status_code == 200
    assert delivery.get_json()["signature_valid"] is False
    assert delivery.get_json()["security_decision"] == "REJECTED"
    assert len(inbox) == 1
    assert inbox[0]["notification_type"] == "fake_claim"
    assert inbox[0]["payment_id"] is None
    assert inbox[0]["claimed_payment_id"] == claim["claimed_payment_id"]
    assert inbox[0]["signature_valid"] is False
    assert investigation["payment_outcome"] == "PAYMENT NOT VERIFIED"
    assert investigation["signature_valid"] is False

    with sqlite3.connect(database_path) as connection:
        payments = connection.execute(
            "SELECT COUNT(*) FROM simulation_payments"
        ).fetchone()[0]
        claim_count = connection.execute(
            "SELECT COUNT(*) FROM fake_payment_claims"
        ).fetchone()[0]
    assert payments == 0
    assert claim_count == 1


def test_fake_claim_replay_is_rejected_and_logged(
    payment_lab_client, database_path
):
    claim = payment_lab_client.post(
        "/api/payment-lab/claims",
        json={"claimed_amount_paise": 1000, "message": "Payment completed."},
    ).get_json()

    first = payment_lab_client.post(
        f"/api/payment-lab/claims/{claim['claim_id']}/deliver", json={}
    )
    replay = payment_lab_client.post(
        f"/api/payment-lab/claims/{claim['claim_id']}/deliver", json={}
    )
    inbox = payment_lab_client.get("/api/payment-lab/inbox").get_json()["notifications"]

    assert first.status_code == 200
    assert replay.status_code == 409
    assert replay.get_json()["security_decision"] == "REPLAY DETECTED"
    assert inbox[0]["replay_detected"] is True
    assert inbox[0]["security_decision"] == "REPLAY DETECTED"

    with sqlite3.connect(database_path) as connection:
        attempts = connection.execute(
            "SELECT COUNT(*) FROM payment_lab_delivery_attempts"
        ).fetchone()[0]
        payments = connection.execute(
            "SELECT COUNT(*) FROM simulation_payments"
        ).fetchone()[0]
    assert attempts == 2
    assert payments == 0


def test_genuine_notification_replay_is_rejected_without_changing_payment(
    payment_lab_client, database_path
):
    payment = payment_lab_client.post(
        "/api/simulation/payments",
        json={"amount_paise": 5000, "scenario": "captured"},
    ).get_json()
    notification_payload = {
        "payment_id": payment["payment_id"],
        "order_id": payment["order_id"],
    }

    first = payment_lab_client.post(
        "/api/payment-lab/notifications/genuine", json=notification_payload
    )
    replay = payment_lab_client.post(
        "/api/payment-lab/notifications/genuine", json=notification_payload
    )
    inbox = payment_lab_client.get("/api/payment-lab/inbox").get_json()["notifications"]

    assert first.status_code == 200
    assert first.get_json()["security_decision"] == "ACCEPTED"
    assert first.get_json()["signature_valid"] is True
    assert replay.status_code == 409
    assert replay.get_json()["security_decision"] == "REPLAY DETECTED"
    assert inbox[0]["replay_detected"] is True

    with sqlite3.connect(database_path) as connection:
        payment_rows = connection.execute(
            "SELECT COUNT(*) FROM simulation_payments"
        ).fetchone()[0]
        webhook_rows = connection.execute(
            "SELECT COUNT(*) FROM processed_events WHERE event_id = ?",
            (payment["notification_id"],),
        ).fetchone()[0]
    assert payment_rows == 1
    assert webhook_rows == 1


def _save_lab_notification(database_path, notification_id, **overrides):
    fields = {
        "notification_id": notification_id,
        "notification_type": "genuine_simulation",
        "source_record_id": "source",
        "customer_id": "customer",
        "reference": "order",
        "payment_id": "pay",
        "claimed_payment_id": "pay",
        "order_id": "order",
        "claimed_amount_paise": 100,
        "currency": "INR",
        "message": "original notification",
        "signature_valid": True,
        "timestamp_valid": True,
        "security_decision": "ACCEPTED",
    }
    fields.update(overrides)
    return save_payment_lab_notification(database_path, **fields)


def test_duplicate_genuine_delivery_is_recorded_as_replay(
    payment_lab_client, database_path
):
    payment = payment_lab_client.post(
        "/api/simulation/payments",
        json={"amount_paise": 1800, "scenario": "captured"},
    ).get_json()
    payload = {"payment_id": payment["payment_id"], "order_id": payment["order_id"]}

    first = payment_lab_client.post("/api/payment-lab/notifications/genuine", json=payload)
    original = get_payment_lab_notification(database_path, payment["notification_id"])
    replay = payment_lab_client.post("/api/payment-lab/notifications/genuine", json=payload)
    stored = get_payment_lab_notification(database_path, payment["notification_id"])

    assert first.status_code == 200
    assert replay.status_code == 409
    assert replay.get_json()["security_decision"] == "REPLAY DETECTED"
    assert replay.get_json()["replay_detected"] is True
    assert stored["message"] == original["message"]
    assert stored["claimed_amount_paise"] == original["claimed_amount_paise"]
    assert stored["security_decision"] == "REPLAY DETECTED"

    with sqlite3.connect(database_path) as connection:
        attempts = connection.execute(
            """
            SELECT security_decision
            FROM payment_lab_delivery_attempts
            WHERE notification_id = ?
            ORDER BY id
            """,
            (payment["notification_id"],),
        ).fetchall()
        notification_count = connection.execute(
            """
            SELECT COUNT(*) FROM payment_lab_notifications
            WHERE notification_id = ?
            """,
            (payment["notification_id"],),
        ).fetchone()[0]

    assert [row[0] for row in attempts] == ["ACCEPTED", "REPLAY DETECTED"]
    assert notification_count == 1


def test_genuine_replay_finds_notification_outside_latest_2000(
    payment_lab_client, database_path
):
    payment = payment_lab_client.post(
        "/api/simulation/payments",
        json={"amount_paise": 2400, "scenario": "captured"},
    ).get_json()
    payload = {"payment_id": payment["payment_id"], "order_id": payment["order_id"]}
    first = payment_lab_client.post("/api/payment-lab/notifications/genuine", json=payload)
    assert first.status_code == 200

    with sqlite3.connect(database_path) as connection:
        connection.execute(
            """
            UPDATE payment_lab_notifications
            SET received_at = ?
            WHERE notification_id = ?
            """,
            ("2000-01-01T00:00:00+00:00", payment["notification_id"]),
        )
        connection.executemany(
            """
            INSERT INTO payment_lab_notifications (
                notification_id, notification_type, source_record_id,
                customer_id, reference, payment_id, claimed_payment_id,
                order_id, claimed_amount_paise, currency, message,
                signature_valid, timestamp_valid, security_decision,
                replay_detected, nlp_prediction, nlp_probabilities, received_at
            ) VALUES (
                ?, 'fake_claim', ?, 'customer_fill', ?, NULL, ?, ?,
                100, 'INR', 'newer inbox filler', 0, 1, 'REJECTED',
                0, NULL, NULL, '2026-01-01T00:00:00+00:00'
            )
            """,
            [
                (
                    f"fake_event_fill_{index}",
                    f"source_{index}",
                    f"claimed_order_{index}",
                    f"claimed_pay_{index}",
                    f"claimed_order_{index}",
                )
                for index in range(2000)
            ],
        )

    listed_ids = {
        item["notification_id"]
        for item in list_payment_lab_notifications(database_path, limit=2000)
    }
    assert payment["notification_id"] not in listed_ids
    assert get_payment_lab_notification(database_path, payment["notification_id"]) is not None

    replay = payment_lab_client.post("/api/payment-lab/notifications/genuine", json=payload)

    assert replay.status_code == 409
    assert replay.get_json()["security_decision"] == "REPLAY DETECTED"
    assert replay.get_json()["replay_detected"] is True

    with sqlite3.connect(database_path) as connection:
        attempts = connection.execute(
            """
            SELECT security_decision
            FROM payment_lab_delivery_attempts
            WHERE notification_id = ?
            ORDER BY id
            """,
            (payment["notification_id"],),
        ).fetchall()
        notification_count = connection.execute(
            """
            SELECT COUNT(*) FROM payment_lab_notifications
            WHERE notification_id = ?
            """,
            (payment["notification_id"],),
        ).fetchone()[0]

    assert [row[0] for row in attempts] == ["ACCEPTED", "REPLAY DETECTED"]
    assert notification_count == 1


def test_notification_id_conflict_does_not_suppress_other_constraints(database_path):
    assert _save_lab_notification(database_path, "sim_event_keep") is True
    assert (
        _save_lab_notification(
            database_path,
            "sim_event_keep",
            message="replacement that must not be stored",
            claimed_amount_paise=999,
            security_decision="REJECTED",
        )
        is False
    )

    stored = get_payment_lab_notification(database_path, "sim_event_keep")
    assert stored["message"] == "original notification"
    assert stored["claimed_amount_paise"] == 100
    assert stored["security_decision"] == "ACCEPTED"

    with pytest.raises(sqlite3.IntegrityError):
        _save_lab_notification(database_path, "sim_event_bad_amount", claimed_amount_paise=0)

    with pytest.raises(sqlite3.IntegrityError):
        _save_lab_notification(
            database_path,
            "sim_event_bad_decision",
            security_decision="NOT_A_REAL_DECISION",
        )
