"""
app.py - Travel Mate Flask Application
======================================
Travel Mate — Trip Planner & Booking Analytics

Public routes
- /                       Homepage: search (destination, dates, travellers) + 3 popular destinations
- /destinations           All destinations, browse by travel style
- /destination/<id>       One destination: its own hotels and transport only
- /search                 Results for one destination: sorting, hotels / transport tabs
- /register, /login, /logout (POST), /dashboard
- /health, /health-check  Developer health check (JSON, not linked anywhere in the UI)
"""

import os
import re
import time
import hmac
import secrets
import logging
from datetime import datetime, date, timedelta
from functools import wraps
from dotenv import load_dotenv
from flask import Flask, render_template, jsonify, request, redirect, url_for, session, flash, abort
from werkzeug.security import generate_password_hash, check_password_hash
from pymongo.errors import DuplicateKeyError
from bson import ObjectId

from db import (
    init_db,
    check_db_connection,
    find_user_by_email,
    find_user_by_id,
    create_user,
    get_all_destinations,
    get_destination_by_id,
    get_style_counts,
    get_hotel_price_summary,
    get_hotels_for_destination,
    get_transports_for_destination,
    is_per_person_unit,
    search_stays,
    TRIP_STATUSES,
    to_object_id,
    create_trip,
    sync_trip_statuses,
    get_user_trips,
    get_trip,
    update_trip,
    set_trip_status,
    delete_trip,
    add_expense,
    get_expense,
    update_expense,
    delete_expense,
    list_expenses,
    list_itinerary_items,
    itinerary_time_conflict,
    add_itinerary_item,
    update_itinerary_item,
    delete_itinerary_item,
    get_trip_budget_summary,
    get_dashboard_data,
    BOOKING_STATUSES,
    get_travel_option,
    get_travel_options_by_ids,
    create_booking,
    cancel_booking,
    get_user_bookings,
    get_booking,
    get_trip_bookings,
    DEFAULT_DESTINATION_IMAGE,
    TRAVEL_STYLES,
)

from auth import login_required, current_user
from budget import budget_status, EXPENSE_CATEGORIES
from forms import validate_trip, validate_expense, validate_booking
from pricing import (unit_kind, booking_defaults, quantity_text, estimate_quantity, compare_savings,
                     total_price, QUANTITY_LABELS)

load_dotenv()

app = Flask(__name__)

# --- Configuration ----------------------------------------------------------
_secret = os.getenv("SECRET_KEY")
if not _secret:
    # Never fall back to a key that is written in the source code.
    _secret = secrets.token_hex(32)
    logging.getLogger("TravelMate").warning(
        "SECRET_KEY is not set in .env - using a temporary random key. "
        "Logins will be reset every time the server restarts."
    )
app.config["SECRET_KEY"] = _secret
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(days=7)
app.config["CSRF_ENABLED"] = True
app.config["LOGIN_MAX_ATTEMPTS"] = 5
app.config["LOGIN_WINDOW_SECONDS"] = 600

EMAIL_REGEX = r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$"

MAX_STAY_NIGHTS = 30
MAX_TRAVELLERS = 20
DEFAULT_TRAVELLERS = 2
HOTEL_SORT_LABELS = {
    "popular": "Top rated",
    "price_asc": "Price: low to high",
    "price_desc": "Price: high to low",
}

try:
    db = init_db(app)
except Exception as e:  # pragma: no cover - startup problem is shown by /health
    app.logger.error("Failed to initialize database on startup: %s", str(e))
    db = None


# --- Helpers ----------------------------------------------------------------
def enrich_destination(dest):
    """Make sure a destination always has an image URL for the templates."""
    if not dest:
        return None
    d = dict(dest)
    d["image_url"] = d.get("image") or DEFAULT_DESTINATION_IMAGE
    return d


def enrich_option(opt):
    if not opt:
        return None
    o = dict(opt)
    kind = "hotel" if o.get("type") == "hotel" else "transport"
    stored_image = (o.get("image") or "").strip()
    if stored_image:
        image_path = stored_image
    elif kind == "hotel":
        hotel_image = "hotel-resort.webp" if any(word in o.get("name", "").lower() for word in ("resort", "serena", "pearl continental", "shangrila")) else "hotel-room.webp"
        image_path = url_for("static", filename=f"images/{hotel_image}")
    else:
        transport_image = "transport-bus.webp" if any(word in o.get("name", "").lower() for word in ("bus", "coach")) else "transport-jeep.webp"
        image_path = url_for("static", filename=f"images/{transport_image}")
    o["image_url"] = image_path
    return o


def parse_int(value, minimum=None, maximum=None):
    """Return an int or None when the value is empty / not a whole number / out of range."""
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    if number < 0:
        return None
    if minimum is not None and number < minimum:
        return None
    if maximum is not None and number > maximum:
        return None
    return number


