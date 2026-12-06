import sqlite3

import pytest

from app import create_app


AMOUNT_PAISE = 2599


@pytest.fixture
def simulation_client(tmp_path, monkeypatch):
    monkeypatch.delenv("RAZORPAY_KEY_ID", raising=False)
    monkeypatch.delenv("RAZORPAY_KEY_SECRET", raising=False)
    app = create_app(
        {
            "TESTING": True,
            "DATABASE": str(tmp_path / "simulation.sqlite3"),
        }
    )
    return app.test_client()


def create_simulation(client, scenario="captured", **extra):
    return client.post(
        "/api/simulation/payments",
        json={
            "amount_paise": AMOUNT_PAISE,
            "scenario": scenario,
            **extra,
        },
    )


def verify_simulation(client, payment_id, order_id, **extra):
    return client.post(
        "/api/simulation/verify",
        json={"payment_id": payment_id, "order_id": order_id, **extra},
    )


def test_captured_simulation_generates_and_verifies_server_records(simulation_client):
    create_response = create_simulation(
        simulation_client,
        order_id="caller_order_id",
        payment_id="caller_payment_id",
        status="failed",
    )
    simulated = create_response.get_json()

    assert create_response.status_code == 201
    assert simulated["mode"] == "SIMULATED"
    assert simulated["payment_status"] == "captured"
    assert simulated["order_id"].startswith("sim_order_")
    assert simulated["payment_id"].startswith("sim_pay_")
    assert simulated["notification_id"].startswith("sim_event_")
    assert simulated["order_id"] != "caller_order_id"
    assert simulated["payment_id"] != "caller_payment_id"

    verification = verify_simulation(
        simulation_client, simulated["payment_id"], simulated["order_id"]
    )

    assert verification.status_code == 200
    assert verification.get_json()["outcome"] == "SIMULATED - VERIFIED"
    assert verification.get_json()["mode"] == "SIMULATED"


def test_local_simulation_needs_no_razorpay_credentials(simulation_client):
    response = create_simulation(simulation_client)

    assert response.status_code == 201
    assert response.get_json()["mode"] == "SIMULATED"


@pytest.mark.parametrize(
    ("scenario", "expected_outcome"),
    [
        ("pending", "SIMULATED - PENDING"),
        ("failed", "SIMULATED - REJECTED"),
    ],
)
def test_pending_and_failed_simulations_do_not_verify(
    simulation_client, scenario, expected_outcome
):
    simulated = create_simulation(simulation_client, scenario).get_json()

    response = verify_simulation(
        simulation_client, simulated["payment_id"], simulated["order_id"]
    )

    assert response.get_json()["outcome"] == expected_outcome


def test_simulated_amount_mismatch_is_detected_from_database(simulation_client):
    simulated = create_simulation(simulation_client, "amount_mismatch").get_json()

    response = verify_simulation(
        simulation_client, simulated["payment_id"], simulated["order_id"]
    )

    assert response.get_json()["outcome"] == "SIMULATED - AMOUNT MISMATCH"
    assert response.get_json()["actual_amount_paise"] == AMOUNT_PAISE + 1
    assert response.get_json()["expected_amount_paise"] == AMOUNT_PAISE


def test_order_mismatch_is_detected_for_two_valid_simulated_records(simulation_client):
    first = create_simulation(simulation_client).get_json()
    second = create_simulation(simulation_client).get_json()

    response = verify_simulation(
        simulation_client, first["payment_id"], second["order_id"]
    )

    assert response.get_json()["outcome"] == "SIMULATED - ORDER MISMATCH"


def test_nonexistent_ids_cannot_create_or_verify_payment(simulation_client):
    response = verify_simulation(
        simulation_client,
        "sim_pay_not_created",
        "sim_order_not_created",
        status="captured",
        amount_paise=AMOUNT_PAISE,
    )

    assert response.get_json()["outcome"] == "SIMULATED - NOT FOUND"
    with sqlite3.connect(simulation_client.application.config["DATABASE"]) as connection:
        count = connection.execute("SELECT COUNT(*) FROM simulation_payments").fetchone()[0]
    assert count == 0


def test_frontend_status_change_cannot_upgrade_pending_record(simulation_client):
    simulated = create_simulation(simulation_client, "pending").get_json()

    response = verify_simulation(
        simulation_client,
        simulated["payment_id"],
        simulated["order_id"],
        status="captured",
        payment_status="captured",
    )

    assert response.get_json()["outcome"] == "SIMULATED - PENDING"
    assert response.get_json()["payment_status"] == "pending"


def test_simulated_notification_replay_is_detected(simulation_client):
    simulated = create_simulation(simulation_client).get_json()
    payload = {
        "order_id": simulated["order_id"],
        "notification_id": simulated["notification_id"],
    }

    first = simulation_client.post("/api/simulation/notifications", json=payload)
    replay = simulation_client.post("/api/simulation/notifications", json=payload)
    unknown = simulation_client.post(
        "/api/simulation/notifications",
        json={"order_id": simulated["order_id"], "notification_id": "sim_event_forged"},
    )

    assert first.status_code == 200
    assert first.get_json()["outcome"] == "SIMULATED - DELIVERED"
    assert replay.status_code == 409
    assert replay.get_json()["outcome"] == "SIMULATED - REPLAY DETECTED"
    assert unknown.status_code == 404
    assert unknown.get_json()["outcome"] == "SIMULATED - NOT FOUND"


def test_simulation_ids_are_unique(simulation_client):
    first = create_simulation(simulation_client).get_json()
    second = create_simulation(simulation_client).get_json()

    assert first["order_id"] != second["order_id"]
    assert first["payment_id"] != second["payment_id"]
    assert first["notification_id"] != second["notification_id"]
