"""
test_trips_budget.py - Trips, expenses, Smart Budget Alerts and the dashboard
=============================================================================
Covers: trip create / edit / cancel / restore / delete, ownership (a user can never see or change
another user's trips and expenses), expenses add / edit / delete, the 80% warning and the 100% alert,
remaining budget, MongoDB aggregations, the dashboard and CSRF on the new routes.
"""
import html as htmllib
import re
import sys
import uuid
from datetime import date, datetime, timedelta

from app import app
from budget import budget_status
from db import (get_db, get_trip_budget_summary, get_user_trips, get_dashboard_data, sync_trip_statuses, list_itinerary_items)
from tests.testkit import Report

app.config["CSRF_ENABLED"] = False
RUN = uuid.uuid4().hex[:8]


def day(offset):
    return (date.today() + timedelta(days=offset)).isoformat()


def grab(html, key):
    m = re.search(rf'data-test="{key}">(.*?)<', html, re.S)
    return re.sub(r"\s+|&nbsp;", " ", m.group(1)).strip() if m else None


def new_user(label):
    email = f"{label}_{RUN}@example.com"
    c = app.test_client()
    c.post("/register", data={"name": f"User {label.upper()}", "email": email, "password": "Secret123", "confirm_password": "Secret123"})
    c.post("/login", data={"email": email, "password": "Secret123"})
    return c, email


def dest_id(name):
    return str(get_db().destinations.find_one({"name": name})["_id"])


def trip_payload(dest="Hunza", dep=5, ret=9, travellers=2, budget="100000", notes="Trip notes"):
    return {"destination": dest_id(dest), "departure_date": day(dep), "return_date": day(ret),
            "travellers": str(travellers), "total_budget": str(budget), "notes": notes}


def make_trip(client, **kw):
    res = client.post("/trips/new", data=trip_payload(**kw))
    assert res.status_code == 302, res.get_data(as_text=True)[:300]
    return res.headers["Location"].rstrip("/").split("/")[-1]


def add_expense(client, trip_id, category="Food", amount="1000", description="x", when=None):
    return client.post(f"/trips/{trip_id}/expenses", data={"category": category, "amount": str(amount),
                                                          "description": description, "expense_date": when or day(0)})


