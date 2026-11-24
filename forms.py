"""
forms.py - validation of trip and expense forms (pure functions, easy to test)
==============================================================================
Every function returns (clean_values, errors). `errors` maps a field name to a message; an empty
dict means the input is valid.
"""
import math
from datetime import date, datetime, timedelta

import re

from budget import EXPENSE_CATEGORIES
from pricing import HOTEL_CATEGORIES

MAX_TRAVELLERS = 20
MAX_TRIP_DAYS = 60
MAX_TRIP_BUDGET = 50_000_000
MAX_EXPENSE = 10_000_000
MAX_NOTES = 1000
MAX_DESCRIPTION = 200


def parse_date(raw):
    try:
        return datetime.strptime((raw or "").strip(), "%Y-%m-%d").date()
    except ValueError:
        return None


def parse_money(raw):
    """'12,500' -> 12500.0. Returns None for empty, negative, zero, NaN or non-numeric input."""
    text = str(raw or "").replace(",", "").strip()
    if not text:
        return None
    try:
        value = float(text)
    except ValueError:
        return None
    if math.isnan(value) or math.isinf(value) or value <= 0:
        return None
    return round(value, 2)


def validate_trip(form, today, existing=None):
    """
    Validate the create / edit trip form.
    `existing` is the stored trip when editing: an unchanged departure date is accepted even if it is
    already in the past (the trip may be under way), a changed one must not be in the past.
    """
    errors, clean = {}, {}

    departure = parse_date(form.get("departure_date"))
    return_date = parse_date(form.get("return_date"))

    if departure is None:
        errors["departure_date"] = "Choose a valid departure date."
    else:
        unchanged = existing is not None and existing["departure_date"].date() == departure
        if departure < today and not unchanged:
            errors["departure_date"] = "Departure can't be in the past."
    if return_date is None:
        errors["return_date"] = "Choose a valid return date."
    elif departure is not None and "departure_date" not in errors:
        if return_date < departure:
            errors["return_date"] = "Return can't be before departure."
        elif (return_date - departure).days + 1 > MAX_TRIP_DAYS:
            errors["return_date"] = f"Trips are limited to {MAX_TRIP_DAYS} days."
    elif departure is not None and return_date is not None and return_date < departure:
        errors["return_date"] = "Return can't be before departure."
    clean["departure_date"], clean["return_date"] = departure, return_date

    try:
        travellers = int(str(form.get("travellers", "")).strip())
    except ValueError:
        travellers = None
    if travellers is None or not 1 <= travellers <= MAX_TRAVELLERS:
        errors["travellers"] = f"Enter between 1 and {MAX_TRAVELLERS} travellers."
    clean["travellers"] = travellers

    budget = parse_money(form.get("total_budget"))
    if budget is None:
        errors["total_budget"] = "Enter a budget greater than 0."
    elif budget > MAX_TRIP_BUDGET:
        errors["total_budget"] = f"Budget can't be more than PKR {MAX_TRIP_BUDGET:,}."
    clean["total_budget"] = budget

    notes = (form.get("notes") or "").strip()
    if len(notes) > MAX_NOTES:
        errors["notes"] = f"Notes can be at most {MAX_NOTES} characters."
    clean["notes"] = notes

    return clean, errors


def validate_expense(form, today):
    errors, clean = {}, {}

    category = (form.get("category") or "").strip()
    if category not in EXPENSE_CATEGORIES:
        errors["category"] = "Choose a category."
    clean["category"] = category

    amount = parse_money(form.get("amount"))
    if amount is None:
        errors["amount"] = "Enter an amount greater than 0."
    elif amount > MAX_EXPENSE:
        errors["amount"] = f"Amount can't be more than PKR {MAX_EXPENSE:,}."
    clean["amount"] = amount

    description = (form.get("description") or "").strip()
    if len(description) > MAX_DESCRIPTION:
        errors["description"] = f"Description can be at most {MAX_DESCRIPTION} characters."
    clean["description"] = description

    raw_date = (form.get("expense_date") or "").strip()
    expense_date = parse_date(raw_date) if raw_date else today
    if expense_date is None:
        errors["expense_date"] = "Choose a valid date."
    elif expense_date > today + timedelta(days=365) or expense_date < date(2020, 1, 1):
        errors["expense_date"] = "Choose a date within a sensible range."
    clean["expense_date"] = expense_date

    return clean, errors


