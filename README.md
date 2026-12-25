# DineLedger

A Flask + SQLite financial workspace for independent restaurants.

## Included
- Restaurant registration, password hashing, Flask-Login sessions and restaurant-scoped records.
- Sales, expenses, suppliers, purchase invoices and partial supplier payments.
- Inventory quantities, stock-in, usage and wastage transactions.
- Dashboard totals, overdue invoice status, low-stock indicators and in-app notifications.
- Cash movement summary, date-filtered reports and CSV export.
- Rule-based financial assistant that queries the signed-in restaurant's database.
- Responsive forest-green/cream UI, light/dark theme and demo dataset.

## Windows setup
1. Install Python 3.10 or newer.
2. Open Command Prompt in this folder.
3. Create and activate a virtual environment:
   ```bat
   py -m venv .venv
   .venv\Scripts\activate
   ```
4. Install packages:
   ```bat
   pip install -r requirements.txt
   ```
5. Initialize the database (the app also creates tables on first run):
   ```bat
   flask --app app init-db
   ```
6. Optional: load the Spice Corner demo:
   ```bat
   flask --app app seed-demo
   ```
7. Start:
   ```bat
   py app.py
   ```
8. Open http://127.0.0.1:5000

Demo login: **demo@dineledger.in** / **DineLedger@123**

## Notes and production hardening
- Set a long random `SECRET_KEY` environment variable before deployment.
- Use HTTPS, CSRF protection, rate limiting, backups and a production WSGI server before public use.
- Uploads are stored locally in `uploads/`; restrict access and configure durable private storage in production.
- Invoice upload is OCR-ready storage only; OCR extraction is not enabled.
- The assistant is rule-based, not a generative AI integration.
- CSV export is implemented. PDF export, supplier statement downloads, editing UI for every field, and browser push notifications are not included in this starter release.
- All financial figures are based on entered records. Cash-flow is an estimate of recorded money movement, not a bank reconciliation.
