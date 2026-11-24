"""
test_part2_5.py - Navigation, Destinations & Search
===================================================
Homepage (destination + dates + travellers), destination catalog with travel-style chips,
destination-specific detail pages, and search by destination with stay dates and travellers.
Travel style and budget are NOT part of the homepage search any more; style is a browse
filter on /destinations and hotel sorting is available on the results page.
"""
import re
import sys
from app import app
from db import get_db, get_style_counts, TRAVEL_STYLES
from tests.testkit import Report, future

app.config["CSRF_ENABLED"] = False


def run_tests():
    r = Report("TRAVEL MATE - NAVIGATION, DESTINATIONS & SEARCH")
    client = app.test_client()
    db = get_db()
    dests = {d["name"]: d for d in db.destinations.find({})}

    r.section("1. Homepage")
    html = client.get("/").get_data(as_text=True)
    r.check("Hero heading 'Plan Your Perfect Trip'", "Plan Your Perfect Trip" in html)
    form = re.search(r'<form id="searchForm".*?</form>', html, re.S)
    form_html = form.group(0) if form else ""
    r.check("Search form has destination, check-in, check-out, travellers",
            all(f'name="{n}"' in form_html for n in ("destination", "check_in", "check_out", "travelers")))
    r.check("Search form has NO travel style or budget fields",
            'name="travel_style"' not in form_html and 'name="budget"' not in form_html)
    r.check("Exactly 3 popular destination cards (Skardu, Hunza, Murree)",
            html.count('class="card dest-card') == 3 and all(n in html for n in ("Skardu", "Hunza", "Murree")))
    r.check("'View All Destinations (6)' link present", "View All Destinations (6)" in html)
    nav = re.search(r'<nav.*?</nav>', html, re.S).group(0)
    r.check("Navbar: Home, Destinations and Plan a Trip (opens the trip form, not the search page)",
            all(x in nav for x in ("Home", "Destinations", "Plan a Trip")) and 'href="/trips/new"' in nav and 'href="/search"' not in nav)
    r.check("3 feature titles present",
            all(t in html for t in ("Smart Budget Management", "Travel Cost Comparison", "Easy Trip Planning")))
    r.check("No technical / project text on the public homepage",
            not any(t in html for t in ("MongoDB", "ADBMS", "collection", "Part 2", "Part 3", "Verified")))

    r.section("2. Destinations catalog")
    html = client.get("/destinations").get_data(as_text=True)
    r.check("All 6 destinations listed", all(n in html for n in dests))
    r.check("Each card links to its own ObjectId page",
            all(f"/destination/{d['_id']}" in html for d in dests.values()))

    r.section("3. Travel style chips (no dead ends)")
    counts = {c["name"]: c["count"] for c in get_style_counts()}
    manual = {s: db.destinations.count_documents({"travel_styles": s}) for s in TRAVEL_STYLES}
    r.check("Chip counts come from the database and match a manual count", counts == {k: v for k, v in manual.items() if v}, f"{counts} vs {manual}")
    dead = []
    for style in counts:
        page = client.get("/destinations", query_string={"style": style}).get_data(as_text=True)
        shown = [n for n in dests if f"/destination/{dests[n]['_id']}" in page]
        expected = [d["name"] for d in db.destinations.find({"travel_styles": style})]
        if not shown or sorted(shown) != sorted(expected):
            dead.append((style, shown, expected))
    r.check("Every style chip shows exactly the destinations that offer it", not dead, dead)
    cult = client.get("/destinations?style=Culture+%26+Heritage").get_data(as_text=True)
    r.check("Murree and Skardu are NOT listed under Culture & Heritage",
            f"/destination/{dests['Murree']['_id']}" not in cult and f"/destination/{dests['Skardu']['_id']}" not in cult)
    total = db.destinations.count_documents({})
    r.check("No chip covers all destinations (every chip really filters)", all(c < total for c in counts.values()), counts)
    expected_styles = {
        "Skardu": {"Adventure", "Nature"},
        "Hunza": {"Nature", "Culture & Heritage", "Adventure"},
        "Murree": {"Family", "Relaxation", "Nature"},
        "Lahore": {"Culture & Heritage", "Family"},
        "Karachi": {"Relaxation", "Family", "Culture & Heritage"},
        "Islamabad": {"Nature", "Family", "Culture & Heritage"},
    }
    r.check("Each destination has its agreed 2-3 style tags", all(set(dests[n]["travel_styles"]) == st for n, st in expected_styles.items()))
    r.check("Unknown style falls back to the full list", all(f"/destination/{d['_id']}" in client.get("/destinations?style=Bogus").get_data(as_text=True) for d in dests.values()))

    r.section("4. Destination detail pages (own hotels and transport only)")
    leaks = []
    for name, d in dests.items():
        res = client.get(f"/destination/{d['_id']}")
        page = res.get_data(as_text=True)
        own = [o["name"] for o in db.travel_options.find({"destination_id": d["_id"]})]
        foreign = [o["name"] for o in db.travel_options.find({"destination_id": {"$ne": d["_id"]}})]
        if res.status_code != 200 or f"<h1 class=\"fw-extrabold mb-3\">{name}</h1>" not in page:
            leaks.append((name, "wrong page"))
        if not all(n.replace("&", "&amp;").replace("'", "&#39;") in page or n in page for n in own):
            leaks.append((name, "missing own option"))
        bad = [n for n in foreign if n in page]
        if bad:
            leaks.append((name, bad))
    r.check("All 6 pages open, show their own options and nothing from other destinations", not leaks, leaks)
    r.check("Invalid / unknown ids redirect to the catalog",
            client.get("/destination/garbage").status_code == 302 and client.get("/destination/000000000000000000000000").status_code == 302)
    hz = client.get(f"/destination/{dests['Hunza']['_id']}").get_data(as_text=True)
    r.check("Detail page has Hotels and Transport tabs", "Hotels (" in hz and "Transport (" in hz)

    r.section("5. Search by destination")
    page = client.get("/search?destination=Hunza").get_data(as_text=True)
    r.check("Hunza results show Hunza hotels and transport",
            all(n in page for n in ("Hunza Serena Inn", "Eagle", "Mountain Jeep")))
    others = [o["name"] for o in db.travel_options.find({"destination_id": {"$ne": dests["Hunza"]["_id"]}})]
    r.check("Results never include another destination's options", not [n for n in others if n in page])
    page = client.get("/search").get_data(as_text=True)
    r.check("Search without a destination asks where to go and lists all 6 destinations",
            "Where would you like to go?" in page and all(f"/destination/{d['_id']}" in page for d in dests.values()))
    r.check("Search without a destination shows no hotel prices dump", "Hotels (" not in page)
    page = client.get("/search?destination=Atlantis").get_data(as_text=True)
    r.check("Unknown destination gives a clear message and no fake results", "couldn't find" in page and "Hotels (" not in page)

    r.section("6. Dates, nights and travellers")
    ci, co = future(30), future(33)
    page = client.get(f"/search?destination=Skardu&check_in={ci}&check_out={co}&travelers=3").get_data(as_text=True)
    r.check("3 nights x PKR 8,500 = PKR 25,500 for Karakoram Riverside Lodge", "25,500" in page and "3 nights" in page)
    page = client.get(f"/search?destination=Skardu&check_in={ci}&check_out={co}&travelers=3&tab=transport").get_data(as_text=True)
    r.check("Per-ticket flight x 3 travellers = PKR 96,000", "96,000" in page and "3 travellers" in page)
    prado = re.search(r"4x4 Toyota Prado Jeep Safari.*?</article>", page, re.S)
    r.check("Per-day jeep is not multiplied by travellers", bool(prado) and "54,000" not in prado.group(0))
    cases = {
        "only check-in": (f"check_in={future(10)}", "both"),
        "past check-in": ("check_in=2020-01-01&check_out=2020-01-03", "past"),
        "check-out before check-in": (f"check_in={future(10)}&check_out={future(8)}", "after check-in"),
        "stay over 30 nights": (f"check_in={future(10)}&check_out={future(60)}", "30 nights"),
        "garbage dates": ("check_in=abc&check_out=def", "valid dates"),
    }
    for label, (qs, expect) in cases.items():
        page = client.get(f"/search?destination=Skardu&{qs}").get_data(as_text=True)
        r.check(f"Date error shown for {label}", expect in page and "25,500" not in page)
    for bad in ("999", "0", "abc", "-3"):
        page = client.get(f"/search?destination=Skardu&travelers={bad}").get_data(as_text=True)
        r.check(f"travelers={bad} falls back to the default of 2 travellers",
                'name="travelers" class="form-control" min="1" max="20" value="2"' in page, bad)
    page = client.get("/search?destination=Skardu&travelers=5").get_data(as_text=True)
    r.check("A valid traveller count (5) is kept", 'min="1" max="20" value="5"' in page)

    return r.finish()


if __name__ == "__main__":
    sys.exit(0 if run_tests() else 1)
