"""Payments tab: read the quotes from the Google Sheet and save the amount a client has paid.

    GET  /api/admin/payments               -> {"rows": [...]}  (newest quote first)
    POST /api/admin/payments               -> body {name, quote_no, amount}; writes Booking Amount + Payment Status into the sheet
    POST /api/admin/payments/confirm       -> body {name, quote_no, confirmed}; paints that quote's row green (or clears it) in the sheet; records the 25% booking amount if nothing is paid yet
    POST /api/admin/payments/complete      -> body {name, quote_no, completed}; writes today's date in the sheet's "Completed On" column and records the booking as paid in full (or clears the date)
    POST /api/admin/payments/lead          -> body {name, quote_no, lead_status, follow_up_date}; hot / warm / cold / dead + follow-up date, written to the sheet
    POST /api/admin/payments/import/parse  -> JSON {pages: [text of each PDF page], created}  (the browser reads the PDF, so size does not matter)
                                              or multipart "file" (a small PDF); returns the fields read from it
    POST /api/admin/payments/import        -> body {name, quote_no, cost, travel_date, ...}; adds / updates that quote's row in the sheet
    GET  /api/admin/payments/quote         -> ?name=&quote_no=; the editable fields of a quote (date, hotels, adults, start / end ...)
    POST /api/admin/payments/quote         -> body {name, quote_no, <edited fields>}; overwrites that quote's row in the sheet and
                                              saves the edited itinerary
    POST /api/admin/payments/quote/pdf     -> body {name, quote_no}; rebuilds the PDF from the saved itinerary (same quote number)

The sheet stays the source of truth for money. The only thing kept in the database is each quote's itinerary
(QuotePayload), which is what the PDF is rebuilt from after an edit.
"""
import os
import re

from flask import Blueprint, jsonify, request, send_file

from backend.auth import main_admin_required
from backend.services import quote_edit
from backend.services.pdf_archive import archive_pdf
from backend.services.pdf_import import parse_pages, parse_quote_pdf
from backend.services.pdf_service import generate_pdf
from backend.services.sheet_log import call_script, send_row

payments_bp = Blueprint("payments", __name__)

MAX_PDF_BYTES = 4 * 1024 * 1024          # the host rejects request bodies over ~4.5 MB


@payments_bp.get("/admin/payments")
@main_admin_required
def list_payments():
    data, error = call_script("list")
    if error:
        return jsonify({"error": error}), 502
    return jsonify({"rows": data.get("rows", [])})


@payments_bp.post("/admin/payments")
@main_admin_required
def save_payment():
    body = request.get_json(silent=True) or {}
    name = str(body.get("name") or "").strip()
    quote_no = str(body.get("quote_no") or "").strip()
    try:
        amount = int(round(float(str(body.get("amount")).replace(",", "").strip())))
    except (TypeError, ValueError, OverflowError):
        return jsonify({"error": "Enter the amount as a number."}), 400
    if not name or not quote_no:
        return jsonify({"error": "Quote not specified."}), 400
    if amount < 0 or amount > 100_000_000:
        return jsonify({"error": "Amount is out of range."}), 400
    data, error = call_script("pay", {"name": name, "quote_no": quote_no, "amount": amount})
    if error:
        return jsonify({"error": error}), 502
    return jsonify({"ok": True, "row": data.get("row")})


@payments_bp.post("/admin/payments/confirm")
@main_admin_required
def confirm_quote():
    body = request.get_json(silent=True) or {}
    name = str(body.get("name") or "").strip()
    quote_no = str(body.get("quote_no") or "").strip()
    if not name or not quote_no:
        return jsonify({"error": "Quote not specified."}), 400
    data, error = call_script("confirm", {"name": name, "quote_no": quote_no, "confirmed": bool(body.get("confirmed"))})
    if error:
        return jsonify({"error": error}), 502
    return jsonify({"ok": True, "confirmed": bool(data.get("confirmed")), "row": data.get("row")})


@payments_bp.post("/admin/payments/complete")
@main_admin_required
def complete_quote():
    body = request.get_json(silent=True) or {}
    name = str(body.get("name") or "").strip()
    quote_no = str(body.get("quote_no") or "").strip()
    if not name or not quote_no:
        return jsonify({"error": "Quote not specified."}), 400
    data, error = call_script("complete", {"name": name, "quote_no": quote_no, "completed": bool(body.get("completed"))})
    if error:
        return jsonify({"error": error}), 502
    return jsonify({"ok": True, "completed": bool(data.get("completed")), "completed_on": data.get("completed_on") or "",
                    "row": data.get("row")})


@payments_bp.post("/admin/payments/lead")
@main_admin_required
def quote_lead():
    body = request.get_json(silent=True) or {}
    name = str(body.get("name") or "").strip()
    quote_no = str(body.get("quote_no") or "").strip()
    status = str(body.get("lead_status") or "").strip().lower()
    day = str(body.get("follow_up_date") or "").strip()
    if not name or not quote_no:
        return jsonify({"error": "Quote not specified."}), 400
    if status not in ("", "hot", "warm", "cold", "dead"):
        return jsonify({"error": "Lead status must be hot, warm, cold or dead."}), 400
    if day and not re.match(r"^\d{4}-\d{2}-\d{2}$", day):
        return jsonify({"error": "Follow-up date must look like 2026-11-30."}), 400
    data, error = call_script("quote_lead", {"name": name, "quote_no": quote_no, "lead_status": status, "follow_up_date": day})
    if error:
        return jsonify({"error": error}), 502
    return jsonify({"ok": True, "lead_status": data.get("lead_status") or "", "follow_up_date": data.get("follow_up_date") or ""})


