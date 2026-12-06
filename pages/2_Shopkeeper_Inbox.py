import os

import pandas as pd
import requests
import streamlit as st

from streamlit_navigation import render_navigation


BACKEND_URL = os.environ.get("PAYMENT_LAB_BACKEND_URL", "http://127.0.0.1:5000").rstrip("/")
TIMEOUT_SECONDS = 8

st.set_page_config(page_title="Shopkeeper Inbox", layout="wide")
render_navigation("Shopkeeper Inbox")
st.title("Shopkeeper Inbox")
st.caption(
    "Investigate the stored payment record separately from notification authenticity, replay detection, and advisory NLP."
)


def get_inbox():
    try:
        response = requests.get(
            f"{BACKEND_URL}/api/payment-lab/inbox", timeout=TIMEOUT_SECONDS
        )
    except requests.RequestException:
        st.error("Could not reach the Flask backend. Start it and refresh the inbox.")
        return []
    try:
        result = response.json()
    except requests.exceptions.JSONDecodeError:
        st.error("The Flask backend returned an unreadable inbox response.")
        return []
    if not response.ok:
        st.error(result.get("error", "The inbox is unavailable."))
        return []
    return result.get("notifications", [])


def investigate(notification_id):
    try:
        response = requests.post(
            f"{BACKEND_URL}/api/payment-lab/inbox/{notification_id}/investigate",
            timeout=TIMEOUT_SECONDS,
        )
    except requests.RequestException:
        st.error("Could not reach the Flask backend to investigate this notification.")
        return None
    try:
        result = response.json()
    except requests.exceptions.JSONDecodeError:
        st.error("The Flask backend returned an unreadable investigation response.")
        return None
    if not response.ok:
        st.error(result.get("error", "Investigation failed."))
        return None
    return result


def amount_inr(amount_paise, currency):
    if not isinstance(amount_paise, int):
        return "Unavailable"
    return f"{currency} {amount_paise / 100:.2f}"


if st.button("Refresh inbox"):
    st.rerun()

notifications = get_inbox()
if not notifications:
    st.info("No payment notifications have been delivered yet.")
else:
    display_rows = []
    for item in notifications:
        display_rows.append(
            {
                "Received at (UTC)": item["received_at"],
                "Notification type": item["notification_type"].replace("_", " ").title(),
                "Customer / simulation ID": item["customer_id"],
                "Claimed amount": amount_inr(
                    item["claimed_amount_paise"], item["currency"]
                ),
                "Reference": item["reference"],
                "Security decision": item["security_decision"],
                "Replay detected": item["replay_detected"],
            }
        )
    st.dataframe(pd.DataFrame(display_rows), use_container_width=True, hide_index=True)

    notification_ids = [item["notification_id"] for item in notifications]
    selected_id = st.selectbox(
        "Select a notification to investigate",
        notification_ids,
        format_func=lambda notification_id: next(
            f"{item['notification_type'].replace('_', ' ').title()} · "
            f"{item['reference']} · {item['received_at']}"
            for item in notifications
            if item["notification_id"] == notification_id
        ),
    )
    selected = next(item for item in notifications if item["notification_id"] == selected_id)

    st.subheader("Notification details")
    detail_columns = st.columns(2)
    with detail_columns[0]:
        st.write(f"**Notification type:** {selected['notification_type']}")
        st.write(f"**Customer / simulation ID:** {selected['customer_id']}")
        st.write(f"**Reference:** {selected['reference']}")
        st.write(f"**Claimed amount:** {amount_inr(selected['claimed_amount_paise'], selected['currency'])}")
        st.write(f"**Claimed message:** {selected['message']}")
    with detail_columns[1]:
        st.write(f"**Notification signature:** {'VALID' if selected['signature_valid'] else 'INVALID'}")
        st.write(f"**Timestamp window:** {'VALID' if selected['timestamp_valid'] else 'INVALID'}")
        st.write(f"**Replay detection:** {'REPLAY DETECTED' if selected['replay_detected'] else 'No replay recorded'}")
        st.write(f"**NLP threat classification:** {selected['nlp_prediction'] or 'Not analyzed'} (advisory only)")
        st.write(f"**Security decision:** {selected['security_decision']}")

    if st.button("Investigate / Verify payment", type="primary"):
        result = investigate(selected_id)
        if result:
            st.session_state[f"investigation_{selected_id}"] = result
    investigation = st.session_state.get(f"investigation_{selected_id}")
    if investigation:
        st.subheader("Investigation result")
        if selected["notification_type"] == "fake_claim":
            st.error(f"**{investigation['payment_outcome']}**")
        elif investigation["payment_outcome"] == "SIMULATED - VERIFIED":
            st.success("**SIMULATED - VERIFIED**")
            st.caption("Verified against a server-stored simulated payment record; this is not a real money transfer.")
        else:
            st.warning(f"**{investigation['payment_outcome']}**")
        st.write(f"**Payment verification:** {investigation['payment_outcome']}")
        st.write(f"**Reason:** {investigation['payment_reason']}")
        st.write(f"**Notification authenticity:** {'VALID' if investigation['signature_valid'] else 'INVALID'}")
        st.write(f"**Replay detection:** {'REPLAY DETECTED' if investigation['replay_detected'] else 'No replay recorded'}")
        st.write(f"**NLP classification:** {investigation['nlp_prediction'] or 'Not analyzed'} (advisory only)")
        st.caption(investigation["investigation_details"])
