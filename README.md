# Webhook Security and Replay Attack Prevention Using NLP-Based Threat Analysis

## Milestones 1-4

The Flask receiver verifies HMAC-SHA256 signatures, validates timestamp freshness, prevents duplicate event processing, and optionally classifies message text. A separate Streamlit dashboard reads request history and NLP results from the same SQLite database.

### Project files

- `app.py` provides the Flask health and webhook endpoints and preserves the security decision flow.
- `database.py` initializes SQLite, records processed event IDs, and logs privacy-limited request outcomes.
- `razorpay_service.py` creates Test Mode orders and verifies Checkout signatures and provider-fetched payment details.
- `templates/payment_checkout.html` provides the INR amount form and Razorpay Checkout page.
- `templates/payment_verify.html` provides the independent Payment ID and Order ID verification console.
- Local Simulation uses separate SQLite tables and API routes to create clearly labeled demo records without Razorpay credentials or network calls.
- `dashboard.py` runs the separate Streamlit monitoring dashboard.
- `dashboard_data.py` reads and aggregates dashboard-safe fields from SQLite.
- `streamlit_navigation.py` provides navigation within Streamlit and links to the separate Flask payment tools.
- `pages/` contains the customer simulation, shopkeeper inbox, payment verification hub, and webhook analytics views.
- `scripts/demo_webhook.py` sends four synthetic signed-request scenarios to the local Flask receiver.
- `nlp/data/webhook_messages.csv` contains the synthetic labeled training dataset.
- `nlp/train_model.py` trains and evaluates the TF-IDF/logistic-regression classifier.
- `nlp/predict.py` loads the model and predicts a class and probabilities.
- `nlp/models/` contains the trained model and vectorizer artifacts.
- `tests/test_app.py`, `tests/test_nlp.py`, `tests/test_dashboard_data.py`, and `tests/test_razorpay.py` cover the receiver, classifier, dashboard data, and mocked payment verification logic.
- `requirements.txt` lists Flask, Streamlit, pandas, the Razorpay SDK, and supporting Python libraries.
- `.env.example` shows placeholder webhook and Razorpay Test Mode settings; replace them only in a local `.env` file.

### Run locally

Install dependencies and configure the local secret from the project directory:

```powershell
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Edit `.env` and replace the placeholders with a private `WEBHOOK_SECRET` and Razorpay **Test Mode** credentials. The Razorpay Key ID must begin with `rzp_test_`; never put the Key Secret in frontend code. Train the model if its artifacts are missing:

```powershell
python -m nlp.train_model
```

Run the applications in separate terminals, both from the project directory. Streamlit links to Flask using `PAYMENT_LAB_BACKEND_URL`; Flask payment templates link back to Streamlit using `PAYMENT_LAB_STREAMLIT_URL`. Both settings have localhost defaults and can be overridden when the apps use different hosts or ports.

Terminal 1, Flask receiver:

```powershell
python app.py
```

With Flask running, open `http://127.0.0.1:5000/payments` to choose Local Simulation or Razorpay Test Mode. Local Simulation is selected by default and needs no Razorpay credentials. Use `http://127.0.0.1:5000/payments/verify` for separate Razorpay and Local Simulation verification consoles.

Terminal 2, Streamlit dashboard:

```powershell
streamlit run dashboard.py
```

Streamlit opens the existing **Overview Dashboard** as the landing page. Use its sidebar to reach **Customer / Fraud Simulation**, **Shopkeeper Inbox**, **Payment Verification**, and **Webhook Security Analytics**. Flask Checkout and Razorpay Verification remain separate pages served by Flask and are linked from the Streamlit sidebar.

Run the automated tests with:

```powershell
python -m pytest
```

### Live webhook demonstration

With Flask running in Terminal 1, run the demo from the project directory in another terminal:

```powershell
python scripts/demo_webhook.py
```

