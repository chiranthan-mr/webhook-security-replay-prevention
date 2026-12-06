import hashlib
import hmac
import os
import re
import uuid

import razorpay

from database import (
    get_payment_order,
    record_payment_verification,
    save_payment_order,
)


class RazorpayConfigurationError(Exception):
    """Raised when safe Test Mode credentials are unavailable."""


class RazorpayProviderError(Exception):
    """Raised when the Razorpay API cannot complete an operation."""


class RazorpayPersistenceError(Exception):
    """Raised when a provider-created order cannot be stored locally."""


CURRENCY_PATTERN = re.compile(r"^[A-Z]{3}$")
SIGNATURE_PATTERN = re.compile(r"^[0-9a-fA-F]{64}$")


def _get_credentials():
    key_id = os.environ.get("RAZORPAY_KEY_ID", "").strip()
    key_secret = os.environ.get("RAZORPAY_KEY_SECRET", "")
    if not key_id or not key_secret:
        raise RazorpayConfigurationError("Razorpay Test Mode credentials are not configured.")
    if not key_id.startswith("rzp_test_"):
        raise RazorpayConfigurationError("Only Razorpay Test Mode keys are allowed.")
    return key_id, key_secret


def create_razorpay_client():
    key_id, key_secret = _get_credentials()
    return razorpay.Client(auth=(key_id, key_secret))


def create_payment_order(database_path, amount_paise, currency=None):
    if isinstance(amount_paise, bool) or not isinstance(amount_paise, int) or amount_paise <= 0:
        raise ValueError("amount_paise must be a positive integer.")

    configured_currency = os.environ.get("RAZORPAY_CURRENCY", "INR").strip().upper()
    currency = (currency or configured_currency).strip().upper()
    if not CURRENCY_PATTERN.fullmatch(currency) or currency != configured_currency:
        raise ValueError("Currency must match the configured payment currency.")

    key_id, _ = _get_credentials()
    client = create_razorpay_client()
    receipt = f"demo-{uuid.uuid4().hex[:30]}"
    try:
        provider_order = client.order.create(
            data={
                "amount": amount_paise,
                "currency": currency,
                "receipt": receipt,
            }
        )
    except Exception as error:
        raise RazorpayProviderError("Razorpay could not create the order.") from error

    if not isinstance(provider_order, dict):
        raise RazorpayProviderError("Razorpay returned an invalid order response.")

    order_id = provider_order.get("id")
    provider_amount = provider_order.get("amount")
    provider_currency = provider_order.get("currency")
    if (
        not isinstance(order_id, str)
        or not order_id
        or provider_amount != amount_paise
        or provider_currency != currency
    ):
        raise RazorpayProviderError("Razorpay order details did not match the request.")

    try:
        save_payment_order(
            database_path,
            order_id=order_id,
            receipt=receipt,
            amount_paise=amount_paise,
            currency=currency,
            status=str(provider_order.get("status", "created")),
        )
    except Exception as error:
        raise RazorpayPersistenceError(
            "The order was created but could not be recorded by this application."
        ) from error

    return {
        "order_id": order_id,
        "key_id": key_id,
        "amount_paise": amount_paise,
        "currency": currency,
        "receipt": receipt,
    }