def parse_stay(check_in_raw, check_out_raw):
    """
    Validate stay dates (YYYY-MM-DD).
    Returns (check_in, check_out, nights, error_message). Dates are optional;
    when none are given every value is None and there is no error.
    """
    check_in_raw = (check_in_raw or "").strip()
    check_out_raw = (check_out_raw or "").strip()
    if not check_in_raw and not check_out_raw:
        return None, None, None, None
    if not check_in_raw or not check_out_raw:
        return None, None, None, "Choose both a check-in and a check-out date."
    try:
        check_in = datetime.strptime(check_in_raw, "%Y-%m-%d").date()
        check_out = datetime.strptime(check_out_raw, "%Y-%m-%d").date()
    except ValueError:
        return None, None, None, "Enter valid dates."
    if check_in < date.today():
        return None, None, None, "Check-in can't be in the past."
    if check_out <= check_in:
        return None, None, None, "Check-out must be after check-in."
    nights = (check_out - check_in).days
    if nights > MAX_STAY_NIGHTS:
        return None, None, None, f"Stays are limited to {MAX_STAY_NIGHTS} nights."
    return check_in, check_out, nights, None


def parse_search_args(args):
    """Read and validate the shared search parameters from a query string."""
    check_in, check_out, nights, date_error = parse_stay(args.get("check_in"), args.get("check_out"))
    travellers = parse_int(args.get("travelers"), minimum=1, maximum=MAX_TRAVELLERS) or DEFAULT_TRAVELLERS

    sort = args.get("sort", "popular")
    if sort not in HOTEL_SORT_LABELS:
        sort = "popular"

    tab = args.get("tab", "hotels")
    if tab not in ("hotels", "transport"):
        tab = "hotels"

    return {
        "check_in": check_in,
        "check_out": check_out,
        "nights": nights,
        "date_error": date_error,
        "travellers": travellers,
        "sort": sort,
        "tab": tab,
    }


def decorate_hotels(hotels, nights):
    items = []
    for h in hotels:
        h = enrich_option(h)
        h["total_price"] = h["price_pkr"] * nights if nights else None
        items.append(h)
    return items


def decorate_transports(transports, travellers):
    items = []
    for t in transports:
        t = enrich_option(t)
        t["per_person"] = is_per_person_unit(t.get("price_unit"))
        t["total_price"] = t["price_pkr"] * travellers if t["per_person"] and travellers > 1 else None
        items.append(t)
    return items


def is_safe_next_url(target):
    return bool(target) and target.startswith("/") and not target.startswith("//") and "\\" not in target


# --- CSRF protection (no extra dependency) ----------------------------------
def get_csrf_token():
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_hex(16)
        session["_csrf_token"] = token
    return token


@app.context_processor
def inject_globals():
    return {"csrf_token": get_csrf_token, "today": date.today().isoformat()}


@app.before_request
def csrf_protect():
    if not app.config.get("CSRF_ENABLED", True):
        return None
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        expected = session.get("_csrf_token")
        sent = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token") or ""
        if not expected or not hmac.compare_digest(expected, sent):
            abort(400)
    return None


# --- Login throttling (in-memory, per client + email) -----------------------
_failed_logins = {}


def _login_key(email):
    return f"{request.remote_addr}|{email}"


def login_is_blocked(email):
    window = app.config["LOGIN_WINDOW_SECONDS"]
    now = time.time()
    attempts = [t for t in _failed_logins.get(_login_key(email), []) if now - t < window]
    _failed_logins[_login_key(email)] = attempts
    return len(attempts) >= app.config["LOGIN_MAX_ATTEMPTS"]


def record_failed_login(email):
    _failed_logins.setdefault(_login_key(email), []).append(time.time())


def clear_failed_logins(email):
    _failed_logins.pop(_login_key(email), None)


# --- Public pages -----------------------------------------------------------
@app.route("/")
def homepage():
    if request.headers.get("Accept") == "application/json" and not request.accept_mimetypes.accept_html:
        status = check_db_connection()
        return jsonify({
            "message": "Welcome to Travel Mate",
            "project": "Travel Mate — Trip Planner & Booking Analytics",
            "database": status["database"],
            "connected": status["connected"],
            "destinations_count": len(get_all_destinations()) if status["connected"] else 0,
        })

    all_destinations = [enrich_destination(d) for d in get_all_destinations()]
    prices = get_hotel_price_summary()
    popular = all_destinations[:3]
    for d in popular:
        d["from_price"] = prices.get(d["_id"], {}).get("min_price")
    return render_template(
        "index.html",
        all_destinations=all_destinations,
        popular_destinations=popular,
        travellers=DEFAULT_TRAVELLERS,
    )


@app.route("/destinations")
def destinations_list():
    style = request.args.get("style", "").strip()
    if style not in TRAVEL_STYLES:
        style = ""
    destinations = [enrich_destination(d) for d in get_all_destinations(style or None)]
    prices = get_hotel_price_summary()
    for d in destinations:
        d["from_price"] = prices.get(d["_id"], {}).get("min_price")
    return render_template(
        "destinations.html",
        destinations=destinations,
        styles=get_style_counts(),
        selected_style=style,
    )


@app.route("/destinations/<destination_id>")
def destination_detail_alias(destination_id):
    """Older plural URL: keep it working but send visitors to the canonical page."""
    return redirect(url_for("destination_detail", destination_id=destination_id, **request.args), code=301)


