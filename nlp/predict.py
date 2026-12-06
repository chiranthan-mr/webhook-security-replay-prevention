from functools import lru_cache
from pathlib import Path

import joblib


MODEL_DIR = Path(__file__).resolve().parent / "models"
MODEL_PATH = MODEL_DIR / "webhook_message_model.joblib"
VECTORIZER_PATH = MODEL_DIR / "webhook_message_vectorizer.joblib"


@lru_cache(maxsize=1)
def load_model_artifacts():
    model = joblib.load(MODEL_PATH)
    vectorizer = joblib.load(VECTORIZER_PATH)
    return model, vectorizer


def predict_message(message_text):
    if not isinstance(message_text, str) or not message_text.strip():
        raise ValueError("Message text must be a non-empty string.")

    model, vectorizer = load_model_artifacts()
    message_features = vectorizer.transform([message_text])
    predicted_class = model.predict(message_features)[0]
    probabilities = model.predict_proba(message_features)[0]
    class_probabilities = {
        label: float(probability)
        for label, probability in zip(model.classes_, probabilities)
    }

    return {
        "predicted_class": predicted_class,
        "confidence": max(class_probabilities.values()),
        "probabilities": class_probabilities,
    }