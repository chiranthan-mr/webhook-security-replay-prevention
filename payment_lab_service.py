import json
import os
import time
from uuid import uuid4

from database import (
    get_fake_claim_for_delivery,
    get_fake_payment_claim,
    get_payment_lab_notification,
    get_simulated_order,
    get_simulated_payment,
    list_payment_lab_notifications,
    process_webhook_event,
    record_payment_lab_delivery_attempt,
    record_payment_lab_investigation,
    record_webhook_event,
    save_payment_lab_notification,
    update_fake_claim_delivery,
    store_fake_payment_claim,
    verify_simulated_payment,
)
from nlp.predict import predict_message
from webhook_security import (
    calculate_webhook_signature,
    is_valid_webhook_timestamp,
    verify_webhook_signature,
)


MAX_CLAIM_MESSAGE_LENGTH = 2000


def create_fake_payment_claim(database_path, claimed_amount_paise, message):
    if (
        isinstance(claimed_amount_paise, bool)
        or not isinstance(claimed_amount_paise, int)
        or claimed_amount_paise <= 0
    ):
        raise ValueError("claimed_amount_paise must be a positive integer.")
    if not isinstance(message, str) or not message.strip():
        raise ValueError("message must be a non-empty string.")

    message = message.strip()
    if len(message) > MAX_CLAIM_MESSAGE_LENGTH:
        raise ValueError(
            f"message must be {MAX_CLAIM_MESSAGE_LENGTH} characters or fewer."
        )

    claim_id = f"fakeclaim_{uuid4().hex}"
    customer_id = f"customer_{uuid4().hex}"
    claimed_payment_id = f"claimed_pay_{uuid4().hex}"
    claimed_order_id = f"claimed_order_{uuid4().hex}"
    notification_event_id = f"fake_event_{uuid4().hex}"

    try:
        nlp_analysis = predict_message(message)
    except Exception:
        nlp_analysis = None

    store_fake_payment_claim(
        database_path,
        claim_id=claim_id,
        customer_id=customer_id,
        claimed_payment_id=claimed_payment_id,
        claimed_order_id=claimed_order_id,
        claimed_amount_paise=claimed_amount_paise,
        message=message,
        notification_event_id=notification_event_id,
        nlp_analysis=nlp_analysis,
    )

    claim = get_fake_payment_claim(database_path, claim_id)
    return {
        "mode": "FAKE CLAIM SIMULATION",
        "claim_id": claim["claim_id"],
        "customer_id": claim["customer_id"],
        "claimed_payment_id": claim["claimed_payment_id"],
        "claimed_order_id": claim["claimed_order_id"],
        "claimed_amount_paise": claim["claimed_amount_paise"],
        "currency": claim["currency"],
        "claimed_status": claim["claimed_status"],
        "message": claim["message"],
        "notification_event_id": claim["notification_event_id"],
        "signature_valid": claim["signature_valid"],
        "security_decision": claim["security_decision"],
        "nlp_prediction": claim["nlp_prediction"],
        "nlp_probabilities": claim["nlp_probabilities"],
        "payment_record_created": False,
    }


def _classify_message(message):
    try:
        return predict_message(message)
    except Exception:
        return None


def _notification_message(payment):
    return (
        f"Payment notification for reference {payment['order_id']} "
        f"reports status {payment['status']}."
    )


def deliver_genuine_simulated_payment(database_path, payment_id, order_id):
    if not isinstance(payment_id, str) or not payment_id.strip():
        raise ValueError("payment_id is required.")
    if not isinstance(order_id, str) or not order_id.strip():
        raise ValueError("order_id is required.")

    payment_id = payment_id.strip()
    order_id = order_id.strip()
    payment = get_simulated_payment(database_path, payment_id)
    order = get_simulated_order(database_path, order_id)
    if payment is None or order is None or payment["order_id"] != order_id:
        raise ValueError("The payment and order must match stored simulation records.")

    secret = os.environ.get("WEBHOOK_SECRET")
    if not secret:
        raise ValueError("WEBHOOK_SECRET must be configured to sign notifications.")

    notification_id = order["notification_id"]
    message = _notification_message(payment)
    payload = {
        "event_id": notification_id,
        "event": "payment.succeeded" if payment["status"] == "captured" else "payment.updated",
        "payment_id": payment["payment_id"],
        "order_id": payment["order_id"],
        "amount_paise": payment["amount_paise"],
        "currency": payment["currency"],
        "status": payment["status"],
        "message": message,
    }
    raw_body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    timestamp = str(int(time.time()))
    signature = calculate_webhook_signature(secret, timestamp, raw_body)
    signature_valid = verify_webhook_signature(secret, timestamp, raw_body, signature)
    timestamp_valid = is_valid_webhook_timestamp(timestamp, tolerance_seconds=300)
    nlp_analysis = _classify_message(message)

    if signature_valid and timestamp_valid:
        security_decision = process_webhook_event(
            database_path,
            notification_id,
            int(timestamp),
            nlp_analysis,
        )
        if security_decision == "duplicate":
            security_decision = "REPLAY DETECTED"
        else:
            security_decision = "ACCEPTED"
    else:
        security_decision = "REJECTED"
        record_webhook_event(
            database_path,
            "rejected",
            nlp_analysis=nlp_analysis,
        )

    notification_exists = (
        get_payment_lab_notification(database_path, notification_id) is not None
    )
    if not notification_exists:
        notification_exists = not save_payment_lab_notification(
            database_path,
            notification_id=notification_id,
            notification_type="genuine_simulation",
            source_record_id=payment_id,
            customer_id=f"customer_{payment_id.removeprefix('sim_pay_')[:12]}",
            reference=order_id,
            payment_id=payment_id,
            claimed_payment_id=payment_id,
            order_id=order_id,
            claimed_amount_paise=payment["amount_paise"],
            currency=payment["currency"],
            message=message,
            signature_valid=signature_valid,
            timestamp_valid=timestamp_valid,
            security_decision=security_decision,
            nlp_analysis=nlp_analysis,
        )
    if notification_exists:
        security_decision = "REPLAY DETECTED"

    final_decision = record_payment_lab_delivery_attempt(
        database_path,
        notification_id,
        security_decision,
        signature_valid,
        timestamp_valid,
    )
    return {
        "notification_id": notification_id,
        "notification_type": "genuine_simulation",
        "security_decision": final_decision,
        "signature_valid": signature_valid,
        "timestamp_valid": timestamp_valid,
        "replay_detected": final_decision == "REPLAY DETECTED",
        "nlp_prediction": nlp_analysis.get("predicted_class") if nlp_analysis else None,
    }