def run_tests():
    r = Report("TRAVEL MATE - TRIPS, EXPENSES & SMART BUDGET ALERTS")
    db = get_db()
    created_emails = []
    try:
        r.section("1. Budget alert rules (pure logic)")
        cases = [(79_999, "ok"), (80_000, "warning"), (99_999, "warning"), (100_000, "exceeded"), (120_000, "exceeded")]
        for spent, level in cases:
            r.check(f"PKR {spent:,} of 100,000 -> {level}", budget_status(100_000, spent)["level"] == level)
        b = budget_status(100_000, 80_000)
        r.check("80% message is 'Warning! You have used 80% of your trip budget.'", b["message"] == "Warning! You have used 80% of your trip budget.")
        r.check("Exceeded message matches the requirement", budget_status(100_000, 100_000)["message"] == "Budget Exceeded! You have crossed your planned trip budget.")
        r.check("Remaining = budget - spent; negative when over", budget_status(100_000, 25_000)["remaining"] == 75_000 and budget_status(100_000, 130_000)["remaining"] == -30_000)
        r.check("Percentage = spent x 100 / budget", budget_status(200_000, 50_000)["percent"] == 25.0)
        r.check("79.96% is shown as 79.9 (never rounds up into the warning band)", budget_status(10_000, 7_996)["percent"] == 79.9 and budget_status(10_000, 7_996)["level"] == "ok")
        r.check("Progress bar is capped at 100%", budget_status(100, 450)["bar_percent"] == 100.0)
        r.check("Zero budget does not crash", budget_status(0, 0)["percent"] == 0 and budget_status(0, 50)["level"] == "exceeded")

        r.section("2. Private pages need a login")
        anon = app.test_client()
        paths = ["/dashboard", "/trips", "/trips/new", "/trips/" + "a" * 24]
        r.check("Anonymous GET is redirected to the login page", all(anon.get(p).status_code == 302 and "/login" in anon.get(p).headers["Location"] for p in paths))
        posts = ["/trips/new", "/trips/" + "a" * 24 + "/cancel", "/trips/" + "a" * 24 + "/delete", "/trips/" + "a" * 24 + "/expenses"]
        r.check("Anonymous POST is redirected to the login page", all(anon.post(p, data={}).status_code == 302 and "/login" in anon.post(p, data={}).headers["Location"] for p in posts))

        a, a_email = new_user("a")
        b_client, b_email = new_user("b")
        created_emails += [a_email, b_email]
        a_id = db.users.find_one({"email": a_email})["_id"]
        b_id = db.users.find_one({"email": b_email})["_id"]

        r.section("3. Create a trip")
        page = a.get("/trips/new").get_data(as_text=True)
        r.check("Form shows destination, dates, travellers, budget and notes", all(f'name="{n}"' in page for n in ("destination", "departure_date", "return_date", "travellers", "total_budget", "notes")))
        r.check("Form has no travel-style field", 'name="travel_style"' not in page)
        pre = a.get(f"/trips/new?destination={dest_id('Skardu')}&check_in={day(10)}&check_out={day(14)}&travelers=4").get_data(as_text=True)
        r.check("Arriving from a destination pre-fills destination, dates and travellers",
                f'value="{dest_id("Skardu")}" selected' in pre and day(10) in pre and 'value="4"' in pre)
        trip_id = make_trip(a, budget="100,000")
        stored = db.trips.find_one({"user_id": a_id})
        r.check("Trip is stored for the logged-in user", stored is not None and str(stored["_id"]) == trip_id)
        r.check("It references the destination by ObjectId", stored["destination_id"] == db.destinations.find_one({"name": "Hunza"})["_id"])
        r.check("Status Planned, budget 100000.0 (commas accepted), 2 travellers", stored["status"] == "Planned" and stored["total_budget"] == 100000.0 and stored["travellers"] == 2)
        r.check("Dates are stored as real dates", isinstance(stored["departure_date"], datetime) and stored["departure_date"].date().isoformat() == day(5))
        page = a.get(f"/trips/{trip_id}").get_data(as_text=True)
        r.check("Trip page shows destination, nights and travellers", "Trip to Hunza" in page and "4 nights" in page and "2 travellers" in page)
        r.check("Trip page links to hotels and transport for the same dates", f"destination=Hunza&amp;check_in={day(5)}&amp;check_out={day(9)}" in page)

        r.section("3.5 Daily itinerary and time-conflict checks")
        itinerary_url = f"/trips/{trip_id}/itinerary"
        activity = {"activity_name": "Lake visit", "activity_date": day(6), "start_time": "10:00", "end_time": "12:00", "location": "Hunza", "notes": "Photo stop"}
        added = a.post(itinerary_url, data=activity)
        items = list_itinerary_items(stored["_id"], a_id)
        r.check("Activity is saved against the user's trip", added.status_code == 302 and len(items) == 1 and items[0]["activity_name"] == "Lake visit")
        conflict = dict(activity, activity_name="Overlapping activity", start_time="11:00", end_time="13:00")
        a.post(itinerary_url, data=conflict)
        r.check("Overlapping activity is rejected", len(list_itinerary_items(stored["_id"], a_id)) == 1)
        item_id = str(items[0]["_id"])
        edited = dict(activity, activity_name="Updated lake visit", start_time="13:00", end_time="14:00")
        a.post(f"{itinerary_url}/{item_id}/edit", data=edited)
        updated_items = list_itinerary_items(stored["_id"], a_id)
        r.check("Activity can be edited", len(updated_items) == 1 and updated_items[0]["activity_name"] == "Updated lake visit" and updated_items[0]["start_time"] == "13:00")
        a.post(f"{itinerary_url}/{item_id}/delete")
        r.check("Activity can be deleted", len(list_itinerary_items(stored["_id"], a_id)) == 0)
        outside = dict(activity, activity_date=day(20))
        a.post(itinerary_url, data=outside)
        r.check("Activities outside trip dates are rejected", len(list_itinerary_items(stored["_id"], a_id)) == 0)

        r.section("4. Trip validation (nothing is stored when input is wrong)")
        before = db.trips.count_documents({"user_id": a_id})
        bad = {
            "departure in the past": ({"dep": -2, "ret": 3}, "Departure can't be in the past"),
            "return before departure": ({"dep": 8, "ret": 5}, "Return can't be before departure"),
            "zero travellers": ({"travellers": 0}, "between 1 and 20"),
            "21 travellers": ({"travellers": 21}, "between 1 and 20"),
            "text travellers": ({"travellers": "abc"}, "between 1 and 20"),
            "zero budget": ({"budget": "0"}, "greater than 0"),
            "negative budget": ({"budget": "-500"}, "greater than 0"),
            "text budget": ({"budget": "lots"}, "greater than 0"),
            "NaN budget": ({"budget": "nan"}, "greater than 0"),
            "huge budget": ({"budget": "999999999"}, "can't be more than"),
            "over 60 days": ({"dep": 5, "ret": 100}, "limited to 60 days"),
            "long notes": ({"notes": "x" * 1001}, "at most 1000"),
        }
        for label, (kw, msg) in bad.items():
            res = a.post("/trips/new", data=trip_payload(**kw))
            r.check(f"Rejected: {label}", res.status_code == 200 and msg in htmllib.unescape(res.get_data(as_text=True)), res.status_code)
        data = trip_payload(); data["destination"] = ""
        r.check("Rejected: no destination", "Choose a destination" in a.post("/trips/new", data=data).get_data(as_text=True))
        data["destination"] = "not-an-id"
        r.check("Rejected: invalid destination id", "Choose a destination" in a.post("/trips/new", data=data).get_data(as_text=True))
        data = trip_payload(); data["departure_date"] = "31-02-2026"
        r.check("Rejected: impossible date", "valid departure date" in a.post("/trips/new", data=data).get_data(as_text=True))
        r.check("Nothing was saved by the rejected forms", db.trips.count_documents({"user_id": a_id}) == before)
        res = a.post("/trips/new", data=trip_payload(budget="0", notes="keep me"))
        r.check("Typed values stay in the form after an error", "keep me" in res.get_data(as_text=True))

        r.section("5. Edit a trip")
        res = a.post(f"/trips/{trip_id}/edit", data=trip_payload(dest="Murree", dep=6, ret=8, travellers=3, budget="250000", notes="Updated"))
        t = db.trips.find_one({"_id": stored["_id"]})
        r.check("Edit saves destination, dates, travellers, budget and notes",
                res.status_code == 302 and t["destination_id"] == db.destinations.find_one({"name": "Murree"})["_id"]
                and t["travellers"] == 3 and t["total_budget"] == 250000.0 and t["notes"] == "Updated" and t["departure_date"].date().isoformat() == day(6))
        r.check("Edit form is pre-filled with the stored values", "Updated" in a.get(f"/trips/{trip_id}/edit").get_data(as_text=True))
        res = a.post(f"/trips/{trip_id}/edit", data=trip_payload(budget="-1"))
        r.check("An invalid edit is rejected and not saved", res.status_code == 200 and db.trips.find_one({"_id": stored["_id"]})["total_budget"] == 250000.0)
        db.trips.update_one({"_id": stored["_id"]}, {"$set": {"departure_date": datetime.combine(date.today() - timedelta(days=1), datetime.min.time()),
                                                               "return_date": datetime.combine(date.today() + timedelta(days=2), datetime.min.time())}})
        res = a.post(f"/trips/{trip_id}/edit", data={**trip_payload(dest="Murree", dep=-1, ret=2, budget="300000")})
        r.check("A trip already under way can still be edited (unchanged departure accepted)", res.status_code == 302 and db.trips.find_one({"_id": stored["_id"]})["total_budget"] == 300000.0)
        res = a.post(f"/trips/{trip_id}/edit", data={**trip_payload(dest="Murree", dep=-3, ret=2)})
        r.check("...but moving the departure into the past is not", res.status_code == 200)
        db.trips.update_one({"_id": stored["_id"]}, {"$set": {"departure_date": datetime.combine(date.today() + timedelta(days=5), datetime.min.time()),
                                                               "return_date": datetime.combine(date.today() + timedelta(days=9), datetime.min.time()),
                                                               "total_budget": 100000.0, "destination_id": db.destinations.find_one({"name": "Hunza"})["_id"], "travellers": 2}})

        r.section("6. Status: cancel, restore, auto-complete")
        a.post(f"/trips/{trip_id}/cancel")
        r.check("Cancel sets status Cancelled", db.trips.find_one({"_id": stored["_id"]})["status"] == "Cancelled")
        page = a.get(f"/trips/{trip_id}").get_data(as_text=True)
        r.check("Cancelled trip shows Restore (no Edit / Cancel)", "Restore trip" in page and "Cancel trip" not in page and "/edit" not in page)
        r.check("Cancelled trips can't be edited", a.get(f"/trips/{trip_id}/edit").status_code == 302)
        a.post(f"/trips/{trip_id}/restore")
        r.check("Restore sets status back to Planned", db.trips.find_one({"_id": stored["_id"]})["status"] == "Planned")
        r.check("Restoring a planned trip changes nothing", (a.post(f"/trips/{trip_id}/restore").status_code == 302) and db.trips.find_one({"_id": stored["_id"]})["status"] == "Planned")

        old = make_trip(a, dep=1, ret=2)
        db.trips.update_one({"_id": db.trips.find_one({"_id": {"$exists": True}, "user_id": a_id, "departure_date": datetime.combine(date.today() + timedelta(days=1), datetime.min.time())})["_id"]},
                            {"$set": {"departure_date": datetime.combine(date.today() - timedelta(days=5), datetime.min.time()),
                                      "return_date": datetime.combine(date.today() - timedelta(days=2), datetime.min.time())}})
        a.get("/trips")
        from bson import ObjectId
        r.check("A planned trip whose return date has passed becomes Completed", db.trips.find_one({"_id": ObjectId(old)})["status"] == "Completed")
        r.check("Completed trips can't be cancelled or edited", a.post(f"/trips/{old}/cancel").status_code == 302 and db.trips.find_one({"_id": ObjectId(old)})["status"] == "Completed"
                and a.get(f"/trips/{old}/edit").status_code == 302)
        gone = make_trip(a, dep=1, ret=2)
        a.post(f"/trips/{gone}/cancel")
        db.trips.update_one({"_id": ObjectId(gone)}, {"$set": {"return_date": datetime.combine(date.today() - timedelta(days=1), datetime.min.time())}})
        a.post(f"/trips/{gone}/restore")
        r.check("A cancelled trip whose return date has passed can't be restored", db.trips.find_one({"_id": ObjectId(gone)})["status"] == "Cancelled")
        r.check("Cancelled trips never turn into Completed by themselves", (a.get("/trips") and db.trips.find_one({"_id": ObjectId(gone)})["status"] == "Cancelled"))

        r.section("7. Expenses: add, edit, delete")
        res = add_expense(a, trip_id, "Food", "2,500", "Dinner by the lake")
        e = db.expenses.find_one({"trip_id": stored["_id"]})
        r.check("Expense is stored with user, trip, category, amount and date", res.status_code == 302 and e["user_id"] == a_id and e["trip_id"] == stored["_id"]
                and e["category"] == "Food" and e["amount"] == 2500.0 and e["expense_date"].date() == date.today())
        r.check("All six categories are accepted", all(add_expense(a, trip_id, c, "100").status_code == 302 for c in ("Accommodation", "Transport", "Activities", "Shopping", "Other")))
        n = db.expenses.count_documents({"trip_id": stored["_id"]})
        bad_exp = {
            "unknown category": {"category": "Gambling", "amount": "10"}, "no category": {"category": "", "amount": "10"},
            "zero": {"category": "Food", "amount": "0"}, "negative": {"category": "Food", "amount": "-5"},
            "text": {"category": "Food", "amount": "abc"}, "too large": {"category": "Food", "amount": "99999999"},
            "bad date": {"category": "Food", "amount": "10", "expense_date": "2026-13-45"},
            "far future": {"category": "Food", "amount": "10", "expense_date": day(900)},
            "long description": {"category": "Food", "amount": "10", "description": "x" * 201},
        }
        for label, form in bad_exp.items():
            res = a.post(f"/trips/{trip_id}/expenses", data=form)
            r.check(f"Expense rejected: {label}", res.status_code == 400)
        r.check("Rejected expenses are not stored", db.expenses.count_documents({"trip_id": stored["_id"]}) == n)
        a.post(f"/trips/{trip_id}/expenses", data={"category": "Other", "amount": "50"})
        r.check("Blank date defaults to today", db.expenses.find_one({"trip_id": stored["_id"], "amount": 50.0})["expense_date"].date() == date.today())
        db.expenses.delete_many({"trip_id": stored["_id"]})

        eid = add_expense(a, trip_id, "Food", "1000", "Lunch") and str(db.expenses.find_one({"trip_id": stored["_id"]})["_id"])
        res = a.post(f"/trips/{trip_id}/expenses/{eid}/edit", data={"category": "Shopping", "amount": "4500", "description": "Souvenirs", "expense_date": day(-1)})
        e = db.expenses.find_one({"_id": ObjectId(eid)})
        r.check("Edit expense saves category, amount, description and date", res.status_code == 302 and e["category"] == "Shopping" and e["amount"] == 4500.0
                and e["description"] == "Souvenirs" and e["expense_date"].date().isoformat() == day(-1))
        res = a.post(f"/trips/{trip_id}/expenses/{eid}/edit", data={"category": "Food", "amount": "0"})
        r.check("Invalid expense edit is rejected and not saved", res.status_code == 400 and db.expenses.find_one({"_id": ObjectId(eid)})["amount"] == 4500.0)
        r.check("Edit page is pre-filled", "Souvenirs" in a.get(f"/trips/{trip_id}/expenses/{eid}/edit").get_data(as_text=True))
        r.check("Deleting needs POST (GET is not allowed)", a.get(f"/trips/{trip_id}/expenses/{eid}/delete").status_code == 405)
        a.post(f"/trips/{trip_id}/expenses/{eid}/delete")
        r.check("Delete removes the expense", db.expenses.find_one({"_id": ObjectId(eid)}) is None)
        r.check("Deleting it again is a 404", a.post(f"/trips/{trip_id}/expenses/{eid}/delete").status_code == 404)

        a.post(f"/trips/{trip_id}/cancel")
        res = add_expense(a, trip_id, "Food", "100")
        r.check("A cancelled trip does not accept expenses", res.status_code == 302 and db.expenses.count_documents({"trip_id": stored["_id"]}) == 0)
        a.post(f"/trips/{trip_id}/restore")
        done = make_trip(a, dep=1, ret=2)
        db.trips.update_one({"_id": ObjectId(done)}, {"$set": {"status": "Completed"}})
        r.check("A completed trip still accepts expenses", add_expense(a, done, "Food", "300").status_code == 302 and db.expenses.count_documents({"trip_id": ObjectId(done)}) == 1)

        r.section("8. Smart Budget Alerts on the trip page (budget PKR 100,000)")
        alerts = make_trip(a, dep=20, ret=24, budget="100000")
        aid = ObjectId(alerts)

        def page(tab="overview"):
            return a.get(f"/trips/{alerts}?tab={tab}").get_data(as_text=True)

        p = page()
        r.check("No expenses: normal status, 0% used, nothing spent", grab(p, "budget-percent") == "0.0% of your budget used" and "within your budget" in p and "data-budget-level" not in p)
        add_expense(a, alerts, "Accommodation", "50000")
        p = page()
        r.check("50% used: still normal, remaining PKR 50,000", "data-budget-level" not in p and grab(p, "budget-remaining") == "PKR 50,000" and grab(p, "budget-spent") == "PKR 50,000")
        r.check("Progress bar is green below 80%", "bg-success" in p)
        add_expense(a, alerts, "Food", "29000")
        p = page()
        r.check("79% used: no warning yet", "data-budget-level" not in p and "79.0%" in p)
        add_expense(a, alerts, "Food", "1000")
        p = page()
        r.check("Exactly 80%: warning 'Warning! You have used 80% of your trip budget.'", 'data-budget-level="warning"' in p and "Warning! You have used 80% of your trip budget." in p)
        r.check("Progress bar turns amber at 80%", "bg-warning" in p and "bg-success" not in p)
        r.check("Warning shows what is left (PKR 20,000)", "PKR&nbsp;20,000 left" in p)
        add_expense(a, alerts, "Transport", "15000")
        p = page()
        r.check("95% used: warning says 95%", "Warning! You have used 95% of your trip budget." in p)
        add_expense(a, alerts, "Other", "5000")
        p = page()
        r.check("Exactly 100%: 'Budget Exceeded! You have crossed your planned trip budget.'", 'data-budget-level="exceeded"' in p and "Budget Exceeded! You have crossed your planned trip budget." in p)
        r.check("Progress bar turns red", "bg-danger" in p)
        add_expense(a, alerts, "Shopping", "20000")
        p = page()
        r.check("120% used: over budget by PKR 20,000, remaining shown as 'Over budget'", "PKR&nbsp;20,000 over your" in p and grab(p, "budget-remaining") == "PKR 20,000" and "Over budget" in p)
        r.check("Bar stays capped at 100% width", "width: 100.0%" in p)
        r.check("Alert also appears on the Expenses tab", 'data-budget-level="exceeded"' in page("expenses"))

        big = db.expenses.find_one({"trip_id": aid, "category": "Shopping"})
        a.post(f"/trips/{alerts}/expenses/{big['_id']}/delete")
        r.check("DELETE the 20,000 expense -> exactly 100,000 spent, still 'exceeded'", 'data-budget-level="exceeded"' in page())
        a.post(f"/trips/{alerts}/expenses/{db.expenses.find_one({'trip_id': aid, 'category': 'Other'})['_id']}/edit",
               data={"category": "Other", "amount": "1000", "expense_date": day(0)})
        p = page()
        r.check("EDIT the 5,000 expense down to 1,000 (96,000 spent) -> warning at 96%", 'data-budget-level="warning"' in p and "Warning! You have used 96% of your trip budget." in p)
        a.post(f"/trips/{alerts}/expenses/{db.expenses.find_one({'trip_id': aid, 'category': 'Transport'})['_id']}/delete")
        p = page()
        r.check("DELETE the 15,000 transport expense (81,000 spent) -> warning at 81%", "Warning! You have used 81% of your trip budget." in p)
        a.post(f"/trips/{alerts}/expenses/{db.expenses.find_one({'trip_id': aid, 'category': 'Food', 'amount': 29000.0})['_id']}/delete")
        r.check("Spending falls to 52,000 -> alert disappears", "data-budget-level" not in page() and grab(page(), "budget-spent") == "PKR 52,000")
        a.post(f"/trips/{alerts}/edit", data=trip_payload(dep=20, ret=24, budget="60000"))
        r.check("Lowering the trip budget to 60,000 (86% used) raises a warning at once", "Warning! You have used 86% of your trip budget." in page())
        a.post(f"/trips/{alerts}/edit", data=trip_payload(dep=20, ret=24, budget="40000"))
        r.check("Lowering it to 40,000 shows 'Budget Exceeded'", 'data-budget-level="exceeded"' in page())
        a.post(f"/trips/{alerts}/cancel")
        r.check("Cancelled trips show no budget alert banner", "data-budget-level" not in page())
        r.check("Trips list shows 'Over budget by' for the trip", "Over budget by" in a.get("/trips").get_data(as_text=True))
        a.post(f"/trips/{alerts}/restore")

        r.section("9. MongoDB aggregations")
        s = get_trip_budget_summary(aid, a_id)
        manual = {}
        for ex in db.expenses.find({"trip_id": aid}):
            manual[ex["category"]] = manual.get(ex["category"], 0) + ex["amount"]
        r.check("get_trip_budget_summary total equals the sum of the stored expenses", s["total"] == sum(manual.values()) == 52000.0, s)
        r.check("Per-category totals match a manual calculation", {c["category"]: c["total"] for c in s["by_category"]} == manual)
        r.check("Categories are sorted from largest to smallest", [c["total"] for c in s["by_category"]] == sorted((c["total"] for c in s["by_category"]), reverse=True))
        r.check("A trip with no expenses gives zeros", get_trip_budget_summary(stored["_id"], a_id)["total"] == 0)
        r.check("The summary is user-scoped (another user sees nothing)", get_trip_budget_summary(aid, b_id)["total"] == 0)
        listed = {str(t["_id"]): t for t in get_user_trips(a_id)}
        r.check("get_user_trips ($lookup) attaches destination and spent", listed[alerts]["spent"] == 52000.0 and listed[alerts]["destination"]["name"] == "Hunza")
        r.check("Upcoming trips are listed first, soonest departure first", [t["status"] for t in get_user_trips(a_id)][0] == "Planned")

        r.section("10. Ownership: user B can't touch user A's data")
        snap = (db.trips.count_documents({"user_id": a_id}), db.expenses.count_documents({"user_id": a_id}))
        a_expense = str(db.expenses.find_one({"trip_id": aid})["_id"])
        b_trip = make_trip(b_client, dest="Lahore", dep=3, ret=5, budget="50000")
        checks = {
            "view trip": b_client.get(f"/trips/{alerts}").status_code, "edit page": b_client.get(f"/trips/{alerts}/edit").status_code,
            "edit save": b_client.post(f"/trips/{alerts}/edit", data=trip_payload(budget="1")).status_code,
            "cancel": b_client.post(f"/trips/{alerts}/cancel").status_code, "restore": b_client.post(f"/trips/{alerts}/restore").status_code,
            "delete": b_client.post(f"/trips/{alerts}/delete").status_code,
            "add expense": add_expense(b_client, alerts, "Food", "10").status_code,
            "edit expense page": b_client.get(f"/trips/{alerts}/expenses/{a_expense}/edit").status_code,
            "edit expense save": b_client.post(f"/trips/{alerts}/expenses/{a_expense}/edit", data={"category": "Food", "amount": "1"}).status_code,
            "delete expense": b_client.post(f"/trips/{alerts}/expenses/{a_expense}/delete").status_code,
            "A's expense through B's own trip": b_client.post(f"/trips/{b_trip}/expenses/{a_expense}/delete").status_code,
            "A's expense page through B's trip": b_client.get(f"/trips/{b_trip}/expenses/{a_expense}/edit").status_code,
            "garbage trip id": b_client.get("/trips/not-an-id").status_code,
        }
        for label, code in checks.items():
            r.check(f"B gets 404 for: {label}", code == 404, code)
        r.check("A's trips and expenses are exactly as before", snap == (db.trips.count_documents({"user_id": a_id}), db.expenses.count_documents({"user_id": a_id})))
        r.check("A's trip budget was not changed by B", db.trips.find_one({"_id": aid})["total_budget"] == 40000.0)
        page_b = b_client.get("/trips").get_data(as_text=True)
        r.check("B's trip list shows only B's trip", "Lahore" in page_b and "Hunza" not in page_b)

        r.section("11. Delete a trip (cascade)")
        victim = make_trip(a, dest="Karachi", dep=30, ret=33, budget="80000")
        other = make_trip(a, dest="Karachi", dep=40, ret=43, budget="80000")
        add_expense(a, victim, "Food", "100"); add_expense(a, victim, "Other", "200"); add_expense(a, other, "Food", "300")
        r.check("Delete form asks for confirmation", "data-confirm" in a.get(f"/trips/{victim}").get_data(as_text=True))
        r.check("Deleting needs POST (GET is not allowed)", a.get(f"/trips/{victim}/delete").status_code == 405)
        a.post(f"/trips/{victim}/delete")
        r.check("Trip is removed", db.trips.find_one({"_id": ObjectId(victim)}) is None)
        r.check("Its expenses are removed too (no orphans)", db.expenses.count_documents({"trip_id": ObjectId(victim)}) == 0)
        r.check("Other trips and their expenses are untouched", db.trips.find_one({"_id": ObjectId(other)}) is not None and db.expenses.count_documents({"trip_id": ObjectId(other)}) == 1)
        r.check("The deleted trip now gives 404", a.get(f"/trips/{victim}").status_code == 404)

        r.section("12. My Trips list")
        page_a = a.get("/trips").get_data(as_text=True)
        r.check("List shows trips with status badges and budget bars", "Hunza" in page_a and "Planned" in page_a and "progress-bar" in page_a)
        r.check("Status filter shows only that status", "Completed" in a.get("/trips?status=Completed").get_data(as_text=True) and "Karachi" not in a.get("/trips?status=Completed").get_data(as_text=True))
        r.check("Unknown status falls back to all trips", "Karachi" in a.get("/trips?status=bogus").get_data(as_text=True))
        empty_client, empty_email = new_user("empty")
        created_emails.append(empty_email)
        r.check("A new user sees a friendly empty state", "haven't planned a trip yet" in empty_client.get("/trips").get_data(as_text=True))

        r.section("13. Dashboard (all numbers from MongoDB, per user)")
        dash = empty_client.get("/dashboard").get_data(as_text=True)
        r.check("New user: welcome message with name and an empty state", "Welcome, User EMPTY" in dash and "Ready for your first trip?" in dash)
        d = a.get("/dashboard").get_data(as_text=True)
        data = get_dashboard_data(a_id)
        all_trips = list(db.trips.find({"user_id": a_id}))
        r.check("Welcome message uses the user's name", "Welcome, User A" in d)
        r.check("Total trips = number of A's trips", grab(d, "stat-trips") == str(len(all_trips)))
        r.check("Upcoming / completed counts match the database",
                grab(d, "stat-upcoming") == str(sum(1 for t in all_trips if t["status"] == "Planned")) and grab(d, "stat-completed") == str(sum(1 for t in all_trips if t["status"] == "Completed")))
        total_spent = sum(x["amount"] for x in db.expenses.find({"user_id": a_id}))
        r.check("Total spent = sum of all of A's expenses", grab(d, "stat-spent") == f"PKR {total_spent:,.0f}", grab(d, "stat-spent"))
        planned = [t for t in all_trips if t["status"] == "Planned"]
        remaining = sum(t["total_budget"] for t in planned) - sum(x["amount"] for t in planned for x in db.expenses.find({"trip_id": t["_id"]}))
        r.check("Remaining budget = planned trips' budgets minus their spending", abs(data["remaining_budget"] - remaining) < 0.01)
        r.check("Next trip is the planned trip departing soonest", data["next_trip"]["_id"] == min(planned, key=lambda t: t["departure_date"])["_id"])
        r.check("Recent activity lists A's newest expenses and trips", len(data["activity"]) > 0 and "Added PKR" in " ".join(x["text"] for x in data["activity"]))
        import json
        raw = re.search(r'data-doughnut="([^"]+)"', d)
        chart = json.loads(htmllib.unescape(raw.group(1))) if raw else {"labels": [], "values": []}
        expected = {}
        for x in db.expenses.find({"user_id": a_id}):
            expected[x["category"]] = expected.get(x["category"], 0) + x["amount"]
        r.check("Spending chart data equals A's totals per category (from the database)", dict(zip(chart["labels"], chart["values"])) == expected and len(expected) > 1, chart)
        db_b = get_dashboard_data(b_id)
        r.check("B's dashboard counts only B's data", db_b["total_trips"] == 1 and db_b["total_spent"] == 0)
        r.check("B's page does not mention A's trips", "Hunza" not in b_client.get("/dashboard").get_data(as_text=True))
        sync_trip_statuses(a_id)

        r.section("14. CSRF on the new routes")
        app.config["CSRF_ENABLED"] = True
        csrf_client = app.test_client()
        app.config["CSRF_ENABLED"] = False
        email = f"csrf_{RUN}@example.com"
        csrf_client.post("/register", data={"name": "Csrf", "email": email, "password": "Secret123", "confirm_password": "Secret123"})
        csrf_client.post("/login", data={"email": email, "password": "Secret123"})
        created_emails.append(email)
        app.config["CSRF_ENABLED"] = True
        csrf_client.get("/trips/new")
        with csrf_client.session_transaction() as sess:
            tok = sess["_csrf_token"]
        r.check("Creating a trip without a token is rejected", csrf_client.post("/trips/new", data=trip_payload()).status_code == 400)
        res = csrf_client.post("/trips/new", data={**trip_payload(), "csrf_token": tok})
        r.check("...and works with a token", res.status_code == 302)
        tid = res.headers["Location"].split("/")[-1]
        r.check("Adding an expense without a token is rejected", add_expense(csrf_client, tid).status_code == 400)
        r.check("Cancelling without a token is rejected", csrf_client.post(f"/trips/{tid}/cancel").status_code == 400)
        r.check("Deleting without a token is rejected and the trip survives", csrf_client.post(f"/trips/{tid}/delete").status_code == 400 and db.trips.find_one({"_id": ObjectId(tid)}))
        page = csrf_client.get(f"/trips/{tid}").get_data(as_text=True)
        r.check("Every form on the trip page carries a token", page.count('name="csrf_token"') >= 4)
        app.config["CSRF_ENABLED"] = False

        r.section("15. Navigation")
        home = app.test_client().get("/").get_data(as_text=True)
        nav = re.search(r"<nav.*?</nav>", home, re.S).group(0)
        r.check("Navbar: Plan a Trip opens the trip form; My Trips hidden for visitors", 'href="/trips/new"' in nav and "My Trips" not in nav)
        nav_a = re.search(r"<nav.*?</nav>", a.get("/").get_data(as_text=True), re.S).group(0)
        r.check("Logged-in navbar shows My Trips", 'href="/trips"' in nav_a)
        page = a.get(f"/destination/{dest_id('Skardu')}").get_data(as_text=True)
        r.check("Destination page offers 'Plan a trip to Skardu' for that destination", f"/trips/new?destination={dest_id('Skardu')}" in page and "Plan a trip to Skardu" in page)
        page = a.get("/search?destination=Hunza").get_data(as_text=True)
        r.check("Search results offer 'Plan a trip' for that destination", f"/trips/new?destination={dest_id('Hunza')}" in page)

    finally:
        for email in created_emails:
            u = db.users.find_one({"email": email})
            if u:
                db.expenses.delete_many({"user_id": u["_id"]})
                db.bookings.delete_many({"user_id": u["_id"]})
                db.trips.delete_many({"user_id": u["_id"]})
                db.users.delete_one({"_id": u["_id"]})
        app.config["CSRF_ENABLED"] = False
    return r.finish()


if __name__ == "__main__":
    sys.exit(0 if run_tests() else 1)