def _bounded_int(raw, low, high):
    try:
        value = int(str(raw).strip())
    except (TypeError, ValueError):
        return None
    return value if low <= value <= high else None


def validate_booking(form, option_type, kind):
    """Validate the 'add to trip' form. Hotels: nights + rooms. Everything else: one quantity."""
    errors, clean = {}, {}
    if option_type == "hotel":
        nights = _bounded_int(form.get("nights"), 1, MAX_TRIP_DAYS // 2)
        rooms = _bounded_int(form.get("rooms"), 1, 10)
        if nights is None:
            errors["nights"] = f"Enter between 1 and {MAX_TRIP_DAYS // 2} nights."
        if rooms is None:
            errors["rooms"] = "Enter between 1 and 10 rooms."
        clean.update(nights=nights, rooms=rooms)
        clean["quantity"] = nights * rooms if nights and rooms else None
    else:
        limits = {"person": (1, MAX_TRAVELLERS, "travellers"), "day": (1, MAX_TRIP_DAYS, "days"), "flat": (1, 20, "units")}
        low, high, label = limits.get(kind, limits["flat"])
        quantity = _bounded_int(form.get("quantity"), low, high)
        if quantity is None:
            errors["quantity"] = f"Enter between {low} and {high} {label}."
        clean.update(nights=None, rooms=None, quantity=quantity)
    return clean, errors


# ---------------------------------------------------------------------------------------------
# Admin forms
# ---------------------------------------------------------------------------------------------
TRAVEL_STYLE_CHOICES = ["Adventure", "Nature", "Culture & Heritage", "Relaxation", "Family"]
TRANSPORT_TYPES = ["Flight", "Bus", "Jeep / 4x4", "Van", "Private Car", "Cab", "Public Transit", "Boat", "Chairlift", "Other"]
TRANSPORT_UNITS = ["per day", "per ticket", "per ticket (one way)", "per seat", "per trip", "per excursion", "round trip"]
MAX_OPTION_PRICE = 10_000_000

_IMAGE_URL = re.compile(r"^https://[^\s<>\"']+$")
_IMAGE_PATH = re.compile(r"^/static/images/[\w.\-]+\.(jpg|jpeg|png|webp|svg)$", re.IGNORECASE)


def _values(form, key):
    """All values of a (possibly repeated) form field, for dicts and for werkzeug MultiDicts alike."""
    if hasattr(form, "getlist"):
        return form.getlist(key)
    value = form.get(key)
    return value if isinstance(value, list) else ([value] if value else [])


def _split_list(raw, max_items, max_len):
    items, seen = [], set()
    for part in re.split(r"[\n,]", raw or ""):
        part = part.strip()
        if part and part.lower() not in seen:
            seen.add(part.lower())
            items.append(part)
    too_many = len(items) > max_items
    too_long = any(len(i) > max_len for i in items)
    return items, too_many, too_long


def validate_image(value):
    """An https:// link or a file inside static/images/ (or empty). Anything else, such as javascript:, is refused."""
    value = (value or "").strip()
    if not value:
        return "", None
    if _IMAGE_URL.match(value) or _IMAGE_PATH.match(value):
        return value, None
    return value, "Use an https:// link or a path like /static/images/photo.jpg."


def validate_destination(form):
    errors, clean = {}, {}

    name = (form.get("name") or "").strip()
    if not 2 <= len(name) <= 60:
        errors["name"] = "Enter a name of 2 to 60 characters."
    clean["name"] = name

    province = (form.get("province") or "").strip()
    if not 2 <= len(province) <= 60:
        errors["province"] = "Enter the region or province (2 to 60 characters)."
    clean["province"] = province

    country = (form.get("country") or "").strip() or "Pakistan"
    if len(country) > 60:
        errors["country"] = "Country can be at most 60 characters."
    clean["country"] = country

    category = (form.get("category") or "").strip()
    if len(category) > 60:
        errors["category"] = "Category can be at most 60 characters."
    clean["category"] = category

    description = (form.get("description") or "").strip()
    if not 20 <= len(description) <= 1000:
        errors["description"] = "Write a description of 20 to 1000 characters."
    clean["description"] = description

    styles = [s for s in _values(form, "travel_styles") if s in TRAVEL_STYLE_CHOICES]
    if not styles:
        errors["travel_styles"] = "Choose at least one travel style."
    clean["travel_styles"] = [s for s in TRAVEL_STYLE_CHOICES if s in styles]

    attractions, too_many, too_long = _split_list(form.get("popular_attractions"), 12, 80)
    if too_many or too_long:
        errors["popular_attractions"] = "Use at most 12 attractions of up to 80 characters each."
    clean["popular_attractions"] = attractions

    season = (form.get("best_season") or "").strip()
    if not 2 <= len(season) <= 80:
        errors["best_season"] = "Enter the best time to visit (2 to 80 characters)."
    clean["best_season"] = season

    image, image_error = validate_image(form.get("image"))
    if image_error:
        errors["image"] = image_error
    clean["image"] = image
    return clean, errors


def validate_option(form, option_type):
    """Admin form for a hotel or a transport option."""
    errors, clean = {}, {}

    name = (form.get("name") or "").strip()
    if not 2 <= len(name) <= 80:
        errors["name"] = "Enter a name of 2 to 80 characters."
    clean["name"] = name

    price = parse_money(form.get("price_pkr"))
    if price is None:
        errors["price_pkr"] = "Enter a price greater than 0."
    elif price > MAX_OPTION_PRICE:
        errors["price_pkr"] = f"Price can't be more than PKR {MAX_OPTION_PRICE:,}."
    clean["price_pkr"] = price

    try:
        rating = round(float(str(form.get("rating", "")).strip() or 4.0), 1)
    except ValueError:
        rating = None
    if rating is None or not 0 <= rating <= 5:
        errors["rating"] = "Enter a rating between 0 and 5."
    clean["rating"] = rating

    description = (form.get("description") or "").strip()
    if len(description) > 500:
        errors["description"] = "Description can be at most 500 characters."
    clean["description"] = description

    image, image_error = validate_image(form.get("image"))
    if image_error:
        errors["image"] = image_error
    clean["image"] = image

    if option_type == "hotel":
        category = (form.get("category") or "").strip()
        if category not in HOTEL_CATEGORIES:
            errors["category"] = "Choose Budget, Mid-range or Luxury."
        clean["category"] = category
        tier = (form.get("tier") or "").strip()
        if len(tier) > 60:
            errors["tier"] = "Hotel type can be at most 60 characters."
        clean["tier"] = tier or category
        amenities, too_many, too_long = _split_list(form.get("amenities"), 8, 40)
        if too_many or too_long:
            errors["amenities"] = "Use at most 8 amenities of up to 40 characters each."
        clean["amenities"] = amenities
        clean["price_unit"] = "per night"
    else:
        ttype = (form.get("transport_type") or "").strip()
        if ttype not in TRANSPORT_TYPES:
            errors["transport_type"] = "Choose a transport type."
        clean["transport_type"] = ttype
        unit = (form.get("price_unit") or "").strip()
        if unit not in TRANSPORT_UNITS:
            errors["price_unit"] = "Choose how the price is charged."
        clean["price_unit"] = unit
        vehicle = (form.get("vehicle_type") or "").strip()
        if len(vehicle) > 60:
            errors["vehicle_type"] = "Vehicle can be at most 60 characters."
        clean["vehicle_type"] = vehicle or ttype
        capacity = (form.get("capacity") or "").strip()
        if len(capacity) > 40:
            errors["capacity"] = "Capacity can be at most 40 characters."
        clean["capacity"] = capacity
        clean["driver_included"] = form.get("driver_included") in ("on", "true", "1", "yes")
    return clean, errors
