import hashlib
import hmac
import os
import sqlite3
import time

from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, request

from database import (
    create_simulated_payment,
    get_database_path,
    initialize_database,
    process_webhook_event,
    process_simulated_notification,
    record_webhook_event,
    verify_simulated_payment,
)
from nlp.predict import predict_message
from payment_lab_service import (
    create_fake_payment_claim,
    deliver_fake_payment_claim,
    deliver_genuine_simulated_payment,
    get_shopkeeper_inbox,
    investigate_payment_notification,
)
from razorpay_service import (
    RazorpayConfigurationError,
    RazorpayPersistenceError,
    RazorpayProviderError,
    create_payment_order,
    verify_payment,
)


load_dotenv()


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.from_mapping(
        DATABASE=os.environ.get("WEBHOOK_DATABASE", get_database_path()),
        TIMESTAMP_TOLERANCE_SECONDS=300,
        STREAMLIT_URL=os.environ.get("PAYMENT_LAB_STREAMLIT_URL", "http://localhost:8501").rstrip("/"),
    )
    if test_config:
        app.config.update(test_config)

    os.makedirs(app.instance_path, exist_ok=True)
    initialize_database(app.config["DATABASE"])

    @app.get("/health")
    def health():
        return jsonify({"status": "ok"})

    @app.get("/payments")
    def payment_checkout_page():
        return render_template(
            "payment_checkout.html", streamlit_url=app.config["STREAMLIT_URL"]
        )

    @app.get("/payments/verify")
    def payment_verification_page():
        return render_template(
            "payment_verify.html", streamlit_url=app.config["STREAMLIT_URL"]
        )

    @app.post("/api/simulation/payments")
    def create_simulation_payment():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"error": "Request body must be a JSON object."}), 400

        amount_paise = payload.get("amount_paise")
        scenario = payload.get("scenario", "captured")
        if isinstance(amount_paise, bool) or not isinstance(amount_paise, int):
            return jsonify({"error": "amount_paise must be a positive integer."}), 400
        if not isinstance(scenario, str):
            return jsonify({"error": "scenario must be a string."}), 400

        try:
            result = create_simulated_payment(
                app.config["DATABASE"], amount_paise, scenario
            )
        except ValueError as error:
            return jsonify({"error": str(error)}), 400
        return jsonify(result), 201

    @app.post("/api/simulation/verify")
    def verify_simulation_payment():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"error": "Request body must be a JSON object."}), 400
        try:
            result = verify_simulated_payment(
                app.config["DATABASE"],
                payload.get("payment_id"),
                payload.get("order_id"),
            )
        except ValueError as error:
            return jsonify({"error": str(error)}), 400
        return jsonify(result), 200

    @app.post("/api/simulation/notifications")
    def process_simulation_notification():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"error": "Request body must be a JSON object."}), 400
        order_id = payload.get("order_id")
        notification_id = payload.get("notification_id")
        if not isinstance(order_id, str) or not order_id.strip():
            return jsonify({"error": "order_id is required."}), 400
        if not isinstance(notification_id, str) or not notification_id.strip():
            return jsonify({"error": "notification_id is required."}), 400

        result = process_simulated_notification(
            app.config["DATABASE"], order_id.strip(), notification_id.strip()
        )
        status_code = 404 if result == "SIMULATED - NOT FOUND" else 409 if result == "SIMULATED - REPLAY DETECTED" else 200
        return jsonify({"mode": "SIMULATED", "outcome": result}), status_code

    @app.post("/api/payment-lab/notifications/genuine")
    def deliver_genuine_payment_lab_notification():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"error": "Request body must be a JSON object."}), 400
        try:
            result = deliver_genuine_simulated_payment(
                app.config["DATABASE"],
                payload.get("payment_id"),
                payload.get("order_id"),
            )
        except ValueError as error:
            return jsonify({"error": str(error)}), 400
        except sqlite3.Error:
            app.logger.exception("Genuine simulation notification could not be stored.")
            return jsonify({"error": "Notification delivery is unavailable."}), 503
        except RuntimeError as error:
            return jsonify({"error": str(error)}), 503

        status_code = 409 if result["replay_detected"] else 200
        return jsonify(result), status_code

    @app.post("/api/payment-lab/claims")
    def create_payment_lab_claim():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"error": "Request body must be a JSON object."}), 400
        try:
            claim = create_fake_payment_claim(
                app.config["DATABASE"],
                payload.get("claimed_amount_paise"),
                payload.get("message"),
            )
        except ValueError as error:
            return jsonify({"error": str(error)}), 400
        except sqlite3.Error:
            app.logger.exception("Fake payment claim could not be stored.")
            return jsonify({"error": "Fake claim creation is unavailable."}), 503
        return jsonify(claim), 201

    @app.post("/api/payment-lab/claims/<claim_id>/deliver")
    def deliver_payment_lab_claim(claim_id):
        try:
            result = deliver_fake_payment_claim(app.config["DATABASE"], claim_id)
        except sqlite3.Error:
            app.logger.exception("Fake claim notification could not be stored.")
            return jsonify({"error": "Claim delivery is unavailable."}), 503
        if result is None:
            return jsonify({"error": "Fake claim was not found."}), 404
        status_code = 409 if result["replay_detected"] else 200
        return jsonify(result), status_code

    @app.get("/api/payment-lab/inbox")
    def payment_lab_inbox():
        try:
            notifications = get_shopkeeper_inbox(app.config["DATABASE"])
        except sqlite3.Error:
            app.logger.exception("Shopkeeper inbox could not be read.")
            return jsonify({"error": "Shopkeeper inbox is unavailable."}), 503
        return jsonify({"notifications": notifications})

    @app.post("/api/payment-lab/inbox/<notification_id>/investigate")
    def investigate_payment_lab_inbox_item(notification_id):
        try:
            investigation = investigate_payment_notification(
                app.config["DATABASE"], notification_id
            )
        except ValueError as error:
            return jsonify({"error": str(error)}), 400
        except sqlite3.Error:
            app.logger.exception("Payment notification investigation failed.")
            return jsonify({"error": "Investigation is unavailable."}), 503
        if investigation is None:
            return jsonify({"error": "Notification was not found."}), 404
        return jsonify(investigation), 200

    @app.post("/api/razorpay/orders")
    def create_razorpay_order():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"error": "Request body must be a JSON object."}), 400

        amount_paise = payload.get("amount_paise")
        currency = payload.get("currency")
        if isinstance(amount_paise, bool) or not isinstance(amount_paise, int):
            return jsonify({"error": "amount_paise must be a positive integer."}), 400
        if currency is not None and not isinstance(currency, str):
            return jsonify({"error": "currency must be a string."}), 400

        try:
            created_order = create_payment_order(
                app.config["DATABASE"], amount_paise, currency
            )
        except ValueError as error:
            return jsonify({"error": str(error)}), 400
        except RazorpayConfigurationError:
            return jsonify({"error": "Razorpay Test Mode is not configured."}), 503
        except RazorpayProviderError:
            return jsonify({"error": "Razorpay could not create the order."}), 502
        except RazorpayPersistenceError:
            app.logger.exception("Razorpay order could not be recorded locally.")
            return jsonify({"error": "Order could not be recorded by this application."}), 503

        return jsonify(created_order), 201

    def verify_razorpay_request(require_checkout_signature):
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"error": "Request body must be a JSON object."}), 400

        payment_id = payload.get("payment_id")
        order_id = payload.get("order_id")
        checkout_signature = payload.get("razorpay_signature")
        if require_checkout_signature and not isinstance(checkout_signature, str):
            return jsonify({"error": "razorpay_signature is required."}), 400

        try:
            result = verify_payment(
                app.config["DATABASE"],
                payment_id,
                order_id,
                checkout_signature=checkout_signature,
                require_checkout_signature=require_checkout_signature,
            )
        except ValueError as error:
            return jsonify({"error": str(error)}), 400
        except sqlite3.Error:
            app.logger.exception("Payment verification could not access local storage.")
            return jsonify({"outcome": "VERIFICATION UNAVAILABLE"}), 503

        return jsonify(result), 200

    @app.post("/api/razorpay/verify")
    def verify_razorpay_payment():
        return verify_razorpay_request(require_checkout_signature=False)

    @app.post("/api/razorpay/checkout/verify")
    def verify_razorpay_checkout():
        return verify_razorpay_request(require_checkout_signature=True)

    def reject_webhook(message, status_code):
        try:
            record_webhook_event(app.config["DATABASE"], "rejected")
        except sqlite3.Error:
            app.logger.exception("Could not record rejected webhook request.")
        return jsonify({"error": message}), status_code

    @app.post("/webhook")
    def webhook():
        timestamp = request.headers.get("X-Webhook-Timestamp")
        signature = request.headers.get("X-Webhook-Signature")
        if not timestamp or not signature:
            return reject_webhook(
                "Missing required webhook authentication headers.", 401
            )

        secret = os.environ.get("WEBHOOK_SECRET")
        if not secret:
            return reject_webhook("Webhook secret is not configured.", 500)

        raw_body = request.get_data(cache=True)
        signed_payload = timestamp.encode("utf-8") + b"." + raw_body
        expected_signature = hmac.new(
            secret.encode("utf-8"), signed_payload, hashlib.sha256
        ).hexdigest()

        if not hmac.compare_digest(expected_signature, signature):
            return reject_webhook("Invalid webhook signature.", 401)

        if not timestamp.isascii() or not timestamp.isdecimal():
            return reject_webhook("Invalid webhook timestamp.", 401)

        timestamp_seconds = int(timestamp)
        current_time = time.time()
        tolerance = app.config["TIMESTAMP_TOLERANCE_SECONDS"]
        if timestamp_seconds < current_time - tolerance or timestamp_seconds > current_time + tolerance:
            return reject_webhook(
                "Webhook timestamp is outside the allowed window.", 401
            )

        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return reject_webhook("Request body must be a JSON object.", 400)

        event_id = payload.get("event_id")
        if not isinstance(event_id, str) or not event_id.strip():
            return reject_webhook(
                "Request body must include a non-empty event_id.", 400
            )

        nlp_analysis = None
        message_text = payload.get("message")
        if isinstance(message_text, str) and message_text.strip():
            try:
                nlp_analysis = predict_message(message_text)
            except Exception:
                app.logger.exception(
                    "NLP analysis failed; webhook acceptance is not affected."
                )
                nlp_analysis = {"status": "unavailable"}

        decision = process_webhook_event(
            app.config["DATABASE"], event_id, timestamp_seconds, nlp_analysis
        )
        if decision == "duplicate":
            return jsonify({"error": "Webhook event has already been processed."}), 409

        return jsonify(
            {
                "status": "success",
                "message": "Webhook signature verified.",
                "nlp_analysis": nlp_analysis,
            }
        )

    return app


if __name__ == "__main__":
    create_app().run()