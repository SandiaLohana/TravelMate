"""
create_admin.py - create an administrator account (or promote an existing user)
===============================================================================

    python create_admin.py                    asks for a name, an email and a password
    python create_admin.py --promote EMAIL    makes an existing Travel Mate user an admin

There is no built-in admin account and no default password: you choose the credentials here, and only
a password hash is stored in MongoDB. Run it once, then log in on the website with that email.
"""
import argparse
import getpass
import re
import sys

from pymongo.errors import DuplicateKeyError
from werkzeug.security import generate_password_hash

from db import create_user, find_user_by_email, get_db, init_db

EMAIL_REGEX = r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$"
MIN_PASSWORD_LENGTH = 8


def make_admin(name, email, password):
    """Create a new admin. Returns (ok, message)."""
    name = (name or "").strip()
    email = (email or "").strip().lower()
    if not 2 <= len(name) <= 60:
        return False, "Enter a name of 2 to 60 characters."
    if not re.match(EMAIL_REGEX, email):
        return False, "Enter a valid email address."
    if len(password or "") < MIN_PASSWORD_LENGTH:
        return False, f"The password must be at least {MIN_PASSWORD_LENGTH} characters long."
    if find_user_by_email(email):
        return False, "A user with this email already exists. Use --promote to make that user an admin."
    try:
        create_user(name=name, email=email, password_hash=generate_password_hash(password), role="admin")
    except DuplicateKeyError:
        return False, "A user with this email already exists."
    return True, f"Admin account created for {email}. You can log in on the website now."


def promote_user(email):
    """Make an existing user an admin (and make sure the account is active). Returns (ok, message)."""
    email = (email or "").strip().lower()
    user = find_user_by_email(email)
    if not user:
        return False, "No user with this email was found."
    if user.get("role") == "admin":
        return False, "This user is already an admin."
    get_db().users.update_one({"_id": user["_id"]}, {"$set": {"role": "admin", "is_active": True}})
    return True, f"{email} is now an admin."


def main(argv=None):
    parser = argparse.ArgumentParser(description="Create or promote a Travel Mate administrator.")
    parser.add_argument("--promote", metavar="EMAIL", help="make an existing user an admin")
    args = parser.parse_args(argv)
    init_db()

    if args.promote:
        ok, message = promote_user(args.promote)
    else:
        name = input("Full name: ")
        email = input("Email: ")
        password = getpass.getpass(f"Password (at least {MIN_PASSWORD_LENGTH} characters): ")
        if password != getpass.getpass("Repeat the password: "):
            ok, message = False, "The passwords do not match."
        else:
            ok, message = make_admin(name, email, password)
    print(message)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
