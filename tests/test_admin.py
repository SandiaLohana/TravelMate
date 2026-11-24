"""
test_admin.py - Admin panel
===========================
Access control (role is read from MongoDB), the create_admin script, overview numbers, user management,
destination and travel-option management, bookings, CSRF, and "the admin owns the data" (seed-once policy).
Every record this file creates carries a random run id and is removed again at the end.
"""
import html as htmllib
import re
import sys
import uuid
from datetime import date, datetime, timedelta

from bson import ObjectId
from werkzeug.security import check_password_hash

import create_admin
from app import app
from db import (get_db, init_db, get_destination_popularity, get_style_counts, SEED_VERSION)
from tests.testkit import Report

app.config["CSRF_ENABLED"] = False
RUN = uuid.uuid4().hex[:8]
PW = "Secret123"


def day(n):
    return (date.today() + timedelta(days=n)).isoformat()


def text(res):
    return htmllib.unescape(res.get_data(as_text=True)).replace("\xa0", " ")


def plain(res):
    raw = htmllib.unescape(res.get_data(as_text=True))
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", raw)).replace("\xa0", " ")


def grab(page, key):
    m = re.search(rf'data-test="{key}">(.*?)<', page, re.S)
    return re.sub(r"\s+", " ", m.group(1)).strip() if m else None


def register(label):
    email = f"{label}_{RUN}@example.com"
    c = app.test_client()
    c.post("/register", data={"name": f"User {label.upper()} {RUN}", "email": email, "password": PW, "confirm_password": PW})
    c.post("/login", data={"email": email, "password": PW})
    return c, email


def dest(name):
    return get_db().destinations.find_one({"name": name})


def make_trip(client, name="Hunza", dep=10, ret=14, travellers=2, budget="500000"):
    res = client.post("/trips/new", data={"destination": str(dest(name)["_id"]), "departure_date": day(dep), "return_date": day(ret),
                                          "travellers": str(travellers), "total_budget": budget, "notes": ""})
    assert res.status_code == 302, text(res)[:300]
    return res.headers["Location"].rstrip("/").split("/")[-1]


def book(client, trip_id, option_doc, **form):
    return client.post(f"/trips/{trip_id}/bookings/new?option={option_doc['_id']}", data=form)


def dest_form(name, **over):
    data = {"name": name, "province": "Test Province", "country": "", "category": "Test", "description": "A lovely test destination with lakes and hills.",
            "travel_styles": ["Nature", "Adventure"], "popular_attractions": "First Lake\nSecond Peak, Third Fort", "best_season": "May to September", "image": ""}
    data.update(over)
    return data


def hotel_form(destination_id, name, **over):
    data = {"destination": str(destination_id), "name": name, "price_pkr": "12,000", "rating": "4.4", "description": "Nice rooms.", "image": "",
            "category": "Mid-range", "tier": "", "amenities": "Wi-Fi, Breakfast Included"}
    data.update(over)
    return data


def transport_form(destination_id, name, **over):
    data = {"destination": str(destination_id), "name": name, "price_pkr": "9000", "rating": "4.2", "description": "A ride.", "image": "",
            "transport_type": "Jeep / 4x4", "price_unit": "per day", "vehicle_type": "", "capacity": "5 passengers", "driver_included": "on"}
    data.update(over)
    return data


