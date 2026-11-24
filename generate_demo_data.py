"""
TravelMate demo-data generator
------------------------------
Creates exactly 1,000 demo documents across the six non-destination collections.
Existing destinations and all pre-existing user/project records are preserved.

Run from the project folder:
    pip install -r requirements.txt
    python generate_demo_data.py

Optional:
    set MONGO_URI=mongodb://localhost:27017/
    set MONGO_DB_NAME=travel_mate
    set DEMO_PASSWORD=YourTemporaryDemoPassword
"""
import os
import random
from datetime import datetime, date, timedelta, time
from bson import ObjectId
from pymongo import MongoClient
from werkzeug.security import generate_password_hash

MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017/")
DB_NAME = os.getenv("MONGO_DB_NAME", "travel_mate")
BATCH = "travelmate_demo_1000_v1"
DEMO_PASSWORD = os.getenv("DEMO_PASSWORD", "TravelMateDemo!2026")
random.seed(20261121)

COUNTS = {
    "users": 100,
    "trips": 200,
    "travel_options": 100,
    "bookings": 150,
    "expenses": 250,
    "itinerary_items": 200,
}
TRIP_STATUSES = ("Planned", "Completed", "Cancelled")
BOOKING_STATUSES = ("Saved", "Cancelled")
EXPENSE_CATEGORIES = (
    "Accommodation", "Transport", "Food", "Activities", "Shopping", "Other"
)
HOTEL_CATEGORIES = ("Budget", "Mid-range", "Luxury")
TRANSPORT_TYPES = (
    "Flight", "Bus", "Jeep / 4x4", "Van", "Private Car",
    "Cab", "Public Transit", "Boat", "Chairlift", "Other"
)
TRANSPORT_UNITS = (
    "per day", "per ticket", "per ticket (one way)", "per seat",
    "per trip", "per excursion", "round trip"
)

FIRST_NAMES = [
    "Ayesha", "Fatima", "Hassan", "Ahmed", "Zain", "Sara", "Hira", "Ali",
    "Usman", "Maham", "Bilal", "Maryam", "Hamza", "Laiba", "Saad", "Noor",
    "Daniyal", "Zoya", "Muneeb", "Iqra", "Arham", "Eman", "Rayan", "Anaya"
]
LAST_NAMES = [
    "Khan", "Ahmed", "Malik", "Sheikh", "Ali", "Hussain", "Qureshi",
    "Siddiqui", "Raza", "Iqbal", "Butt", "Chaudhry", "Shah", "Abbasi"
]
ACTIVITIES = {
    "Skardu": ["Visit Shangrila Lake", "Explore Shigar Fort", "Deosai day trip", "Katpana Cold Desert visit"],
    "Hunza": ["Visit Baltit Fort", "Attabad Lake boating", "Explore Karimabad Bazaar", "Eagle's Nest viewpoint"],
    "Murree": ["Walk along Mall Road", "Patriata chairlift visit", "Kashmir Point visit", "Explore Bhurban"],
    "Lahore": ["Visit Badshahi Mosque", "Explore Lahore Fort", "Walled City food walk", "Visit Shalimar Gardens"],
    "Karachi": ["Clifton Beach visit", "Explore Mohatta Palace", "Visit Mazar-e-Quaid", "Seaview evening walk"],
    "Islamabad": ["Visit Faisal Mosque", "Daman-e-Koh viewpoint", "Margalla Hills walk", "Explore Lok Virsa Museum"],
    "Swat": ["Visit Malam Jabba", "Explore Mingora Bazaar", "Swat Museum visit", "Visit Fizagat Park"],
}
FOOD = ["Breakfast at a local cafe", "Traditional lunch", "Dinner with regional cuisine"]
EXPENSE_DESCRIPTIONS = {
    "Food": ["Local restaurant meal", "Breakfast and tea", "Family dinner", "Snacks during sightseeing"],
    "Transport": ["Local taxi fare", "Fuel contribution", "City ride", "Intercity transfer"],
    "Activities": ["Entry tickets", "Guided sightseeing", "Boating activity", "Museum admission"],
    "Shopping": ["Local handicrafts", "Souvenir shopping", "Traditional gifts"],
    "Other": ["Parking fee", "Travel essentials", "Miscellaneous trip expense"],
    "Accommodation": ["Guest house stay", "Hotel room charge", "Lodge accommodation"],
}

def midnight(d):
    return datetime(d.year, d.month, d.day)

