# store.py - the database and the rules for who gets offered a slot.
# Times are kept as UTC text (see STAMP) so plain string comparison orders them correctly.
import json
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

HOLD_MINUTES = 10
STAMP = "%Y-%m-%dT%H:%M:%SZ"
RANKING = ("Guests are filtered by duration, stylist skill, requested stylist, earliest arrival and opt-in. "
           "Whoever is left is offered the slot in the order they joined.")

SCHEMA = """
create table if not exists meta (k text primary key, v text);
create table if not exists stylists (id integer primary key, name text unique, skills text);
create table if not exists services (id integer primary key, name text unique, minutes int, skill text);
create table if not exists slots (id integer primary key, stylist_id int, start text, minutes int,
                                  status text default 'open');            -- open, held, booked, cancelled
create table if not exists entries (id integer primary key autoincrement, token text unique, name text,
                                    contact text, service_id int, stylist_id int, earliest text, opt_in int,
                                    note text, status text default 'waiting',  -- waiting, held, booked, removed
                                    joined text, last_invited text);
create table if not exists holds (id integer primary key, slot_id int, entry_id int, expires text,
                                  status text);   -- held, accepted, confirmed, released, expired
"""


class Problem(Exception):
    """Something the person can fix. The message is safe to show them."""


def utcnow():
    return datetime.now(timezone.utc)


def stamp(dt):
    return dt.astimezone(timezone.utc).strftime(STAMP)


