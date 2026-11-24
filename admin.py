"""
admin.py - Admin panel (Flask blueprint, every route needs the 'admin' role)
===========================================================================
/admin                      overview: users, trips, bookings, destinations, popular destinations
/admin/users                list + search, details, activate / deactivate
/admin/destinations         add, edit, hide / show, delete (only when safe)
/admin/options              hotels and transport: add, edit, delete
/admin/bookings             all bookings: view, cancel

Authorization is checked in auth.admin_required against the role stored in MongoDB.
CSRF tokens are enforced for every POST by the application's before_request hook.
"""
from bson import ObjectId
from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from pymongo.errors import DuplicateKeyError

from auth import admin_required, current_user
from db import (
    ADMIN_PAGE_SIZE, BOOKING_STATUSES, admin_cancel_booking, create_destination, create_option, delete_destination,
    delete_option, destination_name_taken, destination_usage, get_admin_overview, get_booking_admin, get_destination_admin,
    get_option_admin, get_user_admin_detail, list_bookings_admin, list_destinations_admin, list_options_admin, list_users,
    option_name_taken, set_destination_active, set_user_active, to_object_id, update_destination, update_option,
)
from forms import TRANSPORT_TYPES, TRANSPORT_UNITS, TRAVEL_STYLE_CHOICES, validate_destination, validate_option
from pricing import HOTEL_CATEGORIES, quantity_text, unit_kind

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


