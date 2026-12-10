# Vy Train Delay Reimbursement Automation

Python Playwright script that opens a **visible** browser window to Vy's train delay/cancellation reimbursement form (`https://www.vy.no/en/customer-service/form/refund-and-reimbursement?ticketInputType=REFERENCE_CODE&step=2`), fills in your ticket and personal details, and pauses before final submission so you can review and complete any AWS WAF verification/CAPTCHA directly in the browser.

## Fixed Form Assumptions
- **Ticket input type**: `REFERENCE_CODE`
- **Reason**: `Delayed or cancelled train` (`DELAY_OR_CANCELLATION`)
- **Arrived at destination**: `Yes` (`YES`)
- **Additional expenses**: `No` (`NO`)
- **Bank account type**: Norwegian 11-digit bank account (`NORWEGIAN`, when shown by Vy; for single Vy-operated train tickets without extra expenses, Vy hides the bank account field and refunds to the original payment card)
- **Missing departure handling**: In manual journey mode, the script initially selects a detour arrival station (`Halden stasjon`, or `Bergen stasjon`/`Trondheim S` if needed) to unlock Step 3 directly without rendering an incomplete departure list, and then restores your `--to-station`, `--date`, and `--time` in the final step before submission

## Setup

### macOS & Linux
```bash
chmod +x setup.sh vy_refund.sh vy_refund.py
./setup.sh            # on Linux, pass --with-deps if system browser libraries are missing
```

### Windows (PowerShell)
```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\playwright.exe install chromium
```

## Usage

### macOS & Linux
```bash
./vy_refund.sh \
  --reference-code ABC-123-XYZ \
  --date 2026-12-09 \
  --time 08:15 \
  --from-station "Oslo S" \
  --to-station "Drammen" \
  --name "Ola Nordmann" \
  --email "ola@example.no" \
  --account-number "1234 56 78903"
```

### Windows (PowerShell)
```powershell
.venv\Scripts\python.exe vy_refund.py `
  --reference-code ABC-123-XYZ `
  --date 2026-12-09 `
  --time 08:15 `
  --from-station "Oslo S" `
  --to-station "Drammen" `
  --name "Ola Nordmann" `
  --email "ola@example.no" `
  --account-number "1234 56 78903"
```

Optional flags:
- `--browser {chromium,chrome,msedge}` (default: `chromium`)
- `--auto-submit`: click **Submit form** automatically after filling Step 4 (still keeps the browser open for any AWS WAF puzzle)
- `--timeout 180`: timeout in seconds for page loads and manual challenge resolution