def deliver_fake_payment_claim(database_path, claim_id):
    if not isinstance(claim_id, str) or not claim_id.strip():
        raise ValueError("claim_id is required.")
    claim = get_fake_claim_for_delivery(database_path, claim_id.strip())
    if claim is None:
        return None

    secret = os.environ.get("WEBHOOK_SECRET")
    timestamp = str(int(time.time()))
    message = claim["message"]
    payload = {
        "event_id": claim["notification_event_id"],
        "event": "payment.succeeded",
        "payment_id": claim["claimed_payment_id"],
        "order_id": claim["claimed_order_id"],
        "amount_paise": claim["claimed_amount_paise"],
        "currency": claim["currency"],
        "status": claim["claimed_status"],
        "message": message,
    }
    raw_body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    timestamp_valid = is_valid_webhook_timestamp(timestamp, tolerance_seconds=300)
    signature_valid = False
    if secret:
        signature_valid = verify_webhook_signature(
            secret, timestamp, raw_body, "forged-invalid-signature"
        )
    nlp_analysis = _classify_message(message)
    security_decision = "REJECTED"

    if get_payment_lab_notification(
        database_path, claim["notification_event_id"]
    ) is None:
        save_payment_lab_notification(
            database_path,
            notification_id=claim["notification_event_id"],
            notification_type="fake_claim",
            source_record_id=claim["claim_id"],
            customer_id=claim["customer_id"],
            reference=claim["claimed_order_id"],
            payment_id=None,
            claimed_payment_id=claim["claimed_payment_id"],
            order_id=claim["claimed_order_id"],
            claimed_amount_paise=claim["claimed_amount_paise"],
            currency=claim["currency"],
            message=message,
            signature_valid=False,
            timestamp_valid=timestamp_valid,
            security_decision=security_decision,
            nlp_analysis=nlp_analysis,
        )

    record_webhook_event(
        database_path,
        "rejected",
        nlp_analysis=nlp_analysis,
    )
    final_decision = record_payment_lab_delivery_attempt(
        database_path,
        claim["notification_event_id"],
        security_decision,
        signature_valid,
        timestamp_valid,
    )
    update_fake_claim_delivery(
        database_path,
        claim["claim_id"],
        "REPLAY DETECTED" if final_decision == "REPLAY DETECTED" else "REJECTED",
    )
    return {
        "notification_id": claim["notification_event_id"],
        "notification_type": "fake_claim",
        "security_decision": final_decision,
        "signature_valid": False,
        "timestamp_valid": timestamp_valid,
        "replay_detected": final_decision == "REPLAY DETECTED",
        "nlp_prediction": nlp_analysis.get("predicted_class") if nlp_analysis else None,
    }


def get_shopkeeper_inbox(database_path, limit=500):
    return list_payment_lab_notifications(database_path, limit=limit)


def investigate_payment_notification(database_path, notification_id):
    if not isinstance(notification_id, str) or not notification_id.strip():
        raise ValueError("notification_id is required.")
    notification = get_payment_lab_notification(database_path, notification_id.strip())
    if notification is None:
        return None

    if notification["notification_type"] == "genuine_simulation":
        verification = verify_simulated_payment(
            database_path,
            notification["payment_id"],
            notification["order_id"],
        )
        payment_outcome = verification["outcome"]
        payment_reason = "Matched against the server-stored simulated payment record."
    else:
        verification = verify_simulated_payment(
            database_path,
            notification["claimed_payment_id"],
            notification["order_id"],
        )
        payment_outcome = "PAYMENT NOT VERIFIED"
        payment_reason = "No corresponding genuine simulated payment record exists for this claim."

    details = (
        f"Notification type: {notification['notification_type']}; "
        f"payment check: {verification['outcome']}; "
        f"signature valid: {notification['signature_valid']}; "
        f"timestamp valid: {notification['timestamp_valid']}; "
        f"replay detected: {notification['replay_detected']}."
    )
    record_payment_lab_investigation(
        database_path,
        notification_id=notification["notification_id"],
        payment_outcome=payment_outcome,
        payment_reason=payment_reason,
        signature_valid=notification["signature_valid"],
        timestamp_valid=notification["timestamp_valid"],
        replay_detected=notification["replay_detected"],
        nlp_prediction=notification["nlp_prediction"],
        investigation_details=details,
    )
    notification["payment_outcome"] = payment_outcome
    notification["payment_reason"] = payment_reason
    notification["investigation_details"] = details
    notification["verification"] = verification
    return notification