def make_pager(page, total, per_page=ADMIN_PAGE_SIZE):
    pages = max((total + per_page - 1) // per_page, 1)
    page = min(max(page, 1), pages)
    return {"page": page, "pages": pages, "total": total, "has_prev": page > 1, "has_next": page < pages,
            "first": (page - 1) * per_page + 1 if total else 0, "last": min(page * per_page, total)}


def page_number():
    try:
        return max(int(request.args.get("page", 1)), 1)
    except ValueError:
        return 1


def oid_or_404(value):
    oid = to_object_id(value)
    if oid is None:
        abort(404)
    return oid


# --------------------------------------------------------------------------- overview
@admin_bp.route("/")
@admin_required
def overview():
    stats = get_admin_overview()
    most = max((p["trips"] for p in stats["popular"]), default=0)
    chart_rows = [{"name": p["name"], "trips": p["trips"]} for p in stats["popular"]]
    return render_template("admin/overview.html", stats=stats, most=most, chart_rows=chart_rows)


# --------------------------------------------------------------------------- users
@admin_bp.route("/users")
@admin_required
def users():
    q = request.args.get("q", "").strip()
    role = request.args.get("role", "")
    page = page_number()
    items, total = list_users(q, role, page)
    pager = make_pager(page, total)
    if pager["page"] != page:
        items, total = list_users(q, role, pager["page"])
    return render_template("admin/users.html", users=items, pager=pager, q=q, role=role)


@admin_bp.route("/users/<user_id>")
@admin_required
def user_detail(user_id):
    detail = get_user_admin_detail(oid_or_404(user_id))
    if not detail:
        abort(404)
    me = current_user()
    return render_template("admin/user_detail.html", is_self=detail["user"]["_id"] == me["_id"], **detail)


@admin_bp.route("/users/<user_id>/status", methods=["POST"])
@admin_required
def user_status(user_id):
    oid = oid_or_404(user_id)
    detail = get_user_admin_detail(oid)
    if not detail:
        abort(404)
    user, me = detail["user"], current_user()
    action = request.form.get("action")
    if oid == me["_id"]:
        flash("You can't change your own account here.", "warning")
    elif user.get("role") == "admin":
        flash("Admin accounts can't be deactivated here.", "warning")
    elif action == "deactivate":
        set_user_active(oid, False)
        flash(f"{user['name']} was deactivated and can no longer log in.", "info")
    elif action == "activate":
        set_user_active(oid, True)
        flash(f"{user['name']} was reactivated.", "success")
    return redirect(url_for("admin.user_detail", user_id=oid))


# --------------------------------------------------------------------------- destinations
@admin_bp.route("/destinations")
@admin_required
def destinations():
    return render_template("admin/destinations.html", destinations=list_destinations_admin())


def destination_form_values(doc=None):
    if doc is None:
        return {"name": "", "province": "", "country": "Pakistan", "category": "", "description": "", "travel_styles": [],
                "popular_attractions": "", "best_season": "", "image": ""}
    return {"name": doc["name"], "province": doc.get("province", ""), "country": doc.get("country", "Pakistan"),
            "category": doc.get("category", ""), "description": doc.get("description", ""),
            "travel_styles": doc.get("travel_styles", []), "popular_attractions": "\n".join(doc.get("popular_attractions", [])),
            "best_season": doc.get("best_season", ""), "image": doc.get("image", "")}


def destination_form_from_request():
    values = request.form.to_dict()
    values["travel_styles"] = request.form.getlist("travel_styles")
    return values


@admin_bp.route("/destinations/new", methods=["GET", "POST"])
@admin_required
def destination_new():
    errors, values = {}, destination_form_values()
    if request.method == "POST":
        values = destination_form_from_request()
        clean, errors = validate_destination(request.form)
        if "name" not in errors and destination_name_taken(clean["name"]):
            errors["name"] = "A destination with this name already exists."
        if not errors:
            try:
                create_destination(clean)
            except DuplicateKeyError:
                errors["name"] = "A destination with this name already exists."
            else:
                flash(f"{clean['name']} was added.", "success")
                return redirect(url_for("admin.destinations"))
    return render_template("admin/destination_form.html", mode="new", values=values, errors=errors, styles=TRAVEL_STYLE_CHOICES, dest=None), (400 if errors else 200)


@admin_bp.route("/destinations/<dest_id>/edit", methods=["GET", "POST"])
@admin_required
def destination_edit(dest_id):
    dest = get_destination_admin(dest_id)
    if not dest:
        abort(404)
    errors, values = {}, destination_form_values(dest)
    if request.method == "POST":
        values = destination_form_from_request()
        clean, errors = validate_destination(request.form)
        if "name" not in errors and destination_name_taken(clean["name"], exclude_id=dest["_id"]):
            errors["name"] = "A destination with this name already exists."
        if not errors:
            try:
                update_destination(dest["_id"], clean)
            except DuplicateKeyError:
                errors["name"] = "A destination with this name already exists."
            else:
                flash("Destination updated.", "success")
                return redirect(url_for("admin.destinations"))
    return render_template("admin/destination_form.html", mode="edit", values=values, errors=errors, styles=TRAVEL_STYLE_CHOICES, dest=dest), (400 if errors else 200)


@admin_bp.route("/destinations/<dest_id>/visibility", methods=["POST"])
@admin_required
def destination_visibility(dest_id):
    dest = get_destination_admin(dest_id)
    if not dest:
        abort(404)
    show = request.form.get("action") == "show"
    set_destination_active(dest["_id"], show)
    flash(f"{dest['name']} is now {'visible to travellers' if show else 'hidden from travellers'}.", "success" if show else "info")
    return redirect(url_for("admin.destinations"))


@admin_bp.route("/destinations/<dest_id>/delete", methods=["POST"])
@admin_required
def destination_delete(dest_id):
    dest = get_destination_admin(dest_id)
    if not dest:
        abort(404)
    deleted, reason = delete_destination(dest["_id"])
    if deleted:
        flash(f"{dest['name']} and its hotels and transport options were deleted.", "info")
    else:
        flash(f"{dest['name']} can't be deleted because it is used by {reason}. Hide it instead.", "warning")
    return redirect(url_for("admin.destinations"))


# --------------------------------------------------------------------------- travel options
def option_form_values(doc=None, option_type="hotel", destination=""):
    if doc is None:
        return {"destination": destination, "name": "", "price_pkr": "", "rating": "4.0", "description": "", "image": "",
                "category": "", "tier": "", "amenities": "", "transport_type": "", "price_unit": "", "vehicle_type": "",
                "capacity": "", "driver_included": False}
    price = doc["price_pkr"]
    return {"destination": str(doc["destination_id"]), "name": doc["name"], "price_pkr": f"{price:.0f}" if float(price).is_integer() else price,
            "rating": doc.get("rating", ""), "description": doc.get("description", ""), "image": doc.get("image", ""),
            "category": doc.get("category", ""), "tier": doc.get("tier", ""), "amenities": ", ".join(doc.get("amenities", [])),
            "transport_type": doc.get("transport_type", ""), "price_unit": doc.get("price_unit", ""), "vehicle_type": doc.get("vehicle_type", ""),
            "capacity": doc.get("capacity", ""), "driver_included": bool(doc.get("driver_included"))}


@admin_bp.route("/options")
@admin_required
def options():
    dest_filter = request.args.get("destination", "")
    option_type = request.args.get("type", "")
    q = request.args.get("q", "").strip()
    dest_oid = to_object_id(dest_filter) if dest_filter else None
    page = page_number()
    items, total = list_options_admin(dest_oid, option_type, q, page)
    pager = make_pager(page, total)
    if pager["page"] != page:
        items, total = list_options_admin(dest_oid, option_type, q, pager["page"])
    return render_template("admin/options.html", options=items, pager=pager, destinations=list_destinations_admin(),
                           dest_filter=dest_filter if dest_oid else "", option_type=option_type, q=q)


def _save_option(option_type, existing=None):
    """Validate the posted option form. Returns (values, errors, saved_id)."""
    values = request.form.to_dict()
    values["driver_included"] = request.form.get("driver_included") in ("on", "true", "1", "yes")
    clean, errors = validate_option(request.form, option_type)
    dest = get_destination_admin(request.form.get("destination", ""))
    if not dest:
        errors["destination"] = "Choose a destination."
    if not errors and option_name_taken(dest["_id"], option_type, clean["name"], exclude_id=existing["_id"] if existing else None):
        errors["name"] = f"This destination already has a {option_type} with this name."
    if errors:
        return values, errors, None
    fields = dict(clean, destination_id=dest["_id"], destination_name=dest["name"], type=option_type, currency="PKR")
    if existing:
        update_option(existing["_id"], fields)
        return values, errors, existing["_id"]
    return values, errors, create_option(fields)


@admin_bp.route("/options/new", methods=["GET", "POST"])
@admin_required
def option_new():
    option_type = request.values.get("type", "hotel")
    if option_type not in ("hotel", "transport"):
        abort(404)
    errors, values = {}, option_form_values(None, option_type, request.args.get("destination", ""))
    if request.method == "POST":
        values, errors, saved = _save_option(option_type)
        if saved:
            flash(f"{values['name'].strip()} was added.", "success")
            return redirect(url_for("admin.options", destination=request.form.get("destination", ""), type=option_type))
    return render_template("admin/option_form.html", mode="new", otype=option_type, values=values, errors=errors, option=None,
                           destinations=list_destinations_admin(), categories=HOTEL_CATEGORIES, transport_types=TRANSPORT_TYPES,
                           units=TRANSPORT_UNITS), (400 if errors else 200)


@admin_bp.route("/options/<option_id>/edit", methods=["GET", "POST"])
@admin_required
def option_edit(option_id):
    option = get_option_admin(option_id)
    if not option:
        abort(404)
    errors, values = {}, option_form_values(option)
    if request.method == "POST":
        values, errors, saved = _save_option(option["type"], existing=option)
        if saved:
            flash("Travel option updated.", "success")
            return redirect(url_for("admin.options", destination=request.form.get("destination", ""), type=option["type"]))
    return render_template("admin/option_form.html", mode="edit", otype=option["type"], values=values, errors=errors, option=option,
                           destinations=list_destinations_admin(), categories=HOTEL_CATEGORIES, transport_types=TRANSPORT_TYPES,
                           units=TRANSPORT_UNITS), (400 if errors else 200)


@admin_bp.route("/options/<option_id>/delete", methods=["POST"])
@admin_required
def option_delete(option_id):
    option = get_option_admin(option_id)
    if not option:
        abort(404)
    delete_option(option["_id"])
    flash(f"{option['name']} was deleted. Existing bookings keep their saved details.", "info")
    return redirect(url_for("admin.options", destination=option["destination_id"], type=option["type"]))


# --------------------------------------------------------------------------- bookings
def _with_quantity_text(b):
    b.setdefault("user", {})  # the traveller's account may no longer exist
    b["quantity_text"] = quantity_text(b["booking_type"], unit_kind(b["price_unit"]), b["price_unit"], b["quantity"], b.get("nights"), b.get("rooms"))
    return b


@admin_bp.route("/bookings")
@admin_required
def bookings():
    status = request.args.get("status", "")
    if status not in BOOKING_STATUSES:
        status = ""
    q = request.args.get("q", "").strip()
    page = page_number()
    items, total = list_bookings_admin(status, q, page)
    pager = make_pager(page, total)
    if pager["page"] != page:
        items, total = list_bookings_admin(status, q, pager["page"])
    return render_template("admin/bookings.html", bookings=[_with_quantity_text(b) for b in items], pager=pager, status=status, q=q)


@admin_bp.route("/bookings/<booking_id>")
@admin_required
def booking_detail(booking_id):
    booking = get_booking_admin(booking_id)
    if not booking:
        abort(404)
    return render_template("admin/booking_detail.html", booking=_with_quantity_text(booking))


@admin_bp.route("/bookings/<booking_id>/cancel", methods=["POST"])
@admin_required
def booking_cancel(booking_id):
    booking = get_booking_admin(booking_id)
    if not booking:
        abort(404)
    if booking["status"] != "Saved":
        flash("This booking is already cancelled.", "warning")
    elif admin_cancel_booking(booking["_id"]):
        flash("Booking cancelled and its expense was removed from the traveller's trip.", "info")
    return redirect(url_for("admin.booking_detail", booking_id=booking["_id"]))
