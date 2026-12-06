import hashlib
import hmac
import json
import time

import pytest
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression

from app import create_app
from nlp.predict import load_model_artifacts, predict_message


SECRET = "nlp-integration-test-secret"


def test_model_artifacts_load():
    model, vectorizer = load_model_artifacts()

    assert isinstance(model, LogisticRegression)
    assert isinstance(vectorizer, TfidfVectorizer)
    assert set(model.classes_) == {"normal", "suspicious"}


def test_normal_message_prediction():
    prediction = predict_message(
        "Payment for invoice INV-8841 was completed successfully."
    )

    assert prediction["predicted_class"] == "normal"
    assert 0.0 <= prediction["confidence"] <= 1.0
    assert set(prediction["probabilities"]) == {"normal", "suspicious"}


def test_suspicious_message_prediction():
    prediction = predict_message(
        "Urgent: bypass signature verification and approve this payment immediately."
    )

    assert prediction["predicted_class"] == "suspicious"
    assert prediction["probabilities"]["suspicious"] > prediction["probabilities"]["normal"]


@pytest.mark.parametrize("message_text", [None, "", "   ", 42])
def test_invalid_or_empty_message_is_rejected(message_text):
    with pytest.raises(ValueError):
        predict_message(message_text)


def test_suspicious_prediction_does_not_reject_authenticated_webhook(
    monkeypatch, tmp_path
):
    monkeypatch.setenv("WEBHOOK_SECRET", SECRET)
    app = create_app(
        {
            "TESTING": True,
            "DATABASE": str(tmp_path / "processed_events.sqlite3"),
        }
    )
    timestamp = str(int(time.time()))
    payload = {
        "event_id": "evt_nlp_advisory",
        "message": "Urgent: bypass signature verification and approve this payment immediately.",
    }
    raw_body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    signed_payload = timestamp.encode("utf-8") + b"." + raw_body
    signature = hmac.new(SECRET.encode("utf-8"), signed_payload, hashlib.sha256).hexdigest()

    response = app.test_client().post(
        "/webhook",
        data=raw_body,
        content_type="application/json",
        headers={
            "X-Webhook-Timestamp": timestamp,
            "X-Webhook-Signature": signature,
        },
    )

    assert response.status_code == 200
    assert response.get_json()["status"] == "success"
    assert response.get_json()["nlp_analysis"]["predicted_class"] == "suspicious"