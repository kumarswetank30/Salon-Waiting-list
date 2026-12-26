# server.py - tiny web server for the guest page, the desk page and the JSON they talk to.
#   DESK_KEY=secret SALON_NAME="Studio Noor" SALON_TZ=Asia/Kolkata python server.py
import json
import os
import re
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import prefs
import store

HERE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(HERE, "static")
DB_PATH = os.environ.get("WAITLIST_DB", os.path.join(HERE, "waitlist.db"))
DESK_KEY = os.environ.get("DESK_KEY") or secrets.token_urlsafe(6)
SALON_NAME = os.environ.get("SALON_NAME", "Your Salon")
SALON_TZ = os.environ.get("SALON_TZ", "UTC")
FILE_TYPES = {".html": "text/html", ".css": "text/css", ".js": "text/javascript"}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, code, body, kind="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.cors()
        self.end_headers()
        self.wfile.write(data)

    def cors(self):
        # lets the pages be opened from an editor's live-preview server while this one runs on :8000
        origin = self.headers.get("Origin", "")
        if re.match(r"http://(127\.0\.0\.1|localhost)(:\d+)?$", origin):
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Desk-Key")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")

    def do_OPTIONS(self):
        self.send_response(204)
        self.cors()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        self.handle_request("GET")

    def do_POST(self):
        self.handle_request("POST")

    def handle_request(self, method):
        db = store.open_db(DB_PATH, SALON_TZ)
        try:
            self.dispatch(db, method)
        except store.Problem as e:
            self.reply(400, {"error": str(e)})
        except (KeyError, TypeError, ValueError):
            self.reply(400, {"error": "Something in that request was missing or wrong."})
        finally:
            db.close()

    def dispatch(self, db, method):
        path = self.path.split("?")[0].rstrip("/") or "/"

        if method == "GET":
            name = {"/": "guest.html", "/desk": "desk.html"}.get(path, path.lstrip("/"))
            ext = os.path.splitext(name)[1]
            if os.path.basename(name) == name and ext in FILE_TYPES:
                # normally in static/, but also fine if the files were put next to server.py
                for folder in (STATIC, HERE):
                    full = os.path.join(folder, name)
                    if os.path.isfile(full):
                        with open(full, "rb") as f:
                            return self.reply(200, f.read(), FILE_TYPES[ext])
                if name in ("guest.html", "desk.html"):
                    note = (f"{name} was not found. Put guest.html, desk.html, style.css and common.js "
                            f"in a folder called 'static' next to server.py.")
                    return self.reply(404, note.encode(), "text/plain")

        body = {}
        if method == "POST":
            size = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(size) or b"{}")

        if path == "/api/catalog":
            return self.reply(200, {**store.catalog(db), "salon": SALON_NAME})
        if path == "/api/read-text":
            return self.reply(200, prefs.read_free_text(db, body.get("text")))
        if path == "/api/join":
            return self.reply(200, {"token": store.join_waitlist(db, body)})

        m = re.fullmatch(r"/api/guest/([\w-]+)(?:/(accept|decline|optout))?", path)
        if m:
            token, action = m.groups()
            if action:
                return self.reply(200, {"status": store.answer(db, token, action)})
            return self.reply(200, store.guest_page(db, token))

        if path.startswith("/api/desk"):
            sent = self.headers.get("X-Desk-Key", "").encode()
            if not secrets.compare_digest(sent, DESK_KEY.encode()):
                return self.reply(401, {"error": "Wrong desk key."})
            action = path.split("/")[-1]
            if action == "desk":
                return self.reply(200, {**store.desk_page(db), "salon": SALON_NAME})
            if action == "slot":
                return self.reply(200, {"id": store.open_slot(db, body["stylist_id"], body["start_local"], body["minutes"])})
            if action == "offer":
                return self.reply(200, store.offer(db, body["slot_id"], body["entry_id"]))
            if action == "advance":
                return self.reply(200, {"moved": store.pass_on(db, to_next=True)})
            if action == "confirm":
                store.confirm_booking(db, body["hold_id"])
            elif action == "release":
                store.release_hold(db, body["hold_id"])
            elif action == "cancel-slot":
                store.cancel_slot(db, body["slot_id"])
            else:
                return self.reply(404, {"error": "Not found."})
            return self.reply(200, {"ok": True})

        self.reply(404, {"error": "Not found."})


if __name__ == "__main__":
    db = store.open_db(DB_PATH, SALON_TZ)
    if not db.execute("select 1 from stylists").fetchone():
        # sample data so the first run isn't empty - swap in your own people and services
        store.add_stylist(db, "Asha Rao", ["cut", "colour"])
        store.add_stylist(db, "Ben Ito", ["cut"])
        store.add_service(db, "Haircut", 45, "cut")
        store.add_service(db, "Colour", 120, "colour")
    db.close()
    port = int(os.environ.get("PORT", 8000))
    try:
        server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    except OSError:
        raise SystemExit(f"Port {port} is already in use (maybe an old copy of this server is still running).\n"
                         f"Close it, or pick another port, e.g. PowerShell:  $env:PORT=\"8080\"; python server.py")
    print(f"Guests: http://127.0.0.1:{port}/")
    print(f"Desk:   http://127.0.0.1:{port}/desk   (key: {DESK_KEY})")
    server.serve_forever()