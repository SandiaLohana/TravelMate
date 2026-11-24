"""Search results, hotel sorting, and local fallback photo checks."""
import sys
from app import app
from db import get_db, search_stays
from tests.testkit import Report

app.config["CSRF_ENABLED"] = False


def run_tests():
    r = Report("TRAVEL MATE - SEARCH SORTING & PHOTO FALLBACK")
    client = app.test_client()
    db = get_db()

    r.section("1. Hotel price-range controls are removed")
    page = client.get("/search?destination=Hunza").get_data(as_text=True)
    r.check("No minimum price input", 'name="min_price"' not in page)
    r.check("No maximum price input", 'name="max_price"' not in page)
    r.check("No price range filter heading", "Filter hotels" not in page)
    r.check("All Hunza hotels are listed", "Hotels (4)" in page)
    r.check("Legacy min/max query parameters are ignored", "Hotels (4)" in client.get("/search?destination=Hunza&min_price=1&max_price=2").get_data(as_text=True))

    r.section("2. Sorting remains available")
    asc = [h["price_pkr"] for h in search_stays("Murree", sort="price_asc")["hotels"]]
    desc = [h["price_pkr"] for h in search_stays("Murree", sort="price_desc")["hotels"]]
    r.check("Price low-to-high sorting works", asc == sorted(asc) and len(asc) >= 2, asc)
    r.check("Price high-to-low sorting works", desc == sorted(desc, reverse=True), desc)
    r.check("Unknown sort safely falls back", client.get("/search?destination=Murree&sort=bogus").status_code == 200)

    r.section("3. Local hotel and transport fallback photos")
    page = client.get("/search?destination=Karachi").get_data(as_text=True)
    r.check("Hotel cards use bundled hotel photos", "/static/images/hotel-" in page)
    transport_page = client.get("/search?destination=Hunza&tab=transport").get_data(as_text=True)
    r.check("Transport cards use bundled transport photos", "/static/images/transport-" in transport_page)
    r.check("No neutral missing-photo placeholders in results", "placeholder-hotel.svg" not in page and "placeholder-transport.svg" not in transport_page)

    r.section("4. Destination separation and transport units")
    hunza = db.destinations.find_one({"name": "Hunza"})
    results = search_stays("Hunza")
    r.check("All hotel results belong to Hunza", all(x["destination_id"] == hunza["_id"] and x["type"] == "hotel" for x in results["hotels"]))
    r.check("All transport results belong to Hunza", all(x["destination_id"] == hunza["_id"] and x["type"] == "transport" for x in results["transports"]))
    r.check("Transport retains its own price units", all(x.get("price_unit") for x in results["transports"]))

    return r.finish()


if __name__ == "__main__":
    sys.exit(0 if run_tests() else 1)
