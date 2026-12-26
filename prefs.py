# prefs.py - turns "colour with Asha after 3pm tomorrow" into form values.
# It only suggests. The guest still has to look at the form and press join.
import re
from datetime import datetime, timedelta

import store


def read_free_text(db, text, now=None):
    now = now or store.utcnow()
    t = (text or "").lower()
    found, notes = {}, []

    for s in db.execute("select * from stylists"):
        first = s["name"].split()[0].lower()
        m = re.search(r"\b" + re.escape(first) + r"\b", t)
        if not m:
            continue
        if re.search(r"(not|except|avoid|without)\s+(with\s+)?$", t[:m.start()]):
            notes.append(f"It sounds like you'd rather avoid {s['name']}. We can only match on who you do want, so choose a stylist or leave it on Any.")
        else:
            found["stylist_id"] = s["id"]
    if "stylist_id" not in found and re.search(r"any ?(stylist|one|body)|no preference|don'?t mind", t):
        found["stylist_id"] = None

    hits = [s for s in db.execute("select * from services")
            if s["name"].lower() in t or any(len(w) > 3 and w in t for w in s["name"].lower().split())]
    if len(hits) == 1:
        found["service_id"] = hits[0]["id"]
    elif hits:
        notes.append("More than one service matched, so please choose.")

    day = now.astimezone(store.salon_tz(db)).date()
    if "tomorrow" in t:
        day += timedelta(days=1)
    iso = re.search(r"\b(20\d\d-\d\d-\d\d)\b", t)
    if iso:
        try:
            day = datetime.fromisoformat(iso.group(1)).date()
        except ValueError:
            pass

    m = re.search(r"(?:after|from|earliest|not before)\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", t)
    if m:
        hour, minute, half = int(m.group(1)), int(m.group(2) or 0), m.group(3)
        if half == "pm" and hour < 12:
            hour += 12
        if half == "am" and hour == 12:
            hour = 0
        if half or hour > 12 or hour == 0:
            found["earliest_local"] = f"{day.isoformat()}T{hour:02d}:{minute:02d}"
        else:
            notes.append(f"\"{m.group(0).strip()}\" could be morning or evening, so please set the time yourself.")

    return {"suggested": found, "notes": notes}