@app.route("/destination/<destination_id>")
def destination_detail(destination_id):
    raw_dest = get_destination_by_id(destination_id)
    if not raw_dest:
        flash("We couldn't find that destination.", "warning")
        return redirect(url_for("destinations_list"))

    params = parse_search_args(request.args)
    hotels = get_hotels_for_destination(raw_dest["_id"], sort=params["sort"])
    transports = get_transports_for_destination(raw_dest["_id"])

    return render_template(
        "destination_detail.html",
        destination=enrich_destination(raw_dest),
        hotels=decorate_hotels(hotels, params["nights"]),
        transports=decorate_transports(transports, params["travellers"]),
        sort_labels=HOTEL_SORT_LABELS,
        **params,
    )


@app.route("/search")
def search():
    params = parse_search_args(request.args)
    selected_dest = request.args.get("destination", "").strip()
    if selected_dest.lower() in ("all", "any"):
        selected_dest = ""

    result = search_stays(selected_dest, sort=params["sort"])
    destination = enrich_destination(result["destination"])
    destination_not_found = bool(selected_dest) and destination is None

    all_destinations = [enrich_destination(d) for d in get_all_destinations()]
    if destination is None:
        prices = get_hotel_price_summary()
        for d in all_destinations:
            d["from_price"] = prices.get(d["_id"], {}).get("min_price")

    return render_template(
        "search_results.html",
        selected_dest=destination["name"] if destination else selected_dest,
        destination=destination,
        destination_not_found=destination_not_found,
        all_destinations=all_destinations,
        hotels=decorate_hotels(result["hotels"], params["nights"]),
        transports=decorate_transports(result["transports"], params["travellers"]),
        sort_labels=HOTEL_SORT_LABELS,
        **params,
    )


# --- Authentication ---------------------------------------------------------
@app.route("/register", methods=["GET", "POST"])
def register():
    if session.get("user_id"):
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not name or not email or not password or not confirm_password:
            flash("All fields are required. Please fill in all fields.", "danger")
            return render_template("register.html", name=name, email=email)

        if not re.match(EMAIL_REGEX, email):
            flash("Please enter a valid email address.", "danger")
            return render_template("register.html", name=name, email=email)

        if len(password) < 8:
            flash("Password must be at least 8 characters long.", "danger")
            return render_template("register.html", name=name, email=email)

        if password != confirm_password:
            flash("Passwords do not match. Please re-enter your password carefully.", "danger")
            return render_template("register.html", name=name, email=email)

        try:
            if find_user_by_email(email):
                flash("An account with this email address already exists. Please log in.", "danger")
                return render_template("register.html", name=name, email=email)

            create_user(name=name, email=email, password_hash=generate_password_hash(password), role="user")
            flash("Your account has been created successfully! Please log in.", "success")
            return redirect(url_for("login"))

        except DuplicateKeyError:
            flash("An account with this email address already exists. Please log in.", "danger")
            return render_template("register.html", name=name, email=email)
        except Exception as e:
            app.logger.error("Registration error: %s", str(e))
            flash("An unexpected error occurred during registration. Please try again.", "danger")
            return render_template("register.html", name=name, email=email)

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if session.get("user_id"):
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not email or not password:
            flash("Please enter both your email address and password.", "danger")
            return render_template("login.html", email=email)

        if login_is_blocked(email):
            flash("Too many failed attempts. Please wait a few minutes and try again.", "danger")
            return render_template("login.html", email=email), 429

        try:
            user = find_user_by_email(email)

            if not user or not check_password_hash(user.get("password_hash", ""), password):
                record_failed_login(email)
                flash("Invalid email or password. Please check your credentials and try again.", "danger")
                return render_template("login.html", email=email)

            if user.get("is_active") is False:
                flash("This account has been deactivated. Please contact an administrator.", "danger")
                return render_template("login.html", email=email)

            clear_failed_logins(email)
            session.clear()
            session.permanent = True
            session["user_id"] = str(user["_id"])
            session["user_name"] = user.get("name", "Traveler")
            session["user_email"] = user.get("email")
            session["user_role"] = user.get("role", "user")

            flash(f"Welcome back, {user.get('name')}!", "success")

            next_page = request.args.get("next")
            if is_safe_next_url(next_page):
                return redirect(next_page)
            return redirect(url_for("dashboard"))

        except Exception as e:
            app.logger.error("Login error: %s", str(e))
            flash("An unexpected error occurred during login. Please try again.", "danger")
            return render_template("login.html", email=email)

    return render_template("login.html")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been successfully logged out. See you on your next journey!", "info")
    return redirect(url_for("homepage"))


# --- Trips, expenses, dashboard (login required, every record belongs to ONE user) ----------
def current_user_oid():
    return ObjectId(session["user_id"])


def decorate_trip(trip):
    """Add the display values every trip card / page needs."""
    t = dict(trip)
    t["nights"] = (t["return_date"] - t["departure_date"]).days
    t["budget"] = budget_status(t["total_budget"], t.get("spent", 0))
    t["destination"] = enrich_destination(t.get("destination") or {}) or {}
    return t


