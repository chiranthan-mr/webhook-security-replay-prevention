import hashlib
import hmac
import sqlite3
from unittest.mock import Mock

import pytest

import razorpay_service
from app import create_app
from database import get_payment_order, initialize_database, save_payment_order
from razorpay_service import (
    RazorpayConfigurationError,
    create_payment_order,
    verify_checkout_signature,
    verify_payment,
)


TEST_KEY_ID = "rzp_test_example_key_id"
TEST_KEY_SECRET = "example-test-key-secret"
ORDER_ID = "order_test_123"
PAYMENT_ID = "pay_test_456"
AMOUNT_PAISE = 2599


@pytest.fixture
def database_path(tmp_path):
    path = tmp_path / "payments.sqlite3"
    initialize_database(path)
    return str(path)


def configure_test_credentials(monkeypatch):
    monkeypatch.setenv("RAZORPAY_KEY_ID", TEST_KEY_ID)
    monkeypatch.setenv("RAZORPAY_KEY_SECRET", TEST_KEY_SECRET)
    monkeypatch.setenv("RAZORPAY_CURRENCY", "INR")


def install_fake_client(monkeypatch, fake_client):
    def make_client(auth):
        assert auth == (TEST_KEY_ID, TEST_KEY_SECRET)
        return fake_client

    monkeypatch.setattr(razorpay_service.razorpay, "Client", make_client)


def save_expected_order(database_path, amount=AMOUNT_PAISE, currency="INR"):
    save_payment_order(
        database_path,
        ORDER_ID,
        "receipt-test-123",
        amount,
        currency,
        "created",
    )


def captured_payment(
    payment_id=PAYMENT_ID,
    order_id=ORDER_ID,
    amount=AMOUNT_PAISE,
    currency="INR",
    status="captured",
    captured=True,
):
    return {
        "id": payment_id,
        "order_id": order_id,
        "amount": amount,
        "currency": currency,
        "status": status,
        "captured": captured,
    }


def test_create_payment_order_uses_test_credentials_and_persists_expected_values(
    monkeypatch, database_path
):
    configure_test_credentials(monkeypatch)
    fake_client = Mock()
    fake_client.order.create.return_value = {
        "id": ORDER_ID,
        "amount": AMOUNT_PAISE,
        "currency": "INR",
        "status": "created",
    }
    install_fake_client(monkeypatch, fake_client)

    result = create_payment_order(database_path, AMOUNT_PAISE)

    assert result == {
        "order_id": ORDER_ID,
        "key_id": TEST_KEY_ID,
        "amount_paise": AMOUNT_PAISE,
        "currency": "INR",
        "receipt": result["receipt"],
    }
    assert result["receipt"].startswith("demo-")
    fake_client.order.create.assert_called_once_with(
        data={
            "amount": AMOUNT_PAISE,
            "currency": "INR",
            "receipt": result["receipt"],
        }
    )
    assert get_payment_order(database_path, ORDER_ID)["expected_amount_paise"] == AMOUNT_PAISE


def test_create_order_rejects_non_test_key_without_calling_provider(
    monkeypatch, database_path
):
    monkeypatch.setenv("RAZORPAY_KEY_ID", "rzp_live_do_not_use")
    monkeypatch.setenv("RAZORPAY_KEY_SECRET", TEST_KEY_SECRET)
    provider_factory = Mock()
    monkeypatch.setattr(razorpay_service.razorpay, "Client", provider_factory)

    with pytest.raises(RazorpayConfigurationError):
        create_payment_order(database_path, AMOUNT_PAISE)

    provider_factory.assert_not_called()


@pytest.mark.parametrize("amount", [0, -1, 25.99, True, "2599"])
def test_create_order_rejects_invalid_amount(monkeypatch, database_path, amount):
    configure_test_credentials(monkeypatch)

    with pytest.raises(ValueError):
        create_payment_order(database_path, amount)


def test_create_order_rejects_currency_different_from_configuration(
    monkeypatch, database_path
):
    configure_test_credentials(monkeypatch)

    with pytest.raises(ValueError):
        create_payment_order(database_path, AMOUNT_PAISE, "USD")


def test_order_endpoint_returns_public_key_but_not_key_secret(
    monkeypatch, database_path
):
    configure_test_credentials(monkeypatch)
    fake_client = Mock()
    fake_client.order.create.return_value = {
        "id": ORDER_ID,
        "amount": AMOUNT_PAISE,
        "currency": "INR",
        "status": "created",
    }
    install_fake_client(monkeypatch, fake_client)
    app = create_app({"TESTING": True, "DATABASE": database_path})

    response = app.test_client().post(
        "/api/razorpay/orders", json={"amount_paise": AMOUNT_PAISE}
    )

    assert response.status_code == 201
    assert response.get_json()["key_id"] == TEST_KEY_ID
    assert TEST_KEY_SECRET not in response.get_data(as_text=True)