def run_tests():
    r = Report("TRAVEL MATE - ADMIN PANEL")
    db = get_db()
    created_emails, temp_dest_ids, temp_booking_ids = [], [], []
    hunza = dest("Hunza")
    hunza_backup = {k: hunza[k] for k in ("description", "is_active", "travel_styles", "best_season") if k in hunza}
    try:
        # ------------------------------------------------------------------ setup
        admin_email = f"admin_{RUN}@example.com"
        ok, _ = create_admin.make_admin("Test Admin", admin_email, "AdminPass123")
        created_emails.append(admin_email)
        adm = app.test_client()
        adm.post("/login", data={"email": admin_email, "password": "AdminPass123"})
        admin_doc = db.users.find_one({"email": admin_email})
        u1, u1_email = register("u1")
        u2, u2_email = register("u2")
        created_emails += [u1_email, u2_email]
        u1_doc, u2_doc = db.users.find_one({"email": u1_email}), db.users.find_one({"email": u2_email})
        d_id = str(hunza["_id"])
        o_id = str(db.travel_options.find_one({"destination_id": hunza["_id"], "type": "hotel"})["_id"])
        b_id = str(admin_doc["_id"])

        # ------------------------------------------------------------------ 1
        r.section("1. Access control")
        gets = ["/admin/", "/admin/users", f"/admin/users/{u1_doc['_id']}", "/admin/destinations", "/admin/destinations/new", f"/admin/destinations/{d_id}/edit",
                "/admin/options", "/admin/options/new?type=hotel", f"/admin/options/{o_id}/edit", "/admin/bookings"]
        posts = [f"/admin/users/{u1_doc['_id']}/status", f"/admin/destinations/{d_id}/delete", f"/admin/destinations/{d_id}/visibility",
                 f"/admin/options/{o_id}/delete", f"/admin/bookings/{b_id}/cancel", "/admin/destinations/new", "/admin/options/new"]
        anon = app.test_client()
        r.check("Visitors are sent to the login page for every admin URL",
                all(anon.get(u).status_code == 302 and "/login" in anon.get(u).headers["Location"] for u in gets))
        r.check("...also for every admin POST", all(anon.post(u, data={}).status_code == 302 and "/login" in anon.post(u, data={}).headers["Location"] for u in posts))
        snapshot = (db.destinations.count_documents({}), db.travel_options.count_documents({}), db.users.count_documents({}))
        r.check("A normal user gets 403 on every admin page", all(u1.get(u).status_code == 403 for u in gets), [u for u in gets if u1.get(u).status_code != 403])
        r.check("...and on every admin POST", all(u1.post(u, data={"action": "deactivate"}).status_code == 403 for u in posts))
        r.check("The 403 page is friendly", "only for Travel Mate administrators" in plain(u1.get("/admin/")))
        r.check("Nothing was changed by those attempts", snapshot == (db.destinations.count_documents({}), db.travel_options.count_documents({}), db.users.count_documents({})))
        with u1.session_transaction() as s:
            s["user_role"] = "admin"
        r.check("Editing the session cookie to say 'admin' does not help (role is read from the database)", u1.get("/admin/").status_code == 403 and u1.get("/admin/users").status_code == 403)
        r.check("The admin can open every page", all(adm.get(u).status_code == 200 for u in gets), [u for u in gets if adm.get(u).status_code != 200])
        home_admin, home_user, home_anon = text(adm.get("/")), text(u2.get("/")), text(anon.get("/"))
        r.check("The 'Admin' link is shown only to admins", 'href="/admin/"' in home_admin and 'href="/admin/"' not in home_user and 'href="/admin/"' not in home_anon)
        db.users.update_one({"_id": admin_doc["_id"]}, {"$set": {"role": "user"}})
        r.check("An admin who is demoted loses access immediately", adm.get("/admin/").status_code == 403)
        db.users.update_one({"_id": admin_doc["_id"]}, {"$set": {"role": "admin"}})
        r.check("...and gets it back when promoted again", adm.get("/admin/").status_code == 200)
        r.check("Malformed and unknown ids give 404 for the admin",
                all(adm.get(u).status_code == 404 for u in ["/admin/users/garbage", f"/admin/users/{'0' * 24}", "/admin/destinations/garbage/edit", f"/admin/destinations/{'0' * 24}/edit",
                                                            "/admin/options/garbage/edit", f"/admin/options/{'0' * 24}/edit", "/admin/bookings/garbage", f"/admin/bookings/{'0' * 24}", "/admin/options/new?type=bogus"]))

        # ------------------------------------------------------------------ 2
        r.section("2. create_admin script")
        a_doc = db.users.find_one({"email": admin_email})
        r.check("The admin was created with role 'admin', active, and a hashed password", ok and a_doc["role"] == "admin" and a_doc["is_active"] is True
                and a_doc["password_hash"] != "AdminPass123" and check_password_hash(a_doc["password_hash"], "AdminPass123"))
        bad = {"short password": ("Name", f"x1_{RUN}@example.com", "short"), "bad email": ("Name", "not-an-email", "LongPassword1"),
               "blank name": ("  ", f"x2_{RUN}@example.com", "LongPassword1"), "long name": ("n" * 61, f"x3_{RUN}@example.com", "LongPassword1")}
        for label, args in bad.items():
            ok_, msg = create_admin.make_admin(*args)
            r.check(f"Refused: {label}", not ok_ and not db.users.find_one({"email": args[1].lower()}), msg)
        ok_, msg = create_admin.make_admin("Dup", admin_email.upper(), "LongPassword1")
        r.check("A duplicate email (any capitals) is refused and points to --promote", not ok_ and "--promote" in msg)
        ok_, msg = create_admin.promote_user(u2_email)
        r.check("--promote makes an existing user an admin", ok_ and db.users.find_one({"email": u2_email})["role"] == "admin")
        r.check("Promoting an admin again / an unknown email is refused", not create_admin.promote_user(u2_email)[0] and not create_admin.promote_user("nobody@example.com")[0])
        db.users.update_one({"email": u2_email}, {"$set": {"role": "user"}})
        r.check("main(--promote) works and returns 0", create_admin.main(["--promote", u2_email]) == 0 and db.users.find_one({"email": u2_email})["role"] == "admin")
        db.users.update_one({"email": u2_email}, {"$set": {"role": "user"}})
        src = open("create_admin.py", encoding="utf-8").read() + open("app.py", encoding="utf-8").read() + open("admin.py", encoding="utf-8").read()
        r.check("No admin password or default account is written in the source code", not re.search(r"""password\s*=\s*["'][^"']""", src) and "admin@" not in src)

        # ------------------------------------------------------------------ 3
        r.section("3. Overview numbers")
        page = text(adm.get("/admin/"))
        r.check("Registered users = users in the database", grab(page, "stat-users") == str(db.users.count_documents({})))
        r.check("Trips, bookings and destinations match the database",
                grab(page, "stat-trips") == str(db.trips.count_documents({})) and grab(page, "stat-bookings") == str(db.bookings.count_documents({}))
                and grab(page, "stat-destinations") == str(db.destinations.count_documents({})))
        before = {p["name"]: p["trips"] for p in get_destination_popularity()}
        t_a, t_b, t_c, t_d = make_trip(u1, "Hunza", 10, 12), make_trip(u1, "Hunza", 20, 22), make_trip(u1, "Hunza", 30, 32), make_trip(u1, "Murree", 12, 14)
        db.trips.update_one({"_id": ObjectId(t_b)}, {"$set": {"status": "Completed"}})
        u1.post(f"/trips/{t_c}/cancel")
        after = {p["name"]: p["trips"] for p in get_destination_popularity()}
        r.check("Popularity counts planned + completed trips, not cancelled ones (Hunza +2, Murree +1)",
                after.get("Hunza", 0) - before.get("Hunza", 0) == 2 and after.get("Murree", 0) - before.get("Murree", 0) == 1, (before, after))
        manual = {}
        for t in db.trips.find({"status": {"$in": ["Planned", "Completed"]}}):
            manual[t["destination_id"]] = manual.get(t["destination_id"], 0) + 1
        names = {d["_id"]: d["name"] for d in db.destinations.find({})}
        r.check("The aggregation equals a manual count of the stored trips", after == {names[k]: v for k, v in manual.items()})
        ranking = [p["trips"] for p in get_destination_popularity()]
        r.check("Ranked from most to fewest trips", ranking == sorted(ranking, reverse=True))
        page = plain(adm.get("/admin/"))
        top = get_destination_popularity(limit=5)
        r.check("The overview lists the top destinations with their trip counts", f"1. {top[0]['name']}" in page and f"{top[0]['trips']} trip" in page)
        r.check("It tells the admin cancelled trips are left out", "cancelled trips are left out" in page)

        # ------------------------------------------------------------------ 4
        r.section("4. Users")
        r.check("New accounts are active by default", u1_doc.get("is_active") is True)
        page = text(adm.get(f"/admin/users?q={u1_email}"))
        r.check("Search by email finds the user", u1_email in page and u2_email not in page)
        r.check("Search by name is case-insensitive", u2_email in text(adm.get(f"/admin/users?q=user u2 {RUN}")))
        r.check("Regex characters in the search are treated as plain text", u1_email not in text(adm.get("/admin/users?q=.*")) and adm.get("/admin/users?q=(").status_code == 200)
        page = text(adm.get("/admin/users?role=admin"))
        r.check("Role filter: admins only", admin_email in page and u1_email not in page)
        r.check("User list shows each user's trip count", re.search(rf"{re.escape(u1_email)}.*?<td class=\"text-end\">(\d+)</td>", text(adm.get(f"/admin/users?q={u1_email}")), re.S).group(1) == str(db.trips.count_documents({"user_id": u1_doc["_id"]})))
        now = datetime.utcnow()
        db.users.insert_many([{"name": f"Pager {RUN} {i:02d}", "email": f"pg{RUN}_{i:02d}@example.com", "password_hash": "x", "role": "user", "is_active": True,
                               "created_at": now - timedelta(minutes=i)} for i in range(17)])
        created_emails += [f"pg{RUN}_{i:02d}@example.com" for i in range(17)]
        p1, p2 = text(adm.get(f"/admin/users?q=Pager {RUN}")), text(adm.get(f"/admin/users?q=Pager {RUN}&page=2"))
        r.check("Pagination: 17 users = 15 on page 1 and 2 on page 2", p1.count('href="/admin/users/') == 15 and p2.count('href="/admin/users/') == 2)
        r.check("Page 1 says 'Page 1 of 2' and has a Next link", "Page 1 of 2" in p1 and "page=2" in p1)
        r.check("A page beyond the end shows the last page; garbage shows page 1", "Page 2 of 2" in text(adm.get(f"/admin/users?q=Pager {RUN}&page=99")) and "Page 1 of 2" in text(adm.get(f"/admin/users?q=Pager {RUN}&page=abc")))

        db.expenses.delete_many({"user_id": u1_doc["_id"]})
        opt = db.travel_options.find_one({"destination_id": hunza["_id"], "type": "hotel", "price_pkr": 13500.0})
        book(u1, t_a, opt, option=str(opt["_id"]), nights="2", rooms="1")
        page = text(adm.get(f"/admin/users/{u1_doc['_id']}"))
        trips_n = db.trips.count_documents({"user_id": u1_doc["_id"]})
        r.check("Detail shows that user's trip, booking and spending numbers", grab(page, "u-trips") == str(trips_n) and grab(page, "u-bookings") == "1" and grab(page, "u-spent") == "PKR 27,000")
        r.check("Detail lists the user's trips but never another user's", "Hunza" in page and u2_email not in page)
        r.check("It shows no password hash", "password" not in page.lower() or "pbkdf2" not in page)

        r.check("The admin can't deactivate their own account", "own account" in plain(adm.get(f"/admin/users/{admin_doc['_id']}")))
        adm.post(f"/admin/users/{admin_doc['_id']}/status", data={"action": "deactivate"})
        r.check("...even by posting directly", db.users.find_one({"_id": admin_doc["_id"]}).get("is_active") is True)
        db.users.update_one({"_id": u2_doc["_id"]}, {"$set": {"role": "admin"}})
        adm.post(f"/admin/users/{u2_doc['_id']}/status", data={"action": "deactivate"})
        r.check("Other admin accounts can't be deactivated here", db.users.find_one({"_id": u2_doc["_id"]}).get("is_active") is True)
        db.users.update_one({"_id": u2_doc["_id"]}, {"$set": {"role": "user"}})
        r.check("A bogus action changes nothing", (adm.post(f"/admin/users/{u2_doc['_id']}/status", data={"action": "explode"}).status_code == 302) and db.users.find_one({"_id": u2_doc["_id"]}).get("is_active") is True)
        r.check("The detail page asks for confirmation before deactivating", "data-confirm" in text(adm.get(f"/admin/users/{u2_doc['_id']}")))
        res = adm.post(f"/admin/users/{u2_doc['_id']}/status", data={"action": "deactivate"}, follow_redirects=True)
        r.check("Deactivating a user works and says so", db.users.find_one({"_id": u2_doc["_id"]})["is_active"] is False and "deactivated" in plain(res) and 'data-test="user-status"' in text(res))
        r.check("The deactivated user is logged out at once (their old session no longer works)", u2.get("/trips").status_code == 302 and "/login" in u2.get("/trips").headers["Location"])
        res = app.test_client().post("/login", data={"email": u2_email, "password": PW})
        r.check("...and can't log in again", "account has been deactivated" in plain(res) and res.status_code == 200)
        r.check("A wrong password still gets the normal message (no hint about the status)", "Invalid email or password" in plain(app.test_client().post("/login", data={"email": u2_email, "password": "wrong"})))
        r.check("The detail page now offers 'Reactivate'", "Reactivate account" in text(adm.get(f"/admin/users/{u2_doc['_id']}")))
        adm.post(f"/admin/users/{u2_doc['_id']}/status", data={"action": "activate"})
        u2 = app.test_client()
        r.check("Reactivated: the user can log in and use the site again", u2.post("/login", data={"email": u2_email, "password": PW}).status_code == 302 and u2.get("/trips").status_code == 200)

        # ------------------------------------------------------------------ 5
        r.section("5. Destinations")
        page = text(adm.get("/admin/destinations"))
        r.check("The list shows all destinations with trip and option counts", all(n in page for n in ("Skardu", "Hunza", "Murree", "Lahore", "Karachi", "Islamabad")) and page.count('data-test="dest-row"') == db.destinations.count_documents({}))
        name = f"Testland {RUN}"
        before_n = db.destinations.count_documents({})
        res = adm.post("/admin/destinations/new", data=dest_form(name))
        new_d = db.destinations.find_one({"name": name})
        if new_d:
            temp_dest_ids.append(new_d["_id"])
        r.check("A valid destination is added", res.status_code == 302 and new_d is not None)
        r.check("It is stored with styles (in the standard order), attractions list, default country, active, created_at",
                new_d["travel_styles"] == ["Adventure", "Nature"] and new_d["popular_attractions"] == ["First Lake", "Second Peak", "Third Fort"]
                and new_d["country"] == "Pakistan" and new_d["is_active"] is True and isinstance(new_d["created_at"], datetime) and new_d["province"] == "Test Province")
        pub = text(app.test_client().get("/destinations"))
        r.check("It appears for travellers on Destinations, in the style filters and in the trip form", name in pub and name in text(app.test_client().get("/destinations?style=Adventure")) and name in text(u1.get("/trips/new")))
        r.check("Its detail page opens", app.test_client().get(f"/destination/{new_d['_id']}").status_code == 200 and name in text(app.test_client().get(f"/destination/{new_d['_id']}")))

        n = db.destinations.count_documents({})
        bad_forms = {
            "name too short": dest_form("X"), "no name": dest_form(""), "no region": dest_form(f"A{RUN}1", province=""), "short description": dest_form(f"A{RUN}2", description="Too short"),
            "no styles": dest_form(f"A{RUN}3", travel_styles=[]), "only an invalid style": dest_form(f"A{RUN}4", travel_styles=["Gambling"]),
            "13 attractions": dest_form(f"A{RUN}5", popular_attractions=", ".join(f"Place {i}" for i in range(13))),
            "very long attraction": dest_form(f"A{RUN}6", popular_attractions="x" * 81), "no season": dest_form(f"A{RUN}7", best_season=""),
            "javascript image": dest_form(f"A{RUN}8", image="javascript:alert(1)"), "http image": dest_form(f"A{RUN}9", image="http://example.com/a.jpg"),
            "path traversal image": dest_form(f"A{RUN}10", image="/static/images/../app.py"),
            "duplicate name": dest_form(name), "duplicate in other capitals": dest_form(name.upper()),
        }
        for label, form in bad_forms.items():
            res = adm.post("/admin/destinations/new", data=form)
            r.check(f"Refused: {label}", res.status_code == 400, res.status_code)
        r.check("Nothing was stored by the refused forms", db.destinations.count_documents({}) == n)
        res = adm.post("/admin/destinations/new", data=dest_form(f"A{RUN}11", description="short", province="Kept Province"))
        r.check("The form keeps what was typed after an error", "Kept Province" in text(res) and "Write a description" in plain(res))
        ok_img = adm.post("/admin/destinations/new", data=dest_form(f"Imgland {RUN}", image="/static/images/imgland.jpg"))
        img_d = db.destinations.find_one({"name": f"Imgland {RUN}"})
        if img_d:
            temp_dest_ids.append(img_d["_id"])
        r.check("A /static/images/ path is accepted as the photo", ok_img.status_code == 302 and img_d["image"] == "/static/images/imgland.jpg")

        res = adm.post(f"/admin/destinations/{new_d['_id']}/edit", data=dest_form(name, description="A different description that is long enough.", travel_styles=["Family"], best_season="All year"))
        e = db.destinations.find_one({"_id": new_d["_id"]})
        r.check("Edit saves description, styles and season", res.status_code == 302 and e["description"].startswith("A different") and e["travel_styles"] == ["Family"] and e["best_season"] == "All year")
        r.check("Edit keeps the fields the form doesn't touch", e["is_active"] is True and e["created_at"] == new_d["created_at"])
        r.check("The edit page is pre-filled", "A different description" in text(adm.get(f"/admin/destinations/{new_d['_id']}/edit")))
        r.check("Saving the destination under its own name is fine", adm.post(f"/admin/destinations/{new_d['_id']}/edit", data=dest_form(name)).status_code == 302)
        r.check("Renaming it to an existing name is refused", adm.post(f"/admin/destinations/{new_d['_id']}/edit", data=dest_form("Hunza")).status_code == 400 and db.destinations.find_one({"_id": new_d["_id"]})["name"] == name)
        r.check("An invalid edit is not saved", adm.post(f"/admin/destinations/{new_d['_id']}/edit", data=dest_form(name, description="no")).status_code == 400 and not db.destinations.find_one({"_id": new_d["_id"]})["description"].startswith("no"))

        # options + trip on the temp destination, then rename
        adm.post("/admin/options/new", data=hotel_form(new_d["_id"], f"Rename Hotel {RUN}"))
        trip_x = make_trip(u1, name, 40, 42, 2, "100000")
        renamed = f"Renamedland {RUN}"
        adm.post(f"/admin/destinations/{new_d['_id']}/edit", data=dest_form(renamed))
        r.check("Renaming updates the name on its travel options", db.travel_options.find_one({"name": f"Rename Hotel {RUN}"})["destination_name"] == renamed)
        r.check("...and existing trips follow (same destination id, new name)", renamed in text(u1.get(f"/trips/{trip_x}")))
        adm.post(f"/admin/destinations/{new_d['_id']}/edit", data=dest_form(name))

        r.check("Hide: the visibility form is protected and the destination becomes inactive", adm.post(f"/admin/destinations/{new_d['_id']}/visibility", data={"action": "hide"}).status_code == 302
                and db.destinations.find_one({"_id": new_d["_id"]})["is_active"] is False)
        anon2 = app.test_client()
        r.check("Hidden: not on Destinations, the homepage or style chips", name not in text(anon2.get("/destinations")) and name not in text(anon2.get("/")) and name not in text(anon2.get("/destinations?style=Family")))
        r.check("Hidden: not in the search box or the new-trip form", name not in text(anon2.get("/search")) and f'value="{new_d["_id"]}"' not in text(u1.get("/trips/new")))
        res = u1.post("/trips/new", data={"destination": str(new_d["_id"]), "departure_date": day(50), "return_date": day(52), "travellers": "2", "total_budget": "1000", "notes": ""})
        r.check("Hidden: a new trip to it is refused", res.status_code == 200 and "Choose a destination" in plain(res))
        r.check("Hidden: counted out of the style chips", "Family" not in [c["name"] for c in get_style_counts()] or db.destinations.count_documents({"travel_styles": "Family", "is_active": {"$ne": False}}) >= 1)
        r.check("Hidden: existing trips keep working", u1.get(f"/trips/{trip_x}").status_code == 200)
        r.check("Hidden: the admin list still shows it, marked Hidden", "Hidden" in plain(adm.get("/admin/destinations")) and name in text(adm.get("/admin/destinations")))
        adm.post(f"/admin/destinations/{new_d['_id']}/visibility", data={"action": "show"})
        r.check("Show: it is back in the public list", name in text(anon2.get("/destinations")))

        r.check("Delete is blocked while a trip uses the destination", "used by 1 trip" in plain(adm.post(f"/admin/destinations/{new_d['_id']}/delete", follow_redirects=True)) and db.destinations.find_one({"_id": new_d["_id"]}))
        u1.post(f"/trips/{trip_x}/delete")
        stray = db.bookings.insert_one({"user_id": u1_doc["_id"], "trip_id": ObjectId(), "travel_option_id": ObjectId(), "booking_type": "hotel", "option_name": "Stray", "option_category": "Budget",
                                        "destination_id": new_d["_id"], "destination_name": name, "price": 1.0, "price_unit": "per night", "quantity": 1, "nights": 1, "rooms": 1,
                                        "total_price": 1.0, "status": "Saved", "created_at": datetime.utcnow(), "cancelled_at": None}).inserted_id
        r.check("Delete is blocked while a booking refers to it", "1 booking" in plain(adm.post(f"/admin/destinations/{new_d['_id']}/delete", follow_redirects=True)) and db.destinations.find_one({"_id": new_d["_id"]}))
        db.bookings.delete_one({"_id": stray})
        n_opts = db.travel_options.count_documents({})
        res = adm.post(f"/admin/destinations/{new_d['_id']}/delete", follow_redirects=True)
        r.check("An unused destination is deleted together with its travel options", db.destinations.find_one({"_id": new_d["_id"]}) is None and db.travel_options.count_documents({"destination_id": new_d["_id"]}) == 0
                and db.travel_options.count_documents({}) == n_opts - 1 and "were deleted" in plain(res))
        r.check("The six demo destinations are untouched", all(dest(n_) for n_ in ("Skardu", "Hunza", "Murree", "Lahore", "Karachi", "Islamabad")))

        # ------------------------------------------------------------------ 6
        r.section("6. Hotels and transport")
        od = adm.post("/admin/destinations/new", data=dest_form(f"Optland {RUN}"))
        optland = db.destinations.find_one({"name": f"Optland {RUN}"})
        temp_dest_ids.append(optland["_id"])
        res = adm.post("/admin/options/new", data=hotel_form(optland["_id"], f"Test Hotel {RUN}", image="/static/images/h.jpg"))
        h = db.travel_options.find_one({"name": f"Test Hotel {RUN}"})
        r.check("A valid hotel is added", res.status_code == 302 and h is not None)
        r.check("Stored as a hotel: PKR, per night, category, amenities list, rating, destination reference and name",
                h["type"] == "hotel" and h["price_pkr"] == 12000.0 and h["price_unit"] == "per night" and h["currency"] == "PKR" and h["category"] == "Mid-range"
                and h["amenities"] == ["Wi-Fi", "Breakfast Included"] and h["rating"] == 4.4 and h["destination_id"] == optland["_id"] and h["destination_name"] == f"Optland {RUN}"
                and h["tier"] == "Mid-range" and h["image"] == "/static/images/h.jpg")
        r.check("A price unit posted for a hotel is ignored (always per night)", db.travel_options.find_one({"_id": adm.post("/admin/options/new", data=hotel_form(optland["_id"], f"Unit Hotel {RUN}", price_unit="per day")) and db.travel_options.find_one({"name": f"Unit Hotel {RUN}"})["_id"]})["price_unit"] == "per night")
        res = adm.post("/admin/options/new?type=transport", data=transport_form(optland["_id"], f"Test Jeep {RUN}"))
        t = db.travel_options.find_one({"name": f"Test Jeep {RUN}"})
        r.check("A valid transport option is added with type, unit, vehicle default, capacity and driver", res.status_code == 302 and t["type"] == "transport" and t["transport_type"] == "Jeep / 4x4"
                and t["price_unit"] == "per day" and t["vehicle_type"] == "Jeep / 4x4" and t["capacity"] == "5 passengers" and t["driver_included"] is True)
        r.check("A transport without the 'driver' tick is stored as no driver", adm.post("/admin/options/new?type=transport", data={k: v for k, v in transport_form(optland["_id"], f"Self Jeep {RUN}", price_pkr="7000").items() if k != "driver_included"}).status_code == 302
                and db.travel_options.find_one({"name": f"Self Jeep {RUN}"})["driver_included"] is False)

        pub = text(app.test_client().get(f"/destination/{optland['_id']}"))
        r.check("Travellers see them on the destination page", f"Test Hotel {RUN}" in pub and f"Test Jeep {RUN}" in pub)
        r.check("...and in search results", f"Test Hotel {RUN}" in text(app.test_client().get(f"/search?destination=Optland {RUN}")))
        page = plain(app.test_client().get(f"/compare?ids={t['_id']}&ids={db.travel_options.find_one({'name': f'Self Jeep {RUN}'})['_id']}"))
        r.check("Two jeeps (same type, same unit) compare with a saving of PKR 2,000 per day", "saves PKR 2,000 per day" in page)

        n = db.travel_options.count_documents({})
        bad = {
            "no name": hotel_form(optland["_id"], ""), "price 0": hotel_form(optland["_id"], "A1", price_pkr="0"), "negative price": hotel_form(optland["_id"], "A2", price_pkr="-5"),
            "text price": hotel_form(optland["_id"], "A3", price_pkr="lots"), "huge price": hotel_form(optland["_id"], "A4", price_pkr="99999999"),
            "rating 6": hotel_form(optland["_id"], "A5", rating="6"), "negative rating": hotel_form(optland["_id"], "A6", rating="-1"), "text rating": hotel_form(optland["_id"], "A7", rating="great"),
            "bad category": hotel_form(optland["_id"], "A8", category="Palace"), "no category": hotel_form(optland["_id"], "A9", category=""),
            "no destination": hotel_form("", "B1"), "unknown destination": hotel_form("0" * 24, "B2"), "garbage destination": hotel_form("zzz", "B3"),
            "9 amenities": hotel_form(optland["_id"], "B4", amenities=", ".join(f"a{i}" for i in range(9))), "bad image": hotel_form(optland["_id"], "B5", image="javascript:alert(1)"),
            "duplicate name (other capitals)": hotel_form(optland["_id"], f"TEST HOTEL {RUN}"),
            "transport: bad type": transport_form(optland["_id"], "C1", transport_type="Rocket"), "transport: unit per night": transport_form(optland["_id"], "C2", price_unit="per night"),
            "transport: no unit": transport_form(optland["_id"], "C3", price_unit=""), "transport: duplicate name": transport_form(optland["_id"], f"Test Jeep {RUN}"),
        }
        for label, form in bad.items():
            otype = "transport" if label.startswith("transport") else "hotel"
            r.check(f"Refused: {label}", adm.post(f"/admin/options/new?type={otype}", data=form).status_code == 400, label)
        r.check("Nothing was stored by the refused forms", db.travel_options.count_documents({}) == n)
        r.check("The same hotel name is allowed in another destination", adm.post("/admin/options/new", data=hotel_form(hunza["_id"], f"Test Hotel {RUN}")).status_code == 302)
        db.travel_options.delete_one({"destination_id": hunza["_id"], "name": f"Test Hotel {RUN}"})

        res = adm.post(f"/admin/options/{h['_id']}/edit", data=hotel_form(optland["_id"], f"Test Hotel {RUN} Plus", price_pkr="15500", category="Luxury", rating="4.9"))
        e = db.travel_options.find_one({"_id": h["_id"]})
        r.check("Edit saves name, price, category and rating", res.status_code == 302 and e["name"].endswith("Plus") and e["price_pkr"] == 15500.0 and e["category"] == "Luxury" and e["rating"] == 4.9 and e["type"] == "hotel")
        r.check("The edit form is pre-filled", f"Test Hotel {RUN} Plus" in text(adm.get(f"/admin/options/{h['_id']}/edit")))
        r.check("An invalid edit is rejected and not saved", adm.post(f"/admin/options/{h['_id']}/edit", data=hotel_form(optland["_id"], "Broken", price_pkr="0")).status_code == 400 and db.travel_options.find_one({"_id": h["_id"]})["price_pkr"] == 15500.0)
        adm.post(f"/admin/options/{h['_id']}/edit", data=hotel_form(optland["_id"], f"Test Hotel {RUN}"))
        db.travel_options.update_one({"_id": h["_id"]}, {"$set": {"price_pkr": 12000.0}})
        r.check("Moving an option to another destination updates its destination name", adm.post(f"/admin/options/{t['_id']}/edit", data=transport_form(hunza["_id"], f"Test Jeep {RUN}")).status_code == 302
                and db.travel_options.find_one({"_id": t["_id"]})["destination_name"] == "Hunza")
        adm.post(f"/admin/options/{t['_id']}/edit", data=transport_form(optland["_id"], f"Test Jeep {RUN}"))

        # filters + pagination
        db.travel_options.insert_many([{"destination_id": optland["_id"], "destination_name": f"Optland {RUN}", "type": "hotel", "name": f"Bulk {RUN} {i:02d}", "tier": "Budget", "category": "Budget",
                                        "price_pkr": 1000.0 + i, "price_unit": "per night", "rating": 4.0, "description": "", "image": "", "currency": "PKR", "created_at": now} for i in range(17)])
        page1 = text(adm.get(f"/admin/options?q=Bulk {RUN}"))
        page2 = text(adm.get(f"/admin/options?q=Bulk {RUN}&page=2"))
        r.check("Name search + pagination: 17 matches = 15 + 2", page1.count('data-test="option-row"') == 15 and page2.count('data-test="option-row"') == 2)
        by_dest = text(adm.get(f"/admin/options?destination={optland['_id']}&type=transport"))
        r.check("Filter by destination and type (2 transport rows, no hotels, no other destination)", by_dest.count('data-test="option-row"') == 2 and f"Test Jeep {RUN}" in by_dest and f"Test Hotel {RUN}" not in by_dest and "Hunza" not in re.sub(r"<select.*?</select>", "", by_dest, flags=re.S))
        r.check("An invalid destination filter is ignored", adm.get("/admin/options?destination=garbage").status_code == 200)
        r.check("Delete buttons ask for confirmation", "data-confirm" in text(adm.get(f"/admin/options?destination={optland['_id']}")))
        db.travel_options.delete_many({"name": {"$regex": f"^Bulk {RUN}"}})

        # deleting an option that has a booking
        trip_o = make_trip(u1, f"Optland {RUN}", 15, 18, 2, "900000")
        book(u1, trip_o, h, option=str(h["_id"]), nights="2", rooms="1")
        bk = db.bookings.find_one({"travel_option_id": h["_id"]})
        res = adm.post(f"/admin/options/{h['_id']}/delete", follow_redirects=True)
        r.check("Deleting an option removes it", db.travel_options.find_one({"_id": h["_id"]}) is None and "was deleted" in plain(res))
        page = text(u1.get(f"/bookings/{bk['_id']}"))
        r.check("A booking of the deleted option keeps its saved details", f"Test Hotel {RUN}" in page and grab(page, "detail-total") == "PKR 24,000")
        r.check("Travellers no longer see the deleted option", f"Test Hotel {RUN}" not in text(app.test_client().get(f"/destination/{optland['_id']}")))
        r.check("It can't be compared any more", "could not be found" in plain(app.test_client().get(f"/compare?ids={h['_id']}&ids={t['_id']}", follow_redirects=True)))

        # ------------------------------------------------------------------ 7
        r.section("7. Bookings")
        trip_u2 = make_trip(u2, "Hunza", 10, 14, 2, "900000")
        jeep = db.travel_options.find_one({"destination_id": hunza["_id"], "type": "transport", "price_pkr": 12500.0})
        book(u2, trip_u2, jeep, option=str(jeep["_id"]), quantity="5")
        page = text(adm.get("/admin/bookings"))
        r.check("The list shows bookings of different users with their emails", u1_email in page and u2_email in page)
        r.check("Filter by status", "Saved" in text(adm.get("/admin/bookings?status=Saved")) and u2_email in text(adm.get("/admin/bookings?status=Saved")))
        r.check("Search by traveller email", u2_email in text(adm.get(f"/admin/bookings?q={u2_email}")) and u1_email not in text(adm.get(f"/admin/bookings?q={u2_email}")))
        r.check("Search by option name", jeep["name"] in text(adm.get(f"/admin/bookings?q={jeep['name'][:12]}")))
        r.check("Regex characters in the search are plain text", adm.get("/admin/bookings?q=.*").status_code == 200 and u2_email not in text(adm.get("/admin/bookings?q=.*")))
        junk_user = db.users.insert_one({"name": f"Filler {RUN}", "email": f"filler_{RUN}@example.com", "password_hash": "x", "role": "user", "is_active": True, "created_at": now}).inserted_id
        created_emails.append(f"filler_{RUN}@example.com")
        ids = db.bookings.insert_many([{"user_id": junk_user, "trip_id": ObjectId(), "travel_option_id": ObjectId(), "booking_type": "hotel", "option_name": f"Filler {RUN} {i:02d}", "option_category": "Budget",
                                        "destination_id": hunza["_id"], "destination_name": "Hunza", "price": 100.0, "price_unit": "per night", "quantity": 1, "nights": 1, "rooms": 1,
                                        "total_price": 100.0, "status": "Saved", "created_at": now - timedelta(seconds=i), "cancelled_at": None} for i in range(17)]).inserted_ids
        temp_booking_ids += ids
        p1, p2 = text(adm.get(f"/admin/bookings?q=Filler {RUN}")), text(adm.get(f"/admin/bookings?q=Filler {RUN}&page=2"))
        r.check("Pagination: 17 bookings = 15 + 2", p1.count('data-test="booking-row"') == 15 and p2.count('data-test="booking-row"') == 2)
        db.bookings.insert_one({"user_id": ObjectId(), "trip_id": ObjectId(), "travel_option_id": ObjectId(), "booking_type": "hotel", "option_name": f"Orphan {RUN}", "option_category": "Budget",
                                "destination_id": hunza["_id"], "destination_name": "Hunza", "price": 1.0, "price_unit": "per night", "quantity": 1, "nights": 1, "rooms": 1, "total_price": 1.0,
                                "status": "Saved", "created_at": now, "cancelled_at": None})
        orphan = db.bookings.find_one({"option_name": f"Orphan {RUN}"})
        temp_booking_ids.append(orphan["_id"])
        r.check("A booking whose user no longer exists does not break the list or the detail page", adm.get(f"/admin/bookings?q=Orphan {RUN}").status_code == 200 and adm.get(f"/admin/bookings/{orphan['_id']}").status_code == 200)

        b2 = db.bookings.find_one({"trip_id": ObjectId(trip_u2)})
        page = text(adm.get(f"/admin/bookings/{b2['_id']}"))
        r.check("Detail: price with unit, total, traveller and trip", grab(page, "a-price") == "PKR 12,500 per day" and grab(page, "a-total") == "PKR 62,500" and u2_email in page and "planning record" in page)
        spent_before = text(u2.get(f"/trips/{trip_u2}"))
        r.check("The booking's expense is part of the traveller's budget before the cancel", grab(spent_before, "budget-spent") == "PKR 62,500")
        r.check("The detail page asks for confirmation before cancelling", "data-confirm" in page)
        res = adm.post(f"/admin/bookings/{b2['_id']}/cancel", follow_redirects=True)
        r.check("The admin can cancel a booking", db.bookings.find_one({"_id": b2["_id"]})["status"] == "Cancelled" and "Booking cancelled" in plain(res))
        r.check("Its expense disappears from the traveller's trip budget", db.expenses.find_one({"booking_id": b2["_id"]}) is None and grab(text(u2.get(f"/trips/{trip_u2}")), "budget-spent") == "PKR 0")
        r.check("Cancelling again is refused politely", "already cancelled" in plain(adm.post(f"/admin/bookings/{b2['_id']}/cancel", follow_redirects=True)))
        r.check("The traveller sees it as Cancelled", "Cancelled" in text(u2.get(f"/bookings/{b2['_id']}")))
        keep = db.bookings.find_one({"trip_id": ObjectId(t_a)})
        db.trips.update_one({"_id": ObjectId(t_a)}, {"$set": {"status": "Completed"}})
        adm.post(f"/admin/bookings/{keep['_id']}/cancel")
        r.check("The admin can cancel even when the trip is already completed (override)", db.bookings.find_one({"_id": keep["_id"]})["status"] == "Cancelled" and db.expenses.find_one({"booking_id": keep["_id"]}) is None)
        db.trips.update_one({"_id": ObjectId(t_a)}, {"$set": {"status": "Planned"}})

        # ------------------------------------------------------------------ 8
        r.section("8. CSRF on admin forms")
        app.config["CSRF_ENABLED"] = True
        c = app.test_client()
        app.config["CSRF_ENABLED"] = False
        c.post("/login", data={"email": admin_email, "password": "AdminPass123"})
        app.config["CSRF_ENABLED"] = True
        c.get("/admin/destinations/new")
        with c.session_transaction() as s:
            tok = s["_csrf_token"]
        guard = f"Csrfland {RUN}"
        r.check("Adding a destination without a token is rejected", c.post("/admin/destinations/new", data=dest_form(guard)).status_code == 400 and db.destinations.find_one({"name": guard}) is None)
        res = c.post("/admin/destinations/new", data={**dest_form(guard), "csrf_token": tok})
        g = db.destinations.find_one({"name": guard})
        if g:
            temp_dest_ids.append(g["_id"])
        r.check("...and works with a token", res.status_code == 302 and g is not None)
        r.check("Deleting a destination without a token is rejected", c.post(f"/admin/destinations/{g['_id']}/delete").status_code == 400 and db.destinations.find_one({"_id": g["_id"]}))
        r.check("Hiding without a token is rejected", c.post(f"/admin/destinations/{g['_id']}/visibility", data={"action": "hide"}).status_code == 400 and db.destinations.find_one({"_id": g["_id"]})["is_active"] is True)
        r.check("Deactivating a user without a token is rejected", c.post(f"/admin/users/{u1_doc['_id']}/status", data={"action": "deactivate"}).status_code == 400 and db.users.find_one({"_id": u1_doc["_id"]})["is_active"] is True)
        oo = db.travel_options.find_one({"_id": t["_id"]})
        r.check("Deleting an option without a token is rejected", c.post(f"/admin/options/{oo['_id']}/delete").status_code == 400 and db.travel_options.find_one({"_id": oo["_id"]}))
        r.check("Cancelling a booking without a token is rejected", c.post(f"/admin/bookings/{db.bookings.find_one({'status': 'Saved', 'user_id': u1_doc['_id']})['_id']}/cancel").status_code == 400 if db.bookings.find_one({"status": "Saved", "user_id": u1_doc["_id"]}) else True)
        page = c.get(f"/admin/destinations").get_data(as_text=True)
        r.check("Every admin form carries a token", page.count('name="csrf_token"') >= 2 * db.destinations.count_documents({}))
        app.config["CSRF_ENABLED"] = False

        # ------------------------------------------------------------------ 9
        r.section("9. The admin owns the data (demo data is created only once)")
        r.check("The demo destinations carry the seed version", db.destinations.count_documents({"name": {"$in": ["Skardu", "Hunza", "Murree", "Lahore", "Karachi", "Islamabad"]}, "seed_version": SEED_VERSION}) == 6)
        adm.post(f"/admin/destinations/{hunza['_id']}/edit", data=dest_form("Hunza", description="Edited by the admin during the test run.", travel_styles=["Family"], best_season="Always"))
        adm.post(f"/admin/destinations/{hunza['_id']}/visibility", data={"action": "hide"})
        counts_before = (db.destinations.count_documents({}), db.travel_options.count_documents({}))
        init_db()
        h2 = db.destinations.find_one({"_id": hunza["_id"]})
        r.check("A restart keeps the admin's edits to a demo destination", h2["description"] == "Edited by the admin during the test run." and h2["travel_styles"] == ["Family"] and h2["best_season"] == "Always")
        r.check("A restart keeps a destination hidden", h2["is_active"] is False)
        r.check("A restart creates no duplicates and no extra records", counts_before == (db.destinations.count_documents({}), db.travel_options.count_documents({})))
    finally:
        db.destinations.update_one({"_id": hunza["_id"]}, {"$set": hunza_backup})
        for did in temp_dest_ids:
            db.travel_options.delete_many({"destination_id": did})
            db.trips.delete_many({"destination_id": did})
            db.destinations.delete_one({"_id": did})
        db.bookings.delete_many({"_id": {"$in": temp_booking_ids}})
        db.bookings.delete_many({"option_name": {"$regex": f"{RUN}"}})
        db.travel_options.delete_many({"name": {"$regex": RUN}})
        for email in created_emails:
            u = db.users.find_one({"email": email})
            if u:
                for coll in (db.expenses, db.bookings, db.trips):
                    coll.delete_many({"user_id": u["_id"]})
                db.users.delete_one({"_id": u["_id"]})
        app.config["CSRF_ENABLED"] = False
    return r.finish()


if __name__ == "__main__":
    sys.exit(0 if run_tests() else 1)
