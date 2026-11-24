"""
auth.py - who is logged in, and who may open which page
=======================================================
The role and the active flag are always read from MongoDB on every request, never trusted from the
session cookie. So a deactivated account is logged out at once and a demoted admin loses access at once.
"""
from functools import wraps

from flask import abort, flash, g, redirect, request, session, url_for

from db import find_user_by_id


def current_user():
    """The logged-in user document, or None (not logged in, deleted or deactivated). Cached per request."""
    if "_current_user" not in g:
        user = find_user_by_id(session.get("user_id")) if session.get("user_id") else None
        if user is not None and user.get("is_active") is False:
            user = None
        g._current_user = user
    return g._current_user


def _to_login():
    session.clear()
    flash("Please log in to continue.", "warning")
    return redirect(url_for("login", next=request.full_path.rstrip("?")))


def login_required(f):
    """Protect routes from visitors who are not logged in (or whose account was deactivated)."""
    @wraps(f)
    def decorated(*args, **kwargs):
        if current_user() is None:
            return _to_login()
        return f(*args, **kwargs)
    return decorated


def admin_required(f):
    """Only users whose role in the database is 'admin'. Everyone else gets 403 (visitors go to the login page)."""
    @wraps(f)
    def decorated(*args, **kwargs):
        user = current_user()
        if user is None:
            return _to_login()
        if user.get("role") != "admin":
            abort(403)
        return f(*args, **kwargs)
    return decorated