def load_trip_or_404(trip_id):
    """The trip, only when it belongs to the logged-in user. Anything else is a 404 (nothing is leaked)."""
    uid = current_user_oid()
    sync_trip_statuses(uid)
    trip = get_trip(trip_id, uid)
    if not trip:
        abort(404)
    return trip


def chart_data(rows):
    return {"labels": [r["category"] for r in rows], "values": [round(r["total"], 2) for r in rows]}


@app.route("/dashboard")
@login_required
def dashboard():
    user = find_user_by_id(session.get("user_id"))
    if not user:
        session.clear()
        flash("Your session expired. Please log in again.", "warning")
        return redirect(url_for("login"))
    uid = current_user_oid()
    sync_trip_statuses(uid)
    data = get_dashboard_data(uid)
    next_trip = None
    if data["next_trip"]:
        next_trip = decorate_trip(data["next_trip"])
    return render_template("dashboard.html", user=user, data=data, next_trip=next_trip,
                           spending_chart=chart_data(data["by_category"]),
                           budget=budget_status(data["planned_budget"], data["planned_spent"]))


@app.route("/trips")
@login_required
def trips_list():
    uid = current_user_oid()
    sync_trip_statuses(uid)
    all_trips = [decorate_trip(t) for t in get_user_trips(uid)]
    status = request.args.get("status", "")
    if status not in TRIP_STATUSES:
        status = ""
    counts = {s: sum(1 for t in all_trips if t["status"] == s) for s in TRIP_STATUSES}
    trips = [t for t in all_trips if not status or t["status"] == status]
    return render_template("trips.html", trips=trips, counts=counts, total=len(all_trips), selected_status=status)


def _trip_form_context(form, errors, destinations, existing=None):
    return {"form": form, "errors": errors, "destinations": destinations, "trip": existing}


@app.route("/trips/new", methods=["GET", "POST"])
@login_required
def trip_new():
    destinations = [enrich_destination(d) for d in get_all_destinations()]
    errors, form = {}, {}

    if request.method == "POST":
        form = request.form.to_dict()
        clean, errors = validate_trip(form, date.today())
        dest = get_destination_by_id(form.get("destination", "")) if form.get("destination") else None
        if not dest or dest.get("is_active") is False:
            errors["destination"] = "Choose a destination."
        if not errors:
            trip_id = create_trip(current_user_oid(), dest["_id"], clean["departure_date"], clean["return_date"],
                                  clean["travellers"], clean["total_budget"], clean["notes"])
            flash(f"Your trip to {dest['name']} is planned.", "success")
            return redirect(url_for("trip_detail", trip_id=trip_id))
    else:
        # Arriving from a destination page or from search results: pre-fill what we already know
        dest = get_destination_by_id(request.args.get("destination", "")) if request.args.get("destination") else None
        form = {
            "destination": str(dest["_id"]) if dest else "",
            "departure_date": request.args.get("check_in", ""),
            "return_date": request.args.get("check_out", ""),
            "travellers": request.args.get("travelers", DEFAULT_TRAVELLERS),
        }
    return render_template("trip_form.html", mode="new", **_trip_form_context(form, errors, destinations))


def trip_page_context(trip, uid, tab, form, errors, search_url):
    summary = get_trip_budget_summary(trip["_id"], uid)
    trip["spent"] = summary["total"]
    bookings = get_trip_bookings(trip["_id"], uid)
    return {
        "trip": decorate_trip(trip), "expenses": list_expenses(trip["_id"], uid), "summary": summary, "tab": tab,
        "itinerary_items": list_itinerary_items(trip["_id"], uid),
        "categories": EXPENSE_CATEGORIES, "chart": chart_data(summary["by_category"]), "form": form, "errors": errors,
        "search_url": search_url, "bookings": bookings,
        "booked_total": sum(b["total_price"] for b in bookings if b["status"] == "Saved"),
        "booked_count": sum(1 for b in bookings if b["status"] == "Saved"),
    }


@app.route("/trips/<trip_id>")
@login_required
def trip_detail(trip_id):
    trip = load_trip_or_404(trip_id)
    uid = current_user_oid()
    tab = request.args.get("tab", "overview")
    if tab not in ("overview", "bookings", "expenses", "itinerary"):
        tab = "overview"
    d = get_destination_by_id(str(trip["destination_id"])) or {}
    search_url = url_for("search", destination=d.get("name", ""),
                         check_in=trip["departure_date"].date().isoformat(),
                         check_out=trip["return_date"].date().isoformat(),
                         travelers=trip["travellers"]) if d else None
    return render_template("trip_detail.html", **trip_page_context(
        trip, uid, tab, {"expense_date": date.today().isoformat()}, {}, search_url))


