from datetime import date, timedelta

from dashboard_data import get_dashboard_data, get_payment_lab_dashboard_data
from database import (
    create_simulated_payment,
    initialize_database,
    process_webhook_event,
    record_payment_verification,
    record_webhook_event,
    save_payment_order,
    verify_simulated_payment,
)
from payment_lab_service import create_fake_payment_claim, deliver_fake_payment_claim


def test_missing_database_returns_empty_results_without_creating_a_file(tmp_path):
    database_path = tmp_path / "not_created.sqlite3"

    dashboard = get_dashboard_data(database_path)

    assert dashboard["summary"]["total_requests"] == 0
    assert dashboard["events"] == []
    assert not database_path.exists()


def test_dashboard_aggregates_accepted_rejected_and_duplicate_requests(tmp_path):
    database_path = tmp_path / "webhooks.sqlite3"
    initialize_database(database_path)
    normal_analysis = {
        "predicted_class": "normal",
        "probabilities": {"normal": 0.9, "suspicious": 0.1},
    }
    suspicious_analysis = {
        "predicted_class": "suspicious",
        "probabilities": {"normal": 0.2, "suspicious": 0.8},
    }

    accepted = process_webhook_event(
        database_path, "evt_accepted", 1762041600, normal_analysis
    )
    duplicate = process_webhook_event(
        database_path, "evt_accepted", 1762041600, suspicious_analysis
    )
    record_webhook_event(database_path, "rejected")

    dashboard = get_dashboard_data(database_path)

    assert accepted == "accepted"
    assert duplicate == "duplicate"
    assert dashboard["summary"] == {
        "total_requests": 3,
        "accepted_requests": 1,
        "rejected_requests": 1,
        "duplicate_attempts": 1,
        "normal_predictions": 1,
        "suspicious_predictions": 1,
    }
    accepted_event = next(
        event for event in dashboard["events"] if event["security_decision"] == "accepted"
    )
    assert accepted_event["normal_probability"] == 0.9
    assert accepted_event["suspicious_probability"] == 0.1


def test_dashboard_filters_by_date_status_and_nlp_classification(tmp_path):
    database_path = tmp_path / "webhooks.sqlite3"
    initialize_database(database_path)
    today = date.today()
    old_date = today - timedelta(days=2)
    record_webhook_event(
        database_path,
        "accepted",
        "evt_today_normal",
        {"predicted_class": "normal", "probabilities": {"normal": 0.8}},
        received_at=f"{today.isoformat()}T10:00:00+00:00",
    )
    record_webhook_event(
        database_path,
        "accepted",
        "evt_old_suspicious",
        {"predicted_class": "suspicious", "probabilities": {"suspicious": 0.9}},
        received_at=f"{old_date.isoformat()}T10:00:00+00:00",
    )
    record_webhook_event(
        database_path,
        "rejected",
        received_at=f"{today.isoformat()}T11:00:00+00:00",
    )

    dashboard = get_dashboard_data(
        database_path,
        start_date=today,
        end_date=today,
        request_statuses=["accepted"],
        classifications=["normal"],
    )

    assert dashboard["summary"]["total_requests"] == 1
    assert dashboard["summary"]["accepted_requests"] == 1
    assert dashboard["events"][0]["event_id"] == "evt_today_normal"


def test_payment_dashboard_metrics_aggregate_stored_provider_simulation_and_claim_records(
    tmp_path,
):
    database_path = tmp_path / "webhooks.sqlite3"
    initialize_database(database_path)

    simulated = create_simulated_payment(database_path, 2500, "captured")
    verify_simulated_payment(
        database_path, simulated["payment_id"], simulated["order_id"]
    )
    save_payment_order(
        database_path,
        "order_provider_1",
        "receipt_provider_1",
        3800,
        "INR",
        "created",
    )
    record_payment_verification(
        database_path,
        "pay_provider_1",
        "order_provider_1",
        "VERIFIED",
        "payment_captured_and_matched",
        expected_amount_paise=3800,
        actual_amount_paise=3800,
        expected_currency="INR",
        actual_currency="INR",
    )
    claim = create_fake_payment_claim(
        database_path, 9000, "Claimed funds received, release this order."
    )
    deliver_fake_payment_claim(database_path, claim["claim_id"])
    deliver_fake_payment_claim(database_path, claim["claim_id"])

    summary = get_payment_lab_dashboard_data(database_path, limit=1)["summary"]

    assert summary["verified_payments"] == 2
    assert summary["razorpay_verified_payments"] == 1
    assert summary["simulated_verified_payments"] == 1
    assert summary["unverified_payment_claims"] == 1
    assert summary["fake_claim_notifications"] == 1
    assert summary["replay_attempts"] == 1