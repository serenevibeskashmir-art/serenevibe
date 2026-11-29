"""Editing a quote that was already generated (Accounts > Client payments > Edit).

The Google Sheet only keeps a summary of each quote, so every generated quote's full itinerary (the payload the
PDF is built from) is also saved in the QuotePayload table, keyed by client name + quote number. Editing a quote:

    1. loads that payload (or, for an older quote that was generated before this existed, builds a standard one),
    2. applies the changed fields,
    3. saves it back and overwrites the quote's row in the sheet (same name + quote no, so no duplicate row),
    4. the PDF is rebuilt on demand from the saved payload, keeping the ORIGINAL quote number.
"""
import copy
import json
import re

from backend.extensions import db
from backend.models import QuotePayload
from backend.services.pdf_service import COUPLE_EXTRAS, DEFAULT_POINT

MEAL_CODES = ("EP", "CP", "MAP", "AP")
BUDGET_TIERS = ("Budget", "Mid-Range", "Luxury")
_COUPLE_KEYS = {k for k, _ in COUPLE_EXTRAS}


# ── storage ──────────────────────────────────────────────────────────────────────────────────────────────────
def save_payload(client, quote_no, payload):
    """Insert or replace the saved itinerary of one quote. Returns True when saved. Never raises."""
    client, quote_no = str(client or "")[:150], str(quote_no or "")[:40]
    try:
        text = json.dumps(payload, ensure_ascii=False, default=str)
    except (TypeError, ValueError) as exc:
        print(f"Quote payload not saved (not JSON): {exc}")
        return False
    for attempt in (1, 2):
        try:
            row = QuotePayload.query.filter_by(client=client, quote_no=quote_no).first()
            if row:
                row.payload = text
            else:
                db.session.add(QuotePayload(client=client, quote_no=quote_no, payload=text))
            db.session.commit()
            return True
        except Exception as exc:
            db.session.rollback()
            if attempt == 1:
                try:
                    db.create_all()               # table may be missing on a database that existed before this feature
                except Exception:
                    db.session.rollback()
                continue
            print(f"Quote payload not saved: {exc}")
    return False


def load_payload(client, quote_no):
    """The saved itinerary of one quote as a dict, or None when there is none (older quotes)."""
    for attempt in (1, 2):
        try:
            row = QuotePayload.query.filter_by(client=str(client or "")[:150], quote_no=str(quote_no or "")[:40]).first()
            if not row:
                return None
            data = json.loads(row.payload or "{}")
            return data if isinstance(data, dict) and data.get("timeline") else None
        except Exception as exc:
            db.session.rollback()
            if attempt == 1:
                try:
                    db.create_all()
                except Exception:
                    db.session.rollback()
                continue
            print(f"Quote payload not read: {exc}")
    return None


# ── reading a payload ────────────────────────────────────────────────────────────────────────────────────────
def _is_departure(day, overnight):
    signal = f"{day.get('title', '')} {day.get('transit_route', '')}".lower()
    return "departure" in signal or "airport drop" in signal or overnight == "departure"


def _selections(payload):
    """{day index (str): hotel id} from whichever key the payload uses; ids may be stored as {"id": ...}."""
    raw = payload.get("selected_hotels") or payload.get("hotelSelections") or {}
    out = {}
    if isinstance(raw, dict):
        for k, v in raw.items():
            v = v.get("id") if isinstance(v, dict) else v
            if v not in (None, ""):
                out[str(k)] = str(v)
    return out


def stays(payload):
    """One entry per hotel night: [{idx, day, overnight, hotel_id, hotel_name}] (departure day has no night)."""
    sel, details = _selections(payload), payload.get("hotel_details") or {}
    out = []
    for idx, day in enumerate(payload.get("timeline") or []):
        if not isinstance(day, dict):
            continue
        overnight = str(day.get("overnight_stay") or "").strip()
        if _is_departure(day, overnight.lower()):
            continue
        hid = sel.get(str(idx), "")
        info = details.get(hid) if isinstance(details, dict) else None
        out.append({"idx": idx, "day": day.get("day") or idx + 1, "overnight": overnight, "hotel_id": hid,
                    "hotel_name": (info or {}).get("name", "") if isinstance(info, dict) else ""})
    return out


