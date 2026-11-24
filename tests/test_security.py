"""
test_security.py - CSRF, logout, login throttling, health check, error pages, seed data
======================================================================================
"""
import sys
import uuid
from app import app
from db import get_db, init_db
from tests.testkit import Report, csrf_token


def register_and_get_client(email, password="Secret123"):
    app.config["CSRF_ENABLED"] = False
    c = app.test_client()
    c.post("/register", data={"name": "Sec Test", "email": email, "password": password, "confirm_password": password})
    app.config["CSRF_ENABLED"] = True
    return c


def run_tests():
    r = Report("TRAVEL MATE - SECURITY & HOUSEKEEPING")
    app.config["CSRF_ENABLED"] = True
    db = get_db()
    uid = uuid.uuid4().hex[:8]
    email = f"sec_{uid}@example.com"

    r.section("1. CSRF protection")
    c = app.test_client()
    r.check("POST /login without a token is rejected (400)", c.post("/login", data={"email": email, "password": "x"}).status_code == 400)
    r.check("POST /register without a token is rejected (400)", c.post("/register", data={"name": "a", "email": email}).status_code == 400)
    r.check("A wrong token is rejected", c.post("/login", data={"email": email, "password": "x", "csrf_token": "nope"}).status_code == 400)
    token = csrf_token(c)
    r.check("Login and register pages contain a token field", 'name="csrf_token"' in c.get("/login").get_data(as_text=True) and 'name="csrf_token"' in c.get("/register").get_data(as_text=True))
    res = c.post("/login", data={"email": email, "password": "x", "csrf_token": token})
    r.check("A valid token is accepted (normal 'invalid login' response)", res.status_code == 200 and b"Invalid email or password" in res.data)
    r.check("The 400 page is a friendly error page", b"expired" in c.post("/login", data={}).data)

    r.section("2. Logout is POST-only and protected")
    app.config["CSRF_ENABLED"] = False
    user = register_and_get_client(email)
    app.config["CSRF_ENABLED"] = False
    user.post("/login", data={"email": email, "password": "Secret123"})
    app.config["CSRF_ENABLED"] = True
    r.check("Logged-in user can open the dashboard", user.get("/dashboard").status_code == 200)
    r.check("GET /logout is not allowed (405)", user.get("/logout").status_code == 405)
    r.check("Still logged in after a GET /logout", user.get("/dashboard").status_code == 200)
    r.check("POST /logout without a token is rejected", user.post("/logout").status_code == 400)
    tok = csrf_token(user)
    res = user.post("/logout", data={"csrf_token": tok})
    r.check("POST /logout with a token logs out", res.status_code == 302 and user.get("/dashboard").status_code == 302)
    home = user.get("/").get_data(as_text=True)
    r.check("Navbar shows Log In / Sign Up again", "Log In" in home and "Sign Up" in home)

    r.section("3. Login throttling")
    app.config["CSRF_ENABLED"] = False
    t_email = f"throttle_{uid}@example.com"
    t_client = register_and_get_client(t_email)
    app.config["CSRF_ENABLED"] = False
    codes = [t_client.post("/login", data={"email": t_email, "password": "wrong"}).status_code for _ in range(5)]
    r.check("First 5 wrong passwords get the normal response (200)", codes == [200] * 5, codes)
    res = t_client.post("/login", data={"email": t_email, "password": "Secret123"})
    r.check("6th attempt is blocked (429) even with the right password", res.status_code == 429 and b"Too many failed attempts" in res.data)
    other = app.test_client().post("/login", data={"email": f"someone_else_{uid}@example.com", "password": "x"})
    r.check("A different email is not affected", other.status_code == 200)

    r.section("4. Redirect safety after login")
    safe_email = f"safe_{uid}@example.com"
    register_and_get_client(safe_email)
    app.config["CSRF_ENABLED"] = False
    for nxt in ("//evil.com", "https://evil.com", "/\\evil.com"):
        res = app.test_client().post(f"/login?next={nxt}", data={"email": safe_email, "password": "Secret123"})
        r.check(f"next={nxt!r} is ignored", res.status_code == 302 and "evil" not in res.headers["Location"], res.headers.get("Location"))
    res = app.test_client().post("/login?next=/destinations", data={"email": safe_email, "password": "Secret123"})
    r.check("next=/destinations is honoured", res.headers["Location"].endswith("/destinations"))

    r.section("5. Health check and error pages")
    health = app.test_client().get("/health").get_json()
    r.check("/health reports healthy", health["status"] == "healthy")
    r.check("/health does NOT expose the connection URI", "uri" not in health and "mongodb" not in str(health).lower().replace("mongodb ", ""))
    page = app.test_client().get("/this-page-does-not-exist")
    r.check("Unknown URL shows the branded 404 page", page.status_code == 404 and b"Page not found" in page.data and b"Travel" in page.data)

    r.section("6. Configuration")
    src = open("app.py", encoding="utf-8").read()
    r.check("No secret key written in app.py", "travelmate_default_secret_key" not in src and "development_secret" not in src)
    r.check("SECRET_KEY is set at runtime", bool(app.config["SECRET_KEY"]) and len(app.config["SECRET_KEY"]) >= 16)
    readme = open("README.md", encoding="utf-8").read()
    r.check("README does not publish a real secret key", "travelmate_development_secret_key" not in readme)

    r.section("7. Seed data")
    before = (db.destinations.count_documents({}), db.travel_options.count_documents({}))
    init_db()
    after = (db.destinations.count_documents({}), db.travel_options.count_documents({}))
    r.check("Re-running init_db creates no duplicates", before == after, f"{before} -> {after}")
    r.check("6 destinations and 42 options (24 original + 12 demo hotels + 6 demo transport)", before == (6, 42), before)
    r.check("Every destination has an image stored in MongoDB", db.destinations.count_documents({"image": {"$exists": True, "$ne": ""}}) == 6)
    r.check("Every travel option has an image field (empty uses local fallback photo)", db.travel_options.count_documents({"image": {"$exists": True}}) == 42)
    r.check("Every option has a PKR price and a price unit", db.travel_options.count_documents({"price_pkr": {"$gt": 0}, "price_unit": {"$exists": True}}) == 42)

    app.config["CSRF_ENABLED"] = True
    return r.finish()


if __name__ == "__main__":
    sys.exit(0 if run_tests() else 1)
