# Salon Waitlist

A waitlist for salons. Guests join through a link, and reception uses a desk dashboard to fill a freed-up slot with the right person, fairly.

## What it does

- **Guest link.** Guests pick a service, an optional stylist and the earliest time they can arrive, and tick an opt-in box. They can also type what they want in their own words ("colour with Asha after 3pm tomorrow"). The app suggests form values, and nothing is saved until the guest checks the form and presses join.
- **Desk dashboard.** Reception opens a slot (for example after a cancellation) and sees the guests who fit it, with the reason for each. They offer the slot to one guest and confirm the booking once it is in their real calendar. The app never writes to a calendar itself.
- **Fair matching.** Fixed rules only: the service must fit in the slot, the stylist must offer that service, the guest's requested stylist must match, they must be able to arrive in time, and they must have opted in. Guests who pass are offered the slot in the order they joined. Revenue and personal details play no part.
- **10-minute holds.** An offer reserves the slot inside a database transaction. If the guest doesn't answer within 10 minutes, the slot is released or passed to the next guest. A guest who lets an offer lapse is not asked about the same slot again.
- **Opt-out any time.** Every guest has a personal link where they can accept, decline, or leave the list. Leaving also releases any slot being held for them.

## Run it

You need Python 3.9 or newer. Nothing else to install (on Windows, run `pip install tzdata` once if you get a time zone error).

```
# Mac / Linux
DESK_KEY=choose-a-key SALON_NAME="Studio Noor" SALON_TZ=Asia/Kolkata python3 server.py

# Windows PowerShell
$env:DESK_KEY="choose-a-key"; $env:SALON_NAME="Studio Noor"; $env:SALON_TZ="Asia/Kolkata"; python server.py
```

Then open:

- Guests: http://127.0.0.1:8000/
- Reception: http://127.0.0.1:8000/desk (asks for the desk key)

| Setting | Meaning | Default |
| --- | --- | --- |
| `DESK_KEY` | Password for the desk page | random, printed at start |
| `SALON_NAME` | Name shown on both pages | Your Salon |
| `SALON_TZ` | Salon time zone, e.g. `Europe/London` | UTC |
| `PORT` | Port to listen on | 8000 |
| `WAITLIST_DB` | Path of the SQLite file | `waitlist.db` next to `server.py` |

If the port is busy, the server says so. Pick another one, for example `PORT=8080`.

The first run adds sample stylists and services (Asha Rao, Ben Ito, Haircut, Colour). Replace them in the last lines of `server.py` with your own.

## Try it

1. On the guest page, join the waitlist with an earliest arrival of today or tomorrow.
2. On the desk, open a slot that starts after that time and is long enough for the service.
3. The guest appears under the slot. Press **Offer**.
4. As the guest, open your personal link and press **Accept**.
5. On the desk, press **Booked in calendar**.

## Tests

```
python -m unittest
```

The tests cover: the matching filters, arrival-order ranking, eight people claiming one slot at the same moment (exactly one wins), one guest being offered two slots at the same moment, timeouts passing the slot on, decline, opt-out, slot cancellation, time zones including a daylight-saving change, and the free-text suggestions.

## How it is built

| File | Job |
| --- | --- |
| `store.py` | Database, matching rules, holds and transactions |
| `prefs.py` | Turns free text into suggested form values (plain rules, works offline) |
| `server.py` | Small web server and JSON endpoints |
| `static/` | Guest page, desk page, stylesheet, shared script |
| `test_store.py` | Tests |

Python standard library and SQLite on the back end, plain HTML, CSS and JavaScript on the front. Times are stored in UTC and shown in the salon's time zone. Every write that matters takes the database write lock first, which is what stops two people claiming the same slot.

## Limits

- It does not send messages. The desk shows each guest's contact details, and reception contacts them.
- The desk uses one shared key, and the server only listens on the local machine. Put it behind HTTPS with proper staff logins before using it for real.
- One salon time zone per installation.
- An accepted slot stays held until reception confirms or releases it.

---

This README was created by Claude AI.