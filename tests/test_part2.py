"""
test_part2.py - Comprehensive Authentication Verification Suite
==============================================================
Validates all requirements specified in Part 2:
1. User registration with valid credentials.
2. Form field validation (missing fields, invalid email, password length, password mismatch).
3. Secure password hashing with Werkzeug (verifies plain-text password is NEVER saved).
4. Duplicate email prevention (rejects existing email in MongoDB).
5. Default role set to 'user'.
6. User login with valid credentials (session generation).
7. Invalid login handling (wrong password, unknown email).
8. Protected route access control (unauthorized /dashboard access blocked).
9. User dashboard access when authenticated (displays user details).
10. Logout functionality (clears session and protects dashboard again).
11. Navigation bar integration (conditional display of auth vs logged-in links).
"""

import sys
import uuid
from werkzeug.security import check_password_hash
from app import app

# Form posts in this file do not carry a CSRF token; token enforcement is verified in test_security.py
app.config["CSRF_ENABLED"] = False
from db import get_db, find_user_by_email


def run_tests():
    print("=" * 70)
    print("TRAVEL MATE - PART 2 AUTHENTICATION VERIFICATION")
    print("=" * 70)

    db = get_db()
    passed = 0
    total = 11

    # Unique test email to ensure isolation
    test_id = uuid.uuid4().hex[:8]
    test_email = f"testuser_{test_id}@example.com"
    test_password = "Password123!"
    test_name = f"Test Traveler {test_id}"

    # TEST 1: Registration Page (GET /register)
    print("\n[TEST 1] Testing Registration Page Accessibility...")
    client = app.test_client()
    res = client.get("/register")
    if res.status_code == 200 and "Join Travel Mate" in res.get_data(as_text=True):
        print("  [PASS] /register returns HTTP 200 with registration form")
        passed += 1
    else:
        print(f"  [FAIL] /register failed with status {res.status_code}")

    # TEST 2: Registration Validation Checks
    print("\n[TEST 2] Testing Registration Form Validation...")
    # 2a. Missing fields
    res_missing = client.post("/register", data={"name": "", "email": test_email, "password": "123", "confirm_password": "123"}, follow_redirects=True)
    val_missing = "All fields are required" in res_missing.get_data(as_text=True)

    # 2b. Invalid email format
    res_bad_email = client.post("/register", data={"name": test_name, "email": "notanemail", "password": test_password, "confirm_password": test_password}, follow_redirects=True)
    val_bad_email = "valid email" in res_bad_email.get_data(as_text=True)

    # 2c. Short password (< 6 chars)
    res_short_pwd = client.post("/register", data={"name": test_name, "email": test_email, "password": "123", "confirm_password": "123"}, follow_redirects=True)
    val_short_pwd = "at least 6 characters" in res_short_pwd.get_data(as_text=True)

    # 2d. Password mismatch
    res_mismatch = client.post("/register", data={"name": test_name, "email": test_email, "password": test_password, "confirm_password": "DifferentPassword"}, follow_redirects=True)
    val_mismatch = "Passwords do not match" in res_mismatch.get_data(as_text=True)

    if all([val_missing, val_bad_email, val_short_pwd, val_mismatch]):
        print("  [PASS] Field presence, email regex, min length, and password match validations verified")
        passed += 1
    else:
        print(f"  [FAIL] Validation failures: missing={val_missing}, bad_email={val_bad_email}, short_pwd={val_short_pwd}, mismatch={val_mismatch}")

    # TEST 3: User Registration & Real MongoDB Insertion
    print("\n[TEST 3] Testing Valid Registration in MongoDB...")
    reg_response = client.post(
        "/register",
        data={
            "name": test_name,
            "email": test_email,
            "password": test_password,
            "confirm_password": test_password,
        },
        follow_redirects=False,
    )

    user_doc = find_user_by_email(test_email)
    if reg_response.status_code == 302 and user_doc:
        print(f"  [PASS] User successfully created in MongoDB 'users' collection (ID: {user_doc['_id']})")
        print("  [PASS] Redirected to login page after registration")
        passed += 1
    else:
        print(f"  [FAIL] Registration failed. Status: {reg_response.status_code}, User in DB: {bool(user_doc)}")

    # TEST 4: Secure Password Hashing with Werkzeug
    print("\n[TEST 4] Verifying Password Hashing Security...")
    if user_doc:
        pwd_hash = user_doc.get("password_hash", "")
        # Password must not be plain text
        is_not_plaintext = test_password not in pwd_hash
        # Werkzeug check_password_hash must verify it
        hash_verifies = check_password_hash(pwd_hash, test_password)

        if is_not_plaintext and hash_verifies:
            print("  [PASS] Plaintext password is NEVER stored")
            print(f"  [PASS] Password verified with Werkzeug cryptographic hash: {pwd_hash[:25]}...")
            passed += 1
        else:
            print(f"  [FAIL] Hashing check failed: not_plaintext={is_not_plaintext}, hash_verifies={hash_verifies}")
    else:
        print("  [FAIL] User document not found for hash inspection")

    # TEST 5: Default User Role Verification
    print("\n[TEST 5] Verifying Default Role in MongoDB...")
    if user_doc and user_doc.get("role") == "user":
        print("  [PASS] Default role is correctly set to 'user'")
        passed += 1
    else:
        print(f"  [FAIL] Role was expected to be 'user', got: {user_doc.get('role') if user_doc else 'None'}")

    # TEST 6: Duplicate Email Registration Prevention
    print("\n[TEST 6] Testing Duplicate Email Rejection...")
    dup_res = client.post(
        "/register",
        data={
            "name": "Duplicate Person",
            "email": test_email,
            "password": "AnotherPassword123",
            "confirm_password": "AnotherPassword123",
        },
        follow_redirects=True,
    )
    dup_html = dup_res.get_data(as_text=True)
    if "already exists" in dup_html:
        # Confirm collection count didn't duplicate
        user_matches = list(db.users.find({"email": test_email.lower()}))
        if len(user_matches) == 1:
            print("  [PASS] Duplicate registration rejected with clear error message")
            print("  [PASS] MongoDB contains exactly 1 document for this email")
            passed += 1
        else:
            print(f"  [FAIL] Multiple documents found: {len(user_matches)}")
    else:
        print("  [FAIL] Duplicate registration did not show 'already exists' warning")

    # TEST 7: Invalid Login Handling
    print("\n[TEST 7] Testing Invalid Login Rejections...")
    # 7a. Incorrect password
    bad_pwd_res = client.post("/login", data={"email": test_email, "password": "WrongPassword"}, follow_redirects=True)
    rej_bad_pwd = "Invalid email or password" in bad_pwd_res.get_data(as_text=True)

    # 7b. Non-existent email
    unknown_email_res = client.post("/login", data={"email": "nobody_exists_12345@nowhere.com", "password": "SomePassword"}, follow_redirects=True)
    rej_unknown = "Invalid email or password" in unknown_email_res.get_data(as_text=True)

    if rej_bad_pwd and rej_unknown:
        print("  [PASS] Incorrect passwords rejected securely")
        print("  [PASS] Unknown emails rejected securely with standard error message")
        passed += 1
    else:
        print(f"  [FAIL] Invalid login checks failed: bad_pwd={rej_bad_pwd}, unknown={rej_unknown}")

    # TEST 8: Protected Route Protection (Session Security)
    print("\n[TEST 8] Testing Route Protection (Unauthenticated Access)...")
    anon_client = app.test_client()
    dash_res = anon_client.get("/dashboard", follow_redirects=False)
    if dash_res.status_code == 302 and "/login" in dash_res.headers.get("Location", ""):
        # Follow redirect and verify warning flash
        dash_redirect_res = anon_client.get("/dashboard", follow_redirects=True)
        if "Please log in to continue" in dash_redirect_res.get_data(as_text=True):
            print("  [PASS] Unauthenticated access to /dashboard correctly blocked (HTTP 302 to /login)")
            print("  [PASS] Flash warning message presented to visitor")
            passed += 1
        else:
            print("  [FAIL] Warning message not found after redirect")
    else:
        print(f"  [FAIL] /dashboard returned unexpected status: {dash_res.status_code}")

    # TEST 9: Valid User Login & Session Generation
    print("\n[TEST 9] Testing Valid Login & Session Creation...")
    auth_client = app.test_client()
    login_res = auth_client.post(
        "/login",
        data={"email": test_email, "password": test_password},
        follow_redirects=False,
    )

    if login_res.status_code == 302 and "/dashboard" in login_res.headers.get("Location", ""):
        with auth_client.session_transaction() as sess:
            session_valid = (
                sess.get("user_id") == str(user_doc["_id"])
                and sess.get("user_email") == test_email
                and sess.get("user_name") == test_name
                and sess.get("user_role") == "user"
            )

        if session_valid:
            print("  [PASS] Login succeeded, redirected to /dashboard")
            print(f"  [PASS] Flask session populated with user_id: {user_doc['_id']}")
            passed += 1
        else:
            print("  [FAIL] Session transaction variables invalid")
    else:
        print(f"  [FAIL] Login returned status {login_res.status_code}")

    # TEST 10: Authenticated Dashboard Access
    print("\n[TEST 10] Testing Authenticated Dashboard Rendering...")
    auth_dash_res = auth_client.get("/dashboard")
    auth_dash_html = auth_dash_res.get_data(as_text=True)

    if auth_dash_res.status_code == 200 and test_name in auth_dash_html and test_email in auth_dash_html:
        print(f"  [PASS] Dashboard loaded for user '{test_name}'")
        print("  [PASS] Welcome message and account email shown (full dashboard arrives with trips)")
        passed += 1
    else:
        print(f"  [FAIL] Dashboard render failed or missing username. Status: {auth_dash_res.status_code}")

    # TEST 11: Navigation Integration & Logout
    print("\n[TEST 11] Testing Navigation Integration & Logout...")
    # Check that authenticated user sees Dashboard and Logout on the homepage
    home_auth = auth_client.get("/").get_data(as_text=True)
    has_dash_link = "Dashboard" in home_auth
    has_logout_link = "Log Out" in home_auth

    # Execute logout
    logout_res = auth_client.post("/logout", follow_redirects=True)
    logout_html = logout_res.get_data(as_text=True)
    has_logout_msg = "successfully logged out" in logout_html

    # Check dashboard is protected again
    post_logout_dash = auth_client.get("/dashboard", follow_redirects=False)
    dash_reprotected = post_logout_dash.status_code == 302

    # Check unauthenticated homepage shows Login & Sign Up
    home_anon = auth_client.get("/").get_data(as_text=True)
    has_login_btn = "Log In" in home_anon
    has_signup_btn = "Sign Up" in home_anon

    if all([has_dash_link, has_logout_link, has_logout_msg, dash_reprotected, has_login_btn, has_signup_btn]):
        print("  [PASS] Homepage shows Dashboard/Logout when logged in")
        print("  [PASS] /logout clears session securely and redirects to homepage with flash message")
        print("  [PASS] Subsequent /dashboard attempt blocked after logout")
        print("  [PASS] Homepage shows Log In/Sign Up when logged out")
        passed += 1
    else:
        print(f"  [FAIL] Nav/Logout check failed: dash_link={has_dash_link}, logout_link={has_logout_link}, msg={has_logout_msg}, reprotected={dash_reprotected}, login={has_login_btn}")

    # Cleanup test user from MongoDB
    db.users.delete_one({"_id": user_doc["_id"]})

    # SUMMARY
    print("\n" + "=" * 70)
    print(f"PART 2 TEST RESULTS: {passed}/{total} Tests Passed")
    print("=" * 70)

    if passed == total:
        print("\n>>> ALL PART 2 AUTHENTICATION REQUIREMENTS VERIFIED! <<<\n")
        return True
    else:
        print(f"\n>>> {total - passed} test(s) failed. <<<\n")
        return False


if __name__ == "__main__":
    success = run_tests()
    sys.exit(0 if success else 1)

