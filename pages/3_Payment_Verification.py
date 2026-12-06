import streamlit as st

from streamlit_navigation import backend_base_url, render_navigation


st.set_page_config(page_title="Payment Verification", layout="wide")
render_navigation("Payment Verification")

backend_url = backend_base_url()
st.title("Payment Verification")
st.caption("Verification runs in Flask; Streamlit links to the configured backend rather than assuming a shared server.")
st.info(f"Flask payment backend: {backend_url}")

st.subheader("Choose a verification console")
razorpay_column, simulation_column = st.columns(2)
with razorpay_column:
    st.markdown("#### Razorpay Test Mode")
    st.write(
        "The Flask console independently retrieves payment details from Razorpay "
        "and compares them with an order created by this application."
    )
    st.link_button(
        "Open Razorpay Verification Console",
        f"{backend_url}/payments/verify",
        use_container_width=True,
    )
with simulation_column:
    st.markdown("#### Local Simulation")
    st.write(
        "The Flask console checks server-generated simulated records in SQLite. "
        "A simulated result is educational only and does not represent money received."
    )
    st.link_button(
        "Open Simulation Verification Console",
        f"{backend_url}/payments/verify#simulation-title",
        use_container_width=True,
    )

st.caption(
    "Payment authenticity comes from backend verification. A screenshot, entered ID, "
    "frontend status, or NLP classification is not proof of payment."
)
