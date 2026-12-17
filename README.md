<<<<<<< HEAD
# RV_hackathon_0
=======
# Dunder Mifflin Shipment Tracker
Branch Wars: Code Edition, Checkpoint 1, Path 4.

Real-time tracking of paper shipments. Python 3.8+, no packages to install.

## Run
    python app.py              # manual updates
    python app.py --simulate   # shipments move on their own
Open http://127.0.0.1:8000. Test with `python -m unittest`.

## How it works
Browser <-> Python HTTP server (REST + server-sent events) <-> SQLite

Stages: Ordered, Packed, In transit, Out for delivery, Delivered. Any open shipment can be marked delayed.

## Room to grow
Logins and roles, map and GPS feed, delay prediction, alerts, cloud deployment.
>>>>>>> ba479ff (Checkpoint 1)