def form_values(payload):
    """The editable fields of a payload, as the Edit form shows them."""
    meta = payload.get("meta_summary") or {}
    return {
        "client_email": payload.get("client_email") or "",
        "start_date": payload.get("start_date") or meta.get("start_date") or "Flexible",
        "days": int(payload.get("days") or len(payload.get("timeline") or []) or 5),
        "adults": int(payload.get("adults") or 2),
        "kids": int(payload.get("kids") or 0),
        "cost": int(payload.get("custom_cost") or (payload.get("financial_summary") or {}).get("total_payable_inr") or 0),
        "budget_tier": payload.get("budget_tier") or "Mid-Range",
        "vehicle_type": payload.get("vehicle_type") or "Sedan",
        "meal_plan": payload.get("meal_plan") or "MAP",
        "start_point": payload.get("start_point") or DEFAULT_POINT,
        "end_point": payload.get("end_point") or DEFAULT_POINT,
    }


# ── building / changing a payload ────────────────────────────────────────────────────────────────────────────
def build_legacy_payload(name, form):
    """A standard payload for a quote generated before itineraries were saved (only its sheet row is known).
    The day-by-day text is the standard template; the admin's original wording cannot be recovered."""
    from backend.routes.itinerary import _build_default_timeline, _vehicle_type      # lazy: routes import this module

    days = max(1, min(int(form.get("days") or 5), 30))
    adults = max(1, min(int(form.get("adults") or 2), 50))
    timeline = _build_default_timeline(days)
    return {
        "client_name": name, "client_email": "", "days": days, "adults": adults, "kids": 0,
        "start_date": "Flexible", "budget_tier": "Mid-Range", "vehicle_type": _vehicle_type(adults), "meal_plan": "MAP",
        "trip_pace": "Moderate", "start_point": DEFAULT_POINT, "end_point": DEFAULT_POINT,
        "start_info": None, "end_info": None, "selected_hotels": {}, "hotel_details": {},
        "custom_cost": None, "show_per_person": False, "included_extras": [], "cab_other_places": [],
        "snow_chain_other_places": [], "custom_inclusions": [], "couple": False,
        "meta_summary": {}, "logistics": {}, "financial_summary": {},
        "timeline": timeline, "itinerary_timeline": timeline, "legacy": True,
    }


def _clean(v, n):
    return " ".join(str(v or "").split())[:n].strip()


def _swap_point(timeline, old, new, departure):
    """Write a new start (first / pickup days) or end (departure days) point into day text that already names the old one."""
    if not old or not new or old.lower() == new.lower():
        return
    srinagar = "srinagar" in new.lower()
    for i, day in enumerate(timeline):
        overnight = str(day.get("overnight_stay") or "").strip().lower()
        if departure != _is_departure(day, overnight):
            continue
        if not departure and i != 0 and not re.match(r"^\s*(airport|.+ )pickup", str(day.get("transit_route") or ""), re.I):
            continue
        kind = "departure train" if re.search(r"railway", new, re.I) else "departure flight" if re.search(r"airport", new, re.I) else "onward journey"
        sched = day.get("schedule") or []
        keep = []
        for slot in sched:
            for k in ("description", "activity", "activity_title"):
                if not isinstance(slot.get(k), str):
                    continue
                t = slot[k]
                if departure and srinagar:
                    t = re.sub(r"Drive from Srinagar to .+? for your (?:departure flight|departure train|onward journey)\.",
                               f"Transfer to {new} for {kind}.", t)
                t = re.sub(r"\s*\(approx\. \d+ km(?:, about [\d.]+ hrs)?\)", "", t) if old in t else t   # old distance no longer true
                slot[k] = t.replace(old, new)
            # the "From <old>, travel to Srinagar by private cab" step only exists for far-away start points
            if not departure and srinagar and str(slot.get("description") or "").startswith(f"From {new}, travel to"):
                continue
            keep.append(slot)
        day["schedule"] = keep