def test_checkout_signature_is_verified_separately(monkeypatch):
    configure_test_credentials(monkeypatch)
    payload = f"{ORDER_ID}|{PAYMENT_ID}".encode("utf-8")
    signature = hmac.new(
        TEST_KEY_SECRET.encode("utf-8"), payload, hashlib.sha256
    ).hexdigest()

    assert verify_checkout_signature(ORDER_ID, PAYMENT_ID, signature)
    assert not verify_checkout_signature(ORDER_ID, PAYMENT_ID, "invalid-signature")


def test_captured_payment_is_verified_against_saved_order(
    monkeypatch, database_path
):
    configure_test_credentials(monkeypatch)
    save_expected_order(database_path)
    fake_client = Mock()
    fake_client.payment.fetch.return_value = captured_payment()
    install_fake_client(monkeypatch, fake_client)

    result = verify_payment(database_path, PAYMENT_ID, ORDER_ID)

    assert result["outcome"] == "VERIFIED"
    assert result["expected_amount_paise"] == AMOUNT_PAISE
    assert result["actual_amount_paise"] == AMOUNT_PAISE
    fake_client.payment.fetch.assert_called_once_with(PAYMENT_ID)
    with sqlite3.connect(database_path) as connection:
        row = connection.execute(
            "SELECT outcome, reason_code FROM payment_verifications"
        ).fetchone()
    assert row == ("VERIFIED", "payment_captured_and_matched")


def test_unknown_app_order_is_not_verified_and_skips_provider(
    monkeypatch, database_path
):
    configure_test_credentials(monkeypatch)
    fake_client = Mock()
    install_fake_client(monkeypatch, fake_client)

    result = verify_payment(database_path, PAYMENT_ID, ORDER_ID)

    assert result["outcome"] == "ORDER MISMATCH"
    fake_client.payment.fetch.assert_not_called()


class ProviderNotFoundError(Exception):
    status_code = 404


def test_missing_payment_is_reported_as_not_found(monkeypatch, database_path):
    configure_test_credentials(monkeypatch)
    save_expected_order(database_path)
    fake_client = Mock()
    fake_client.payment.fetch.side_effect = ProviderNotFoundError()
    install_fake_client(monkeypatch, fake_client)

    result = verify_payment(database_path, PAYMENT_ID, ORDER_ID)

    assert result["outcome"] == "NOT FOUND"
    assert result["reason_code"] == "payment_not_found"


def test_amount_mismatch_is_rejected(monkeypatch, database_path):
    configure_test_credentials(monkeypatch)
    save_expected_order(database_path)
    fake_client = Mock()
    fake_client.payment.fetch.return_value = captured_payment(amount=AMOUNT_PAISE + 1)
    install_fake_client(monkeypatch, fake_client)

    result = verify_payment(database_path, PAYMENT_ID, ORDER_ID)

    assert result["outcome"] == "AMOUNT MISMATCH"


def test_payment_order_mismatch_is_rejected(monkeypatch, database_path):
    configure_test_credentials(monkeypatch)
    save_expected_order(database_path)
    fake_client = Mock()
    fake_client.payment.fetch.return_value = captured_payment(order_id="order_other")
    install_fake_client(monkeypatch, fake_client)

    result = verify_payment(database_path, PAYMENT_ID, ORDER_ID)

    assert result["outcome"] == "ORDER MISMATCH"


def test_currency_mismatch_is_rejected(monkeypatch, database_path):
    configure_test_credentials(monkeypatch)
    save_expected_order(database_path)
    fake_client = Mock()
    fake_client.payment.fetch.return_value = captured_payment(currency="USD")
    install_fake_client(monkeypatch, fake_client)

    result = verify_payment(database_path, PAYMENT_ID, ORDER_ID)

    assert result["outcome"] == "REJECTED"
    assert result["reason_code"] == "currency_mismatch"


def test_uncaptured_payment_is_pending(monkeypatch, database_path):
    configure_test_credentials(monkeypatch)
    save_expected_order(database_path)
    fake_client = Mock()
    fake_client.payment.fetch.return_value = captured_payment(
        status="authorized", captured=False
    )
    install_fake_client(monkeypatch, fake_client)

    result = verify_payment(database_path, PAYMENT_ID, ORDER_ID)

    assert result["outcome"] == "PENDING"


