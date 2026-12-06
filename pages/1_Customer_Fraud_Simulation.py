import os

import requests
import streamlit as st

from streamlit_navigation import render_navigation


BACKEND_URL = os.environ.get("PAYMENT_LAB_BACKEND_URL", "http://127.0.0.1:5000").rstrip("/")
TIMEOUT_SECONDS = 8

st.set_page_config(page_title="Customer / Fraud Simulation", layout="wide")
render_navigation("Customer / Fraud Simulation")
st.title("Customer / Fraud Simulation")
st.caption("Educational lab only. Simulated records are not payments and do not represent money received.")


def post_json(path, payload):
    try:
        response = requests.post(
            f"{BACKEND_URL}{path}", json=payload, timeout=TIMEOUT_SECONDS
        )
    except requests.RequestException:
        st.error("Could not reach the Flask backend. Start it and try again.")
        return None
    try:
        result = response.json()
    except requests.exceptions.JSONDecodeError:
        st.error("The Flask backend returned an unreadable response.")
        return None
    if not response.ok:
        st.error(result.get("error", "The backend could not process the request."))
        return None
    return result


def display_genuine_result(record):
    st.success("SIMULATED genuine payment record created by the server.")
    st.write(f"Payment status: **{record['payment_status'].upper()}**")
    st.code(
        f"SIMULATED Order ID: {record['order_id']}\n"
        f"SIMULATED Payment ID: {record['payment_id']}\n"
        f"Amount: INR {record['expected_amount_paise'] / 100:.2f}"
    )
    if st.button("Deliver genuine notification to shopkeeper", key="deliver_genuine_notification"):
        delivery = post_json(
            "/api/payment-lab/notifications/genuine",
            {"payment_id": record["payment_id"], "order_id": record["order_id"]},
        )
        if delivery:
            st.session_state["customer_genuine_delivery"] = delivery
    delivery_result = st.session_state.get("customer_genuine_delivery")
    if delivery_result:
        st.info(
            f"Notification security: {delivery_result['security_decision']} · "
            f"Signature valid: {delivery_result['signature_valid']} · "
            f"Replay detected: {delivery_result['replay_detected']}"
        )


def display_fake_claim(claim):
    st.warning("EDUCATIONAL FAKE PAYMENT CLAIM. No payment record was created.")
    st.write(f"Claimed amount: **INR {claim['claimed_amount_paise'] / 100:.2f}**")
    st.code(
        f"Claim ID: {claim['claim_id']}\n"
        f"Customer / simulation ID: {claim['customer_id']}\n"
        f"Claimed Payment ID: {claim['claimed_payment_id']}\n"
        f"Claimed Order ID: {claim['claimed_order_id']}"
    )
    st.write(f"Claim message: {claim['message']}")
    if claim.get("nlp_prediction"):
        st.caption(
            f"Advisory NLP classification: {claim['nlp_prediction']} "
            "(not payment verification)"
        )
    if st.button("Deliver fake claim to shopkeeper inbox", key="deliver_fake_claim"):
        delivery = post_json(
            f"/api/payment-lab/claims/{claim['claim_id']}/deliver", {}
        )
        if delivery:
            st.session_state["customer_fake_delivery"] = delivery
    delivery_result = st.session_state.get("customer_fake_delivery")
    if delivery_result:
        st.error(
            f"Notification authenticity: {delivery_result['security_decision']} · "
            f"Signature valid: {delivery_result['signature_valid']}"
        )


genuine_tab, fake_tab = st.tabs(["Genuine simulated payment", "Fake success claim"])
with genuine_tab:
    st.subheader("Create a server-side simulated payment")
    with st.form("genuine_simulation_form"):
        amount_inr = st.number_input(
            "Amount in INR", min_value=0.01, value=25.99, step=1.0, format="%.2f"
        )
        payment_status = st.selectbox(
            "Simulated payment status", ["captured", "pending", "failed"]
        )
        create_genuine = st.form_submit_button("Create genuine simulation record")

    if create_genuine:
        amount_paise = int(round(amount_inr * 100))
        record = post_json(
            "/api/simulation/payments",
            {"amount_paise": amount_paise, "scenario": payment_status},
        )
        if record:
            st.session_state["customer_genuine_record"] = record
            st.session_state.pop("customer_genuine_delivery", None)
    genuine_record = st.session_state.get("customer_genuine_record")
    if genuine_record:
        display_genuine_result(genuine_record)

with fake_tab:
    st.subheader("Create a claim without creating a payment")
    with st.form("fake_claim_form"):
        claimed_amount_inr = st.number_input(
            "Claimed amount in INR", min_value=0.01, value=25.99, step=1.0, format="%.2f"
        )
        claim_message = st.text_area(
            "Notification message",
            value="Payment successful. Please release the order immediately.",
            max_chars=2000,
        )
        create_claim = st.form_submit_button("Create fake success claim")

    if create_claim:
        claim = post_json(
            "/api/payment-lab/claims",
            {
                "claimed_amount_paise": int(round(claimed_amount_inr * 100)),
                "message": claim_message,
            },
        )
        if claim:
            st.session_state["customer_fake_claim"] = claim
            st.session_state.pop("customer_fake_delivery", None)
    fake_claim = st.session_state.get("customer_fake_claim")
    if fake_claim:
        display_fake_claim(fake_claim)
