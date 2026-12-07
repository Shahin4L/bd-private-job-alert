# Private Sector Smart Job Alert BD — V1.0
Independent of the government job alert repository. No paid AI API or scraping service.

## Setup
1. Settings → Secrets and variables → Actions: add repository secrets TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID using the original credentials. GitHub does not expose existing secret values; do not put them in source, logs or chat.
2. Actions → Private Sector Smart Job Alert → Run workflow. Choose dry-run to test sources, delivery-test to verify Telegram, live to send jobs. Push runs unit tests and live source dry-run plus one labelled Telegram delivery test only if both secrets exist.
3. Scheduled runs at 08:00, 14:00, 20:00 daily and Friday 21:00 Bangladesh time. GitHub can delay or disable scheduled runs after inactivity. Standard public hosted runners are free; avoid paid runners.

## Filtering
Bangladesh only, Dhaka priority; assistant/deputy/senior manager, manager, AGM/DGM/GM, heads and equivalent management positions in logistics, supply chain, operations, courier, production, procurement, electrical/EEE, warehouse, distribution, project/facility/admin and related fields. Explicit monthly BDT maximum ≤40,000 excluded. Salary missing/negotiable included. Crossing/ambiguous ranges flagged. Relevance score is heuristic, not hiring probability. Known expired deadlines excluded. First seen is not necessarily published today.
Canonical URL and company/title/location hashes deduplicate; 90-day cache may be evicted. Up to 30 job messages per run, weekly digest of currently listed matches, urgent reminders for known dates within two days. Source failures reported, total failure exits nonzero. No automatic applications.

## Sources
Nine configured company boards via public Lever, Ashby, Greenhouse and SmartRecruiters APIs. Coverage and availability vary. Sources may return worldwide listings, filtered locally. Some board identifiers may be unavailable. Add approved boards in config.json.
https://github.com/lever/postings-api
https://developers.smartrecruiters.com/docs/posting-api
https://developers.ashbyhq.com/docs/public-job-posting-api
https://docs.greenhouse.io/job-board

## Optional Bdjobs / LinkedIn / Indeed job alert email
Subscribe to official job alerts in a dedicated Gmail account. Create label JobAlerts and filter genuine alerts into it. Use 2-step verification and an app password if eligible; app passwords grant mailbox-wide access, so use a dedicated job-only account. Add secrets JOB_ALERT_EMAIL and JOB_ALERT_APP_PASSWORD. Optional Actions variable JOB_ALERT_MAIL_LABEL defaults to JobAlerts. Parser reads label read-only, recognized direct listing links only; no tracking redirects, no scraping behind login. Some formats and jobs without location are skipped. Email results require manual verification. No account subscription or email credentials configured by this code.
https://support.google.com/mail/answer/185833

## Private application tracking
Copy application_tracker_template.csv to application_tracker_private.csv or import into a private Google Sheet. Do not commit filled history. No automatic Sheets sync.

## Local tests
python -m pip install -r requirements.txt
python -m unittest -v
python job_alert.py --dry-run

GitHub Secrets are required for real Telegram delivery; tests mock credentials. Free-service coverage and quotas may change.
