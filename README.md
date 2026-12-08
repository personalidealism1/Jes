# JES Inspect360 — local release 1.0
Jaywin Engineering Services Pvt. Ltd. | Rope suspended platform inspection

## Run locally
1. Install Python 3.10 or later.
2. Extract this ZIP. Open a terminal in this folder.
3. Run `python -m pip install -r requirements.txt`.
4. Run `python app.py`.
5. Open http://127.0.0.1:8080 in your browser. The server prints the generated demo password. The password is also stored locally in `data/demo-key.txt`.

The application creates its own SQLite database. No hosting or SMS account is needed to test. Stop the server with Ctrl+C. Keep and back up the data folder; do not share it publicly. A local QR points to the local server and is not reachable from another device unless appropriately hosted. Use fictional data in demo mode.

## Workflow
Dashboard → New inspection → site, machinery and certificate information → 28 RSP items → Save draft / Check all details → review and engineer attestation → certificate or unsatisfactory report → Print / Save PDF. The report prints the nine-row SPR-style certificate followed by the RSP checklist. Certificate previews are locked; create a linked revision rather than editing the original. Revocation updates the public verification page. Audit history and CSV summary export are included.

Validation: all 28 items and required site/certificate fields must be populated; item 19 (abnormal noise) must be No and other yes/no checks must be Yes for a satisfactory result. Numeric inputs must be positive and finite. SWL must not exceed actual capacity; dates and international mobile format are checked. These rules are workflow gates, not engineering standards or proof of safety.

## Configuration for later hosting
Environment variables (do not commit secrets):
- `JES_MODE=demo` (default). Demo records are visibly marked and never eligible for real SMS.
- `JES_MODE=production` (only after approval and security review).
- `JES_ENGINEER_NAME`: authorized engineer name, matching the inspection record.
- `JES_ENGINEER_PASSWORD`: long private password, minimum 16 characters in production.
- `JES_PUBLIC_URL`: canonical HTTPS URL for QR and SMS links.
- `JES_DATA_DIR`: persistent private directory for SQLite and backups.
- `JES_HOST`: default 127.0.0.1; bind to 0.0.0.0 behind a secured TLS reverse proxy when hosted.
- `PORT`: default 8080.
- `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_FROM`: optional SMS provider credentials and sender. When configured in production, the review screen offers an owner-consent checkbox and submits the verification link immediately after issuance. A manual SMS action is also included. Provider submission status is not delivery confirmation. India messaging registration/template and sender requirements must be arranged with provider; no live delivery was tested.

## Production acceptance gates
The application is a local functional release, not a legally certified or security-audited system. Jaywin must verify the current applicable law, recognition validity, test methods, checklist acceptance criteria, report wording, renewal dates, authorized signature and seal. The SPR sample is for a material basket; its rule reference and certificate details are not assumed to apply to an RSP. The app uses a single engineer account, in-memory sessions, a local SQLite file, and no external cryptographic signature. Before public deployment add individual role-based accounts, rate limiting, HTTPS reverse proxy, secret storage, monitoring, tested backups/restores, independent security review, tamper-evident offsite audit, and formal signing/approval process. Confirm owner consent and notification requirements. Never rely on the QR or checklist alone as proof of safe equipment.

## Tests
`python test_workflow.py` exercises actual HTTP endpoints for authentication, required fields/SWL, item 19, failed report, attestation, issue, QR SVG, private phone exclusion, record lock, demo SMS blocking, revocation and audit. `node --check static/app.js` checks client syntax. Full browser rendering/print test was not completed because the execution environment blocked local Chromium navigation. Print layout and actual SMS delivery require acceptance testing on the target device.