def verify_checkout_signature(order_id, payment_id, checkout_signature):
    if not all(isinstance(value, str) and value for value in (order_id, payment_id)):
        return False
    if not isinstance(checkout_signature, str) or not SIGNATURE_PATTERN.fullmatch(
        checkout_signature
    ):
        return False

    _, key_secret = _get_credentials()
    signed_payload = f"{order_id}|{payment_id}".encode("utf-8")
    expected_signature = hmac.new(
        key_secret.encode("utf-8"), signed_payload, hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(expected_signature, checkout_signature.lower())


def _is_not_found_error(error):
    status_code = getattr(error, "status_code", None)
    response = getattr(error, "response", None)
    if status_code is None and response is not None:
        status_code = getattr(response, "status_code", None)
    return status_code == 404


def _result(
    database_path,
    outcome,
    reason_code,
    payment_id,
    order_id,
    expected_order=None,
    payment=None,
):
    actual_amount = payment.get("amount") if isinstance(payment, dict) else None
    actual_currency = payment.get("currency") if isinstance(payment, dict) else None
    expected_amount = (
        expected_order["expected_amount_paise"] if expected_order else None
    )
    expected_currency = expected_order["currency"] if expected_order else None

    record_payment_verification(
        database_path,
        payment_id=payment_id,
        order_id=order_id,
        outcome=outcome,
        reason_code=reason_code,
        expected_amount_paise=expected_amount,
        actual_amount_paise=actual_amount if isinstance(actual_amount, int) else None,
        expected_currency=expected_currency,
        actual_currency=actual_currency if isinstance(actual_currency, str) else None,
    )
    return {
        "outcome": outcome,
        "reason_code": reason_code,
        "payment_id": payment_id,
        "order_id": order_id,
        "expected_amount_paise": expected_amount,
        "actual_amount_paise": actual_amount if isinstance(actual_amount, int) else None,
        "expected_currency": expected_currency,
        "actual_currency": actual_currency if isinstance(actual_currency, str) else None,
    }


def verify_payment(
    database_path,
    payment_id,
    order_id,
    checkout_signature=None,
    require_checkout_signature=False,
):
    if not isinstance(payment_id, str) or not payment_id.strip():
        raise ValueError("payment_id is required.")
    if not isinstance(order_id, str) or not order_id.strip():
        raise ValueError("order_id is required.")

    payment_id = payment_id.strip()
    order_id = order_id.strip()
    expected_order = get_payment_order(database_path, order_id)
    if expected_order is None:
        return _result(
            database_path,
            "ORDER MISMATCH",
            "order_not_created_by_application",
            payment_id,
            order_id,
        )

    if require_checkout_signature and not checkout_signature:
        return _result(
            database_path,
            "REJECTED",
            "checkout_signature_required",
            payment_id,
            order_id,
            expected_order,
        )

    if checkout_signature:
        try:
            signature_is_valid = verify_checkout_signature(
                order_id, payment_id, checkout_signature
            )
        except RazorpayConfigurationError:
            return _result(
                database_path,
                "VERIFICATION UNAVAILABLE",
                "credentials_not_configured",
                payment_id,
                order_id,
                expected_order,
            )
        if not signature_is_valid:
            return _result(
                database_path,
                "REJECTED",
                "invalid_checkout_signature",
                payment_id,
                order_id,
                expected_order,
            )

    try:
        client = create_razorpay_client()
    except RazorpayConfigurationError:
        return _result(
            database_path,
            "VERIFICATION UNAVAILABLE",
            "credentials_not_configured",
            payment_id,
            order_id,
            expected_order,
        )

    try:
        payment = client.payment.fetch(payment_id)
    except Exception as error:
        if _is_not_found_error(error):
            return _result(
                database_path,
                "NOT FOUND",
                "payment_not_found",
                payment_id,
                order_id,
                expected_order,
            )
        return _result(
            database_path,
            "VERIFICATION UNAVAILABLE",
            "provider_lookup_failed",
            payment_id,
            order_id,
            expected_order,
        )

    if not isinstance(payment, dict):
        return _result(
            database_path,
            "VERIFICATION UNAVAILABLE",
            "invalid_provider_response",
            payment_id,
            order_id,
            expected_order,
        )

    if payment.get("id") != payment_id:
        return _result(
            database_path,
            "REJECTED",
            "payment_id_mismatch",
            payment_id,
            order_id,
            expected_order,
            payment,
        )

    if payment.get("order_id") != order_id or order_id != expected_order["order_id"]:
        return _result(
            database_path,
            "ORDER MISMATCH",
            "payment_order_mismatch",
            payment_id,
            order_id,
            expected_order,
            payment,
        )

    actual_amount = payment.get("amount")
    if isinstance(actual_amount, bool) or not isinstance(actual_amount, int):
        return _result(
            database_path,
            "REJECTED",
            "invalid_provider_amount",
            payment_id,
            order_id,
            expected_order,
            payment,
        )
    if actual_amount != expected_order["expected_amount_paise"]:
        return _result(
            database_path,
            "AMOUNT MISMATCH",
            "amount_does_not_match_application_order",
            payment_id,
            order_id,
            expected_order,
            payment,
        )

    if payment.get("currency") != expected_order["currency"]:
        return _result(
            database_path,
            "REJECTED",
            "currency_mismatch",
            payment_id,
            order_id,
            expected_order,
            payment,
        )

    status = payment.get("status")
    captured = payment.get("captured")
    if status == "captured" and captured is True:
        return _result(
            database_path,
            "VERIFIED",
            "payment_captured_and_matched",
            payment_id,
            order_id,
            expected_order,
            payment,
        )
    if status in {"created", "authorized"} and captured is not True:
        return _result(
            database_path,
            "PENDING",
            "payment_not_captured",
            payment_id,
            order_id,
            expected_order,
            payment,
        )
    return _result(
        database_path,
        "REJECTED",
        "payment_not_successfully_captured",
        payment_id,
        order_id,
        expected_order,
        payment,
    )
