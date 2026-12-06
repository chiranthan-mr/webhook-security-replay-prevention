from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import streamlit as st
from dotenv import load_dotenv

from dashboard_data import get_dashboard_data, get_payment_lab_dashboard_data
from database import get_database_path
from streamlit_navigation import render_navigation


load_dotenv()
DATABASE_PATH = get_database_path()

st.set_page_config(page_title="Webhook Security Monitor", layout="wide")
render_navigation("Overview Dashboard")
st.title("Webhook Security Monitor")
st.caption(
    "Security decisions show request acceptance; NLP classifications are advisory text analysis."
)

if not Path(DATABASE_PATH).is_file():
    st.info(
        "No webhook database exists yet. Start Flask and send webhook requests to populate this dashboard."
    )

today = date.today()
default_start = today - timedelta(days=29)
filter_columns = st.columns(3)
with filter_columns[0]:
    date_range = st.date_input(
        "Date range",
        value=(default_start, today),
        max_value=today,
    )
with filter_columns[1]:
    status_label = st.selectbox(
        "Request status",
        ["All", "Accepted", "Rejected", "Duplicate / replay"],
    )
with filter_columns[2]:
    classification_label = st.selectbox(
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
classification_values = {
    "Normal": "normal",
    "Suspicious": "suspicious",
    "Not analyzed": "not_analyzed",
}
data = get_dashboard_data(
    DATABASE_PATH,
    start_date=start_date,
    end_date=end_date,
    request_statuses=[status_values[status_label]] if status_label != "All" else None,
    classifications=(
        [classification_values[classification_label]]
        if classification_label != "All"
        else None
    ),
)
summary = data["summary"]
payment_lab_data = get_payment_lab_dashboard_data(DATABASE_PATH)
payment_summary = payment_lab_data["summary"]

metric_columns = st.columns(4)
metric_columns[0].metric("Total webhook requests", summary["total_requests"])
metric_columns[1].metric("Accepted", summary["accepted_requests"])
metric_columns[2].metric("Rejected", summary["rejected_requests"])
metric_columns[3].metric("Duplicate / replay attempts", summary["duplicate_attempts"])

st.subheader("Payment verification overview")
payment_metric_columns = st.columns(4)
payment_metric_columns[0].metric("Verified payments", payment_summary["verified_payments"])
payment_metric_columns[1].metric(
    "Razorpay · verified", payment_summary["razorpay_verified_payments"]
)
payment_metric_columns[2].metric(
    "Simulated · verified", payment_summary["simulated_verified_payments"]
)
payment_metric_columns[3].metric(
    "Unverified payment claims", payment_summary["unverified_payment_claims"]
)

chart_columns = st.columns(2)
with chart_columns[0]:
    st.subheader("Request outcomes")
    outcomes = pd.Series(
        {
            "Accepted": summary["accepted_requests"],
            "Rejected": summary["rejected_requests"],
            "Duplicate / replay": summary["duplicate_attempts"],
        },
        name="Requests",
    )
    st.bar_chart(outcomes)
with chart_columns[1]:
    st.subheader("NLP classifications")
    nlp_counts = pd.Series(
        {
            "Normal": summary["normal_predictions"],
            "Suspicious": summary["suspicious_predictions"],
        },
        name="Predictions",
    )
    st.bar_chart(nlp_counts)

st.subheader("Recent events")
if data["events"]:
    events = pd.DataFrame(data["events"])
    events["nlp_prediction"] = events["nlp_prediction"].fillna("Not analyzed")
    events = events.rename(
        columns={
            "received_at": "Received at (UTC)",
            "event_id": "Event ID",
            "security_decision": "Security decision",
            "nlp_prediction": "NLP prediction",
            "normal_probability": "Normal probability",
            "suspicious_probability": "Suspicious probability",
        }
    )
    st.dataframe(
        events[
            [
                "Received at (UTC)",
                "Event ID",
                "Security decision",
                "NLP prediction",
                "Normal probability",
                "Suspicious probability",
            ]
        ],
        use_container_width=True,
        hide_index=True,
    )
else:
    st.info("No webhook events match these filters.")

st.subheader("Recent payment-lab activity")
if payment_lab_data["recent_events"]:
    payment_events = pd.DataFrame(payment_lab_data["recent_events"])
    payment_events = payment_events.rename(
        columns={
            "received_at": "Received at (UTC)",
            "notification_type": "Notification type",
            "customer_id": "Customer / simulation ID",
            "reference": "Reference",
            "claimed_amount_paise": "Claimed amount (paise)",
            "signature_valid": "Signature valid",
            "timestamp_valid": "Timestamp valid",
            "security_decision": "Security decision",
            "replay_detected": "Replay detected",
            "nlp_prediction": "Advisory NLP",
        }
    )
    visible_payment_columns = [
        "Received at (UTC)",
        "Notification type",
        "Customer / simulation ID",
        "Reference",
        "Claimed amount (paise)",
        "Signature valid",
        "Timestamp valid",
        "Security decision",
        "Replay detected",
        "Advisory NLP",
    ]
    st.dataframe(
        payment_events[visible_payment_columns],
        use_container_width=True,
        hide_index=True,
    )
else:
    st.info("No customer/shopkeeper payment-lab records have been created yet.")

st.caption(
    "The dashboard stores and displays no request bodies, payment details, secrets, or HTTP headers."
)