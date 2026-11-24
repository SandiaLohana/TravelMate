"""
pricing.py - price units, categories, totals and like-for-like savings (pure functions)
=======================================================================================

Rules used by the Travel Cost Comparison and by bookings:

* Hotels and transport are NEVER compared with each other.
* A saving is only calculated between options with the SAME price unit AND the SAME category
  (hotel category: Budget / Mid-range / Luxury; transport type: Bus, Jeep / 4x4, ...).
* Totals depend on the unit: per night -> nights (x rooms), per ticket / seat -> travellers,
  per day -> days, anything else (per trip, per excursion, round trip) -> a flat quantity.
* All prices are indicative demo prices in PKR.
"""
from collections import OrderedDict

HOTEL_CATEGORIES = ("Budget", "Mid-range", "Luxury")

QUANTITY_LABELS = {"night": "Nights", "person": "Travellers", "day": "Days", "flat": "Quantity"}


def hotel_category(tier):
    """Normalise the free-text hotel tier ('5-Star Luxury', 'Budget Guest House', ...) to 3 categories."""
    t = (tier or "").lower()
    if "luxury" in t or "5-star" in t:
        return "Luxury"
    if "budget" in t or "economy" in t:
        return "Budget"
    return "Mid-range"


def transport_type(vehicle_type):
    """Normalise a vehicle description ('SUV 4WD', 'Express Luxury Bus', ...) to a comparable transport type."""
    v = (vehicle_type or "").lower()
    rules = (
        (("flight",), "Flight"),
        (("chairlift", "cable"), "Chairlift"),
        (("boat", "cruise"), "Boat"),
        (("public", "transit"), "Public Transit"),
        (("bus", "coach"), "Bus"),
        (("jeep", "4wd", "suv", "4x4"), "Jeep / 4x4"),
        (("van",), "Van"),
        (("cab", "shuttle", "taxi"), "Cab"),
        (("sedan", "hatchback", "car"), "Private Car"),
    )
    for words, label in rules:
        if any(w in v for w in words):
            return label
    return (vehicle_type or "Other").strip().title() or "Other"


def unit_kind(price_unit):
    """night | person | day | flat"""
    u = (price_unit or "").strip().lower()
    if "night" in u:
        return "night"
    if u.startswith(("per ticket", "per seat", "per person")):
        return "person"
    if "day" in u:
        return "day"
    return "flat"


def option_class(option):
    """The category used to decide whether two options are comparable."""
    return option.get("category") if option.get("type") == "hotel" else option.get("transport_type")


def total_price(price, quantity):
    return round(float(price) * int(quantity), 2)


def booking_defaults(option_type, kind, trip_nights, trip_travellers):
    """Sensible starting values for the booking form, taken from the trip."""
    if option_type == "hotel":
        return {"nights": max(int(trip_nights), 1), "rooms": 1}
    if kind == "person":
        return {"quantity": int(trip_travellers)}
    if kind == "day":
        return {"quantity": int(trip_nights) + 1}
    return {"quantity": 1}


def quantity_text(option_type, kind, unit, quantity, nights=None, rooms=None):
    """Human readable breakdown: '3 nights x 1 room', '2 travellers', '5 days', '1 (per trip)'."""
    if option_type == "hotel":
        n, r = int(nights or 1), int(rooms or 1)
        return f"{n} night{'s' if n != 1 else ''} × {r} room{'s' if r != 1 else ''}"
    q = int(quantity)
    if kind == "person":
        return f"{q} traveller{'s' if q != 1 else ''}"
    if kind == "day":
        return f"{q} day{'s' if q != 1 else ''}"
    return f"{q} ({unit})"


def estimate_quantity(option, nights, travellers):
    """
    Quantity used to show an estimated total in listings and in the comparison.
    Returns None when it can't be known (for example per-day prices without dates).
    """
    kind = unit_kind(option.get("price_unit"))
    if kind == "night":
        return nights or None
    if kind == "person":
        return travellers or None
    if kind == "day":
        return (nights + 1) if nights is not None else None
    return None


def compare_savings(options, quantity_for=None):
    """
    Like-for-like savings between 2-3 options of the same type.

    Returns {"groups": [...], "reason": str or None, "skipped": [options left out of every group]}. A group exists only for options that share
    the same price unit and the same category; the cheapest option is compared with each of the others.
    """
    buckets = OrderedDict()
    for o in options:
        key = (o.get("type"), (o.get("price_unit") or "").strip().lower(), option_class(o))
        buckets.setdefault(key, []).append(o)

    groups = []
    for (otype, unit, klass), members in buckets.items():
        if len(members) < 2:
            continue
        ordered = sorted(members, key=lambda o: o["price_pkr"])
        cheapest = ordered[0]
        qty = quantity_for(cheapest) if quantity_for else None
        others = []
        for other in ordered[1:]:
            diff = round(other["price_pkr"] - cheapest["price_pkr"], 2)
            if diff <= 0:
                continue
            others.append({
                "option": other,
                "per_unit": diff,
                "percent": round(diff * 100 / other["price_pkr"], 1),
                "total": round(diff * qty, 2) if qty else None,
            })
        if others:
            groups.append({"unit": cheapest.get("price_unit"), "class": klass, "cheapest": cheapest,
                           "others": others, "quantity": qty})

    grouped = {id(g_opt) for g in groups for g_opt in [g["cheapest"]] + [x["option"] for x in g["others"]]}
    skipped = [o for o in options if id(o) not in grouped] if groups else []

    reason = None
    if not groups:
        units = sorted({(o.get("price_unit") or "").strip() for o in options})
        classes = sorted({str(option_class(o)) for o in options})
        if len(units) > 1:
            reason = f"These prices use different units ({' and '.join(units)}), so they can't be compared fairly."
        elif len(classes) > 1:
            reason = f"These are different categories ({' and '.join(classes)}), so no saving is calculated."
        else:
            reason = "These options cost the same, so there is nothing to save."
    return {"groups": groups, "reason": reason, "skipped": skipped}
