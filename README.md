# Parts Shop Manager

A stock, sales and business-health system for a Korean auto spare parts shop, built from scratch and running in a real shop in South Africa.

Designed and built by **Elvin Varghese** (BSc Quantitative Risk Management, North-West University) · elvinvarghese15@gmail.com

---

## The problem

The shop had no point-of-sale system. Stock and cash were tracked on paper, the owner lives far away from the shop, and a full stock-take would have closed the shop for days. The owner needed to see that stock and money were accounted for, without being on site.

## What the app does

| Area | What it handles |
|---|---|
| **Part Sale (till)** | Search parts by number, name, car or engine code; VAT-inclusive pricing; sell unlisted parts; quotes and printable slips |
| **Stock without a stock-take** | When a part sells, staff confirm how many are left on the shelf, so stock gets counted bit by bit during normal trading |
| **Suppliers and orders** | Orders per supplier with expected arrival dates; quick stock intake when deliveries arrive; supplier VAT numbers |
| **Returns** | Separate returns page, refunds that need approval, return slips, goods sent back to suppliers |
| **Owner dashboard** | Sales, profit, stock value, expenses, discounts, monthly goals |
| **Insights** | Which parts sell in which months (seasonality) and reorder suggestions |
| **Reports** | Password-protected owner report (PDF) and accountant pack (Excel) that staff can send on but can't open themselves |
| **Home screen** | Notifications (deliveries due, low stock) and a shared to-do list |

## Built for real use

- **Roles and permissions:** assistant, manager and owner, each seeing only what they need. Managers never see profit or reports.
- **Fast, safe sign-in:** a profile screen with a 4-digit PIN for staff, a full password for the owner, and automatic lock after inactivity. Wrong tries get locked out and logged.
- **Catches typing slips:** the app asks "are you sure?" when a price, quantity or cost looks wrong, and refuses impossible values.
- **Audit trail:** every sensitive action is logged, and a system check shows whether the log was altered.
- **Data safety:** SQLite database with automatic daily backups (30 days kept) and a health check.
- **Security:** CSRF protection, hashed passwords and PINs, approval passwords limited per attempt, local-only access by default.
- **Licensing:** offline yearly licence keys signed with Ed25519. The app holds only the public key, so it can check a licence but can't create one. When a licence lapses, the app goes read-only.
- **Bug reports:** staff can send an error log and a screenshot to the developer from inside the app.

## Tech stack

Python · Flask · Waitress · SQLite · Jinja templates · vanilla JavaScript and CSS · ReportLab and pypdf (PDF reports) · openpyxl, XlsxWriter and msoffcrypto (encrypted Excel) · cryptography (Ed25519 licences) · packaged as a Windows program with PyInstaller

About 4,500 lines of Python and JavaScript.

## Try it

```bash
pip install -r requirements.txt
python run.py
```

Then open the address it prints. On the first screen, create an owner login and leave **Load sample data** ticked. All sample data is made up.

On Windows you can double-click `1 Install (first time only).bat` and then `2 Start Shop App.bat`.

> The app needs a licence key for full use. Without one it opens read-only. Developer tools (key signing and builds) are kept private.

## Project layout

```
app.py        pages, sign-in, permissions, sales, stock, orders, returns
core.py       database schema, settings, backups, logging
reports.py    owner PDF report, accountant Excel pack, insights
licence.py    licence check (public-key verification)
seed.py       made-up sample data for trying the app
run.py        starts the server and opens the app
templates/    page templates
static/       styles, scripts, icons, fonts
```

---

© 2026 Elvin Varghese. Shared as a portfolio piece. Please contact me before using it.
