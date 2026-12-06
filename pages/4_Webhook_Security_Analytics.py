from datetime import date, timedelta

import pandas as pd
import streamlit as st

from dashboard_data import get_dashboard_data, get_payment_lab_dashboard_data
from database import get_database_path
from streamlit_navigation import render_navigation


st.set_page_config(page_title="Webhook Security Analytics", layout="wide")
render_navigation("Webhook Security Analytics")
st.title("Webhook Security Analytics")
st.caption("Webhook acceptance, replay detection, and NLP are separate signals. All counts come from SQLite records.")

database_path = get_database_path()
today = date.today()
filter_columns = st.columns(3)
with filter_columns[0]:
    date_range = st.date_input(
        "Date range",
        value=(today - timedelta(days=29), today),
        max_value=today,
    )
with filter_columns[1]:
    status_label = st.selectbox(
        "Webhook outcome",
        ["All", "Accepted", "Rejected", "Duplicate / replay"],
    )
with filter_columns[2]:
    nlp_label = st.selectbox(
        "NLP classification",
        ["All", "Normal", "Suspicious", "Not analyzed"],
    )

start_date, end_date = (None, None)
if isinstance(date_range, tuple):
    if len(date_range) == 2:
        start_date, end_date = date_range
    elif len(date_range) == 1:
        start_date = end_date = date_range[0]
elif date_range:
    start_date = end_date = date_range

status_values = {
    "Accepted": "accepted",
    "Rejected": "rejected",
    "Duplicate / replay": "duplicate",
}
nlp_values = {
    "Normal": "normal",
    "Suspicious": "suspicious",
    "Not analyzed": "not_analyzed",
}
webhook_data = get_dashboard_data(
    database_path,
    start_date=start_date,
    end_date=end_date,
    request_statuses=[status_values[status_label]] if status_label != "All" else None,
    classifications=[nlp_values[nlp_label]] if nlp_label != "All" else None,
)
payment_data = get_payment_lab_dashboard_data(database_path)
webhook_summary = webhook_data["summary"]
payment_summary = payment_data["summary"]

st.subheader("Webhook security")
webhook_metrics = st.columns(4)
webhook_metrics[0].metric("Webhook requests", webhook_summary["total_requests"])
webhook_metrics[1].metric("Accepted", webhook_summary["accepted_requests"])
webhook_metrics[2].metric("Rejected", webhook_summary["rejected_requests"])
webhook_metrics[3].metric("Replay attempts", payment_summary["replay_attempts"])

chart_columns = st.columns(2)
with chart_columns[0]:
    st.subheader("Request outcomes")
    st.bar_chart(
        pd.Series(
            {
                "Accepted": webhook_summary["accepted_requests"],
                "Rejected": webhook_summary["rejected_requests"],
                "Duplicate / replay": webhook_summary["duplicate_attempts"],
            },
            name="Requests",
        )
    )
with chart_columns[1]:
    st.subheader("NLP classifications")
    st.bar_chart(
        pd.Series(
            {
                "Normal": webhook_summary["normal_predictions"],
                "Suspicious": webhook_summary["suspicious_predictions"],
            },
            name="Predictions",
        )
    )

st.subheader("Payment verification outcomes")
payment_metrics = st.columns(4)
payment_metrics[0].metric("Verified payments", payment_summary["verified_payments"])
payment_metrics[1].metric("RAZORPAY - VERIFIED", payment_summary["razorpay_verified_payments"])
payment_metrics[2].metric("SIMULATED - VERIFIED", payment_summary["simulated_verified_payments"])
payment_metrics[3].metric("Unverified claims", payment_summary["unverified_payment_claims"])
st.caption("Simulated verification is not evidence that money was transferred.")

st.subheader("Recent webhook events")
if webhook_data["events"]:
    events = pd.DataFrame(webhook_data["events"]).rename(
        columns={
            "received_at": "Received at (UTC)",
            "event_id": "Event ID",
            "security_decision": "Security decision",
            "nlp_prediction": "NLP prediction",
            "normal_probability": "Normal probability",
            "suspicious_probability": "Suspicious probability",
        }
    )
    events["NLP prediction"] = events["NLP prediction"].fillna("Not analyzed")
    st.dataframe(events, use_container_width=True, hide_index=True)
else:
    st.info("No webhook events match the selected filters.")

st.subheader("Recent customer/shopkeeper events")
if payment_data["recent_events"]:
    payment_events = pd.DataFrame(payment_data["recent_events"]).rename(
        columns={
            "received_at": "Created / received at (UTC)",
            "notification_type": "Notification type",
            "customer_id": "Customer / simulation ID",
            "reference": "Reference",
            "claimed_amount_paise": "Claimed amount (paise)",
            "security_decision": "Notification decision",
            "signature_valid": "Signature valid",
            "timestamp_valid": "Timestamp valid",
            "replay_detected": "Replay detected",
            "nlp_prediction": "NLP prediction",
        }
    )
    st.dataframe(payment_events, use_container_width=True, hide_index=True)
else:
    st.info("No customer/shopkeeper payment-lab records exist yet.")