@app.route("/trips/<trip_id>/edit", methods=["GET", "POST"])
@login_required
def trip_edit(trip_id):
    trip = load_trip_or_404(trip_id)
    if trip["status"] != "Planned":
        flash("Only planned trips can be edited.", "warning")
        return redirect(url_for("trip_detail", trip_id=trip["_id"]))

    destinations = [enrich_destination(d) for d in get_all_destinations()]
    errors = {}
    if request.method == "POST":
        form = request.form.to_dict()
        clean, errors = validate_trip(form, date.today(), existing=trip)
        dest = get_destination_by_id(form.get("destination", "")) if form.get("destination") else None
        if not dest or (dest.get("is_active") is False and dest["_id"] != trip["destination_id"]):
            errors["destination"] = "Choose a destination."
        if not errors:
            planned_items = list_itinerary_items(trip["_id"], current_user_oid())
            if any(item["activity_date"].date() < clean["departure_date"] or item["activity_date"].date() > clean["return_date"] for item in planned_items):
                errors["dates"] = "Trip dates cannot exclude an activity already in your itinerary. Update the itinerary first."
        if not errors:
            update_trip(trip["_id"], current_user_oid(), {
                "destination_id": dest["_id"], "departure_date": clean["departure_date"],
                "return_date": clean["return_date"], "travellers": clean["travellers"],
                "total_budget": clean["total_budget"], "notes": clean["notes"],
            })
            flash("Trip updated.", "success")
            return redirect(url_for("trip_detail", trip_id=trip["_id"]))
    else:
        form = {
            "destination": str(trip["destination_id"]),
            "departure_date": trip["departure_date"].date().isoformat(),
            "return_date": trip["return_date"].date().isoformat(),
            "travellers": trip["travellers"],
            "total_budget": f"{trip['total_budget']:.0f}" if float(trip["total_budget"]).is_integer() else trip["total_budget"],
            "notes": trip.get("notes", ""),
        }
    return render_template("trip_form.html", mode="edit", **_trip_form_context(form, errors, destinations, trip))


@app.route("/trips/<trip_id>/cancel", methods=["POST"])
@login_required
def trip_cancel(trip_id):
    trip = load_trip_or_404(trip_id)
    if trip["status"] != "Planned":
        flash("Only planned trips can be cancelled.", "warning")
    else:
        set_trip_status(trip["_id"], current_user_oid(), "Cancelled")
        flash("Trip cancelled. You can restore it any time before its return date.", "info")
    return redirect(url_for("trip_detail", trip_id=trip["_id"]))


@app.route("/trips/<trip_id>/restore", methods=["POST"])
@login_required
def trip_restore(trip_id):
    trip = load_trip_or_404(trip_id)
    if trip["status"] != "Cancelled":
        flash("Only cancelled trips can be restored.", "warning")
    elif trip["return_date"].date() < date.today():
        flash("This trip's return date has passed, so it can't be restored. Create a new trip instead.", "warning")
    else:
        set_trip_status(trip["_id"], current_user_oid(), "Planned")
        flash("Trip restored.", "success")
    return redirect(url_for("trip_detail", trip_id=trip["_id"]))


@app.route("/trips/<trip_id>/delete", methods=["POST"])
@login_required
def trip_delete(trip_id):
    trip = load_trip_or_404(trip_id)
    delete_trip(trip["_id"], current_user_oid())
    flash("Trip deleted with its bookings, expenses and itinerary.", "info")
    return redirect(url_for("trips_list"))


@app.route("/trips/<trip_id>/itinerary", methods=["POST"])
@login_required
def itinerary_add(trip_id):
    trip = load_trip_or_404(trip_id)
    uid = current_user_oid()
    if trip["status"] != "Planned":
        flash("Only planned trips can be changed.", "warning")
        return redirect(url_for("trip_detail", trip_id=trip["_id"], tab="itinerary"))
    form = request.form
    try:
        activity_date = datetime.strptime(form.get("activity_date", ""), "%Y-%m-%d").date()
        start_time = form.get("start_time", "").strip()
        end_time = form.get("end_time", "").strip()
        datetime.strptime(start_time, "%H:%M")
        datetime.strptime(end_time, "%H:%M")
        if activity_date < trip["departure_date"].date() or activity_date > trip["return_date"].date():
            raise ValueError("Choose a date within your trip.")
        if end_time <= start_time:
            raise ValueError("End time must be after start time.")
        activity_name = form.get("activity_name", "").strip()
        if not activity_name or len(activity_name) > 120:
            raise ValueError("Enter an activity name (up to 120 characters).")
        if len(form.get("location", "")) > 120 or len(form.get("notes", "")) > 300:
            raise ValueError("Location must be 120 characters or less and notes 300 or less.")
        if itinerary_time_conflict(trip["_id"], uid, activity_date, start_time, end_time):
            raise ValueError("This time overlaps another activity. Choose a different time.")
    except ValueError as exc:
        flash(str(exc) or "Enter valid activity details.", "warning")
        return redirect(url_for("trip_detail", trip_id=trip["_id"], tab="itinerary"))
    add_itinerary_item(uid, trip["_id"], activity_date, activity_name,
                       form.get("location", ""), start_time, end_time, form.get("notes", ""))
    flash("Activity added to your itinerary.", "success")
    return redirect(url_for("trip_detail", trip_id=trip["_id"], tab="itinerary"))


