import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4


DECISIONS = {"accepted", "rejected", "duplicate"}
PREDICTIONS = {"normal", "suspicious"}
PAYMENT_OUTCOMES = {
    "VERIFIED",
    "NOT FOUND",
    "AMOUNT MISMATCH",
    "ORDER MISMATCH",
    "PENDING",
    "REJECTED",
    "VERIFICATION UNAVAILABLE",
}


def get_database_path():
    default_path = Path(__file__).resolve().parent / "instance" / "processed_events.sqlite3"
    return os.environ.get("WEBHOOK_DATABASE", str(default_path))


def initialize_database(database_path):
    if str(database_path) != ":memory:":
        Path(database_path).parent.mkdir(parents=True, exist_ok=True)

    connection = sqlite3.connect(database_path)
    try:
        with connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS processed_events (
                    event_id TEXT NOT NULL UNIQUE,
                    timestamp INTEGER NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS webhook_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    received_at TEXT NOT NULL,
                    event_id TEXT,
                    security_decision TEXT NOT NULL
                        CHECK (security_decision IN ('accepted', 'rejected', 'duplicate')),
                    nlp_prediction TEXT
                        CHECK (nlp_prediction IS NULL OR nlp_prediction IN ('normal', 'suspicious')),
                    nlp_probabilities TEXT
                )
                """
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_webhook_events_received_at "
                "ON webhook_events (received_at)"
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS payment_orders (
                    order_id TEXT PRIMARY KEY,
                    receipt TEXT NOT NULL UNIQUE,
                    expected_amount_paise INTEGER NOT NULL CHECK (expected_amount_paise > 0),
                    currency TEXT NOT NULL,
                    order_status TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS payment_verifications (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    payment_id TEXT NOT NULL,
                    order_id TEXT NOT NULL,
                    outcome TEXT NOT NULL CHECK (
                        outcome IN (
                            'VERIFIED', 'NOT FOUND', 'AMOUNT MISMATCH',
                            'ORDER MISMATCH', 'PENDING', 'REJECTED',
                            'VERIFICATION UNAVAILABLE'
                        )
                    ),
                    reason_code TEXT NOT NULL,
                    expected_amount_paise INTEGER,
                    actual_amount_paise INTEGER,
                    expected_currency TEXT,
                    actual_currency TEXT,
                    verified_at TEXT NOT NULL
                )
                """
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_payment_verifications_verified_at "
                "ON payment_verifications (verified_at)"
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS simulation_orders (
                    order_id TEXT PRIMARY KEY,
                    expected_amount_paise INTEGER NOT NULL CHECK (expected_amount_paise > 0),
                    currency TEXT NOT NULL CHECK (currency = 'INR'),
                    notification_id TEXT NOT NULL UNIQUE,
                    created_at TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS simulation_payments (
                    payment_id TEXT PRIMARY KEY,
                    order_id TEXT NOT NULL UNIQUE,
                    amount_paise INTEGER NOT NULL CHECK (amount_paise > 0),
                    currency TEXT NOT NULL CHECK (currency = 'INR'),
                    status TEXT NOT NULL CHECK (status IN ('captured', 'pending', 'failed')),
                    created_at TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS simulation_notification_events (
                    notification_id TEXT PRIMARY KEY,
                    order_id TEXT NOT NULL,
                    first_received_at TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS simulation_notification_attempts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    notification_id TEXT NOT NULL,
                    order_id TEXT NOT NULL,
                    decision TEXT NOT NULL CHECK (
                        decision IN ('SIMULATED - DELIVERED', 'SIMULATED - REPLAY DETECTED')
                    ),
                    received_at TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS simulation_verifications (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    payment_id TEXT NOT NULL,
                    submitted_order_id TEXT NOT NULL,
                    outcome TEXT NOT NULL CHECK (
                        outcome IN (
                            'SIMULATED - VERIFIED', 'SIMULATED - NOT FOUND',
                            'SIMULATED - AMOUNT MISMATCH',
                            'SIMULATED - ORDER MISMATCH',
                            'SIMULATED - PENDING', 'SIMULATED - REJECTED'
                        )
                    ),
                    expected_amount_paise INTEGER,
                    actual_amount_paise INTEGER,
                    expected_currency TEXT,
                    actual_currency TEXT,
                    payment_status TEXT,
                    verified_at TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS fake_payment_claims (
                    claim_id TEXT PRIMARY KEY,
                    customer_id TEXT NOT NULL,
                    claimed_payment_id TEXT NOT NULL UNIQUE,
                    claimed_order_id TEXT NOT NULL,
                    claimed_amount_paise INTEGER NOT NULL CHECK (claimed_amount_paise > 0),
                    currency TEXT NOT NULL CHECK (currency = 'INR'),
                    claimed_status TEXT NOT NULL CHECK (claimed_status = 'captured'),
                    message TEXT NOT NULL,
                    notification_event_id TEXT NOT NULL UNIQUE,
                    signature_valid INTEGER NOT NULL CHECK (signature_valid IN (0, 1)),
                    security_decision TEXT NOT NULL CHECK (
                        security_decision IN (
                            'UNDELIVERED', 'REJECTED', 'REPLAY DETECTED'
                        )
                    ),
                    nlp_prediction TEXT CHECK (
                        nlp_prediction IS NULL OR nlp_prediction IN ('normal', 'suspicious')
                    ),
                    nlp_probabilities TEXT,
                    created_at TEXT NOT NULL
                )
                """
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_fake_payment_claims_created_at "
                "ON fake_payment_claims (created_at)"
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS payment_lab_notifications (
                    notification_id TEXT PRIMARY KEY,
                    notification_type TEXT NOT NULL CHECK (
                        notification_type IN ('genuine_simulation', 'fake_claim')
                    ),
                    source_record_id TEXT NOT NULL,
                    customer_id TEXT NOT NULL,
                    reference TEXT NOT NULL,
                    payment_id TEXT,
                    claimed_payment_id TEXT NOT NULL,
                    order_id TEXT NOT NULL,
                    claimed_amount_paise INTEGER NOT NULL CHECK (claimed_amount_paise > 0),
                    currency TEXT NOT NULL,
                    message TEXT NOT NULL,
                    signature_valid INTEGER NOT NULL CHECK (signature_valid IN (0, 1)),
                    timestamp_valid INTEGER NOT NULL CHECK (timestamp_valid IN (0, 1)),
                    security_decision TEXT NOT NULL CHECK (
                        security_decision IN ('ACCEPTED', 'REJECTED', 'REPLAY DETECTED')
                    ),
                    replay_detected INTEGER NOT NULL CHECK (replay_detected IN (0, 1)),
                    nlp_prediction TEXT CHECK (
                        nlp_prediction IS NULL OR nlp_prediction IN ('normal', 'suspicious')
                    ),
                    nlp_probabilities TEXT,
                    received_at TEXT NOT NULL
                )
                """
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_payment_lab_notifications_received_at "
                "ON payment_lab_notifications (received_at)"
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS payment_lab_delivery_attempts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    notification_id TEXT NOT NULL,
                    security_decision TEXT NOT NULL CHECK (
                        security_decision IN ('ACCEPTED', 'REJECTED', 'REPLAY DETECTED')
                    ),
                    signature_valid INTEGER NOT NULL CHECK (signature_valid IN (0, 1)),
                    timestamp_valid INTEGER NOT NULL CHECK (timestamp_valid IN (0, 1)),
                    attempted_at TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS payment_lab_investigations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    notification_id TEXT NOT NULL,
                    payment_outcome TEXT NOT NULL,
                    payment_reason TEXT NOT NULL,
                    signature_valid INTEGER NOT NULL CHECK (signature_valid IN (0, 1)),
                    timestamp_valid INTEGER NOT NULL CHECK (timestamp_valid IN (0, 1)),
                    replay_detected INTEGER NOT NULL CHECK (replay_detected IN (0, 1)),
                    nlp_prediction TEXT,
                    investigation_details TEXT NOT NULL,
                    investigated_at TEXT NOT NULL
                )
                """
            )
    finally:
        connection.close()


def store_processed_event(database_path, event_id, timestamp):
    connection = sqlite3.connect(database_path, timeout=5)
    try:
        with connection:
            connection.execute(
                "INSERT INTO processed_events (event_id, timestamp) VALUES (?, ?)",
                (event_id, timestamp),
            )
        return True
    except sqlite3.IntegrityError:
        return False
    finally:
        connection.close()


def _insert_webhook_event(
    connection, security_decision, event_id=None, nlp_analysis=None, received_at=None
):
    if security_decision not in DECISIONS:
        raise ValueError("Unknown webhook security decision.")

    received_at = received_at or datetime.now(timezone.utc).isoformat(timespec="seconds")
    nlp_prediction = None
    nlp_probabilities = None
    if isinstance(nlp_analysis, dict):
        prediction = nlp_analysis.get("predicted_class")
        if prediction in PREDICTIONS:
            nlp_prediction = str(prediction)
        probabilities = nlp_analysis.get("probabilities")
        if isinstance(probabilities, dict):
            safe_probabilities = {
                label: float(probabilities[label])
                for label in PREDICTIONS
                if label in probabilities
            }
            if safe_probabilities:
                nlp_probabilities = json.dumps(safe_probabilities, sort_keys=True)

    connection.execute(
        """
        INSERT INTO webhook_events (
            received_at, event_id, security_decision,
            nlp_prediction, nlp_probabilities
        ) VALUES (?, ?, ?, ?, ?)
        """,
        (received_at, event_id, security_decision, nlp_prediction, nlp_probabilities),
    )


def record_webhook_event(
    database_path,
    security_decision,
    event_id=None,
    nlp_analysis=None,
    received_at=None,
):
    connection = sqlite3.connect(database_path, timeout=5)
    try:
        with connection:
            _insert_webhook_event(
                connection,
                security_decision,
                event_id=event_id,
                nlp_analysis=nlp_analysis,
                received_at=received_at,
            )
    finally:
        connection.close()


def process_webhook_event(
    database_path, event_id, timestamp, nlp_analysis=None, received_at=None
):
    connection = sqlite3.connect(database_path, timeout=5)
    try:
        with connection:
            cursor = connection.execute(
                """
                INSERT INTO processed_events (event_id, timestamp)
                VALUES (?, ?)
                ON CONFLICT(event_id) DO NOTHING
                """,
                (event_id, timestamp),
            )
            decision = "accepted" if cursor.rowcount == 1 else "duplicate"
            _insert_webhook_event(
                connection,
                decision,
                event_id=event_id,
                nlp_analysis=nlp_analysis,
                received_at=received_at,
            )
        return decision
    finally:
        connection.close()


def save_payment_order(database_path, order_id, receipt, amount_paise, currency, status):
    created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    connection = sqlite3.connect(database_path, timeout=5)
    try:
        with connection:
            connection.execute(
                """
                INSERT INTO payment_orders (
                    order_id, receipt, expected_amount_paise, currency,
                    order_status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (order_id, receipt, amount_paise, currency, status, created_at),
            )
    finally:
        connection.close()


def get_payment_order(database_path, order_id):
    connection = sqlite3.connect(database_path, timeout=5)
    connection.row_factory = sqlite3.Row
    try:
        row = connection.execute(
            """
            SELECT order_id, receipt, expected_amount_paise, currency,
                   order_status, created_at
            FROM payment_orders
            WHERE order_id = ?
            """,
            (order_id,),
        ).fetchone()
        return dict(row) if row else None
    finally:
        connection.close()


def record_payment_verification(
    database_path,
    payment_id,
    order_id,
    outcome,
    reason_code,
    expected_amount_paise=None,
    actual_amount_paise=None,
    expected_currency=None,
    actual_currency=None,
):
    if outcome not in PAYMENT_OUTCOMES:
        raise ValueError("Unknown payment verification outcome.")

    verified_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    connection = sqlite3.connect(database_path, timeout=5)
    try:
        with connection:
            connection.execute(
                """
                INSERT INTO payment_verifications (
                    payment_id, order_id, outcome, reason_code,
                    expected_amount_paise, actual_amount_paise,
                    expected_currency, actual_currency, verified_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    payment_id,
                    order_id,
                    outcome,
                    reason_code,
                    expected_amount_paise,
                    actual_amount_paise,
                    expected_currency,
                    actual_currency,
                    verified_at,
                ),
            )
    finally:
        connection.close()


def create_simulated_payment(database_path, amount_paise, scenario):
    if isinstance(amount_paise, bool) or not isinstance(amount_paise, int) or amount_paise <= 0:
        raise ValueError("amount_paise must be a positive integer.")
    if scenario not in {"captured", "pending", "failed", "amount_mismatch"}:
        raise ValueError("Unsupported simulation scenario.")

    order_id = f"sim_order_{uuid4().hex}"
    payment_id = f"sim_pay_{uuid4().hex}"
    notification_id = f"sim_event_{uuid4().hex}"
    payment_status = "captured" if scenario == "amount_mismatch" else scenario
    payment_amount = amount_paise + 1 if scenario == "amount_mismatch" else amount_paise
    created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")

    connection = sqlite3.connect(database_path, timeout=5)
    try:
        with connection:
            connection.execute(
                """
                INSERT INTO simulation_orders (
                    order_id, expected_amount_paise, currency, notification_id, created_at
                ) VALUES (?, ?, 'INR', ?, ?)
                """,
                (order_id, amount_paise, notification_id, created_at),
            )
            connection.execute(
                """
                INSERT INTO simulation_payments (
                    payment_id, order_id, amount_paise, currency, status, created_at
                ) VALUES (?, ?, ?, 'INR', ?, ?)
                """,
                (payment_id, order_id, payment_amount, payment_status, created_at),
            )
    finally:
        connection.close()

    return {
        "mode": "SIMULATED",
        "order_id": order_id,
        "payment_id": payment_id,
        "notification_id": notification_id,
        "expected_amount_paise": amount_paise,
        "payment_amount_paise": payment_amount,
        "currency": "INR",
        "payment_status": payment_status,
        "scenario": scenario,
    }


def get_simulated_payment(database_path, payment_id):
    connection = sqlite3.connect(database_path, timeout=5)
    connection.row_factory = sqlite3.Row
    try:
        row = connection.execute(
            """
            SELECT payment_id, order_id, amount_paise, currency, status, created_at
            FROM simulation_payments
            WHERE payment_id = ?
            """,
            (payment_id,),
        ).fetchone()
        return dict(row) if row else None
    finally:
        connection.close()


def get_simulated_order(database_path, order_id):
    connection = sqlite3.connect(database_path, timeout=5)
    connection.row_factory = sqlite3.Row
    try:
        row = connection.execute(
            """
            SELECT order_id, expected_amount_paise, currency, notification_id, created_at
            FROM simulation_orders
            WHERE order_id = ?
            """,
            (order_id,),
        ).fetchone()
        return dict(row) if row else None
    finally:
        connection.close()


def record_simulated_verification(
    database_path,
    payment_id,
    submitted_order_id,
    outcome,
    expected_amount_paise=None,
    actual_amount_paise=None,
    expected_currency=None,
    actual_currency=None,
    payment_status=None,
):
    allowed_outcomes = {
        "SIMULATED - VERIFIED",
        "SIMULATED - NOT FOUND",
        "SIMULATED - AMOUNT MISMATCH",
        "SIMULATED - ORDER MISMATCH",
        "SIMULATED - PENDING",
        "SIMULATED - REJECTED",
    }
    if outcome not in allowed_outcomes:
        raise ValueError("Unknown simulated payment verification outcome.")

    verified_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    connection = sqlite3.connect(database_path, timeout=5)
    try:
        with connection:
            connection.execute(
                """
                INSERT INTO simulation_verifications (
                    payment_id, submitted_order_id, outcome,
                    expected_amount_paise, actual_amount_paise,
                    expected_currency, actual_currency, payment_status, verified_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    payment_id,
                    submitted_order_id,
                    outcome,
                    expected_amount_paise,
                    actual_amount_paise,
                    expected_currency,
                    actual_currency,
                    payment_status,
                    verified_at,
                ),
            )
    finally:
        connection.close()


def verify_simulated_payment(database_path, payment_id, submitted_order_id):
    if not isinstance(payment_id, str) or not payment_id.strip():
        raise ValueError("payment_id is required.")
    if not isinstance(submitted_order_id, str) or not submitted_order_id.strip():
        raise ValueError("order_id is required.")

    payment_id = payment_id.strip()
    submitted_order_id = submitted_order_id.strip()
    payment = get_simulated_payment(database_path, payment_id)
    order = get_simulated_order(database_path, submitted_order_id)
    outcome = None

    if payment is None:
        outcome = "SIMULATED - NOT FOUND"
        order = None
    elif order is None or payment["order_id"] != submitted_order_id:
        outcome = "SIMULATED - ORDER MISMATCH"
    elif payment["amount_paise"] != order["expected_amount_paise"]:
        outcome = "SIMULATED - AMOUNT MISMATCH"
    elif payment["currency"] != order["currency"]:
        outcome = "SIMULATED - REJECTED"
    elif payment["status"] == "captured":
        outcome = "SIMULATED - VERIFIED"
    elif payment["status"] == "pending":
        outcome = "SIMULATED - PENDING"
    else:
        outcome = "SIMULATED - REJECTED"

    record_simulated_verification(
        database_path,
        payment_id=payment_id,
        submitted_order_id=submitted_order_id,
        outcome=outcome,
        expected_amount_paise=(order["expected_amount_paise"] if order else None),
        actual_amount_paise=(payment["amount_paise"] if payment else None),
        expected_currency=(order["currency"] if order else None),
        actual_currency=(payment["currency"] if payment else None),
        payment_status=(payment["status"] if payment else None),
    )
    return {
        "mode": "SIMULATED",
        "outcome": outcome,
        "payment_id": payment_id,
        "order_id": submitted_order_id,
        "expected_amount_paise": (order["expected_amount_paise"] if order else None),
        "actual_amount_paise": (payment["amount_paise"] if payment else None),
        "expected_currency": (order["currency"] if order else None),
        "actual_currency": (payment["currency"] if payment else None),
        "payment_status": (payment["status"] if payment else None),
    }


def process_simulated_notification(database_path, order_id, notification_id):
    received_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    connection = sqlite3.connect(database_path, timeout=5)
    try:
        with connection:
            order = connection.execute(
                """
                SELECT 1 FROM simulation_orders
                WHERE order_id = ? AND notification_id = ?
                """,
                (order_id, notification_id),
            ).fetchone()
            if order is None:
                return "SIMULATED - NOT FOUND"

            cursor = connection.execute(
                """
                INSERT INTO simulation_notification_events (
                    notification_id, order_id, first_received_at
                ) VALUES (?, ?, ?)
                ON CONFLICT(notification_id) DO NOTHING
                """,
                (notification_id, order_id, received_at),
            )
            decision = (
                "SIMULATED - DELIVERED"
                if cursor.rowcount == 1
                else "SIMULATED - REPLAY DETECTED"
            )
            connection.execute(
                """
                INSERT INTO simulation_notification_attempts (
                    notification_id, order_id, decision, received_at
                ) VALUES (?, ?, ?, ?)
                """,
                (notification_id, order_id, decision, received_at),
            )
            return decision
    finally:
        connection.close()


def store_fake_payment_claim(
    database_path,
    claim_id,
    customer_id,
    claimed_payment_id,
    claimed_order_id,
    claimed_amount_paise,
    message,
    notification_event_id,
    nlp_analysis=None,
):
    created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    nlp_prediction = None
    nlp_probabilities = None
    if isinstance(nlp_analysis, dict):
        prediction = nlp_analysis.get("predicted_class")
        if prediction in PREDICTIONS:
            nlp_prediction = str(prediction)
        probabilities = nlp_analysis.get("probabilities")
        if isinstance(probabilities, dict):
            safe_probabilities = {
                label: float(probabilities[label])
                for label in PREDICTIONS
                if label in probabilities
            }
            if safe_probabilities:
                nlp_probabilities = json.dumps(safe_probabilities, sort_keys=True)

    connection = sqlite3.connect(database_path, timeout=5)
    try:
        with connection:
            connection.execute(
                """
                INSERT INTO fake_payment_claims (
                    claim_id, customer_id, claimed_payment_id, claimed_order_id,
                    claimed_amount_paise, currency, claimed_status, message,
                    notification_event_id, signature_valid, security_decision,
                    nlp_prediction, nlp_probabilities, created_at
                ) VALUES (?, ?, ?, ?, ?, 'INR', 'captured', ?, ?, 0,
                          'UNDELIVERED', ?, ?, ?)
                """,
                (
                    claim_id,
                    customer_id,
                    claimed_payment_id,
                    claimed_order_id,
                    claimed_amount_paise,
                    message,
                    notification_event_id,
                    nlp_prediction,
                    nlp_probabilities,
                    created_at,
                ),
            )
    finally:
        connection.close()


def get_fake_payment_claim(database_path, claim_id):
    connection = sqlite3.connect(database_path, timeout=5)
    connection.row_factory = sqlite3.Row
    try:
        row = connection.execute(
            """
            SELECT claim_id, customer_id, claimed_payment_id, claimed_order_id,
                   claimed_amount_paise, currency, claimed_status, message,
                   notification_event_id, signature_valid, security_decision,
                   nlp_prediction, nlp_probabilities, created_at
            FROM fake_payment_claims
            WHERE claim_id = ?
            """,
            (claim_id,),
        ).fetchone()
        if row is None:
            return None
        result = dict(row)
        result["signature_valid"] = bool(result["signature_valid"])
        try:
            result["nlp_probabilities"] = json.loads(
                result["nlp_probabilities"] or "{}"
            )
        except (TypeError, json.JSONDecodeError):
            result["nlp_probabilities"] = {}
        return result
    finally:
        connection.close()


def count_genuine_simulated_payments(database_path):
    connection = sqlite3.connect(database_path, timeout=5)
    try:
        row = connection.execute("SELECT COUNT(*) FROM simulation_payments").fetchone()
        return int(row[0])
    finally:
        connection.close()


def get_fake_claim_for_delivery(database_path, claim_id):
    connection = sqlite3.connect(database_path, timeout=5)
    connection.row_factory = sqlite3.Row
    try:
        row = connection.execute(
            """
            SELECT claim_id, customer_id, claimed_payment_id, claimed_order_id,
                   claimed_amount_paise, currency, claimed_status, message,
                   notification_event_id, signature_valid, security_decision,
                   nlp_prediction, nlp_probabilities, created_at
            FROM fake_payment_claims
            WHERE claim_id = ?
            """,
            (claim_id,),
        ).fetchone()
        if row is None:
            return None
        result = dict(row)
        result["signature_valid"] = bool(result["signature_valid"])
        try:
            result["nlp_probabilities"] = json.loads(
                result["nlp_probabilities"] or "{}"
            )
        except (TypeError, json.JSONDecodeError):
            result["nlp_probabilities"] = {}
        return result
    finally:
        connection.close()


def update_fake_claim_delivery(database_path, claim_id, security_decision):
    if security_decision not in {"REJECTED", "REPLAY DETECTED"}:
        raise ValueError("Invalid fake-claim security decision.")
    connection = sqlite3.connect(database_path, timeout=5)
    try:
        with connection:
            cursor = connection.execute(
                """
                UPDATE fake_payment_claims
                SET security_decision = ?, signature_valid = 0
                WHERE claim_id = ?
                """,
                (security_decision, claim_id),
            )
            return cursor.rowcount == 1
    finally:
        connection.close()


def save_payment_lab_notification(
    database_path,
    notification_id,
    notification_type,
    source_record_id,
    customer_id,
    reference,
    payment_id,
    claimed_payment_id,
    order_id,
    claimed_amount_paise,
    currency,
    message,
    signature_valid,
    timestamp_valid,
    security_decision,
    nlp_analysis=None,
):
    if notification_type not in {"genuine_simulation", "fake_claim"}:
        raise ValueError("Unsupported payment-lab notification type.")
    received_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    nlp_prediction = None
    nlp_probabilities = None
    if isinstance(nlp_analysis, dict):
        prediction = nlp_analysis.get("predicted_class")
        if prediction in PREDICTIONS:
            nlp_prediction = str(prediction)
        probabilities = nlp_analysis.get("probabilities")
        if isinstance(probabilities, dict):
            safe_probabilities = {
                label: float(probabilities[label])
                for label in PREDICTIONS
                if label in probabilities
            }
            if safe_probabilities:
                nlp_probabilities = json.dumps(safe_probabilities, sort_keys=True)

    connection = sqlite3.connect(database_path, timeout=5)
    try:
        with connection:
            cursor = connection.execute(
                """
                INSERT INTO payment_lab_notifications (
                    notification_id, notification_type, source_record_id,
                    customer_id, reference, payment_id, claimed_payment_id,
                    order_id, claimed_amount_paise, currency, message,
                    signature_valid, timestamp_valid, security_decision,
                    replay_detected, nlp_prediction, nlp_probabilities, received_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?)
                ON CONFLICT(notification_id) DO NOTHING
                """,
                (
                    notification_id,
                    notification_type,
                    source_record_id,
                    customer_id,
                    reference,
                    payment_id,
                    claimed_payment_id,
                    order_id,
                    claimed_amount_paise,
                    currency,
                    message,
                    int(signature_valid),
                    int(timestamp_valid),
                    security_decision,
                    nlp_prediction,
                    nlp_probabilities,
                    received_at,
                ),
            )
            return cursor.rowcount == 1
    finally:
        connection.close()


def record_payment_lab_delivery_attempt(
    database_path, notification_id, security_decision, signature_valid, timestamp_valid
):
    attempted_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    connection = sqlite3.connect(database_path, timeout=5)
    try:
        with connection:
            existing = connection.execute(
                "SELECT 1 FROM payment_lab_notifications WHERE notification_id = ?",
                (notification_id,),
            ).fetchone()
            if existing is None:
                return None
            if existing:
                duplicate = connection.execute(
                    """
                    SELECT 1 FROM payment_lab_delivery_attempts
                    WHERE notification_id = ?
                    LIMIT 1
                    """,
                    (notification_id,),
                ).fetchone()
                if duplicate:
                    security_decision = "REPLAY DETECTED"
                    connection.execute(
                        """
                        UPDATE payment_lab_notifications
                        SET replay_detected = 1, security_decision = 'REPLAY DETECTED'
                        WHERE notification_id = ?
                        """,
                        (notification_id,),
                    )
            connection.execute(
                """
                INSERT INTO payment_lab_delivery_attempts (
                    notification_id, security_decision,
                    signature_valid, timestamp_valid, attempted_at
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (
                    notification_id,
                    security_decision,
                    int(signature_valid),
                    int(timestamp_valid),
                    attempted_at,
                ),
            )
            return security_decision
    finally:
        connection.close()


def list_payment_lab_notifications(database_path, limit=500):
    connection = sqlite3.connect(database_path, timeout=5)
    connection.row_factory = sqlite3.Row
    try:
        rows = connection.execute(
            """
            SELECT notification_id, notification_type, source_record_id,
                   customer_id, reference, payment_id, claimed_payment_id,
                   order_id, claimed_amount_paise, currency, message,
                   signature_valid, timestamp_valid, security_decision,
                   replay_detected, nlp_prediction, nlp_probabilities, received_at
            FROM payment_lab_notifications
            ORDER BY received_at DESC
            LIMIT ?
            """,
            (max(1, min(int(limit), 2000)),),
        ).fetchall()
        notifications = []
        for row in rows:
            item = dict(row)
            item["signature_valid"] = bool(item["signature_valid"])
            item["timestamp_valid"] = bool(item["timestamp_valid"])
            item["replay_detected"] = bool(item["replay_detected"])
            try:
                item["nlp_probabilities"] = json.loads(item["nlp_probabilities"] or "{}")
            except (TypeError, json.JSONDecodeError):
                item["nlp_probabilities"] = {}
            notifications.append(item)
        return notifications
    finally:
        connection.close()


def get_payment_lab_notification(database_path, notification_id):
    connection = sqlite3.connect(database_path, timeout=5)
    connection.row_factory = sqlite3.Row
    try:
        row = connection.execute(
            """
            SELECT notification_id, notification_type, source_record_id,
                   customer_id, reference, payment_id, claimed_payment_id,
                   order_id, claimed_amount_paise, currency, message,
                   signature_valid, timestamp_valid, security_decision,
                   replay_detected, nlp_prediction, nlp_probabilities, received_at
            FROM payment_lab_notifications
            WHERE notification_id = ?
            """,
            (notification_id,),
        ).fetchone()
        if row is None:
            return None
        item = dict(row)
        item["signature_valid"] = bool(item["signature_valid"])
        item["timestamp_valid"] = bool(item["timestamp_valid"])
        item["replay_detected"] = bool(item["replay_detected"])
        try:
            item["nlp_probabilities"] = json.loads(item["nlp_probabilities"] or "{}")
        except (TypeError, json.JSONDecodeError):
            item["nlp_probabilities"] = {}
        return item
    finally:
        connection.close()


def record_payment_lab_investigation(
    database_path,
    notification_id,
    payment_outcome,
    payment_reason,
    signature_valid,
    timestamp_valid,
    replay_detected,
    nlp_prediction,
    investigation_details,
):
    investigated_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    connection = sqlite3.connect(database_path, timeout=5)
    try:
        with connection:
            connection.execute(
                """
                INSERT INTO payment_lab_investigations (
                    notification_id, payment_outcome, payment_reason,
                    signature_valid, timestamp_valid, replay_detected,
                    nlp_prediction, investigation_details, investigated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    notification_id,
                    payment_outcome,
                    payment_reason,
                    int(signature_valid),
                    int(timestamp_valid),
                    int(replay_detected),
                    nlp_prediction,
                    investigation_details,
                    investigated_at,
                ),
            )
    finally:
        connection.close()


def get_payment_lab_investigations(database_path, notification_id):
    connection = sqlite3.connect(database_path, timeout=5)
    connection.row_factory = sqlite3.Row
    try:
        rows = connection.execute(
            """
            SELECT payment_outcome, payment_reason, signature_valid,
                   timestamp_valid, replay_detected, nlp_prediction,
                   investigation_details, investigated_at
            FROM payment_lab_investigations
            WHERE notification_id = ?
            ORDER BY id DESC
            """,
            (notification_id,),
        ).fetchall()
        results = []
        for row in rows:
            result = dict(row)
            result["signature_valid"] = bool(result["signature_valid"])
            result["timestamp_valid"] = bool(result["timestamp_valid"])
            result["replay_detected"] = bool(result["replay_detected"])
            results.append(result)
        return results
    finally:
        connection.close()