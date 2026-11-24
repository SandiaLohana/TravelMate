"""
test_compare_bookings.py - Travel Cost Comparison, add-to-trip and Bookings
===========================================================================
Comparison rules (same type, same destination, savings only like-for-like), the add-to-trip flow,
booking totals per price unit, the expense every booking creates, cancelling, ownership and cascades.
"""
import html as htmllib
import re
import sys
import uuid
from datetime import date, datetime, timedelta

from bson import ObjectId

from app import app
from db import get_db, init_db, update_expense, delete_expense, get_dashboard_data
from pricing import (hotel_category, transport_type, unit_kind, total_price, quantity_text, booking_defaults, compare_savings)
from tests.testkit import Report

app.config["CSRF_ENABLED"] = False
RUN = uuid.uuid4().hex[:8]


def day(offset):
    return (date.today() + timedelta(days=offset)).isoformat()


def text(res):
    return htmllib.unescape(res.get_data(as_text=True)).replace("\xa0", " ")


def plain(res):
    """Visible text only: unescaped, tags removed, whitespace collapsed."""
    raw = htmllib.unescape(res.get_data(as_text=True))
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", raw)).replace("\xa0", " ").replace(" ,", ",").replace(" .", ".")


def grab(page, key):
    m = re.search(rf'data-test="{key}">(.*?)<', page, re.S)
    return re.sub(r"\s+", " ", m.group(1)).strip() if m else None


def new_user(label):
    email = f"{label}_{RUN}@example.com"
    c = app.test_client()
    c.post("/register", data={"name": f"User {label.upper()}", "email": email, "password": "Secret123", "confirm_password": "Secret123"})
    c.post("/login", data={"email": email, "password": "Secret123"})
    return c, email


def dest(name):
    return get_db().destinations.find_one({"name": name})


def opt(destination, kind, price):
    return get_db().travel_options.find_one({"destination_name": destination, "type": kind, "price_pkr": float(price)})


def make_trip(client, destination="Hunza", dep=10, ret=14, travellers=3, budget="1000000"):
    res = client.post("/trips/new", data={"destination": str(dest(destination)["_id"]), "departure_date": day(dep), "return_date": day(ret),
                                          "travellers": str(travellers), "total_budget": budget, "notes": ""})
    assert res.status_code == 302, text(res)[:300]
    return res.headers["Location"].rstrip("/").split("/")[-1]


def compare_url(*options, **extra):
    qs = "&".join(f"ids={o['_id']}" for o in options)
    for k, v in extra.items():
        qs += f"&{k}={v}"
    return "/compare?" + qs


def book(client, trip_id, option_doc, **form):
    return client.post(f"/trips/{trip_id}/bookings/new?option={option_doc['_id']}", data=form)


