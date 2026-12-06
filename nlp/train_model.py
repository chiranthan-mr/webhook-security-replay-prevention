import csv
from pathlib import Path

import joblib
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    accuracy_score,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
)
from sklearn.model_selection import train_test_split


NLP_DIR = Path(__file__).resolve().parent
DATASET_PATH = NLP_DIR / "data" / "webhook_messages.csv"
MODEL_DIR = NLP_DIR / "models"
LABELS = ["normal", "suspicious"]
RANDOM_SEED = 42


def load_dataset(dataset_path=DATASET_PATH):
    messages = []
    labels = []
    with dataset_path.open(encoding="utf-8", newline="") as dataset_file:
        for row in csv.DictReader(dataset_file):
            messages.append(row["message"])
            labels.append(row["label"])
    return messages, labels


def train_model():
    messages, labels = load_dataset()
    train_messages, test_messages, train_labels, test_labels = train_test_split(
        messages,
        labels,
        test_size=0.25,
        random_state=RANDOM_SEED,
        stratify=labels,
    )

    vectorizer = TfidfVectorizer(ngram_range=(1, 2))
    train_features = vectorizer.fit_transform(train_messages)
    test_features = vectorizer.transform(test_messages)

    model = LogisticRegression(max_iter=1000, random_state=RANDOM_SEED)
    model.fit(train_features, train_labels)
    predictions = model.predict(test_features)

    metrics = {
        "accuracy": accuracy_score(test_labels, predictions),
        "precision": precision_score(
            test_labels, predictions, pos_label="suspicious", zero_division=0
        ),
        "recall": recall_score(
            test_labels, predictions, pos_label="suspicious", zero_division=0
        ),
        "f1_score": f1_score(
            test_labels, predictions, pos_label="suspicious", zero_division=0
        ),
        "confusion_matrix": confusion_matrix(
            test_labels, predictions, labels=LABELS
        ).tolist(),
        "confusion_matrix_labels": LABELS,
        "training_examples": len(train_messages),
        "testing_examples": len(test_messages),
    }

    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, MODEL_DIR / "webhook_message_model.joblib")
    joblib.dump(vectorizer, MODEL_DIR / "webhook_message_vectorizer.joblib")

    print(f"Dataset: {DATASET_PATH}")
    print(f"Training examples: {metrics['training_examples']}")
    print(f"Testing examples: {metrics['testing_examples']}")
    print(f"Accuracy: {metrics['accuracy']:.4f}")
    print(f"Suspicious precision: {metrics['precision']:.4f}")
    print(f"Suspicious recall: {metrics['recall']:.4f}")
    print(f"Suspicious F1-score: {metrics['f1_score']:.4f}")
    print("Confusion matrix (rows=true, columns=predicted; labels=normal, suspicious):")
    print(metrics["confusion_matrix"])
    print(f"Saved model artifacts to {MODEL_DIR}")
    return metrics


if __name__ == "__main__":
    train_model()