@app.route("/trips/<trip_id>/itinerary/<item_id>/edit", methods=["POST"])
@login_required
def itinerary_edit(trip_id, item_id):
    trip = load_trip_or_404(trip_id)
    uid = current_user_oid()
    item = next((x for x in list_itinerary_items(trip["_id"], uid) if str(x["_id"]) == item_id), None)
    if not item or trip["status"] != "Planned":
        abort(404)
    form = request.form
    try:
        activity_date = datetime.strptime(form.get("activity_date", ""), "%Y-%m-%d").date()
        start_time, end_time = form.get("start_time", "").strip(), form.get("end_time", "").strip()
        datetime.strptime(start_time, "%H:%M"); datetime.strptime(end_time, "%H:%M")
        if activity_date < trip["departure_date"].date() or activity_date > trip["return_date"].date():
            raise ValueError("Choose a date within your trip.")
        if end_time <= start_time:
            raise ValueError("End time must be after start time.")
        name = form.get("activity_name", "").strip()
        if not name or len(name) > 120:
            raise ValueError("Enter an activity name (up to 120 characters).")
        if len(form.get("location", "")) > 120 or len(form.get("notes", "")) > 300:
            raise ValueError("Location must be 120 characters or less and notes 300 or less.")
        if itinerary_time_conflict(trip["_id"], uid, activity_date, start_time, end_time, item["_id"]):
            raise ValueError("This time overlaps another activity.")
    except ValueError as exc:
        flash(str(exc) or "Enter valid activity details.", "warning")
        return redirect(url_for("trip_detail", trip_id=trip["_id"], tab="itinerary"))
    update_itinerary_item(item_id, uid, trip["_id"], {
        "activity_date": activity_date, "activity_name": name,
        "location": form.get("location", ""), "start_time": start_time,
        "end_time": end_time, "notes": form.get("notes", "")
    })
    flash("Activity updated.", "success")
    return redirect(url_for("trip_detail", trip_id=trip["_id"], tab="itinerary"))


@app.route("/trips/<trip_id>/itinerary/<item_id>/delete", methods=["POST"])
@login_required
def itinerary_delete(trip_id, item_id):
    trip = load_trip_or_404(trip_id)
    if trip["status"] != "Planned":
        flash("Only planned trips can be changed.", "warning")
        return redirect(url_for("trip_detail", trip_id=trip["_id"], tab="itinerary"))
    if not delete_itinerary_item(item_id, current_user_oid(), trip["_id"]):
        abort(404)
    flash("Activity removed.", "info")
    return redirect(url_for("trip_detail", trip_id=trip["_id"], tab="itinerary"))


@app.route("/trips/<trip_id>/expenses", methods=["POST"])
@login_required
def expense_add(trip_id):
    trip = load_trip_or_404(trip_id)
    if trip["status"] == "Cancelled":
        flash("Cancelled trips can't take new expenses. Restore the trip first.", "warning")
        return redirect(url_for("trip_detail", trip_id=trip["_id"]))

    form = request.form.to_dict()
    clean, errors = validate_expense(form, date.today())
    if errors:
        return render_template("trip_detail.html", **trip_page_context(
            trip, current_user_oid(), "expenses", form, errors, None)), 400
    add_expense(current_user_oid(), trip["_id"], clean["category"], clean["amount"], clean["description"], clean["expense_date"])
    flash("Expense added.", "success")
    return redirect(url_for("trip_detail", trip_id=trip["_id"], tab="expenses"))


@app.route("/trips/<trip_id>/expenses/<expense_id>/edit", methods=["GET", "POST"])
@login_required
def expense_edit(trip_id, expense_id):
    trip = load_trip_or_404(trip_id)
    expense = get_expense(expense_id, trip["_id"], current_user_oid())
    if not expense:
        abort(404)
    if expense.get("booking_id"):
        flash("This expense comes from a booking. Cancel the booking to remove it.", "warning")
        return redirect(url_for("trip_detail", trip_id=trip["_id"], tab="bookings"))
    errors = {}
    if request.method == "POST":
        form = request.form.to_dict()
        clean, errors = validate_expense(form, date.today())
        if not errors:
            update_expense(expense["_id"], trip["_id"], current_user_oid(), clean["category"], clean["amount"],
                           clean["description"], clean["expense_date"])
            flash("Expense updated.", "success")
            return redirect(url_for("trip_detail", trip_id=trip["_id"], tab="expenses"))
    else:
        amount = expense["amount"]
        form = {
            "category": expense["category"],
            "amount": f"{amount:.0f}" if float(amount).is_integer() else amount,
            "description": expense.get("description", ""),
            "expense_date": expense["expense_date"].date().isoformat(),
        }
    return render_template("expense_form.html", trip=decorate_trip(trip), expense=expense, form=form, errors=errors,
                           categories=EXPENSE_CATEGORIES), (400 if errors else 200)


