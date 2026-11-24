"""Tiny helper shared by the newer test files (prints PASS/FAIL lines and counts them)."""
from datetime import date, timedelta


class Report:
    def __init__(self, title):
        self.title = title
        self.passed = 0
        self.failed = 0
        print("=" * 72)
        print(title)
        print("=" * 72)

    def section(self, name):
        print(f"\n[{name}]")

    def check(self, label, condition, detail=""):
        if condition:
            self.passed += 1
            print(f"  [PASS] {label}")
        else:
            self.failed += 1
            print(f"  [FAIL] {label}" + (f"  ->  {detail}" if detail else ""))
        return bool(condition)

    def finish(self):
        total = self.passed + self.failed
        print("\n" + "=" * 72)
        print(f"{self.title}: {self.passed}/{total} checks passed")
        print("=" * 72)
        return self.failed == 0


def future(days):
    """ISO date `days` from today, so date tests never go stale."""
    return (date.today() + timedelta(days=days)).isoformat()


def csrf_token(client):
    """Load a page so the session has a CSRF token, then return it."""
    client.get("/login")
    with client.session_transaction() as sess:
        return sess.get("_csrf_token")