def open_db(path, tz_name="UTC"):
    db = sqlite3.connect(path, timeout=15, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("pragma journal_mode=wal")
    db.executescript(SCHEMA)
    db.execute("insert or ignore into meta values ('tz', ?)", (tz_name,))
    return db


def salon_tz(db):
    return ZoneInfo(db.execute("select v from meta where k='tz'").fetchone()[0])


def local_to_utc(db, text):
    try:
        return stamp(datetime.fromisoformat(text).replace(tzinfo=salon_tz(db)))
    except (TypeError, ValueError):
        raise Problem("That date or time doesn't look right.")


@contextmanager
def transaction(db):
    # grab the write lock straight away, so two people can't both claim the same slot
    db.execute("begin immediate")
    try:
        yield
        db.execute("commit")
    except BaseException:
        db.execute("rollback")
        raise


def one(db, sql, *args):
    row = db.execute(sql, args).fetchone()
    return dict(row) if row else None


# --- setting things up -------------------------------------------------------

def add_stylist(db, name, skills):
    return db.execute("insert into stylists (name, skills) values (?, ?)", (name, json.dumps(skills))).lastrowid


def add_service(db, name, minutes, skill):
    return db.execute("insert into services (name, minutes, skill) values (?, ?, ?)", (name, minutes, skill)).lastrowid


def open_slot(db, stylist_id, start_local, minutes):
    minutes = int(minutes)
    if minutes < 5:
        raise Problem("A slot needs at least a few minutes.")
    return db.execute("insert into slots (stylist_id, start, minutes) values (?, ?, ?)",
                      (stylist_id, local_to_utc(db, start_local), minutes)).lastrowid


def catalog(db):
    stylists = [{**dict(r), "skills": json.loads(r["skills"])} for r in db.execute("select * from stylists")]
    services = [dict(r) for r in db.execute("select * from services")]
    return {"stylists": stylists, "services": services, "tz": str(salon_tz(db)), "hold_minutes": HOLD_MINUTES}


# --- guests ------------------------------------------------------------------

def join_waitlist(db, form, now=None):
    now = now or utcnow()
    if not form.get("opt_in"):
        raise Problem("Please tick the box so we're allowed to contact you.")
    name = (form.get("name") or "").strip()
    contact = (form.get("contact") or "").strip()
    if not name or not contact:
        raise Problem("We need your name and a phone number or email.")
    service = one(db, "select * from services where id = ?", form.get("service_id"))
    if not service:
        raise Problem("Pick a service first.")
    stylist_id = form.get("stylist_id") or None
    if stylist_id:
        stylist = one(db, "select * from stylists where id = ?", stylist_id)
        if not stylist:
            raise Problem("We don't know that stylist.")
        if service["skill"] not in json.loads(stylist["skills"]):
            raise Problem(f"{stylist['name']} doesn't offer {service['name'].lower()}.")
    token = secrets.token_urlsafe(16)
    db.execute("""insert into entries (token, name, contact, service_id, stylist_id, earliest, opt_in, note, joined)
                  values (?, ?, ?, ?, ?, ?, 1, ?, ?)""",
               (token, name, contact, service["id"], stylist_id, local_to_utc(db, form.get("earliest_local")),
                (form.get("note") or "")[:1000], stamp(now)))
    return token


# --- matching ----------------------------------------------------------------

WHO_FITS = """
select e.id, e.name, e.contact, e.note, e.last_invited,
       sv.name as service, sv.minutes as need, sv.skill
from entries e join services sv on sv.id = e.service_id
where e.status = 'waiting' and e.opt_in = 1
  and sv.minutes <= ? and e.earliest <= ?
  and (e.stylist_id is null or e.stylist_id = ?)
  and not exists (select 1 from holds h where h.slot_id = ? and h.entry_id = e.id)
order by e.id
"""  # e.id is the order people joined. Nothing else is allowed to rank them.


def _who_fits(db, slot):
    skills = json.loads(db.execute("select skills from stylists where id = ?", (slot["stylist_id"],)).fetchone()[0])
    rows = db.execute(WHO_FITS, (slot["minutes"], slot["start"], slot["stylist_id"], slot["id"]))
    return [dict(r) for r in rows if r["skill"] in skills]


def matches_for(db, slot_id):
    slot = one(db, "select * from slots where id = ?", slot_id)
    if not slot:
        raise Problem("No such slot.")
    out = []
    for place, guest in enumerate(_who_fits(db, slot), start=1):
        guest["place"] = place
        guest["why"] = [f"{guest['need']} of {slot['minutes']} min", f"stylist does {guest['skill']}", f"joined #{guest['id']}"]
        out.append(guest)
    return out


# --- holds -------------------------------------------------------------------

def _free(db, hold_id, new_status):
    hold = one(db, "select * from holds where id = ?", hold_id)
    db.execute("update holds set status = ? where id = ?", (new_status, hold_id))
    db.execute("update slots set status = 'open' where id = ? and status = 'held'", (hold["slot_id"],))
    db.execute("update entries set status = 'waiting' where id = ? and status = 'held'", (hold["entry_id"],))


def _expire_old(db, now):
    late = [r[0] for r in db.execute("select id from holds where status = 'held' and expires <= ?", (stamp(now),))]
    for hold_id in late:
        _free(db, hold_id, "expired")
    return late


def _hold(db, slot_id, entry_id, now):
    slot = one(db, "select * from slots where id = ?", slot_id)
    if not slot or slot["status"] != "open":
        raise Problem("That slot isn't open any more.")
    if slot["start"] <= stamp(now):
        raise Problem("That slot has already started.")
    if entry_id not in [g["id"] for g in _who_fits(db, slot)]:
        raise Problem("That guest no longer matches this slot.")
    expires = stamp(now + timedelta(minutes=HOLD_MINUTES))
    hold_id = db.execute("insert into holds (slot_id, entry_id, expires, status) values (?, ?, ?, 'held')",
                         (slot_id, entry_id, expires)).lastrowid
    db.execute("update slots set status = 'held' where id = ?", (slot_id,))
    db.execute("update entries set status = 'held', last_invited = ? where id = ?", (stamp(now), entry_id))
    return {"hold_id": hold_id, "expires": expires}


def offer(db, slot_id, entry_id, now=None):
    now = now or utcnow()
    with transaction(db):
        _expire_old(db, now)
        return _hold(db, slot_id, entry_id, now)


def pass_on(db, now=None, to_next=False):
    """Expire overdue offers. With to_next, hold each freed slot for the next guest in line."""
    now = now or utcnow()
    moved = []
    with transaction(db):
        for hold_id in _expire_old(db, now):
            if not to_next:
                continue
            slot_id = db.execute("select slot_id from holds where id = ?", (hold_id,)).fetchone()[0]
            slot = one(db, "select * from slots where id = ?", slot_id)
            line = _who_fits(db, slot) if slot["status"] == "open" else []
            if line:
                moved.append(_hold(db, slot_id, line[0]["id"], now))
    return moved


def answer(db, token, what, now=None):
    now = now or utcnow()
    with transaction(db):
        _expire_old(db, now)
        guest = one(db, "select * from entries where token = ?", token)
        if not guest:
            raise Problem("That link isn't valid.")
        hold = one(db, "select * from holds where entry_id = ? and status in ('held', 'accepted')", guest["id"])
        if what == "optout":
            db.execute("update entries set status = 'removed', opt_in = 0 where id = ?", (guest["id"],))
            if hold:
                _free(db, hold["id"], "released")
            return "removed"
        if not hold:
            raise Problem("There's no open offer for you. It may have run out of time.")
        if what == "accept" and hold["status"] == "held":
            db.execute("update holds set status = 'accepted' where id = ?", (hold["id"],))
            return "accepted"
        if what == "decline":
            _free(db, hold["id"], "released")
            return "waiting"
    raise Problem("Nothing to do.")


def confirm_booking(db, hold_id):
    # reception calls this after putting the appointment in the real calendar
    with transaction(db):
        hold = one(db, "select * from holds where id = ?", hold_id)
        if not hold or hold["status"] != "accepted":
            raise Problem("Only an accepted offer can be confirmed.")
        db.execute("update holds set status = 'confirmed' where id = ?", (hold_id,))
        db.execute("update slots set status = 'booked' where id = ?", (hold["slot_id"],))
        db.execute("update entries set status = 'booked' where id = ?", (hold["entry_id"],))


def release_hold(db, hold_id):
    with transaction(db):
        hold = one(db, "select * from holds where id = ?", hold_id)
        if not hold or hold["status"] not in ("held", "accepted"):
            raise Problem("That offer isn't active.")
        _free(db, hold_id, "released")


def cancel_slot(db, slot_id):
    with transaction(db):
        db.execute("update slots set status = 'cancelled' where id = ? and status in ('open', 'held')", (slot_id,))
        active = db.execute("select id from holds where slot_id = ? and status in ('held', 'accepted')", (slot_id,))
        for (hold_id,) in active.fetchall():
            _free(db, hold_id, "released")   # the slot stays cancelled, the guest goes back in line


# --- what the pages read -----------------------------------------------------

def guest_page(db, token, now=None):
    with transaction(db):
        _expire_old(db, now or utcnow())
    guest = one(db, """select e.name, e.status, e.earliest, sv.name as service from entries e
                       join services sv on sv.id = e.service_id where e.token = ?""", token)
    if not guest:
        raise Problem("That link isn't valid.")
    guest["hold"] = one(db, """select h.status, h.expires, s.start, s.minutes, st.name as stylist
                               from holds h join entries e on e.id = h.entry_id
                               join slots s on s.id = h.slot_id join stylists st on st.id = s.stylist_id
                               where e.token = ? and h.status in ('held', 'accepted')""", token)
    guest["tz"] = str(salon_tz(db))
    return guest


def desk_page(db, now=None):
    pass_on(db, now)
    slots = [dict(r) for r in db.execute("""select s.*, st.name as stylist from slots s
                join stylists st on st.id = s.stylist_id where s.status != 'cancelled' order by s.start""")]
    for slot in slots:
        if slot["status"] == "open":
            slot["matches"] = matches_for(db, slot["id"])
    holds = [dict(r) for r in db.execute("""select h.id, h.status, h.expires, h.slot_id, e.name, e.contact
                from holds h join entries e on e.id = h.entry_id where h.status in ('held', 'accepted')""")]
    waiting = [dict(r) for r in db.execute("""select e.id, e.name, e.contact, e.status, e.earliest, e.last_invited,
                sv.name as service, sv.minutes, coalesce(st.name, 'Any') as stylist
                from entries e join services sv on sv.id = e.service_id
                left join stylists st on st.id = e.stylist_id
                where e.status in ('waiting', 'held') order by e.id""")]
    return {"slots": slots, "holds": holds, "waiting": waiting, "ranking": RANKING, **catalog(db)}