def apply_edits(payload, form):
    """Return a copy of payload with the edited fields applied. Raises ValueError with a message for bad input."""
    p = copy.deepcopy(payload)
    tl = p.get("timeline") or []

    def num(key, lo, hi, label):
        try:
            n = int(round(float(str(form.get(key)).replace(",", "").strip())))
        except (TypeError, ValueError, OverflowError):
            raise ValueError(f"{label} must be a number.")
        if not lo <= n <= hi:
            raise ValueError(f"{label} must be between {lo} and {hi}.")
        return n

    adults = num("adults", 1, 50, "Adults")
    kids = num("kids", 0, 20, "Kids")
    cost = num("cost", 1, 100_000_000, "Cost")
    meal = str(form.get("meal_plan") or "").strip().upper()
    if meal not in MEAL_CODES:
        raise ValueError("Meal plan must be EP, CP, MAP or AP.")
    tier = _clean(form.get("budget_tier"), 20) or "Mid-Range"
    vehicle = _clean(form.get("vehicle_type"), 40)
    if not vehicle:
        raise ValueError("Vehicle is required.")
    email = _clean(form.get("client_email"), 120)
    if email and not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
        raise ValueError("Email does not look right.")
    start_date = _clean(form.get("start_date"), 30) or "Flexible"
    start_point = _clean(form.get("start_point"), 60) or DEFAULT_POINT
    end_point = _clean(form.get("end_point"), 60) or DEFAULT_POINT

    old_start = str(p.get("start_point") or DEFAULT_POINT)
    old_end = str(p.get("end_point") or DEFAULT_POINT)
    if old_start != start_point:
        _swap_point(tl, old_start, start_point, departure=False)
        p["start_info"] = None
    if old_end != end_point:
        _swap_point(tl, old_end, end_point, departure=True)
        p["end_info"] = None

    # Couple extras (cake, bed decoration...) only apply to exactly two adults.
    extras = [k for k in (p.get("included_extras") or []) if adults == 2 or k not in _COUPLE_KEYS]
    p.update({
        "client_email": email, "start_date": start_date, "adults": adults, "kids": kids, "custom_cost": cost,
        "budget_tier": tier, "vehicle_type": vehicle, "meal_plan": meal, "start_point": start_point,
        "end_point": end_point, "included_extras": extras, "couple": bool(p.get("couple")) and adults == 2,
        "timeline": tl, "itinerary_timeline": tl,
    })
    p["financial_summary"] = {**(p.get("financial_summary") or {}), "total_payable_inr": cost}
    p["logistics"] = {**(p.get("logistics") or {}), "assigned_vehicle": vehicle}
    p["meta_summary"] = {**(p.get("meta_summary") or {}), "client_email": email, "start_date": start_date,
                         "adults": adults, "kids": kids, "budget_tier": tier, "vehicle_type": vehicle,
                         "meal_plan": meal, "start_point": start_point, "end_point": end_point,
                         "total_days": len(tl)}

    # Hotels: {day index: hotel id} plus {hotel id: {name, place}} for any hotel the browser chose.
    hotels = form.get("hotels")
    if isinstance(hotels, dict):
        valid = {s["idx"] for s in stays(p)}
        sel = _selections(p)
        names = form.get("hotel_details") if isinstance(form.get("hotel_details"), dict) else {}
        details = dict(p.get("hotel_details") or {})
        for k, hid in hotels.items():
            try:
                idx = int(k)
            except (TypeError, ValueError):
                continue
            if idx not in valid:
                continue
            hid = _clean(hid, 40)
            if not hid:
                sel.pop(str(idx), None)
                continue
            sel[str(idx)] = hid
            info = names.get(hid)
            if isinstance(info, dict) and _clean(info.get("name"), 150):
                details[hid] = {"name": _clean(info.get("name"), 150), "place": _clean(info.get("place"), 40)}
            elif hid not in details:
                raise ValueError("Hotel details missing for one of the chosen hotels.")
        p["selected_hotels"] = sel
        p["hotel_details"] = {h: d for h, d in details.items() if h in set(sel.values())}
        p.pop("hotelSelections", None)
    return p


def sheet_extras(payload):
    """The extra columns for the sheet row (everything after Name / Quote No / Cost / Travel Date)."""
    from backend.routes.itinerary import _hotel_labels, _inclusion_labels

    sel = {k: v for k, v in _selections(payload).items()}
    return {
        "email": payload.get("client_email") or "", "days": len(payload.get("timeline") or []) or payload.get("days"),
        "adults": payload.get("adults"), "kids": payload.get("kids") or 0,
        "budget_tier": payload.get("budget_tier"), "vehicle": payload.get("vehicle_type"),
        "meal_plan": payload.get("meal_plan"), "pickup": payload.get("start_point"), "drop": payload.get("end_point"),
        "hotels": _hotel_labels(payload, sel), "inclusions": _inclusion_labels(payload),
    }
