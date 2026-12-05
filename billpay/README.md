# billpay

Monthly bill collector for a NAS. It **never pays anything**; it gets you to "review and pay" faster.

For each payee it: logs in and downloads the latest bill (or picks up a PDF you drop in an inbox) → files it on your
share as `<BILLS_DIR>/<YYYY>/<YYYY-MM>/<payee>_<YYYY-MM>.pdf` → has Claude read the amount due and due date →
writes a row to a Google Sheet. Anything odd is marked **REVIEW** (low confidence, past-due date, amount >40% different
from last bill, past-due balance noted on the bill). A site that fails is marked **NEEDS ATTENTION** and doesn't stop the others.

## Google Sheet
Use a **new tab** (default `Bills`); the app creates the headers:

`Payee | Amount Due | Date Due | Month | Minimum Due | Status | Confidence | Notes | File | Paid`

One row per payee per month; re-running updates the row. The `Paid` column (and any extra columns you add) is never touched,
so tick it as you pay in the credit union. Filter on `Month` and sort by `Date Due` to build your pay list.
Card rows: **Amount Due** = statement balance, **Minimum Due** = minimum.

## Setup
1. Google Cloud: create a project → enable the Sheets API → create a **service account** → download its JSON key to
   `./secrets/google.json`. Share your Sheet with the service account's email (Editor).
2. `cp .env.example .env` and fill in `ANTHROPIC_API_KEY`, `SHEET_ID`, and (no-MFA sites only) `<KEY>_USER/_PASS`.
3. Edit `billers.yaml` (selectors; see below) and set the `months:` for the two township billers.
4. TrueNAS: Apps → Install via YAML with `docker-compose.yml` (same way as the carb tracker). Point `/bills` at your bills
   dataset and `/state` and `/secrets` at app datasets. Then `python -m billpay check` (via the app's shell) to verify.

The container runs `serve`: on `RUN_DAY` each month it collects everything and (if `NTFY_URL` is set) pushes a summary.
Manual run: `python -m billpay run [--only dte amex] [--force]`.

## Billers and MFA
- **Inbox billers** (township water/tax, or any site you'd rather not automate): drop the PDF in `<BILLS_DIR>/inbox/` named
  `<key>-whatever.pdf` (e.g. `township_water-dec.pdf`), then `python -m billpay inbox` or wait for the monthly run.
  This also works as a fallback for any portal biller, so the Sheet side is usable on day one.
- **Portal billers**: `billers.yaml` describes how to reach the bill with selectors. Get them with `playwright codegen <url>`
  (click through logging in, opening the bill, and downloading), and paste the recorded selectors in.
- **MFA sites (Citi, Chase, Amex)**: the script never types MFA codes. On a PC with Python + Playwright run
  `python -m billpay login amex`, finish login and MFA in the window it opens (tick "remember this device"), press Enter, then copy
  `state/amex.json` to the server's `/state`. The saved session is reused until the site expires it (typically weeks); then the
  Sheet shows NEEDS ATTENTION for that card and you repeat the login. Treat `/state` like a password file.
- Banks may block headless browsers or change their pages; that's why each biller is isolated and failures are loud.

## Develop
```sh
pip install -r requirements-dev.txt && python -m pytest
```