The script loads `WEBHOOK_SECRET` from the process environment or project `.env`, then sends four requests only to `http://127.0.0.1:5000/webhook`: a valid payment notification, that exact signed request again (expected HTTP 409), a modified body with the original signature (expected HTTP 401), and a validly signed notification with suspicious text (accepted cryptographically with the NLP result included). It uses generated event IDs and current Unix timestamps. The examples are synthetic; the script does not make payments or contact external payment services. It never prints the secret.

If `WEBHOOK_DATABASE` is configured, set the same value for both applications. Otherwise both use `instance/processed_events.sqlite3`. Flask initializes the database; Streamlit reads it and does not create a separate events database.

### Webhook security and NLP

`GET /health` returns a JSON health status. `POST /webhook` expects a JSON object containing a non-empty `event_id`, plus `X-Webhook-Timestamp` and `X-Webhook-Signature` headers.

The signature is the hexadecimal HMAC-SHA256 digest of `timestamp + "." + raw_request_body`, keyed with `WEBHOOK_SECRET`. Signature comparison uses `hmac.compare_digest()`. After signature verification, the receiver accepts Unix timestamps in seconds only within 300 seconds of the server clock. SQLite's `UNIQUE` constraint prevents processing an event ID twice; duplicates receive HTTP 409.

When a payload includes non-empty string field `message`, the receiver adds an NLP prediction to the response. The model uses TF-IDF and logistic regression, trained on synthetic messages with a stratified fixed-seed split. The NLP classification is advisory only: `suspicious` does not prove malicious intent and does not change HMAC, timestamp, or replay acceptance decisions.

### NLP Model Evaluation

Measured on the existing stratified held-out test split:

- Dataset: 68 synthetic messages (34 normal, 34 suspicious)
- Training set: 51 messages
- Testing set: 17 messages
- Test accuracy: 94.12% (16/17)

| Class | Precision | Recall | F1-score |
|---|---:|---:|---:|
| Normal | 1.0000 | 0.8889 | 0.9412 |
| Suspicious | 0.8889 | 1.0000 | 0.9412 |

Confusion matrix, with actual labels as rows and predicted labels as columns in `normal`, `suspicious` order:

```text
[[8, 1],
 [0, 8]]
```

The dataset is small, synthetic, and manually written. These results describe only this held-out split and do not establish real-world detection accuracy.

### Security monitoring dashboard

The dashboard displays actual request history recorded in SQLite: total requests, accepted, rejected, duplicate/replay attempts, normal/suspicious NLP predictions, and available class probabilities. It provides outcome and classification charts, date/status/NLP filters, and a recent-events table containing only receive time, event ID, security decision, NLP label, and probabilities. Request bodies, payment details, secrets, and HTTP headers are not stored in dashboard history or displayed. Empty databases and events without NLP analysis are handled without sample data or invented metrics.

Dashboard history begins when this milestone's Flask receiver is used. Earlier rows cannot be reconstructed from `processed_events`, which retains successful event IDs but not rejected requests or NLP results. The dashboard keeps security decisions and NLP classifications as separate signals. This project is not a claim of complete security; use HTTPS and protect and rotate the secret appropriately.

### Local Payment Simulation

Local Simulation generates unique `sim_order_`, `sim_pay_`, and `sim_event_` identifiers on the Flask backend and stores the order and payment records in dedicated `simulation_*` SQLite tables. Select captured, pending, failed, or a captured amount-mismatch scenario on the payment page. The verification console accepts only IDs and checks the stored records; typing IDs, editing a browser status, or submitting a screenshot cannot create or change a payment record. Reuse the generated simulation notification to demonstrate replay detection. Simulation outcomes are always prefixed `SIMULATED -`; even `SIMULATED - VERIFIED` confirms only a local demo record and never means actual funds were received. Razorpay Test Mode remains a separate optional provider path, and the existing signed `/webhook` endpoint is not used or bypassed by simulation.
