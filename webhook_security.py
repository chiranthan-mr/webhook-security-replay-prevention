import hashlib
import hmac
import time


def calculate_webhook_signature(secret, timestamp, raw_request_body):
    signed_payload = timestamp.encode("utf-8") + b"." + raw_request_body
    return hmac.new(
        secret.encode("utf-8"), signed_payload, hashlib.sha256
    ).hexdigest()


def verify_webhook_signature(secret, timestamp, raw_request_body, signature):
    expected_signature = calculate_webhook_signature(
        secret, timestamp, raw_request_body
    )
    return hmac.compare_digest(expected_signature, signature)


def is_valid_webhook_timestamp(timestamp, tolerance_seconds=300, now=None):
    if not isinstance(timestamp, str) or not timestamp.isascii() or not timestamp.isdecimal():
        return False
    try:
        timestamp_seconds = int(timestamp)
    except ValueError:
        return False

    current_time = time.time() if now is None else now
    return (
        current_time - tolerance_seconds
        <= timestamp_seconds
        <= current_time + tolerance_seconds
    )
