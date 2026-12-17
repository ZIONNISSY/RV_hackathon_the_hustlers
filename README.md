# CityStock — Bengaluru inventory and delivery demo

A beginner-friendly Flask + SQLite demo for product stock, delivery status, map pins, and opt-in partner GPS updates. Sample orders and their simulated positions are fictional and visibly labeled **DEMO**.

## Run locally

1. Install Python 3.10 or newer.
2. In a terminal in this folder, run `python -m venv .venv`.
3. Activate it (`.venv\\Scripts\\Activate.ps1` on Windows, or `source .venv/bin/activate` on macOS/Linux).
4. Run `pip install -r requirements.txt`.
5. Run `python app.py` and open http://127.0.0.1:5000.

The database and fictional sample inventory and delivery records are created automatically the first time the app starts. Create your own account on the sign-in page. The first account becomes the owner; later accounts have user access. Passwords are stored as hashes.

## Run on Replit

1. Create a Python Replit and upload these files (or import this folder).
2. Add a Secret named `SESSION_SECRET` with a long random value.
3. Press **Run**. `.replit` starts `python app.py`; open the web preview.
4. For email alerts, add `GMAIL_ADDRESS`, `GMAIL_APP_PASSWORD`, and `OWNER_EMAIL` as Replit Secrets. Use a Gmail app password, not your regular Gmail password. Email is optional; in-app alerts still work.
5. Create a private owner account before sharing a deployed app. Do not share the account password.

## Pages and how they work

- **Login:** Werkzeug hashes passwords in SQLite. The owner can manage records; the user can view deliveries, inventory, and the partner page.
- **Inventory:** owners add/edit products and record stock in/out. Creating an order checks and deducts available stock. Low stock creates one in-app notification and one email attempt per low-stock event. Add stock above the minimum to reset the alert event. The alert log records sent, failed, or skipped email attempts.
- **Deliveries:** orders are grouped in tabs; select a card to focus the map. The map refreshes every five seconds. DEMO locations are sample coordinates, not live driver GPS. Owners can update status and create orders.
- **Delivery Partner:** choose an active order and press **Share my location**. The browser prompts for GPS permission; accepted positions are posted to Flask and appear on the refreshed map. A deployed HTTPS site is needed for phone GPS access.

## Replit Secrets

| Secret | Purpose |
| --- | --- |
| `SESSION_SECRET` | Flask session signing key; set a random private value |
| `GMAIL_ADDRESS` | Gmail SMTP account used to send alerts |
| `GMAIL_APP_PASSWORD` | Gmail app password |
| `OWNER_EMAIL` | Owner's alert destination |

Optional: `DATABASE_PATH` sets the SQLite file path; `PORT` sets the web port. SQLite is suitable for this single-instance demo. Replit deployments that replace their local filesystem should use persistent storage to retain data.
