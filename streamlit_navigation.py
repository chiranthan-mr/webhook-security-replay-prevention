import os

import streamlit as st


DEFAULT_BACKEND_URL = "http://127.0.0.1:5000"
STREAMLIT_PAGES = [
    ("Overview Dashboard", "dashboard.py"),
    ("Customer / Fraud Simulation", "pages/1_Customer_Fraud_Simulation.py"),
    ("Shopkeeper Inbox", "pages/2_Shopkeeper_Inbox.py"),
    ("Payment Verification", "pages/3_Payment_Verification.py"),
    ("Webhook Security Analytics", "pages/4_Webhook_Security_Analytics.py"),
]
FLASK_PAYMENT_PAGES = [
    ("Flask Razorpay Checkout", "/payments"),
    ("Flask Payment Verification Console", "/payments/verify"),
]


def backend_base_url():
    return os.environ.get("PAYMENT_LAB_BACKEND_URL", DEFAULT_BACKEND_URL).rstrip("/")


def navigation_targets(backend_url=None):
    backend_url = (backend_url or backend_base_url()).rstrip("/")
    streamlit_targets = [
        (label, page_path) for label, page_path in STREAMLIT_PAGES
    ]
    flask_targets = [
        (label, f"{backend_url}{path}")
        for label, path in FLASK_PAYMENT_PAGES
    ]
    return streamlit_targets + flask_targets


def render_navigation(current_page):
    backend_url = backend_base_url()
    st.sidebar.title("Payment & Webhook Lab")
    st.sidebar.page_link("dashboard.py", label="Overview Dashboard")
    st.sidebar.page_link(
        "pages/1_Customer_Fraud_Simulation.py",
        label="Customer / Fraud Simulation",
    )
    st.sidebar.page_link(
        "pages/2_Shopkeeper_Inbox.py",
        label="Shopkeeper Inbox",
    )
    st.sidebar.page_link(
        "pages/3_Payment_Verification.py",
        label="Payment Verification",
    )
    st.sidebar.page_link(
        "pages/4_Webhook_Security_Analytics.py",
        label="Webhook Security Analytics",
    )
    st.sidebar.divider()
    st.sidebar.caption("Flask payment tools (separate server)")
    for label, path in FLASK_PAYMENT_PAGES:
        st.sidebar.link_button(
            label,
            f"{backend_url}{path}",
            use_container_width=True,
        )
    st.sidebar.caption(f"Flask backend: {backend_url}")
    st.sidebar.caption(f"Current view: {current_page}")