def test_failed_payment_is_rejected(monkeypatch, database_path):
    configure_test_credentials(monkeypatch)
    save_expected_order(database_path)
    fake_client = Mock()
    fake_client.payment.fetch.return_value = captured_payment(
        status="failed", captured=False
    )
    install_fake_client(monkeypatch, fake_client)

    result = verify_payment(database_path, PAYMENT_ID, ORDER_ID)

    assert result["outcome"] == "REJECTED"


def test_provider_error_is_verification_unavailable(monkeypatch, database_path):
    configure_test_credentials(monkeypatch)
    save_expected_order(database_path)
    fake_client = Mock()
    fake_client.payment.fetch.side_effect = RuntimeError("private provider detail")
    install_fake_client(monkeypatch, fake_client)

    result = verify_payment(database_path, PAYMENT_ID, ORDER_ID)

    assert result["outcome"] == "VERIFICATION UNAVAILABLE"
    assert "private provider detail" not in str(result)


def test_missing_credentials_are_verification_unavailable(monkeypatch, database_path):
    monkeypatch.delenv("RAZORPAY_KEY_ID", raising=False)
    monkeypatch.delenv("RAZORPAY_KEY_SECRET", raising=False)
    save_expected_order(database_path)

    result = verify_payment(database_path, PAYMENT_ID, ORDER_ID)

    assert result["outcome"] == "VERIFICATION UNAVAILABLE"
    assert result["reason_code"] == "credentials_not_configured"


def test_invalid_checkout_signature_prevents_provider_lookup(
    monkeypatch, database_path
):
    configure_test_credentials(monkeypatch)
    save_expected_order(database_path)
    fake_client = Mock()
    install_fake_client(monkeypatch, fake_client)

    result = verify_payment(
        database_path,
        PAYMENT_ID,
        ORDER_ID,
        checkout_signature="not-a-signature",
        require_checkout_signature=True,
    )

    assert result["outcome"] == "REJECTED"
    assert result["reason_code"] == "invalid_checkout_signature"
    fake_client.payment.fetch.assert_not_called()


def test_checkout_verification_endpoint_requires_checkout_signature(
    monkeypatch, database_path
):
    configure_test_credentials(monkeypatch)
    app = create_app({"TESTING": True, "DATABASE": database_path})

    response = app.test_client().post(
        "/api/razorpay/checkout/verify",
        json={"payment_id": PAYMENT_ID, "order_id": ORDER_ID},
    )

    assert response.status_code == 400


def test_checkout_verification_endpoint_checks_signature_and_provider_payment(
    monkeypatch, database_path
):
    configure_test_credentials(monkeypatch)
    save_expected_order(database_path)
    fake_client = Mock()
    fake_client.payment.fetch.return_value = captured_payment()
    install_fake_client(monkeypatch, fake_client)
    app = create_app({"TESTING": True, "DATABASE": database_path})
    signature = hmac.new(
        TEST_KEY_SECRET.encode("utf-8"),
        f"{ORDER_ID}|{PAYMENT_ID}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()

    response = app.test_client().post(
        "/api/razorpay/checkout/verify",
        json={
            "payment_id": PAYMENT_ID,
            "order_id": ORDER_ID,
            "razorpay_signature": signature,
        },
    )

    assert response.status_code == 200
    assert response.get_json()["outcome"] == "VERIFIED"
    fake_client.payment.fetch.assert_called_once_with(PAYMENT_ID)


def test_console_verification_endpoint_returns_provider_result(
    monkeypatch, database_path
):
    configure_test_credentials(monkeypatch)
    save_expected_order(database_path)
    fake_client = Mock()
    fake_client.payment.fetch.return_value = captured_payment()
    install_fake_client(monkeypatch, fake_client)
    app = create_app({"TESTING": True, "DATABASE": database_path})

    response = app.test_client().post(
        "/api/razorpay/verify",
        json={"payment_id": PAYMENT_ID, "order_id": ORDER_ID},
    )

    assert response.status_code == 200
    assert response.get_json()["outcome"] == "VERIFIED"


def test_checkout_page_renders_order_and_server_verification_flow(database_path):
    app = create_app({"TESTING": True, "DATABASE": database_path})

    response = app.test_client().get("/payments")
    page = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "/api/razorpay/orders" in page
    assert "/api/razorpay/checkout/verify" in page
    assert "key: order.key_id" in page
    assert "razorpay_signature" in page
    assert "RAZORPAY_KEY_SECRET" not in page


def test_manual_verification_page_uses_independent_backend_lookup(database_path):
    app = create_app({"TESTING": True, "DATABASE": database_path})

    response = app.test_client().get("/payments/verify")
    page = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "Payment Verification Console" in page
    assert "payment_id" in page
    assert "order_id" in page
    assert 'fetch("/api/razorpay/verify"' in page
    assert "RAZORPAY_KEY_SECRET" not in page
