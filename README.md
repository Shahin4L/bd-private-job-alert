# Private Sector Smart Job Alert BD — V2.0
Independent of the government job alert repository. No paid AI API or scraping service.

## Setup
1. Settings → Secrets and variables → Actions: add repository secrets TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID using the original credentials. GitHub does not expose existing secret values; do not put them in source, logs or chat.
2. Actions → Private Sector Smart Job Alert → Run workflow. Choose dry-run to test sources, delivery-test to verify Telegram, live to send jobs. Push and PR run unit tests only. Explicit delivery-test sends one labelled diagnostic message.
3. Scheduled runs at 08:00, 14:00, 20:00 daily Bangladesh time. GitHub can delay or disable scheduled runs after inactivity. Standard public hosted runners are free; avoid paid runners.

## Filtering
Bangladesh only, Dhaka priority; assistant/deputy/senior manager, manager, AGM/DGM/GM, heads and equivalent management positions in logistics, supply chain, operations, courier, production, procurement, electrical/EEE, warehouse, distribution, project/facility/admin and related fields. Explicit monthly BDT maximum ≤40,000 excluded. Salary missing/negotiable included. Crossing/ambiguous ranges flagged. Relevance score is heuristic, not hiring probability. Known expired deadlines excluded. Only explicitly dated postings published today in Asia/Dhaka are eligible. Undated, older, future and expired jobs are withheld. Email receipt dates and job update dates are not publication dates.
Canonical URL and company/title/location hashes deduplicate permanently in data/sent_jobs.json. The first live run restores the previous delivery cache (including the known 15 delivered jobs) and refuses to send if history is unavailable. Up to 30 new jobs per run in numbered report pages; no empty reports, old deadline reminders or weekly repeats. Total source failure exits nonzero without a Telegram message. Distinct reposts with identical company/title/location may be suppressed. Network uncertainty or history push failure can still cause duplicates; exactly-once delivery is not guaranteed. No automatic applications.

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

## Production QA hardening — Private V2.1
Current scheduled start (Bangladesh time): 08:13, 14:13, 20:13. This supersedes the original top-of-hour times; staggered minutes reduce peak-hour queue contention but GitHub does not guarantee exact timing. Live delivery fails closed if the permanent history is absent. Ambiguous Telegram responses are quarantined in history instead of automatically replayed (possible missed delivery; inspect Actions errors). Do not delete or restore an older history file. Strict freshness rules and no empty report behavior are retained. No paid dependencies added.
