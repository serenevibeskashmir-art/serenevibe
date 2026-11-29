from datetime import datetime, timezone

from sqlalchemy.orm import deferred

from backend.extensions import db


class Lead(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(120), nullable=False)
    phone = db.Column(db.String(20))
    budget_min = db.Column(db.Integer)
    budget_max = db.Column(db.Integer)
    preferred_destinations = db.Column(db.Text)
    travel_start = db.Column(db.String(20))
    travel_end = db.Column(db.String(20))
    adults = db.Column(db.Integer, default=2)
    kids = db.Column(db.Integer, default=0)


class Package(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(150), nullable=False)
    duration = db.Column(db.String(20))
    route = db.Column(db.Text)
    total_cost = db.Column(db.Integer)
    cab_type = db.Column(db.String(50))
    hotel_category = db.Column(db.String(50))
    inclusions = db.Column(db.Text)
    exclusions = db.Column(db.Text)
    day_plan = db.Column(db.Text)


class Booking(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    lead_id = db.Column(db.Integer, db.ForeignKey("lead.id"), nullable=False)
    package_id = db.Column(db.Integer, db.ForeignKey("package.id"), nullable=False)
    status = db.Column(db.String(50), default="draft")
    pdf_path = db.Column(db.Text)
    email_status = db.Column(db.String(50), default="not_sent")


class HotelImages(db.Model):
    """
    Stores reference photos for each hotel, keyed by hotel ID (e.g. 'htk', 'sghb').
    images_json holds a JSON array of image sources — either https:// URLs or
    base64 data URLs (data:image/jpeg;base64,...) from device uploads.
    Stored in the database so photos survive Render restarts and redeploys.
    """
    __tablename__ = "hotel_images"
    id        = db.Column(db.Integer, primary_key=True)
    hotel_id  = db.Column(db.String(20), unique=True, nullable=False, index=True)
    images_json = db.Column(db.Text, nullable=False, default="[]")


class CustomHotel(db.Model):
    """
    Hotels added from the admin panel (Hotels tab), on top of the built-in list in
    pdf_service.py. Photos for these hotels use the existing HotelImages table, keyed
    by the same hotel_id, so the photo manager / PDF / website slideshow all just work.
    `place` is one of Srinagar / Pahalgam / Gulmarg / Sonamarg.
    """
    __tablename__ = "custom_hotels"
    id       = db.Column(db.Integer, primary_key=True)
    hotel_id = db.Column(db.String(20), unique=True, nullable=False, index=True)
    name     = db.Column(db.String(150), nullable=False)
    place    = db.Column(db.String(40), nullable=False)


class CustomPlace(db.Model):
    """
    A location added from the admin panel (beyond the built-in list). It can be picked as a
    starting point, a destination or an overnight stop, and hotels can be attached to it.
    lat/lon are optional; with coordinates the place gets a pin on the PDF route map.
    """
    __tablename__ = "custom_places"
    id   = db.Column(db.Integer, primary_key=True)
    key  = db.Column(db.String(120), unique=True, nullable=False, index=True)
    name = db.Column(db.String(60), nullable=False)
    lat  = db.Column(db.Float, nullable=True)
    lon  = db.Column(db.Float, nullable=True)


def _utc_now():
    """Naive UTC timestamp (works identically on SQLite and PostgreSQL)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class SitePhoto(db.Model):
    """
    One row per photo slot on the PUBLIC website (hero, destinations, packages,
    about, gallery). The slot list itself lives in routes/site_photos.py.

    The image bytes are stored in the database so photos survive redeploys and
    serverless cold starts. `data` is deferred, so listing photos never loads
    the image bytes. This table is separate from HotelImages, which belongs to
    the itinerary/PDF tool.
    """
    __tablename__ = "site_photos"
    id         = db.Column(db.Integer, primary_key=True)
    slot       = db.Column(db.String(40), unique=True, nullable=False, index=True)
    data       = deferred(db.Column(db.LargeBinary, nullable=False))
    mime       = db.Column(db.String(40), nullable=False)
    size       = db.Column(db.Integer, nullable=False, default=0)
    alt        = db.Column(db.String(200), nullable=False, default="")
    updated_at = db.Column(db.DateTime, nullable=False, default=_utc_now, onupdate=_utc_now)


class CloudMedia(db.Model):
    """
    Pointer to an image stored on Cloudinary (see services/cloud_media.py).
    kind = "site_photo" (ref = slot) or "package" (ref = package id).
    A separate table, so db.create_all() creates it on an existing database.
    """
    __tablename__ = "cloud_media"
    id         = db.Column(db.Integer, primary_key=True)
    kind       = db.Column(db.String(20), nullable=False, index=True)
    ref        = db.Column(db.String(60), nullable=False, index=True)
    url        = db.Column(db.String(500), nullable=False)
    public_id  = db.Column(db.String(200), nullable=False, default="")
    updated_at = db.Column(db.DateTime, nullable=False, default=_utc_now, onupdate=_utc_now)
    __table_args__ = (db.UniqueConstraint("kind", "ref", name="uq_cloud_media_kind_ref"),)


class SiteLink(db.Model):
    """
    An optional link attached to a website photo slot (currently the Highlights
    video card: the thumbnail is a SitePhoto, the video URL lives here).

    Kept in its own table, rather than a new column on `site_photos`, so that
    `db.create_all()` creates it automatically on an existing database.
    No manual migration is needed.
    """
    __tablename__ = "site_links"
    id         = db.Column(db.Integer, primary_key=True)
    slot       = db.Column(db.String(40), unique=True, nullable=False, index=True)
    url        = db.Column(db.String(500), nullable=False, default="")
    updated_at = db.Column(db.DateTime, nullable=False, default=_utc_now, onupdate=_utc_now)


class SiteSetting(db.Model):
    """Small key/value store for admin-editable site settings (e.g. the AI assistant's
    on/off switch and the owner's rate notes). Created automatically by db.create_all()."""
    __tablename__ = "site_settings"
    key        = db.Column(db.String(60), primary_key=True)
    value      = db.Column(db.Text, nullable=False, default="")
    updated_at = db.Column(db.DateTime, nullable=False, default=_utc_now, onupdate=_utc_now)


class AssistantUsage(db.Model):
    """One row per AI-assistant message, used for rate limiting. Only a salted hash of the
    visitor's IP is stored, never the IP itself and never the message text."""
    __tablename__ = "assistant_usage"
    id         = db.Column(db.Integer, primary_key=True)
    ip_hash    = db.Column(db.String(64), nullable=False, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=_utc_now, index=True)


class SitePackage(db.Model):
    """
    One row per "Structured Itinerary" card shown on the public homepage
    (Packages section). Fully editable from the admin panel (/admin, tab
    "Packages"): text fields plus a photo, stored the same way as SitePhoto
    so it survives redeploys.
    """
    __tablename__ = "site_packages"
    id           = db.Column(db.Integer, primary_key=True)
    position     = db.Column(db.Integer, nullable=False, default=0, index=True)
    badge        = db.Column(db.String(60), nullable=False, default="")
    duration     = db.Column(db.String(60), nullable=False, default="")
    name         = db.Column(db.String(150), nullable=False, default="")
    description  = db.Column(db.Text, nullable=False, default="")
    features     = db.Column(db.Text, nullable=False, default="[]")  # JSON array of strings
    price_label  = db.Column(db.String(40), nullable=False, default="")
    price_note   = db.Column(db.String(40), nullable=False, default="/ person")
    featured     = db.Column(db.Boolean, nullable=False, default=False)
    placeholder  = db.Column(db.String(20), nullable=False, default="lake")  # lake | pine | slate
    # --- photo (same pattern as SitePhoto) ---
    photo_data   = deferred(db.Column(db.LargeBinary, nullable=True))
    photo_mime   = db.Column(db.String(40), nullable=True)
    photo_size   = db.Column(db.Integer, nullable=False, default=0)
    photo_alt    = db.Column(db.String(200), nullable=False, default="")
    updated_at   = db.Column(db.DateTime, nullable=False, default=_utc_now, onupdate=_utc_now)


class QuotePayload(db.Model):
    """
    The full itinerary behind one quote PDF (days, hotels, extras ...), keyed by client name + quote number,
    the same pair the Google Sheet row uses. The sheet only holds a summary, so this is what lets the
    Accounts > Client payments > Edit button rebuild the PDF after a change. Created by db.create_all().
    """
    __tablename__ = "quote_payloads"
    id         = db.Column(db.Integer, primary_key=True)
    client     = db.Column(db.String(150), nullable=False, index=True)
    quote_no   = db.Column(db.String(40), nullable=False, index=True)
    payload    = db.Column(db.Text, nullable=False, default="{}")     # JSON
    updated_at = db.Column(db.DateTime, nullable=False, default=_utc_now, onupdate=_utc_now)
    __table_args__ = (db.UniqueConstraint("client", "quote_no", name="uq_quote_payload_client_quote"),)


class WhatsappLead(db.Model):
    """One row per customer phone number that has messaged the business WhatsApp."""
    __tablename__ = "whatsapp_leads"

    id = db.Column(db.Integer, primary_key=True)
    phone = db.Column(db.String(32), unique=True, nullable=False, index=True)
    name = db.Column(db.String(120), default="")
    destination = db.Column(db.String(200), default="")
    travel_dates = db.Column(db.String(120), default="")
    people = db.Column(db.String(60), default="")
    budget = db.Column(db.String(60), default="")
    status = db.Column(db.String(20), default="new")   # new / quoted / follow-up / booked / lost
    notes = db.Column(db.Text, default="")
    last_message = db.Column(db.Text, default="")
    msg_count = db.Column(db.Integer, default=0)
    source = db.Column(db.String(20), default="whatsapp")   # whatsapp (Meta webhook) / website (form or chat assistant)
    first_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    last_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))


class WhatsappMessage(db.Model):
    __tablename__ = "whatsapp_messages"

    id = db.Column(db.Integer, primary_key=True)
    wamid = db.Column(db.String(128), unique=True, index=True)   # WhatsApp message id; blocks duplicates
    lead_id = db.Column(db.Integer, db.ForeignKey("whatsapp_leads.id"), nullable=False, index=True)
    text = db.Column(db.Text, default="")
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
