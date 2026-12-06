import json
import sqlite3
from pathlib import Path


DECISIONS = {"accepted", "rejected", "duplicate"}
CLASSIFICATIONS = {"normal", "suspicious"}


def empty_dashboard_data():
    return {
        "summary": {
            "total_requests": 0,
            "accepted_requests": 0,
            "rejected_requests": 0,
            "duplicate_attempts": 0,
            "normal_predictions": 0,
            "suspicious_predictions": 0,
        },
        "events": [],
    }


def _build_filters(start_date, end_date, request_statuses, classifications):
    conditions = []
    parameters = []

    if start_date:
        conditions.append("date(received_at) >= ?")
        parameters.append(start_date.isoformat())
    if end_date:
        conditions.append("date(received_at) <= ?")
        parameters.append(end_date.isoformat())

    if request_statuses:
        statuses = sorted(set(request_statuses) & DECISIONS)
        if statuses:
            placeholders = ", ".join("?" for _ in statuses)
            conditions.append(f"security_decision IN ({placeholders})")
            parameters.extend(statuses)
        else:
            conditions.append("1 = 0")

    if classifications:
        selected = set(classifications)
        class_values = sorted(selected & CLASSIFICATIONS)
        include_unclassified = "not_analyzed" in selected
        classification_conditions = []
        if class_values:
            placeholders = ", ".join("?" for _ in class_values)
            classification_conditions.append(f"nlp_prediction IN ({placeholders})")
            parameters.extend(class_values)
        if include_unclassified:
            classification_conditions.append("nlp_prediction IS NULL")
        if classification_conditions:
            conditions.append("(" + " OR ".join(classification_conditions) + ")")
        else:
            conditions.append("1 = 0")

    where_clause = " WHERE " + " AND ".join(conditions) if conditions else ""
    return where_clause, parameters


def get_dashboard_data(
    database_path,
    start_date=None,
    end_date=None,
    request_statuses=None,
    classifications=None,
    limit=500,
):
    if not Path(database_path).is_file():
        return empty_dashboard_data()

    connection = sqlite3.connect(database_path)
    connection.row_factory = sqlite3.Row
    try:
        table_exists = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
            ("webhook_events",),
        ).fetchone()
        if table_exists is None:
            return empty_dashboard_data()

        where_clause, parameters = _build_filters(
            start_date, end_date, request_statuses, classifications
        )
        totals = connection.execute(
            """
            SELECT
                COUNT(*) AS total_requests,
                SUM(CASE WHEN security_decision = 'accepted' THEN 1 ELSE 0 END) AS accepted_requests,
                SUM(CASE WHEN security_decision = 'rejected' THEN 1 ELSE 0 END) AS rejected_requests,
                SUM(CASE WHEN security_decision = 'duplicate' THEN 1 ELSE 0 END) AS duplicate_attempts,
                SUM(CASE WHEN nlp_prediction = 'normal' THEN 1 ELSE 0 END) AS normal_predictions,
                SUM(CASE WHEN nlp_prediction = 'suspicious' THEN 1 ELSE 0 END) AS suspicious_predictions
            FROM webhook_events
            """ + where_clause,
            parameters,
        ).fetchone()

        safe_limit = max(1, min(int(limit), 5000))
        rows = connection.execute(
            """
            SELECT received_at, event_id, security_decision,
                   nlp_prediction, nlp_probabilities
            FROM webhook_events
            """ + where_clause + " ORDER BY id DESC LIMIT ?",
            [*parameters, safe_limit],
        ).fetchall()

        events = []
        for row in rows:
            try:
                probabilities = json.loads(row["nlp_probabilities"] or "{}")
            except (TypeError, json.JSONDecodeError):
                probabilities = {}
            if not isinstance(probabilities, dict):
                probabilities = {}
            events.append(
                {
                    "received_at": row["received_at"],
                    "event_id": row["event_id"],
                    "security_decision": row["security_decision"],
                    "nlp_prediction": row["nlp_prediction"],
                    "normal_probability": probabilities.get("normal"),
                    "suspicious_probability": probabilities.get("suspicious"),
                }
            )

        summary = {key: int(totals[key] or 0) for key in empty_dashboard_data()["summary"]}
        return {"summary": summary, "events": events}
    finally:
        connection.close()


