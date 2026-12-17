"""Dunder Mifflin Shipment Tracker: standard library only."""
import json, queue, random, sqlite3, threading, time, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).parent
DB = ROOT / "shipments.db"
FLOW = ["Ordered", "Packed", "In transit", "Out for delivery", "Delivered"]
listeners, lock = set(), threading.Lock()


def query(sql, args=()):
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    try:
        with con:
            return [dict(r) for r in con.execute(sql, args)]
    finally:
        con.close()


def init_db():
    query("CREATE TABLE IF NOT EXISTS shipments(id TEXT PRIMARY KEY, customer TEXT,"
          " destination TEXT, reams INTEGER, status TEXT, delayed INTEGER DEFAULT 0)")
    query("CREATE TABLE IF NOT EXISTS events(n INTEGER PRIMARY KEY AUTOINCREMENT,"
          " shipment_id TEXT, note TEXT, at REAL)")


def log(sid, note):
    query("INSERT INTO events(shipment_id,note,at) VALUES(?,?,?)", (sid, note, time.time()))


def snapshot():
    rows = query("SELECT * FROM shipments ORDER BY rowid DESC")
    for r in rows:
        r["history"] = query("SELECT note,at FROM events WHERE shipment_id=? ORDER BY n", (r["id"],))
    return {"flow": FLOW, "shipments": rows}


def broadcast():
    for q in list(listeners):
        q.put(snapshot())


def create(customer, destination, reams):
    customer, destination = str(customer).strip()[:60], str(destination).strip()[:60]
    reams = int(reams)
    if not customer or not destination or not 0 < reams <= 10000:
        raise ValueError("Enter a customer, a destination and 1 to 10000 reams.")
    sid = "DM-" + uuid.uuid4().hex[:6].upper()
    with lock:
        query("INSERT INTO shipments(id,customer,destination,reams,status) VALUES(?,?,?,?,?)",
              (sid, customer, destination, reams, FLOW[0]))
        log(sid, FLOW[0])
    broadcast()
    return sid


def update(sid, action):
    with lock:
        found = query("SELECT * FROM shipments WHERE id=?", (sid,))
        if not found:
            raise ValueError("Shipment not found.")
        s = found[0]
        if s["status"] == FLOW[-1]:
            raise ValueError("Shipment is already delivered.")
        if action == "advance":
            status = FLOW[FLOW.index(s["status"]) + 1]
            query("UPDATE shipments SET status=?, delayed=0 WHERE id=?", (status, sid))
            log(sid, status)
        elif action == "delay":
            query("UPDATE shipments SET delayed=1 WHERE id=?", (sid,))
            log(sid, "Delayed")
        else:
            raise ValueError("Unknown action.")
    broadcast()


def simulate(every=4):
    """Move a random open shipment along, standing in for real truck updates."""
    while True:
        time.sleep(every)
        open_ids = [r["id"] for r in query("SELECT id FROM shipments WHERE status!=?", (FLOW[-1],))]
        if open_ids:
            try:
                update(random.choice(open_ids), "delay" if random.random() < 0.15 else "advance")
            except ValueError:
                pass


class Handler(BaseHTTPRequestHandler):
    def send(self, code, body, kind="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/":
            self.send(200, (ROOT / "static/index.html").read_bytes(), "text/html; charset=utf-8")
        elif self.path in ("/style.css", "/app.js"):
            kind = "text/css" if self.path.endswith(".css") else "text/javascript"
            self.send(200, (ROOT / "static" / self.path[1:]).read_bytes(), kind + "; charset=utf-8")
        elif self.path == "/api/shipments":
            self.send(200, snapshot())
        elif self.path == "/api/stream":
            self.stream()
        else:
            self.send(404, {"error": "Not found"})

    def stream(self):
        """Server-sent events: push every change to open dashboards."""
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        q = queue.Queue()
        listeners.add(q)
        q.put(snapshot())
        try:
            while True:
                try:
                    msg = f"data: {json.dumps(q.get(timeout=15))}\n\n"
                except queue.Empty:
                    msg = ": ping\n\n"
                self.wfile.write(msg.encode())
                self.wfile.flush()
        except OSError:
            pass
        finally:
            listeners.discard(q)

    def do_POST(self):
        # Requiring JSON blocks form posts from other websites.
        if self.headers.get("Content-Type") != "application/json":
            return self.send(415, {"error": "Send JSON."})
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            if self.path == "/api/shipments":
                self.send(201, {"id": create(body["customer"], body["destination"], body["reams"])})
            elif self.path == "/api/update":
                update(body["id"], body["action"])
                self.send(200, {"ok": True})
            else:
                self.send(404, {"error": "Not found"})
        except (ValueError, KeyError, TypeError) as e:
            self.send(400, {"error": str(e)})


if __name__ == "__main__":
    import sys
    init_db()
    if not query("SELECT 1 FROM shipments LIMIT 1"):
        for row in [("Lackawanna County", "Scranton", 120), ("Blue Cross", "Wilkes-Barre", 40),
                    ("Prince Family Paper", "Carbondale", 75)]:
            create(*row)
    if "--simulate" in sys.argv:
        threading.Thread(target=simulate, daemon=True).start()
    print("Open http://127.0.0.1:8000")
    ThreadingHTTPServer(("127.0.0.1", 8000), Handler).serve_forever()