@payments_bp.post("/admin/payments/import/parse")
@main_admin_required
def import_parse():
    """Read ONE old quote PDF. Nothing is written to the sheet here."""
    body = request.get_json(silent=True)
    if isinstance(body, dict) and isinstance(body.get("pages"), list):
        try:
            return jsonify(parse_pages(body["pages"], body.get("created"), str(body.get("filename") or "")))
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 422
    f = request.files.get("file")
    if not f:
        return jsonify({"error": "Choose a PDF file."}), 400
    data = f.read(MAX_PDF_BYTES + 1)
    if len(data) > MAX_PDF_BYTES:
        return jsonify({"error": "This PDF is over 4 MB, too big to upload here."}), 413
    if not data.startswith(b"%PDF"):
        return jsonify({"error": "This is not a PDF file."}), 400
    try:
        result = parse_quote_pdf(data, f.filename or "")
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 422
    return jsonify(result)


@payments_bp.post("/admin/payments/import")
@main_admin_required
def import_row():
    """Write ONE reviewed quote into the Quotes tab. The same name + quote number updates its row instead of duplicating it."""
    b = request.get_json(silent=True) or {}
    name = str(b.get("name") or "").strip()
    quote_no = str(b.get("quote_no") or "").strip()
    if not name or not quote_no:
        return jsonify({"error": "Client name and quote number are required."}), 400
    try:
        cost = int(round(float(str(b.get("cost")).replace(",", "").strip())))
    except (TypeError, ValueError, OverflowError):
        return jsonify({"error": "Cost must be a number."}), 400
    if cost <= 0 or cost > 100_000_000:
        return jsonify({"error": "Cost is out of range."}), 400

    extra = {k: b.get(k) for k in ("email", "days", "adults", "kids", "budget_tier", "vehicle", "meal_plan",
                                   "pickup", "drop", "hotels", "inclusions")}
    if str(b.get("generated_at") or "").strip():
        extra["generated_at"] = str(b["generated_at"]).strip()[:40]     # keep the original date, not today
    ok, detail = send_row(name, quote_no, cost, str(b.get("travel_date") or "").strip(), extra)
    if not ok:
        return jsonify({"error": detail}), 502
    return jsonify({"ok": True, "detail": detail})


# ── Edit a quote: change date / hotels / adults / start / end ... , overwrite the sheet row, download the new PDF ──
def _key_from(body):
    return str(body.get("name") or "").strip(), str(body.get("quote_no") or "").strip()


@payments_bp.get("/admin/payments/quote")
@main_admin_required
def quote_get():
    name, quote_no = _key_from(request.args)
    if not name or not quote_no:
        return jsonify({"error": "Quote not specified."}), 400
    payload = quote_edit.load_payload(name, quote_no)
    if payload is None:
        # Generated before itineraries were saved: only the sheet row is known.
        return jsonify({"has_itinerary": False})
    return jsonify({"has_itinerary": True, "form": quote_edit.form_values(payload), "stays": quote_edit.stays(payload)})


@payments_bp.post("/admin/payments/quote")
@main_admin_required
def quote_save():
    body = request.get_json(silent=True) or {}
    name, quote_no = _key_from(body)
    if not name or not quote_no:
        return jsonify({"error": "Quote not specified."}), 400
    payload = quote_edit.load_payload(name, quote_no)
    legacy = payload is None
    try:
        if legacy:
            payload = quote_edit.build_legacy_payload(name, body)
        payload = quote_edit.apply_edits(payload, body)
    except (ValueError, TypeError) as exc:
        return jsonify({"error": str(exc)}), 400

    extra = quote_edit.sheet_extras(payload)
    original = str(body.get("generated_at") or "").strip()[:40]
    if original:
        extra["generated_at"] = original                 # keep the day the quote was first made
    ok, detail = send_row(name, quote_no, payload["custom_cost"], payload["start_date"], extra)
    if not ok:
        return jsonify({"error": f"The sheet was not updated: {detail}"}), 502
    saved = quote_edit.save_payload(name, quote_no, payload)
    return jsonify({
        "ok": True, "itinerary_saved": saved, "was_legacy": legacy,
        "row": {"cost": payload["custom_cost"], "travel_date": payload["start_date"], "email": payload["client_email"]},
        "form": quote_edit.form_values(payload), "stays": quote_edit.stays(payload),
    })


@payments_bp.post("/admin/payments/quote/pdf")
@main_admin_required
def quote_pdf():
    """Build the PDF in this same request (a later request may hit another server that has no file), with the quote's original number."""
    body = request.get_json(silent=True) or {}
    name, quote_no = _key_from(body)
    if not name or not quote_no:
        return jsonify({"error": "Quote not specified."}), 400
    payload = quote_edit.load_payload(name, quote_no)
    if payload is None:
        return jsonify({"error": "This quote's itinerary was not saved yet. Press Save changes first."}), 404
    payload = {**payload, "quote_ref": quote_no}
    output_dir = os.environ.get("OUTPUT_DIR", "/tmp/output")
    os.makedirs(output_dir, exist_ok=True)
    try:
        generate_pdf(payload)
    except Exception as exc:
        print(f"PDF rebuild failed: {exc}")
        return jsonify({"error": f"Could not build the PDF: {exc}"}), 500
    safe = str(name).replace(" ", "_")
    path = os.path.join(output_dir, f"Kashmir_Tour_{safe}.pdf")
    if not os.path.exists(path):
        return jsonify({"error": "PDF was built but could not be found on the server."}), 500
    archive_pdf(path, name, quote_no, payload.get("days"), payload.get("custom_cost"))
    return send_file(path, mimetype="application/pdf", as_attachment=True, download_name=f"Kashmir_Tour_{safe}.pdf")
