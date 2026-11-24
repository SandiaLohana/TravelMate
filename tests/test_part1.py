"""
test_part1.py - Automated Verification Suite for Part 1
======================================================
Validates all requirements specified in Task 9:
1. Flask starts successfully.
2. MongoDB connects successfully.
3. Database 'travel_mate' is accessible.
4. All seven collections are created/initialized (including itinerary_items).
5. Sample destinations are inserted (Skardu, Lahore, Islamabad, Karachi, Hunza, Murree).
6. Homepage route ('/') opens successfully and displays the main trip-planning headline.
7. Database health-check route ('/health' and '/health-check') returns HTTP 200 and healthy JSON.
8. Verifies indexes on required collections.
9. Verifies sample hotel and transport options with PKR prices.
"""

import sys
from bson import ObjectId
from app import app
from db import get_db, check_db_connection, REQUIRED_COLLECTIONS


def run_tests():
    print("=" * 70)
    print("TRAVEL MATE - PART 1 AUTOMATED VERIFICATION")
    print("=" * 70)

    passed_tests = 0
    total_tests = 8

    # TEST 1: MongoDB Connectivity & Health Check
    print("\n[TEST 1] Verifying MongoDB Connection...")
    status = check_db_connection()
    if status["connected"]:
        print(f"  [PASS] MongoDB is connected successfully at {status['uri']}")
        print(f"  [PASS] Active database: {status['database']}")
        passed_tests += 1
    else:
        print(f"  [FAIL] MongoDB connection failed: {status['error']}")
        return False

    # TEST 2: Database Name Verification
    print("\n[TEST 2] Verifying Database Name...")
    db = get_db()
    if db.name == "travel_mate":
        print(f"  [PASS] Database name is exactly 'travel_mate'")
        passed_tests += 1
    else:
        print(f"  [FAIL] Expected 'travel_mate', got: '{db.name}'")

    # TEST 3: All 7 Required Collections Exist
    print("\n[TEST 3] Verifying All 7 Collections Exist...")
    existing_cols = db.list_collection_names()
    missing_cols = [c for c in REQUIRED_COLLECTIONS if c not in existing_cols]
    if not missing_cols:
        print(f"  [PASS] All 7 collections found: {', '.join(REQUIRED_COLLECTIONS)}")
        passed_tests += 1
    else:
        print(f"  [FAIL] Missing collections: {missing_cols}")

    # TEST 4: Sample Destinations Insertion
    print("\n[TEST 4] Verifying Sample Destinations...")
    expected_destinations = ["Skardu", "Lahore", "Islamabad", "Karachi", "Hunza", "Murree"]
    dest_docs = list(db.destinations.find())
    dest_names = [d["name"] for d in dest_docs]

    all_found = all(name in dest_names for name in expected_destinations)
    if all_found:
        print(f"  [PASS] All 6 sample destinations exist: {', '.join(dest_names)}")
        passed_tests += 1
    else:
        print(f"  [FAIL] Missing destinations. Found: {dest_names}, Expected: {expected_destinations}")

    # TEST 5: Sample Travel Options with PKR Prices & ObjectId Reference
    print("\n[TEST 5] Verifying Travel Options (Hotels & Transport with PKR)...")
    options = list(db.travel_options.find())
    hotel_count = sum(1 for o in options if o.get("type") == "hotel")
    transport_count = sum(1 for o in options if o.get("type") == "transport")
    all_have_pkr = all("price_pkr" in o and o.get("currency") == "PKR" for o in options)
    all_have_objectid_ref = all(isinstance(o.get("destination_id"), ObjectId) for o in options)

    if options and hotel_count > 0 and transport_count > 0 and all_have_pkr and all_have_objectid_ref:
        print(f"  [PASS] Found {len(options)} total travel options ({hotel_count} hotels, {transport_count} transport)")
        print(f"  [PASS] All options have valid ObjectId destination_id references")
        print(f"  [PASS] All options priced in PKR")
        passed_tests += 1
    else:
        print(f"  [FAIL] Travel options verification failed. Total: {len(options)}, Hotels: {hotel_count}, Transport: {transport_count}")

    # TEST 6: Required Database Indexes
    print("\n[TEST 6] Verifying Database Indexes...")
    indexes_verified = True

    # 1. users.email unique
    users_indexes = db.users.index_information()
    has_email_idx = any("email" in dict(idx.get("key", [])) for idx in users_indexes.values())

    # 2. trips.user_id & trips.destination_id
    trips_indexes = db.trips.index_information()
    has_trips_uid = any("user_id" in dict(idx.get("key", [])) for idx in trips_indexes.values())
    has_trips_did = any("destination_id" in dict(idx.get("key", [])) for idx in trips_indexes.values())

    # 3. travel_options.destination_id
    opt_indexes = db.travel_options.index_information()
    has_opt_did = any("destination_id" in dict(idx.get("key", [])) for idx in opt_indexes.values())

    # 4. bookings.trip_id
    bookings_indexes = db.bookings.index_information()
    has_bk_tid = any("trip_id" in dict(idx.get("key", [])) for idx in bookings_indexes.values())

    # 5. expenses.trip_id
    expenses_indexes = db.expenses.index_information()
    has_exp_tid = any("trip_id" in dict(idx.get("key", [])) for idx in expenses_indexes.values())
    itinerary_indexes = db.itinerary_items.index_information()
    has_itinerary_tid = any("trip_id" in dict(idx.get("key", [])) for idx in itinerary_indexes.values())

    if all([has_email_idx, has_trips_uid, has_trips_did, has_opt_did, has_bk_tid, has_exp_tid, has_itinerary_tid]):
        print("  [PASS] users.email index verified")
        print("  [PASS] trips.user_id and trips.destination_id indexes verified")
        print("  [PASS] travel_options.destination_id index verified")
        print("  [PASS] bookings.trip_id index verified")
        print("  [PASS] expenses.trip_id index verified")
        print("  [PASS] itinerary_items.trip_id index verified")
        passed_tests += 1
    else:
        print(f"  [FAIL] One or more indexes missing: email={has_email_idx}, trips_uid={has_trips_uid}, trips_did={has_trips_did}, opt_did={has_opt_did}, bk_tid={has_bk_tid}, exp_tid={has_exp_tid}, itinerary_tid={has_itinerary_tid}")

    # TEST 7: Homepage Route Testing
    print("\n[TEST 7] Testing Flask Homepage Route ('/')...")
    client = app.test_client()
    home_response = client.get("/")
    if home_response.status_code == 200:
        html_content = home_response.get_data(as_text=True)
        if "Plan Your Perfect Trip" in html_content:
            print("  [PASS] Homepage returned HTTP 200 and contains 'Plan Your Perfect Trip'")
            passed_tests += 1
        else:
            print("  [FAIL] 'Plan Your Perfect Trip' not found in HTML response")
    else:
        print(f"  [FAIL] Homepage returned status code {home_response.status_code}")

    # TEST 8: Health-Check Route Testing ('/health' and '/health-check')
    print("\n[TEST 8] Testing Flask Health-Check Routes...")
    health_res = client.get("/health")
    health_check_res = client.get("/health-check")

    if health_res.status_code == 200 and health_check_res.status_code == 200:
        data = health_res.get_json()
        if data.get("status") == "healthy" and data.get("connected") is True:
            print(f"  [PASS] /health returned HTTP 200 with status: {data['status']}")
            print(f"  [PASS] /health-check alias confirmed working")
            print(f"  [PASS] Collections reported by health-check: {data['collections']}")
            passed_tests += 1
        else:
            print(f"  [FAIL] Unexpected JSON payload: {data}")
    else:
        print(f"  [FAIL] Health route returned status {health_res.status_code}")

    # SUMMARY
    print("\n" + "=" * 70)
    print(f"TEST RESULTS: {passed_tests}/{total_tests} Tests Passed")
    print("=" * 70)

    if passed_tests == total_tests:
        print("\n>>> ALL PART 1 REQUIREMENTS VERIFIED SUCCESSFULLY! <<<\n")
        return True
    else:
        print(f"\n>>> {total_tests - passed_tests} test(s) failed. <<<\n")
        return False


if __name__ == "__main__":
    success = run_tests()
    sys.exit(0 if success else 1)

