from pathlib import Path

from app import create_app
from streamlit_navigation import navigation_targets


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_navigation_exposes_five_streamlit_pages_and_separate_flask_tools():
    targets = navigation_targets("http://127.0.0.1:5007/")

    assert targets == [
        ("Overview Dashboard", "dashboard.py"),
        (
            "Customer / Fraud Simulation",
            "pages/1_Customer_Fraud_Simulation.py",
        ),
        ("Shopkeeper Inbox", "pages/2_Shopkeeper_Inbox.py"),
        ("Payment Verification", "pages/3_Payment_Verification.py"),
        (
            "Webhook Security Analytics",
            "pages/4_Webhook_Security_Analytics.py",
        ),
        ("Flask Razorpay Checkout", "http://127.0.0.1:5007/payments"),
        (
            "Flask Payment Verification Console",
            "http://127.0.0.1:5007/payments/verify",
        ),
    ]


def test_streamlit_navigation_targets_exist():
    for _label, target in navigation_targets():
        if target.endswith(".py"):
            assert (PROJECT_ROOT / target).is_file()


def test_flask_payment_templates_link_to_configured_streamlit_server(
    monkeypatch, tmp_path
):
    streamlit_url = "http://127.0.0.1:8509"
    monkeypatch.setenv("PAYMENT_LAB_STREAMLIT_URL", streamlit_url)
    app = create_app(
        {
            "TESTING": True,
            "DATABASE": str(tmp_path / "navigation.sqlite3"),
        }
    )

    checkout_page = app.test_client().get("/payments").get_data(as_text=True)
    verification_page = app.test_client().get("/payments/verify").get_data(as_text=True)

    assert f'href="{streamlit_url}/"' in checkout_page
    assert f'href="{streamlit_url}/"' in verification_page
