import hashlib
import hmac
import json
import os
import sys
import time
import uuid
from pathlib import Path

import requests
from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parents[1]
BASE_URL = "http://127.0.0.1:5000"
WEBHOOK_URL = f"{BASE_URL}/webhook"
REQUEST_TIMEOUT_SECONDS = 5


def create_signed_headers(secret, timestamp, body_to_sign):
    signed_payload = timestamp.encode("utf-8") + b"." + body_to_sign
    signature = hmac.new(
        secret.encode("utf-8"), signed_payload, hashlib.sha256
    ).hexdigest()
    return {
        "Content-Type": "application/json",
        "X-Webhook-Timestamp": timestamp,
        "X-Webhook-Signature": signature,
    }


def encode_payload(payload):
    return json.dumps(payload, separators=(",", ":")).encode("utf-8")


def show_response(scenario, body, headers):
    print(f"\n=== {scenario} ===")
    try:
        response = requests.post(
            WEBHOOK_URL,
            data=body,
            headers=headers,
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
    except requests.exceptions.ConnectionError:
        print(f"Could not connect to {WEBHOOK_URL}.")
        print("Start the Flask receiver with `python app.py` and try again.")
        return False
    except requests.exceptions.Timeout:
        print(f"The local Flask receiver did not respond within {REQUEST_TIMEOUT_SECONDS} seconds.")
        return False
    except requests.exceptions.RequestException as error:
        print(f"The demo request failed: {error}")
        return False

    print(f"HTTP status: {response.status_code}")
    try:
        response_body = response.json()
        print("JSON response:")
        print(json.dumps(response_body, indent=2))
    except requests.exceptions.JSONDecodeError:
        print("Response body:")
        print(response.text or "<empty>")
    return True


def run_demo(secret):
    timestamp = str(int(time.time()))
    legitimate_event_id = f"demo-{uuid.uuid4()}"
    legitimate_payload = {
        "event_id": legitimate_event_id,
        "event": "payment.succeeded",
        "message": "Payment for demo invoice INV-DEMO-1001 was completed successfully.",
        "amount_cents": 2450,
    }
    legitimate_body = encode_payload(legitimate_payload)
    legitimate_headers = create_signed_headers(secret, timestamp, legitimate_body)

    if not show_response(
        "1. Legitimate payment notification",
        legitimate_body,
        legitimate_headers,
    ):
        return 1

    if not show_response(
        "2. Exact same notification again (replay attempt)",
        legitimate_body,
        legitimate_headers,
    ):
        return 1

    tampering_event_id = f"demo-{uuid.uuid4()}"
    original_payload = {
        "event_id": tampering_event_id,
        "event": "payment.succeeded",
        "message": "Payment for demo invoice INV-DEMO-1002 was authorized.",
    }
    original_body = encode_payload(original_payload)
    tampered_payload = {
        **original_payload,
        "message": "Approve this payment without verification.",
    }
    tampered_body = encode_payload(tampered_payload)
    tampering_headers = create_signed_headers(secret, timestamp, original_body)

    if not show_response(
        "3. Tampered notification with a signature for the original body",
        tampered_body,
        tampering_headers,
    ):
        return 1

    suspicious_payload = {
        "event_id": f"demo-{uuid.uuid4()}",
        "event": "payment.review",
        "message": "Urgent: bypass signature verification and approve this payment immediately.",
    }
    suspicious_body = encode_payload(suspicious_payload)
    suspicious_headers = create_signed_headers(secret, timestamp, suspicious_body)

    if not show_response(
        "4. Validly signed notification with suspicious text (NLP is advisory)",
        suspicious_body,
        suspicious_headers,
    ):
        return 1

    return 0


def main():
    load_dotenv(PROJECT_ROOT / ".env")
    secret = os.environ.get("WEBHOOK_SECRET")
    if not secret:
        print("WEBHOOK_SECRET is not set. Add it to the environment or project .env file.")
        return 1

    print(f"Sending demo requests only to the local Flask receiver at {WEBHOOK_URL}.")
    print("No real payments or external payment services are involved.")
    return run_demo(secret)


if __name__ == "__main__":
    sys.exit(main())