@app.route("/trips/<trip_id>/expenses/<expense_id>/delete", methods=["POST"])
@login_required
def expense_delete(trip_id, expense_id):
    trip = load_trip_or_404(trip_id)
    expense = get_expense(expense_id, trip["_id"], current_user_oid())
    if expense and expense.get("booking_id"):
        flash("This expense comes from a booking. Cancel the booking to remove it.", "warning")
        return redirect(url_for("trip_detail", trip_id=trip["_id"], tab="bookings"))
    if delete_expense(to_object_id(expense_id), trip["_id"], current_user_oid()):
        flash("Expense deleted.", "info")
    else:
        abort(404)
    return redirect(url_for("trip_detail", trip_id=trip["_id"], tab="expenses"))



# --- Travel cost comparison (public) -------------------------------------------------------------
@app.route("/compare")
def compare():
    ids = []
    for chunk in request.args.getlist("ids"):
        ids += [part.strip() for part in chunk.split(",") if part.strip()]
    oids = []
    for raw in ids:
        oid = to_object_id(raw)
        if oid is None:
            flash("One of the options you picked could not be found.", "warning")
            return redirect(url_for("destinations_list"))
        if oid not in oids:
            oids.append(oid)
    if not 2 <= len(oids) <= 3:
        flash("Pick 2 or 3 options to compare.", "warning")
        return redirect(url_for("destinations_list"))

    options = get_travel_options_by_ids(oids)
    if len(options) != len(oids):
        flash("One of the options you picked could not be found.", "warning")
        return redirect(url_for("destinations_list"))
    if len({o["destination_id"] for o in options}) > 1:
        flash("Compare options from one destination at a time.", "warning")
        return redirect(url_for("destinations_list"))
    back = url_for("destination_detail", destination_id=options[0]["destination_id"])
    if len({o["type"] for o in options}) > 1:
        flash("Hotels and transport can't be compared with each other. Pick options of one kind.", "warning")
        return redirect(back)

    params = parse_search_args(request.args)
    items = []
    for opt in options:
        o = enrich_option(opt)
        o["kind"] = unit_kind(o["price_unit"])
        qty = estimate_quantity(o, params["nights"], params["travellers"])
        o["estimate_qty"] = qty
        o["estimate_total"] = total_price(o["price_pkr"], qty) if qty else None
        o["estimate_basis"] = {"night": f"{qty} night{'s' if qty != 1 else ''}", "person": f"{qty} traveller{'s' if qty != 1 else ''}",
                               "day": f"{qty} day{'s' if qty != 1 else ''}"}.get(o["kind"]) if qty else None
        items.append(o)

    same_unit = len({o["price_unit"].strip().lower() for o in items}) == 1
    same_class = len({(o.get("category") if o["type"] == "hotel" else o.get("transport_type")) for o in items}) == 1
    if same_unit and same_class:
        items.sort(key=lambda o: o["price_pkr"])
    destination = enrich_destination(get_destination_by_id(str(options[0]["destination_id"])))
    savings = compare_savings(items, quantity_for=lambda o: o["estimate_qty"])
    cheapest_ids = [group["cheapest"]["_id"] for group in savings["groups"]]
    return render_template(
        "compare.html", items=items, option_type=options[0]["type"], same_unit=same_unit,
        cheapest_ids=cheapest_ids, savings=savings,
        destination=destination, back=back, **params,
    )


# --- Add an option to a trip (booking = internal planning record) -------------------------------
def load_option_or_404(option_id):
    option = get_travel_option(option_id)
    if not option:
        abort(404)
    return option


@app.route("/options/<option_id>/add")
@login_required
def option_add(option_id):
    option = load_option_or_404(option_id)
    uid = current_user_oid()
    sync_trip_statuses(uid)
    trips = [decorate_trip(t) for t in get_user_trips(uid, "Planned") if t["destination_id"] == option["destination_id"]]
    if len(trips) == 1:
        return redirect(url_for("booking_new", trip_id=trips[0]["_id"], option=option["_id"]))
    return render_template("option_add.html", option=enrich_option(option), trips=trips,
                           destination=enrich_destination(get_destination_by_id(str(option["destination_id"]))))


@app.route("/trips/<trip_id>/bookings/new", methods=["GET", "POST"])
@login_required
def booking_new(trip_id):
    trip = load_trip_or_404(trip_id)
    option = get_travel_option(request.values.get("option"))
    if not option:
        abort(404)
    if trip["status"] != "Planned":
        flash("Options can only be added to planned trips.", "warning")
        return redirect(url_for("trip_detail", trip_id=trip["_id"]))
    if option["destination_id"] != trip["destination_id"]:
        place = trip["destination"].get("name") or "this trip's destination"
        flash(f"That option is not in {place}, so it can't be added to this trip.", "warning")
        return redirect(url_for("trip_detail", trip_id=trip["_id"]))

    uid = current_user_oid()
    kind = unit_kind(option["price_unit"])
    nights = (trip["return_date"] - trip["departure_date"]).days
    spent = get_trip_budget_summary(trip["_id"], uid)["total"]
    trip["spent"] = spent
    errors = {}

    if request.method == "POST":
        form = request.form.to_dict()
        clean, errors = validate_booking(form, option["type"], kind)
        if not errors:
            create_booking(uid, trip, option, clean["quantity"], clean["nights"], clean["rooms"])
            flash(f"{option['name']} was saved to your trip.", "success")
            after = budget_status(trip["total_budget"], spent + total_price(option["price_pkr"], clean["quantity"]))
            if after["level"] != "ok":
                flash(after["message"], "danger" if after["level"] == "exceeded" else "warning")
            return redirect(url_for("trip_detail", trip_id=trip["_id"], tab="bookings"))
    else:
        form = {k: str(v) for k, v in booking_defaults(option["type"], kind, nights, trip["travellers"]).items()}

    return render_template(
        "booking_form.html", trip=decorate_trip(trip), option=enrich_option(option), kind=kind, form=form, errors=errors,
        quantity_label=QUANTITY_LABELS[kind], spent=spent,
    ), (400 if errors else 200)