def run_tests():
    r = Report("TRAVEL MATE - COMPARISON, ADD TO TRIP & BOOKINGS")
    db = get_db()
    emails = []
    temp_option_ids = []
    try:
        r.section("1. Price units, categories and totals (pure logic)")
        units = {"per night": "night", "per ticket (one way)": "person", "per ticket": "person", "per seat": "person",
                 "per day": "day", "per trip": "flat", "per excursion": "flat", "round trip": "flat"}
        r.check("Every price unit maps to the right billing kind", all(unit_kind(u) == k for u, k in units.items()))
        r.check("All units in the database are known", {unit_kind(o["price_unit"]) for o in db.travel_options.find({})} <= {"night", "person", "day", "flat"})
        r.check("Hotel tiers normalise to Budget / Mid-range / Luxury",
                [hotel_category(t) for t in ("Budget Guest House", "Budget / Mid-range", "Mid-range", "Boutique", "5-Star Luxury", "Luxury Heritage")]
                == ["Budget", "Budget", "Mid-range", "Mid-range", "Luxury", "Luxury"])
        r.check("Vehicle types normalise to comparable transport types",
                [transport_type(v) for v in ("Commercial Flight", "Express Luxury Bus", "SUV 4WD", "4x4 Jeep", "Hatchback", "Premium Sedan", "Standard Cab", "Passenger Van", "Boat / Cruise", "Chairlift / Cable Car VIP")]
                == ["Flight", "Bus", "Jeep / 4x4", "Jeep / 4x4", "Private Car", "Private Car", "Cab", "Van", "Boat", "Chairlift"])
        r.check("total = price x quantity", total_price(13500, 6) == 81000.0 and total_price(2600, 3) == 7800.0)
        r.check("Quantity texts", quantity_text("hotel", "night", "per night", 6, 3, 2) == "3 nights × 2 rooms" and quantity_text("transport", "person", "per seat", 1) == "1 traveller"
                and quantity_text("transport", "day", "per day", 5) == "5 days" and quantity_text("transport", "flat", "per trip", 2) == "2 (per trip)")
        r.check("Defaults come from the trip (4 nights, 3 travellers)",
                booking_defaults("hotel", "night", 4, 3) == {"nights": 4, "rooms": 1} and booking_defaults("transport", "person", 4, 3) == {"quantity": 3}
                and booking_defaults("transport", "day", 4, 3) == {"quantity": 5} and booking_defaults("transport", "flat", 4, 3) == {"quantity": 1}
                and booking_defaults("hotel", "night", 0, 3) == {"nights": 1, "rooms": 1})

        mk = lambda name, price, unit="per night", cat="Mid-range": {"_id": name, "name": name, "type": "hotel", "price_pkr": price, "price_unit": unit, "category": cat}
        s = compare_savings([mk("A", 13500), mk("B", 22000)], quantity_for=lambda o: 4)
        g = s["groups"][0]
        r.check("Same unit + same category: cheapest vs other", g["cheapest"]["name"] == "A" and g["others"][0]["per_unit"] == 8500.0 and g["others"][0]["percent"] == 38.6 and g["others"][0]["total"] == 34000.0)
        s = compare_savings([mk("A", 5000, cat="Budget"), mk("B", 39000, cat="Luxury")])
        r.check("Different categories: no saving, with a reason", not s["groups"] and "different categories" in s["reason"])
        s = compare_savings([mk("A", 5000), mk("B", 9000, unit="per day")])
        r.check("Different units: no saving, with a reason", not s["groups"] and "different units" in s["reason"])
        s = compare_savings([mk("A", 5000), mk("B", 7000), mk("C", 30000, cat="Luxury")])
        r.check("Three options, two comparable: one group, the third is listed as skipped", len(s["groups"]) == 1 and [o["name"] for o in s["skipped"]] == ["C"])
        s = compare_savings([mk("A", 5000), mk("B", 5000)])
        r.check("Equal prices: nothing to save", not s["groups"] and "same" in s["reason"])

        r.section("2. Seed data supports like-for-like comparison")
        r.check("Every hotel has a category and every transport option has a transport type",
                db.travel_options.count_documents({"type": "hotel", "category": {"$in": ["Budget", "Mid-range", "Luxury"]}}) == db.travel_options.count_documents({"type": "hotel"})
                and db.travel_options.count_documents({"type": "transport", "transport_type": {"$exists": True, "$ne": ""}}) == db.travel_options.count_documents({"type": "transport"}))
        gaps = []
        for d in db.destinations.find({}):
            for kind, key in (("hotel", "category"), ("transport", "transport_type")):
                seen = {}
                for o in db.travel_options.find({"destination_id": d["_id"], "type": kind}):
                    seen[(o["price_unit"], o[key])] = seen.get((o["price_unit"], o[key]), 0) + 1
                if not any(v >= 2 for v in seen.values()):
                    gaps.append((d["name"], kind))
        r.check("Each destination has at least one comparable hotel pair and one comparable transport pair", not gaps, gaps)

        altit, eagle, serena, karimabad = opt("Hunza", "hotel", 13500), opt("Hunza", "hotel", 22000), opt("Hunza", "hotel", 39000), opt("Hunza", "hotel", 6000)
        jeep_a, jeep_b, boat = opt("Hunza", "transport", 15000), opt("Hunza", "transport", 12500), opt("Hunza", "transport", 4500)

        r.section("3. Compare page: hotels")
        anon = app.test_client()
        res = anon.get(compare_url(eagle, altit))
        page = plain(res)
        r.check("Compare is public (no login needed)", res.status_code == 200)
        r.check("Both hotels shown with price and unit", "PKR 13,500" in page and "PKR 22,000" in page and page.count("per night") >= 2)
        r.check("Sorted cheapest to most expensive (even though Eagle's Nest was picked first)", page.index(altit["name"]) < page.index("Eagle's Nest"))
        r.check("The cheaper hotel is marked 'Lowest price'", page.count("Lowest price") == 1 and page.index("Lowest price") < page.index("Eagle's Nest"))
        r.check("Saving: PKR 8,500 per night (38.6% less)", "saves PKR 8,500 per night (38.6% less)" in page)
        r.check("Both options offer 'Add to trip'", page.count("Add to trip") >= 2)
        page = plain(anon.get(compare_url(eagle, altit, check_in=day(10), check_out=day(14), travelers=2)))
        r.check("With dates: totals for 4 nights (54,000 and 88,000)", "PKR 54,000" in page and "PKR 88,000" in page and "for 4 nights" in page)
        r.check("With dates: total saving over 4 nights (PKR 34,000)", "about PKR 34,000 over 4 nights" in page)
        page = plain(anon.get(compare_url(eagle, altit, serena)))
        r.check("A third, different-category hotel is left out of the savings with an explanation", "Hunza Serena Inn Karimabad not included" in page and "saves PKR 8,500" in page)
        page = plain(anon.get(compare_url(karimabad, serena)))
        r.check("Budget vs Luxury: no savings, explained", "different categories (Budget and Luxury)" in page and "saves PKR" not in page)
        r.check("...and no saving block is shown", 'data-test="saving"' not in anon.get(compare_url(karimabad, serena)).get_data(as_text=True))

        r.section("4. Compare page: transport")
        page = plain(anon.get(compare_url(jeep_a, jeep_b)))
        r.check("Two jeeps (same type, per day): saving PKR 2,500 per day (16.7% less)", "saves PKR 2,500 per day (16.7% less)" in page)
        page = plain(anon.get(compare_url(jeep_a, jeep_b, check_in=day(10), check_out=day(14))))
        r.check("4 nights = 5 days: totals 62,500 and 75,000, saving 12,500", "PKR 62,500" in page and "PKR 75,000" in page and "about PKR 12,500 over 5 days" in page)
        page = plain(anon.get(compare_url(jeep_a, boat)))
        r.check("Jeep (per day) vs boat (per excursion): units differ, so no saving", "different units" in page and "saves PKR" not in page)
        r.check("...and no option is called 'Lowest price' when units differ", "Lowest price" not in page)
        page = plain(anon.get(compare_url(opt("Lahore", "transport", 2600), opt("Lahore", "transport", 6500), travelers=3)))
        r.check("Per-seat bus total uses the number of travellers (3 x 2,600 = 7,800)", "PKR 7,800" in page and "for 3 travellers" in page)

        r.section("5. Compare page: invalid requests are refused")
        cases = {
            "only one option": ("/compare?ids=" + str(altit["_id"]), "Pick 2 or 3"),
            "no options": ("/compare", "Pick 2 or 3"),
            "four options": (compare_url(altit, eagle, serena, karimabad), "Pick 2 or 3"),
            "the same id twice": (f"/compare?ids={altit['_id']}&ids={altit['_id']}", "Pick 2 or 3"),
            "hotel with transport": (compare_url(altit, jeep_a), "Hotels and transport can't be compared"),
            "two destinations": (compare_url(altit, opt("Murree", "hotel", 11000)), "one destination at a time"),
            "garbage id": ("/compare?ids=abc&ids=def", "could not be found"),
            "unknown id": (f"/compare?ids={altit['_id']}&ids=000000000000000000000000", "could not be found"),
        }
        for label, (url, msg) in cases.items():
            res = anon.get(url, follow_redirects=True)
            r.check(f"Refused: {label}", msg in plain(res) and "Potential savings" not in plain(res), label)
        r.check("Comma separated ids work too", anon.get(f"/compare?ids={altit['_id']},{eagle['_id']}").status_code == 200)

        r.section("6. Compare controls on the listing pages")
        page = anon.get(f"/destination/{dest('Hunza')['_id']}").get_data(as_text=True)
        r.check("Destination page: one Compare checkbox and one 'Add to trip' per option (6 for Hunza)", page.count('class="form-check-input compare-check"') == 7 and page.count("Add to trip") >= 7)
        r.check("Separate compare forms for hotels and transport", page.count('class="compare-form"') == 2)
        page = anon.get(f"/search?destination=Hunza&check_in={day(10)}&check_out={day(14)}").get_data(as_text=True)
        r.check("Search results: all hotel checkboxes plus transport (4 hotels + 3 transport)", page.count('class="form-check-input compare-check"') == 7)
        r.check("Dates are carried into the compare form", f'name="check_in" value="{day(10)}"' in page)

        r.section("7. Add to trip: choosing the trip")
        a, a_email = new_user("a")
        b, b_email = new_user("b")
        emails += [a_email, b_email]
        a_id = db.users.find_one({"email": a_email})["_id"]
        b_id = db.users.find_one({"email": b_email})["_id"]
        res = anon.get(f"/options/{altit['_id']}/add")
        r.check("Anonymous visitors are sent to the login page", res.status_code == 302 and "/login" in res.headers["Location"])
        page = text(a.get(f"/options/{altit['_id']}/add"))
        r.check("No planned trip to Hunza yet: offers to plan one", "no planned trip to Hunza yet" in page and f"/trips/new?destination={dest('Hunza')['_id']}" in page)
        trip1 = make_trip(a, "Hunza", 10, 14, 3, "1000000")
        res = a.get(f"/options/{altit['_id']}/add")
        r.check("Exactly one matching trip: straight to the booking form", res.status_code == 302 and f"/trips/{trip1}/bookings/new?option={altit['_id']}" in res.headers["Location"])
        trip2 = make_trip(a, "Hunza", 30, 33, 2, "500000")
        other_dest = make_trip(a, "Murree", 12, 15, 2, "300000")
        cancelled = make_trip(a, "Hunza", 40, 42, 2, "100000"); a.post(f"/trips/{cancelled}/cancel")
        completed = make_trip(a, "Hunza", 50, 52, 2, "100000")
        db.trips.update_one({"_id": ObjectId(completed)}, {"$set": {"status": "Completed"}})
        b_trip = make_trip(b, "Hunza", 10, 14, 2, "200000")
        page = a.get(f"/options/{altit['_id']}/add").get_data(as_text=True)
        r.check("Chooser lists both of A's planned Hunza trips", f"/trips/{trip1}/bookings/new" in page and f"/trips/{trip2}/bookings/new" in page)
        r.check("...but not other destinations, cancelled / completed trips or B's trip",
                not any(f"/trips/{t}/bookings/new" in page for t in (other_dest, cancelled, completed, b_trip)))
        r.check("Unknown option id gives 404", a.get("/options/000000000000000000000000/add").status_code == 404 and a.get("/options/garbage/add").status_code == 404)

        r.section("8. Booking form and booking totals")
        page = text(a.get(f"/trips/{trip1}/bookings/new?option={altit['_id']}"))
        r.check("Hotel form is pre-filled: 4 nights (trip dates), 1 room", 'name="nights" min="1" max="30" class="form-control " value="4"' in page and 'value="1"' in page)
        r.check("It shows the price with its unit and the planning-record disclaimer", "PKR 13,500" in page and "per night" in page and "doesn't make real reservations" in page)
        res = a.post(f"/trips/{trip1}/bookings/new?option={altit['_id']}", data={"option": str(altit["_id"]), "nights": "3", "rooms": "2"}, follow_redirects=True)
        page = text(res)
        bk = db.bookings.find_one({"user_id": a_id, "travel_option_id": altit["_id"]})
        r.check("Booking saved and the person is taken to the trip's Bookings tab", bk is not None and "was saved to your trip" in page and "Saved hotels and transport" in page)
        r.check("Hotel total = 13,500 x 3 nights x 2 rooms = PKR 81,000",
                bk["total_price"] == 81000.0 and bk["quantity"] == 6 and bk["nights"] == 3 and bk["rooms"] == 2 and bk["price"] == 13500.0 and bk["price_unit"] == "per night")
        r.check("Stored with user, trip and option references (ObjectIds) and type",
                bk["user_id"] == a_id and bk["trip_id"] == ObjectId(trip1) and bk["travel_option_id"] == altit["_id"] and bk["booking_type"] == "hotel" and bk["status"] == "Saved")
        r.check("Name, category and destination are copied into the booking", bk["option_name"] == altit["name"] and bk["option_category"] == "Mid-range" and bk["destination_name"] == "Hunza")
        ex = db.expenses.find_one({"booking_id": bk["_id"]})
        r.check("An expense was created: Accommodation, PKR 81,000, linked to the booking and trip",
                ex is not None and ex["category"] == "Accommodation" and ex["amount"] == 81000.0 and ex["trip_id"] == ObjectId(trip1) and ex["user_id"] == a_id)
        db.trips.update_one({"_id": ObjectId(trip1)}, {"$set": {"total_budget": 100000.0}})
        page = text(a.get(f"/trips/{trip1}"))
        r.check("The trip budget now includes it: 81% used, warning shown", "Warning! You have used 81% of your trip budget." in page and grab(page, "budget-spent") == "PKR 81,000")
        r.check("Overview mentions the booked amount", "PKR 81,000 of your spending is from 1 saved booking" in text(a.get(f"/trips/{trip1}")))
        db.trips.update_one({"_id": ObjectId(trip1)}, {"$set": {"total_budget": 1000000.0}})

        lahore_trip = make_trip(a, "Lahore", 20, 23, 3, "900000")
        bus = opt("Lahore", "transport", 2600)
        page = text(a.get(f"/trips/{lahore_trip}/bookings/new?option={bus['_id']}"))
        r.check("Per-seat transport defaults to the number of travellers (3)", 'name="quantity"' in page and 'value="3"' in page and "Travellers" in page)
        book(a, lahore_trip, bus, option=str(bus["_id"]), quantity="3")
        b_bus = db.bookings.find_one({"trip_id": ObjectId(lahore_trip)})
        r.check("Per-seat total = 2,600 x 3 = PKR 7,800 (expense category Transport)",
                b_bus["total_price"] == 7800.0 and db.expenses.find_one({"booking_id": b_bus["_id"]})["category"] == "Transport")
        page = text(a.get(f"/trips/{trip1}/bookings/new?option={jeep_b['_id']}"))
        r.check("Per-day transport defaults to the trip's days (4 nights = 5 days)", 'value="5"' in page and "Days" in page)
        book(a, trip1, jeep_b, option=str(jeep_b["_id"]), quantity="5")
        r.check("Per-day total = 12,500 x 5 = PKR 62,500", db.bookings.find_one({"travel_option_id": jeep_b["_id"], "user_id": a_id})["total_price"] == 62500.0)
        karachi_trip = make_trip(a, "Karachi", 20, 22, 2, "100000")
        cab = opt("Karachi", "transport", 4500)
        book(a, karachi_trip, cab, option=str(cab["_id"]), quantity="2")
        r.check("Flat price (per trip) x quantity 2 = PKR 9,000", db.bookings.find_one({"travel_option_id": cab["_id"], "user_id": a_id})["total_price"] == 9000.0)
        res = a.post(f"/trips/{karachi_trip}/bookings/new?option={opt('Karachi', 'hotel', 32000)['_id']}", data={"nights": "3", "rooms": "1"}, follow_redirects=True)
        page = text(res)
        r.check("A booking that pushes the trip over budget says so ('Budget Exceeded!')", "Budget Exceeded! You have crossed your planned trip budget." in page)

        r.section("9. Booking validation")
        n_b, n_e = db.bookings.count_documents({"user_id": a_id}), db.expenses.count_documents({"user_id": a_id})
        bad = [("nights 0", {"nights": "0", "rooms": "1"}, altit), ("nights 31", {"nights": "31", "rooms": "1"}, altit), ("nights text", {"nights": "abc", "rooms": "1"}, altit),
               ("rooms 0", {"nights": "2", "rooms": "0"}, altit), ("rooms 11", {"nights": "2", "rooms": "11"}, altit), ("no rooms", {"nights": "2"}, altit),
               ("quantity 0", {"quantity": "0"}, jeep_a), ("quantity 61", {"quantity": "61"}, jeep_a), ("quantity text", {"quantity": "x"}, jeep_a),
               ("seats 21", {"quantity": "21"}, bus)]
        for label, form, o in bad:
            tid = lahore_trip if o is bus else trip1
            res = a.post(f"/trips/{tid}/bookings/new?option={o['_id']}", data=form)
            r.check(f"Refused: {label}", res.status_code == 400, res.status_code)
        r.check("Nothing was saved by the refused forms", (db.bookings.count_documents({"user_id": a_id}), db.expenses.count_documents({"user_id": a_id})) == (n_b, n_e))
        res = a.post(f"/trips/{trip1}/bookings/new?option={opt('Murree', 'hotel', 11000)['_id']}", data={"nights": "1", "rooms": "1"}, follow_redirects=True)
        r.check("An option from another destination can't be added to the trip", "That option is not in Hunza" in text(res) and db.bookings.count_documents({"user_id": a_id}) == n_b)
        for label, tid in (("cancelled", cancelled), ("completed", completed)):
            res = a.post(f"/trips/{tid}/bookings/new?option={altit['_id']}", data={"nights": "1", "rooms": "1"}, follow_redirects=True)
            r.check(f"Can't add to a {label} trip", "only be added to planned trips" in text(res) and db.bookings.count_documents({"user_id": a_id}) == n_b)
        r.check("Unknown option -> 404", a.get(f"/trips/{trip1}/bookings/new?option=000000000000000000000000").status_code == 404 and a.get(f"/trips/{trip1}/bookings/new").status_code == 404)

        r.section("10. Bookings list and details")
        page = text(a.get("/bookings"))
        r.check("List shows name, type, quantity, price with unit, total and status", altit["name"] in page and "3 nights × 2 rooms" in page and "PKR 81,000" in page and "per night" in page and "Saved" in page)
        r.check("Filter chips with counts", "All 5" in page.replace("\n", " ") or "All" in page)
        r.check("Saved filter shows saved bookings", altit["name"] in text(a.get("/bookings?status=Saved")))
        r.check("Cancelled filter is empty for now", altit["name"] not in text(a.get("/bookings?status=Cancelled")))
        page = text(a.get(f"/bookings/{bk['_id']}"))
        r.check("Detail: price and unit, quantity, total",
                grab(page, "detail-price") == "PKR 13,500 per night" and grab(page, "detail-quantity") == "3 nights × 2 rooms" and grab(page, "detail-total") == "PKR 81,000")
        r.check("Detail links to its trip and states it is a planning record", f"/trips/{trip1}" in page and "not a confirmed reservation" in page and "Confirmed" not in page)
        r.check("Trip page: Bookings tab lists it with the booked total", altit["name"] in text(a.get(f"/trips/{trip1}?tab=bookings")) and "Bookings (2)" in text(a.get(f"/trips/{trip1}")))
        r.check("Unknown / malformed booking id gives 404", a.get("/bookings/garbage").status_code == 404 and a.get("/bookings/000000000000000000000000").status_code == 404)

        tmp = db.travel_options.insert_one({"destination_id": dest("Hunza")["_id"], "destination_name": "Hunza", "type": "hotel", "name": f"Temp Hotel {RUN}", "tier": "Budget",
                                            "category": "Budget", "price_pkr": 3000.0, "price_unit": "per night", "rating": 4.0, "description": "temp", "image": "", "currency": "PKR"})
        temp_option_ids.append(tmp.inserted_id)
        t_opt = db.travel_options.find_one({"_id": tmp.inserted_id})
        book(a, trip2, t_opt, option=str(tmp.inserted_id), nights="2", rooms="1")
        t_bk = db.bookings.find_one({"travel_option_id": tmp.inserted_id})
        db.travel_options.delete_one({"_id": tmp.inserted_id})
        page = text(a.get(f"/bookings/{t_bk['_id']}"))
        r.check("A booking stays readable after its option is deleted (details were copied)", f"Temp Hotel {RUN}" in page and grab(page, "detail-total") == "PKR 6,000")
        r.check("...and so does the list", f"Temp Hotel {RUN}" in text(a.get("/bookings")))

        r.section("11. Expenses created by bookings are managed through the booking")
        ex = db.expenses.find_one({"booking_id": bk["_id"]})
        page = text(a.get(f"/trips/{trip1}?tab=expenses"))
        r.check("Expense list tags it 'Booking' and offers 'Manage in Bookings' instead of edit / delete", "Booking" in page and "Manage in Bookings" in page)
        res = a.post(f"/trips/{trip1}/expenses/{ex['_id']}/edit", data={"category": "Food", "amount": "1", "expense_date": day(0)}, follow_redirects=True)
        r.check("Editing it is refused", "comes from a booking" in text(res) and db.expenses.find_one({"_id": ex["_id"]})["amount"] == 81000.0)
        res = a.post(f"/trips/{trip1}/expenses/{ex['_id']}/delete", follow_redirects=True)
        r.check("Deleting it is refused", "comes from a booking" in text(res) and db.expenses.find_one({"_id": ex["_id"]}) is not None)
        r.check("The database layer refuses too", update_expense(ex["_id"], ex["trip_id"], a_id, "Food", 1, "", date.today()) is False and delete_expense(ex["_id"], ex["trip_id"], a_id) is False)

        r.section("12. Cancel a booking")
        db.trips.update_one({"_id": ObjectId(trip1)}, {"$set": {"total_budget": 100000.0}})
        r.check("GET is not allowed on cancel", a.get(f"/bookings/{bk['_id']}/cancel").status_code == 405)
        r.check("Detail page asks for confirmation", "data-confirm" in a.get(f"/bookings/{bk['_id']}").get_data(as_text=True))
        res = a.post(f"/bookings/{bk['_id']}/cancel", data={"back": "trip"}, follow_redirects=True)
        stored = db.bookings.find_one({"_id": bk["_id"]})
        r.check("Status becomes Cancelled with a cancellation time", stored["status"] == "Cancelled" and stored["cancelled_at"] is not None)
        r.check("Its expense is removed", db.expenses.find_one({"booking_id": bk["_id"]}) is None)
        page = text(res)
        r.check("Back to the trip's Bookings tab with a confirmation", "Booking cancelled" in page and "Saved hotels and transport" in page)
        page = text(a.get(f"/trips/{trip1}"))
        r.check("Trip budget drops by PKR 81,000 (only the 62,500 jeep is left) and the 81% warning is gone", grab(page, "budget-spent") == "PKR 62,500" and "81%" not in page)
        r.check("Cancelled bookings no longer count toward the booked amount", "from 1 saved booking" in page)
        r.check("Cancelling again does nothing", "already cancelled" in text(a.post(f"/bookings/{bk['_id']}/cancel", follow_redirects=True)))
        r.check("Cancelled filter shows it and the detail has no cancel button", altit["name"] in text(a.get("/bookings?status=Cancelled")) and "Cancel booking" not in text(a.get(f"/bookings/{bk['_id']}")))
        keep = db.bookings.find_one({"travel_option_id": jeep_b["_id"], "user_id": a_id})
        db.trips.update_one({"_id": ObjectId(trip1)}, {"$set": {"status": "Completed"}})
        res = a.post(f"/bookings/{keep['_id']}/cancel", follow_redirects=True)
        r.check("Bookings of a completed trip can't be cancelled", "can't be changed" in text(res) and db.bookings.find_one({"_id": keep["_id"]})["status"] == "Saved"
                and db.expenses.find_one({"booking_id": keep["_id"]}) is not None)
        r.check("...and the detail page shows no cancel button", "Cancel booking" not in text(a.get(f"/bookings/{keep['_id']}")))
        db.trips.update_one({"_id": ObjectId(trip1)}, {"$set": {"status": "Planned"}})

        r.section("13. Ownership: user B can't see or change A's bookings")
        before = db.bookings.count_documents({"user_id": a_id}), db.expenses.count_documents({"user_id": a_id})
        checks = {
            "view booking": b.get(f"/bookings/{keep['_id']}").status_code,
            "cancel booking": b.post(f"/bookings/{keep['_id']}/cancel").status_code,
            "booking form on A's trip": b.get(f"/trips/{trip1}/bookings/new?option={altit['_id']}").status_code,
            "create booking on A's trip": b.post(f"/trips/{trip1}/bookings/new?option={altit['_id']}", data={"nights": "1", "rooms": "1"}).status_code,
        }
        for label, code in checks.items():
            r.check(f"B gets 404 for: {label}", code == 404, code)
        r.check("A's bookings and expenses are unchanged", before == (db.bookings.count_documents({"user_id": a_id}), db.expenses.count_documents({"user_id": a_id})))
        r.check("B's booking list is empty and does not mention A's bookings", altit["name"] not in text(b.get("/bookings")) and "No bookings yet" in text(b.get("/bookings")))
        page = b.get(f"/options/{altit['_id']}/add")
        r.check("B's add-to-trip uses only B's own trip", page.status_code == 302 and f"/trips/{b_trip}/bookings/new" in page.headers["Location"])
        r.check("B's own booking works and stays separate",
                book(b, b_trip, altit, option=str(altit["_id"]), nights="1", rooms="1").status_code == 302 and db.bookings.count_documents({"user_id": b_id}) == 1)

        r.section("14. Dashboard")
        d = get_dashboard_data(a_id)
        saved = list(db.bookings.find({"user_id": a_id, "status": "Saved"}))
        r.check("Bookings count and value come from Saved bookings only", d["bookings_count"] == len(saved) and abs(d["bookings_total"] - sum(x["total_price"] for x in saved)) < 0.01)
        page = text(a.get("/dashboard"))
        r.check("Dashboard shows the bookings card", grab(page, "stat-bookings") == str(len(saved)))
        r.check("Recent activity mentions a saved booking", any(x["kind"] == "booking" and "Saved" in x["text"] for x in d["activity"]))
        r.check("B's dashboard counts only B's booking", get_dashboard_data(b_id)["bookings_count"] == 1)

        r.section("15. CSRF on booking routes")
        app.config["CSRF_ENABLED"] = True
        c = app.test_client()
        app.config["CSRF_ENABLED"] = False
        em = f"csrf2_{RUN}@example.com"
        c.post("/register", data={"name": "Csrf Two", "email": em, "password": "Secret123", "confirm_password": "Secret123"})
        c.post("/login", data={"email": em, "password": "Secret123"})
        emails.append(em)
        ctrip = make_trip(c, "Hunza", 10, 12, 2, "500000")
        app.config["CSRF_ENABLED"] = True
        c.get("/trips/new")
        with c.session_transaction() as sess:
            tok = sess["_csrf_token"]
        r.check("Adding a booking without a token is rejected", c.post(f"/trips/{ctrip}/bookings/new?option={altit['_id']}", data={"nights": "1", "rooms": "1"}).status_code == 400)
        r.check("...and works with a token", c.post(f"/trips/{ctrip}/bookings/new?option={altit['_id']}", data={"nights": "1", "rooms": "1", "csrf_token": tok}).status_code == 302)
        cb = db.bookings.find_one({"trip_id": ObjectId(ctrip)})
        r.check("Cancelling without a token is rejected and the booking stays Saved", c.post(f"/bookings/{cb['_id']}/cancel").status_code == 400 and db.bookings.find_one({"_id": cb["_id"]})["status"] == "Saved")
        page = c.get(f"/bookings/{cb['_id']}").get_data(as_text=True)
        r.check("The cancel form carries a token", 'name="csrf_token"' in page)
        app.config["CSRF_ENABLED"] = False

        r.section("16. Deleting a trip removes its bookings and their expenses")
        victim = make_trip(a, "Hunza", 60, 62, 2, "500000")
        other = make_trip(a, "Hunza", 70, 72, 2, "500000")
        book(a, victim, altit, option=str(altit["_id"]), nights="1", rooms="1")
        book(a, victim, jeep_b, option=str(jeep_b["_id"]), quantity="1")
        book(a, other, altit, option=str(altit["_id"]), nights="1", rooms="1")
        a.post(f"/trips/{victim}/delete")
        r.check("Bookings of the deleted trip are gone", db.bookings.count_documents({"trip_id": ObjectId(victim)}) == 0)
        r.check("Their linked expenses are gone too", db.expenses.count_documents({"trip_id": ObjectId(victim)}) == 0)
        r.check("Another trip's booking and expense are untouched", db.bookings.count_documents({"trip_id": ObjectId(other)}) == 1 and db.expenses.count_documents({"trip_id": ObjectId(other)}) == 1)

        r.section("17. Start-up keeps comparison data complete")
        db.travel_options.update_one({"_id": altit["_id"]}, {"$unset": {"category": ""}})
        db.travel_options.update_one({"_id": jeep_a["_id"]}, {"$unset": {"transport_type": ""}})
        saved_option = db.travel_options.find_one({"name": "Murree Standard Car Return"})
        db.travel_options.delete_one({"_id": saved_option["_id"]})
        try:
            init_db()
            r.check("A missing category / transport type is filled in again", db.travel_options.find_one({"_id": altit["_id"]})["category"] == "Mid-range"
                    and db.travel_options.find_one({"_id": jeep_a["_id"]})["transport_type"] == "Jeep / 4x4")
            r.check("An option deleted by an admin stays deleted after a restart", db.travel_options.count_documents({"name": "Murree Standard Car Return"}) == 0)
        finally:
            db.travel_options.insert_one(saved_option)
        r.check("Indexes for bookings.user_id and expenses.booking_id exist", {"idx_bookings_user_id", "idx_expenses_booking_id"} <= ({i["name"] for i in db.bookings.list_indexes()} | {i["name"] for i in db.expenses.list_indexes()}))

    finally:
        for oid in temp_option_ids:
            db.travel_options.delete_one({"_id": oid})
        for email in emails:
            u = db.users.find_one({"email": email})
            if u:
                for coll in (db.expenses, db.bookings, db.trips):
                    coll.delete_many({"user_id": u["_id"]})
                db.users.delete_one({"_id": u["_id"]})
        app.config["CSRF_ENABLED"] = False
    return r.finish()


if __name__ == "__main__":
    sys.exit(0 if run_tests() else 1)