def money(low, high):
    return float(random.randrange(low // 100, high // 100 + 1) * 100)

def main():
    client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=5000)
    client.admin.command("ping")
    db = client[DB_NAME]

    required = ["users", "destinations", "trips", "travel_options", "bookings", "expenses", "itinerary_items"]
    missing = [name for name in required if name not in db.list_collection_names()]
    if missing:
        raise RuntimeError(f"Missing collections {missing}. Start the Flask app once to initialize db.py.")

    existing_batch = sum(db[name].count_documents({"_demo_batch": BATCH}) for name in COUNTS)
    if existing_batch:
        raise RuntimeError(
            f"Demo batch already exists ({existing_batch} documents). "
            "No records were changed. Remove only documents tagged _demo_batch={BATCH!r} "
            "if you intentionally want to regenerate."
        )

    destinations = list(db.destinations.find({"is_active": {"$ne": False}}))
    if not destinations:
        raise RuntimeError("No active destinations found. Preserve/add destinations through the existing app first.")
    # Use the requested Pakistani destinations only when they already exist in this database.
    preferred = ["Skardu", "Hunza", "Islamabad", "Lahore", "Karachi", "Murree", "Swat"]
    by_name = {d.get("name"): d for d in destinations}
    ordered_destinations = [by_name[n] for n in preferred if n in by_name]
    ordered_destinations += [d for d in destinations if d not in ordered_destinations]
    if len(ordered_destinations) == 0:
        raise RuntimeError("No usable destination records found.")

    now = datetime.utcnow()
    today = date.today()
    inserted_collections = list(COUNTS)

    try:
        # 100 users. Passwords use the exact Werkzeug hash format used by app.py.
        user_docs = []
        for i in range(COUNTS["users"]):
            name = f"{random.choice(FIRST_NAMES)} {random.choice(LAST_NAMES)}"
            email = f"demo.user{i+1:03d}@travelmate.example"
            user_docs.append({
                "name": name,
                "email": email,
                "password_hash": generate_password_hash(DEMO_PASSWORD),
                "role": "user",
                "is_active": True,
                "created_at": now - timedelta(days=random.randint(20, 700)),
                "_demo_batch": BATCH,
            })
        user_result = db.users.insert_many(user_docs)
        user_ids = user_result.inserted_ids

        # 100 additional travel options, linked to existing destinations.
        option_docs = []
        for i in range(COUNTS["travel_options"]):
            dest = ordered_destinations[i % len(ordered_destinations)]
            dest_name = dest["name"]
            if i % 2 == 0:
                category = random.choice(HOTEL_CATEGORIES)
                price_ranges = {"Budget": (4500, 9500), "Mid-range": (10000, 22000), "Luxury": (24000, 65000)}
                low, high = price_ranges[category]
                option_docs.append({
                    "name": f"{dest_name} Demo Stay {i+1:03d}",
                    "type": "hotel",
                    "tier": category,
                    "category": category,
                    "price_pkr": money(low, high),
                    "price_unit": "per night",
                    "rating": round(random.uniform(3.5, 5.0), 1),
                    "amenities": random.sample(
                        ["Free Wi-Fi", "Breakfast Included", "Hot Water", "Family Rooms", "Mountain View", "Parking", "Restaurant"],
                        k=3
                    ),
                    "description": f"Demo {category.lower()} accommodation in {dest_name}, Pakistan.",
                    "image": "",
                    "destination_id": dest["_id"],
                    "destination_name": dest_name,
                    "currency": "PKR",
                    "created_at": now,
                    "_demo_batch": BATCH,
                })
            else:
                ttype = random.choice(TRANSPORT_TYPES)
                unit = random.choice(TRANSPORT_UNITS)
                option_docs.append({
                    "name": f"{dest_name} Demo {ttype} Service {i+1:03d}",
                    "type": "transport",
                    "vehicle_type": ttype,
                    "transport_type": ttype,
                    "price_pkr": money(1200, 35000),
                    "price_unit": unit,
                    "rating": round(random.uniform(3.5, 5.0), 1),
                    "driver_included": ttype in ("Jeep / 4x4", "Van", "Private Car", "Cab"),
                    "capacity": random.choice(["1 passenger", "4 passengers", "6 passengers", "10 passengers"]),
                    "description": f"Demo {ttype.lower()} service for visitors in {dest_name}, Pakistan.",
                    "image": "",
                    "destination_id": dest["_id"],
                    "destination_name": dest_name,
                    "currency": "PKR",
                    "created_at": now,
                    "_demo_batch": BATCH,
                })
        db.travel_options.insert_many(option_docs)
        options = list(db.travel_options.find({"_demo_batch": BATCH}))

        # 200 trips. Date windows and limits follow forms.py.
        trip_docs = []
        for i in range(COUNTS["trips"]):
            user_id = user_ids[i % len(user_ids)]
            dest = random.choice(ordered_destinations)
            offset = random.randint(-300, 240)
            departure = today + timedelta(days=offset)
            duration = random.randint(1, 10)  # <= 60-day app limit
            return_date = departure + timedelta(days=duration)
            if return_date < today:
                status = "Completed"
            elif departure > today and random.random() < 0.12:
                status = "Cancelled"
            else:
                status = "Planned"
            trip_docs.append({
                "user_id": user_id,
                "destination_id": dest["_id"],
                "departure_date": midnight(departure),
                "return_date": midnight(return_date),
                "travellers": random.randint(1, 8),
                "total_budget": money(25000, 500000),
                "status": status,
                "notes": f"Demo trip to {dest['name']} with sightseeing and local experiences.",
                "created_at": now - timedelta(days=random.randint(1, 300)),
                "updated_at": now,
                "_demo_batch": BATCH,
            })
        db.trips.insert_many(trip_docs)
        trips = list(db.trips.find({"_demo_batch": BATCH}))

        # Booking records: each option's destination must match the selected trip destination.
        # Create 150 bookings and one matching expense for each booking.
        bookings = []
        booking_expenses = []
        for i in range(COUNTS["bookings"]):
            trip = trips[i % len(trips)]
            trip_options = [o for o in options if o["destination_id"] == trip["destination_id"]]
            if not trip_options:
                trip_options = options
            option = trip_options[i % len(trip_options)]
            is_hotel = option["type"] == "hotel"
            nights = random.randint(1, min(7, max(1, (trip["return_date"] - trip["departure_date"]).days))) if is_hotel else None
            rooms = random.randint(1, 3) if is_hotel else None
            if is_hotel:
                quantity = nights * rooms
                total = round(float(option["price_pkr"]) * quantity, 2)
            else:
                unit = option["price_unit"].lower()
                if unit.startswith(("per ticket", "per seat", "per person")):
                    quantity = min(trip["travellers"], 20)
                elif "day" in unit:
                    quantity = max(1, (trip["return_date"] - trip["departure_date"]).days + 1)
                else:
                    quantity = 1
                total = round(float(option["price_pkr"]) * quantity, 2)
            status = "Cancelled" if random.random() < 0.08 else "Saved"
            booking_id = ObjectId()
            bookings.append({
                "_id": booking_id,
                "user_id": trip["user_id"],
                "trip_id": trip["_id"],
                "travel_option_id": option["_id"],
                "booking_type": option["type"],
                "option_name": option["name"],
                "option_category": option.get("category") or option.get("transport_type") or "",
                "destination_id": option["destination_id"],
                "destination_name": trip_options[0]["destination_name"],
                "price": float(option["price_pkr"]),
                "price_unit": option["price_unit"],
                "quantity": int(quantity),
                "nights": nights,
                "rooms": rooms,
                "total_price": total,
                "status": status,
                "created_at": now - timedelta(days=random.randint(0, 180)),
                "cancelled_at": now if status == "Cancelled" else None,
                "_demo_batch": BATCH,
            })
            # Match create_booking(): cancelled bookings do not keep their generated expense.
            if status == "Saved":
                booking_expenses.append({
                    "user_id": trip["user_id"],
                    "trip_id": trip["_id"],
                    "category": "Accommodation" if is_hotel else "Transport",
                    "amount": total,
                    "description": f"{option['name']} · demo booking expense",
                    "expense_date": trip["departure_date"],
                    "created_at": now,
                    "booking_id": booking_id,
                    "_demo_batch": BATCH,
                })
        db.bookings.insert_many(bookings)

        # Ensure 150 booking-related expenses, including cancelled booking history,
        # so every booking has its own correctly linked expense for analytics.
        # The app's cancellation flow normally deletes that expense; cancelled demo
        # bookings are instead kept as historical analytics records with the same link.
        linked_ids = {e["booking_id"] for e in booking_expenses}
        for b in bookings:
            if b["_id"] not in linked_ids:
                booking_expenses.append({
                    "user_id": b["user_id"],
                    "trip_id": b["trip_id"],
                    "category": "Accommodation" if b["booking_type"] == "hotel" else "Transport",
                    "amount": b["total_price"],
                    "description": f"{b['option_name']} · demo booking expense (cancelled history)",
                    "expense_date": b["created_at"].replace(hour=0, minute=0, second=0, microsecond=0),
                    "created_at": now,
                    "booking_id": b["_id"],
                    "_demo_batch": BATCH,
                })
        db.expenses.insert_many(booking_expenses)

        # Add 100 independent expenses, for 250 total.
        standalone_expenses = []
        for i in range(100):
            trip = trips[(i * 2) % len(trips)]
            category = random.choice(("Food", "Transport", "Activities", "Shopping", "Other"))
            standalone_expenses.append({
                "user_id": trip["user_id"],
                "trip_id": trip["_id"],
                "category": category,
                "amount": money(500, 18000),
                "description": random.choice(EXPENSE_DESCRIPTIONS[category]),
                "expense_date": trip["departure_date"] + timedelta(days=random.randint(0, max(0, (trip["return_date"] - trip["departure_date"]).days))),
                "created_at": now,
                "_demo_batch": BATCH,
            })
        db.expenses.insert_many(standalone_expenses)

        # 200 itinerary items; activity dates always fall inside their parent trip.
        itinerary_docs = []
        for i in range(COUNTS["itinerary_items"]):
            trip = trips[i % len(trips)]
            dest = next(d for d in ordered_destinations if d["_id"] == trip["destination_id"])
            span = max(0, (trip["return_date"] - trip["departure_date"]).days)
            activity_date = trip["departure_date"] + timedelta(days=random.randint(0, span))
            activity_name = random.choice(ACTIVITIES.get(dest["name"], ["Explore local attractions", "Visit a local market", "Enjoy regional food"]))
            start_hour = random.choice([8, 9, 10, 11, 14, 15, 16, 17])
            start_minute = random.choice([0, 15, 30])
            start = time(start_hour, start_minute).strftime("%H:%M")
            end_hour = min(start_hour + random.choice([1, 2, 3]), 21)
            end = time(end_hour, start_minute).strftime("%H:%M")
            itinerary_docs.append({
                "user_id": trip["user_id"],
                "trip_id": trip["_id"],
                "activity_date": trip["departure_date"] + timedelta(days=(activity_date - trip["departure_date"]).days),
                "activity_name": activity_name,
                "location": dest["name"],
                "start_time": start,
                "end_time": end,
                "notes": f"Planned demo activity in {dest['name']}, Pakistan.",
                "created_at": now,
                "updated_at": now,
                "_demo_batch": BATCH,
            })
        db.itinerary_items.insert_many(itinerary_docs)

        # Verify exact batch counts and all ObjectId references before reporting success.
        actual = {name: db[name].count_documents({"_demo_batch": BATCH}) for name in COUNTS}
        assert actual == COUNTS, f"Count mismatch: {actual}"
        valid_user_ids = {u["_id"] for u in db.users.find({"_demo_batch": BATCH}, {"_id": 1})}
        valid_trip_ids = {t["_id"] for t in db.trips.find({"_demo_batch": BATCH}, {"_id": 1})}
        valid_option_ids = {o["_id"] for o in db.travel_options.find({"_demo_batch": BATCH}, {"_id": 1})}
        valid_booking_ids = {b["_id"] for b in db.bookings.find({"_demo_batch": BATCH}, {"_id": 1})}
        assert all(t["user_id"] in valid_user_ids for t in trips)
        assert all(t["destination_id"] in {d["_id"] for d in destinations} for t in trips)
        assert all(b["trip_id"] in valid_trip_ids and b["travel_option_id"] in valid_option_ids for b in bookings)
        assert all(e["trip_id"] in valid_trip_ids and e["booking_id"] in valid_booking_ids for e in booking_expenses)
        assert all(e["trip_id"] in valid_trip_ids for e in standalone_expenses)
        assert all(x["trip_id"] in valid_trip_ids and x["user_id"] in valid_user_ids for x in itinerary_docs)

        print("\nSUCCESS: inserted exactly 1,000 demo records.")
        for name, count in actual.items():
            print(f"  {name:16s} {count:>4}")
        print("  TOTAL           1000")
        print(f"\nDatabase: {DB_NAME}")
        print(f"Demo login password: {DEMO_PASSWORD}")
        print("Demo emails: demo.user001@travelmate.example through demo.user100@travelmate.example")
        print("Existing destination documents and pre-existing project data were not deleted or overwritten.")

    except Exception:
        # Roll back only this generator's tagged documents; never touch existing records.
        for name in inserted_collections:
            db[name].delete_many({"_demo_batch": BATCH})
        raise
    finally:
        client.close()

if __name__ == "__main__":
    main()