# --- Bookings ---------------------------------------------------------------------------------------
@app.route("/bookings")
@login_required
def bookings_list():
    uid = current_user_oid()
    sync_trip_statuses(uid)
    status = request.args.get("status", "")
    if status not in BOOKING_STATUSES:
        status = ""
    all_bookings = get_user_bookings(uid)
    counts = {s: sum(1 for b in all_bookings if b["status"] == s) for s in BOOKING_STATUSES}
    bookings = [b for b in all_bookings if not status or b["status"] == status]
    for b in bookings:
        b["kind"] = unit_kind(b["price_unit"])
        b["quantity_text"] = quantity_text(b["booking_type"], b["kind"], b["price_unit"], b["quantity"], b.get("nights"), b.get("rooms"))
    return render_template("bookings.html", bookings=bookings, counts=counts, total=len(all_bookings), selected_status=status)


def load_booking_or_404(booking_id):
    uid = current_user_oid()
    sync_trip_statuses(uid)
    booking = get_booking(booking_id, uid)
    if not booking:
        abort(404)
    booking["kind"] = unit_kind(booking["price_unit"])
    booking["quantity_text"] = quantity_text(booking["booking_type"], booking["kind"], booking["price_unit"], booking["quantity"],
                                             booking.get("nights"), booking.get("rooms"))
    return booking


@app.route("/bookings/<booking_id>")
@login_required
def booking_detail(booking_id):
    booking = load_booking_or_404(booking_id)
    trip = booking["trip"]
    can_cancel = booking["status"] == "Saved" and trip.get("status") == "Planned"
    return render_template("booking_detail.html", booking=booking, trip=trip, can_cancel=can_cancel)


@app.route("/bookings/<booking_id>/cancel", methods=["POST"])
@login_required
def booking_cancel(booking_id):
    booking = load_booking_or_404(booking_id)
    if booking["status"] != "Saved":
        flash("This booking is already cancelled.", "warning")
    elif booking["trip"].get("status") != "Planned":
        flash("Bookings of completed or cancelled trips can't be changed.", "warning")
    elif cancel_booking(booking["_id"], current_user_oid()):
        flash("Booking cancelled. Its cost was removed from your trip budget.", "info")
    if request.form.get("back") == "trip":
        return redirect(url_for("trip_detail", trip_id=booking["trip_id"], tab="bookings"))
    return redirect(url_for("booking_detail", booking_id=booking["_id"]))


# --- Developer health check (not linked from the UI) ------------------------
@app.route("/health")
@app.route("/health-check")
@app.route("/api/health")
def health_check():
    status = check_db_connection()
    return jsonify({
        "status": "healthy" if status["connected"] else "unhealthy",
        "service": "Travel Mate API",
        "database": status["database"],
        "connected": status["connected"],
        "collections": status["collections"],
        "collection_counts": status["collection_counts"],
        "error": status["error"],
        "timestamp": status["timestamp"],
    }), (200 if status["connected"] else 503)


# --- Error pages ------------------------------------------------------------
def _error_page(code, title, message):
    return render_template("error.html", code=code, title=title, message=message), code


@app.errorhandler(400)
def bad_request(_e):
    return _error_page(400, "That form has expired", "Please go back, reload the page and try again.")


@app.errorhandler(403)
def forbidden(_e):
    return _error_page(403, "You don't have access to this page", "This area is only for Travel Mate administrators.")


@app.errorhandler(404)
def not_found(_e):
    return _error_page(404, "Page not found", "The page you're looking for doesn't exist or has moved.")


@app.errorhandler(405)
def method_not_allowed(_e):
    return _error_page(405, "That action isn't available here", "Please use the buttons on the page instead.")


@app.errorhandler(500)
def server_error(_e):
    return _error_page(500, "Something went wrong", "We hit a problem on our side. Please try again in a moment.")


from admin import admin_bp  # noqa: E402  (registered after the shared helpers above exist)

app.register_blueprint(admin_bp)


if __name__ == "__main__":
    port = int(os.getenv("PORT", 5000))
    debug = os.getenv("FLASK_DEBUG", "False").lower() in ("true", "1", "t")
    print(f"\n * Starting Travel Mate on http://127.0.0.1:{port}\n")
    app.run(host="127.0.0.1", port=port, debug=debug)