def get_payment_lab_dashboard_data(database_path, limit=300):
    empty_result = {
        "summary": {
            "webhook_requests": 0,
            "replay_attempts": 0,
            "verified_payments": 0,
            "razorpay_verified_payments": 0,
            "simulated_verified_payments": 0,
            "unverified_payment_claims": 0,
            "genuine_notifications": 0,
            "fake_claim_notifications": 0,
        },
        "recent_events": [],
    }
    if not Path(database_path).is_file():
        return empty_result

    connection = sqlite3.connect(database_path)
    connection.row_factory = sqlite3.Row
    try:
        existing_tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }

        def count_query(table_name, query, parameters=()):
            if table_name not in existing_tables:
                return 0
            row = connection.execute(query, parameters).fetchone()
            return int(row[0] or 0)

        webhook_requests = count_query(
            "webhook_events", "SELECT COUNT(*) FROM webhook_events"
        )
        webhook_replays = count_query(
            "webhook_events",
            "SELECT COUNT(*) FROM webhook_events WHERE security_decision = 'duplicate'",
        )
        fake_claims = count_query(
            "fake_payment_claims", "SELECT COUNT(*) FROM fake_payment_claims"
        )
        genuine_notifications = count_query(
            "payment_lab_notifications",
            "SELECT COUNT(*) FROM payment_lab_notifications "
            "WHERE notification_type = 'genuine_simulation'",
        )
        delivered_fake_notifications = count_query(
            "payment_lab_notifications",
            "SELECT COUNT(*) FROM payment_lab_notifications "
            "WHERE notification_type = 'fake_claim'",
        )
        razorpay_verified = count_query(
            "payment_verifications",
            "SELECT COUNT(DISTINCT payment_id) FROM payment_verifications "
            "WHERE outcome = 'VERIFIED'",
        )
        simulated_verified = count_query(
            "simulation_verifications",
            "SELECT COUNT(DISTINCT payment_id) FROM simulation_verifications "
            "WHERE outcome = 'SIMULATED - VERIFIED'",
        )
        fake_lab_replays = count_query(
            "payment_lab_delivery_attempts",
            """
            SELECT COUNT(*)
            FROM payment_lab_delivery_attempts AS attempts
            JOIN payment_lab_notifications AS notifications
              ON notifications.notification_id = attempts.notification_id
            WHERE attempts.security_decision = 'REPLAY DETECTED'
              AND notifications.notification_type = 'fake_claim'
            """,
        ) if {"payment_lab_delivery_attempts", "payment_lab_notifications"}.issubset(existing_tables) else 0
        simulation_replays = count_query(
            "simulation_notification_attempts",
            """
            SELECT COUNT(*) FROM simulation_notification_attempts
            WHERE decision = 'SIMULATED - REPLAY DETECTED'
            """,
        )

        summary = {
            "webhook_requests": webhook_requests,
            "replay_attempts": webhook_replays + fake_lab_replays + simulation_replays,
            "verified_payments": razorpay_verified + simulated_verified,
            "razorpay_verified_payments": razorpay_verified,
            "simulated_verified_payments": simulated_verified,
            "unverified_payment_claims": fake_claims,
            "genuine_notifications": genuine_notifications,
            "fake_claim_notifications": delivered_fake_notifications,
        }

        recent_events = []
        safe_limit = max(1, min(int(limit), 2000))
        if "payment_lab_notifications" in existing_tables:
            rows = connection.execute(
                """
                SELECT notification_id, notification_type, source_record_id,
                       customer_id, reference, claimed_amount_paise, currency,
                       signature_valid, timestamp_valid, security_decision,
                       replay_detected, nlp_prediction, received_at
                FROM payment_lab_notifications
                ORDER BY received_at DESC
                LIMIT ?
                """,
                (safe_limit,),
            ).fetchall()
            for row in rows:
                item = dict(row)
                item["signature_valid"] = bool(item["signature_valid"])
                item["timestamp_valid"] = bool(item["timestamp_valid"])
                item["replay_detected"] = bool(item["replay_detected"])
                recent_events.append(item)

        if "fake_payment_claims" in existing_tables and len(recent_events) < safe_limit:
            if "payment_lab_notifications" in existing_tables:
                undelivered_query = """
                    SELECT claims.claim_id, claims.customer_id,
                           claims.claimed_payment_id, claims.claimed_order_id,
                           claims.claimed_amount_paise, claims.currency,
                           claims.message, claims.nlp_prediction, claims.created_at
                    FROM fake_payment_claims AS claims
                    LEFT JOIN payment_lab_notifications AS notifications
                      ON notifications.notification_id = claims.notification_event_id
                    WHERE notifications.notification_id IS NULL
                    ORDER BY claims.created_at DESC
                    LIMIT ?
                    """
            else:
                undelivered_query = """
                    SELECT claim_id, customer_id, claimed_payment_id,
                           claimed_order_id, claimed_amount_paise, currency,
                           message, nlp_prediction, created_at
                    FROM fake_payment_claims
                    ORDER BY created_at DESC
                    LIMIT ?
                    """
            rows = connection.execute(
                undelivered_query,
                (safe_limit - len(recent_events),),
            ).fetchall()
            for row in rows:
                recent_events.append(
                    {
                        "notification_id": row["claim_id"],
                        "notification_type": "fake_claim",
                        "source_record_id": row["claim_id"],
                        "customer_id": row["customer_id"],
                        "reference": row["claimed_order_id"],
                        "claimed_amount_paise": row["claimed_amount_paise"],
                        "currency": row["currency"],
                        "signature_valid": False,
                        "timestamp_valid": False,
                        "security_decision": "NOT DELIVERED",
                        "replay_detected": False,
                        "nlp_prediction": row["nlp_prediction"],
                        "received_at": row["created_at"],
                    }
                )

        recent_events.sort(key=lambda item: item["received_at"], reverse=True)
        return {"summary": summary, "recent_events": recent_events[:safe_limit]}
    finally:
        connection.close()