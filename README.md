# Travel Mate — Trip Planner & Booking Analytics

University ADBMS project. Flask + MongoDB (PyMongo) + Bootstrap 5. MongoDB is the only database.
Prices are indicative demo prices in PKR; the site makes no real reservations and takes no payments.

## Status

| Area | State |
|---|---|
| Homepage search (destination, dates, travellers) | Done |
| Destinations catalog with travel-style chips (counts from a MongoDB aggregation) | Done |
| Destination pages (own hotels / transport only, tabs, sorting, stay totals) | Done |
| Search results (price-per-night range, sorting, empty states, hotels / transport tabs) | Done |
| Register, login, logout (POST), CSRF protection, login throttling | Done |
| Trips: create, edit, cancel / restore, delete, My Trips list, Trip page | Done |
| Daily itinerary: add, edit, delete activities and block overlapping times | Added |
| Expenses: add, edit, delete, 6 categories, spending chart | Done |
| Smart Budget Alerts (80% warning, 100% exceeded, remaining, usage %) | Done |
| Dashboard with real numbers (trips, spent, remaining budget, next trip, activity, chart) | Done |
| Travel Cost Comparison (2-3 options, like-for-like savings) | Done |
| Add to trip and Bookings (list, details, cancel) | Done |
| Admin panel: users, destinations, hotels / transport, bookings, overview | Done |
| Destination popularity analytics with MongoDB aggregation and admin bar chart | Done |

## Project structure

The application is split by responsibility: `app.py` handles web routes, `auth.py` handles access checks, `db.py` owns MongoDB queries, and `budget.py`, `pricing.py` and `forms.py` hold reusable business rules and validation. HTML templates and static assets stay in dedicated folders, automated tests are grouped under `tests/`, and project notes are stored in `docs/`.

```text
app.py              Flask routes, CSRF, login throttling, error pages
budget.py           Budget alerts (80% / 100%), pure functions
admin.py            Admin panel routes (Flask blueprint, role-protected)
auth.py             Who is logged in; login_required and admin_required
create_admin.py     Creates an admin account (or promotes a user)
pricing.py          Price units, categories, totals and fair price comparisons
forms.py            Validation of trip and expense forms
db.py               MongoDB connection, indexes, seed data and database queries
templates/          Website pages and shared page components
static/             CSS, JavaScript and images
set_image.py        Attach your own photo to a destination / hotel / transport option
tests/              Automated test suite (all test_*.py files and shared testkit.py)
docs/               Project improvement notes and supporting documentation
```

## Database collections

MongoDB creates these collections on first startup: `users`, `destinations`, `trips`, `travel_options`, `bookings`, `expenses`, and `itinerary_items`.

## Setup

1. Install MongoDB Community Server and (optionally) MongoDB Compass. The default URI is `mongodb://localhost:27017/`.
2. Install dependencies:
   ```powershell
   pip install -r requirements.txt
   ```
3. Create your `.env` from the template and set a secret key:
   ```powershell
   copy .env.example .env
   python -c "import secrets; print(secrets.token_hex(32))"
   ```
   Paste the printed value after `SECRET_KEY=` in `.env`. Without it the app still starts, but with a temporary key
   (everyone is logged out on every restart).
4. Start the app (it creates collections, indexes and demo data on first run):
   ```powershell
   python app.py
   ```
   Open http://127.0.0.1:5000/

Updating an existing database: starting the app again adds the new demo hotels and fills in missing `image` fields.
Nothing is duplicated and your users are kept. If something looks odd, drop the `travel_mate` database in Compass and start again.

## Tests

```powershell
python -m tests.test_part1
python -m tests.test_part2
python -m tests.test_part2_5
python -m tests.test_search_filters
python -m tests.test_security
python -m tests.test_trips_budget
python -m tests.test_compare_bookings
python -m tests.test_admin
```

`test_trips_budget.py` creates its own temporary users and trips and removes them when it finishes.

Note: restarting the app resets the style tags of the six built-in destinations to the values in `db.py`.

## How search works

- Homepage and results bar: destination (required), check-in, check-out, travellers (dates optional).
- With dates, each hotel shows nights × price per night. For per-person transport (per ticket / per seat), the total is price × travellers; per-day and per-trip prices are never multiplied.
- Hotel sorting is available (popular, price low-to-high, price high-to-low, and rating); no confusing min/max price filter is shown.
- Transport has different units, so it is listed by rating and is never ranked by price against other units.
- Travel style is a browse filter on `/destinations`, and shown as "Best for" tags on destination pages. Each destination carries only its 2-3 honest styles, so every chip really filters.
- Hotels are listed one per row, as on booking sites.

## Data notes

- Destination photos are stored in MongoDB in the `image` field. Hotels and transport without a saved photo automatically use bundled local fallback images (hotel room/resort, jeep, or bus), so listing cards do not appear blank.
- To use your own photo: copy it into `static/images/`, then run `python set_image.py list missing` and `python set_image.py "Clifton Bay Suites" clifton.jpg`. The path is saved in MongoDB and survives restarts.
- Seed data: 6 destinations, 42 travel options (24 original + 12 generic demo hotels + 6 generic demo transport options so every destination has comparable pairs). Every hotel has a `category` (Budget / Mid-range / Luxury) and every transport option a `transport_type` (Bus, Jeep / 4x4, Private Car, ...).
- `/health` is a developer endpoint (JSON). It is not linked in the UI and does not return the connection string.

## Trips, itinerary and budgets

- **Daily itinerary:** add, edit and remove activities for dates within a trip. Each activity has a start and end time. The app blocks overlapping activities on the same date and keeps each item linked to its trip and owner. Editing trip dates is blocked if it would leave an activity outside the trip.

- **Plan a Trip** (login needed): destination, departure and return date, travellers, total budget in PKR and notes. Starting from a destination page or from search results pre-fills what is already known.
- **Statuses:** Planned, Completed, Cancelled. A planned trip becomes Completed automatically once its return date has passed. Users cancel (and can restore before the return date) instead of changing the status by hand. Only planned trips can be edited.
- **Delete** removes the trip together with its expenses (and bookings, once they exist), so no orphan records remain.
- **Ownership:** every trip, expense and itinerary query includes the logged-in user's id. Opening or changing someone else's trip, expense or id that does not exist returns a 404.
- **Smart Budget Alert:** Total Spent = sum of the trip's expenses (MongoDB `$facet` / `$group` aggregation). Usage % = spent x 100 / budget. Below 80% the status is normal, from 80% a warning ("Warning! You have used N% of your trip budget."), from 100% "Budget Exceeded! You have crossed your planned trip budget.". The alert is recalculated on every page view, so it follows each added, edited or deleted expense and each change of the trip budget.
- **Dashboard:** trip counts per status, total spent, remaining budget of upcoming trips (`$lookup` of expenses per planned trip), next trip, spending by category and recent activity, all for the logged-in user only.

## Comparing options and bookings

- **Compare:** tick 2 or 3 hotels (or 2 or 3 transport options) of one destination, then press Compare. Hotels and transport are never compared with each other, and options from different destinations are refused.
- **Savings** are only calculated between options with the **same price unit and the same category / type** (for example two mid-range hotels per night, or two jeeps per day). Anything else is listed as "not like-for-like" with the reason, and no saving is invented. Options with the same unit are sorted from cheapest to most expensive; the cheapest is marked "Lowest price".
- **Totals** depend on the unit: per night x nights (x rooms), per ticket / seat x travellers, per day x days (a 4-night trip = 5 days), other units are a flat quantity. Add dates and travellers to see estimated totals.
- **Add to trip** (login needed): the option must belong to the trip's destination and the trip must be Planned. If you have exactly one matching trip you go straight to the booking form, otherwise you choose one. The form shows the live total and what it does to the trip budget.
- **A booking is an internal planning record**, not a reservation or a payment. It copies the option's name, price and unit, and creates an expense (Accommodation or Transport) linked to the booking, so the trip budget and its alerts include it.
- Expenses created by a booking can't be edited or deleted on their own. **Cancel the booking** instead (allowed while the trip is Planned): the booking becomes Cancelled and its expense is removed. Deleting a trip removes its bookings and their expenses.

## Admin panel

There is **no built-in admin account and no default password**. Create one yourself (it asks for a name, an email and a password of at least 8 characters, and stores only a hash):

```powershell
python create_admin.py
python create_admin.py --promote someone@example.com    # or make an existing user an admin
```

Log in on the website with that email; an **Admin** link appears in the navbar. Pages live under `/admin`:

- **Overview:** registered users, trips, bookings, destinations, and the most popular destinations (a MongoDB aggregation over Planned and Completed trips; Cancelled trips are not counted).
- **Users:** search, details (trips, bookings, spending), deactivate / reactivate. A deactivated user is logged out at once and can't log in. You can't deactivate yourself or another admin.
- **Destinations:** add, edit, hide / show, delete. *Hidden* destinations disappear from the lists, the search box and new trips, but existing trips keep working. A destination can only be **deleted** when no trip or booking uses it (its hotels and transport are deleted with it); otherwise hide it.
- **Hotels & transport:** add, edit, delete (with search, filters and pages). Deleting an option does not break existing bookings, which keep their saved details. A hotel's category and a transport option's type and unit decide what can be compared for savings.
- **Bookings:** see everyone's bookings, view the details, cancel one (the traveller's expense is removed). Admins can cancel even when the trip is already completed.

Security: the role is read from MongoDB on every request (a edited cookie or a demoted admin has no effect), non-admins get a 403 page, and every admin form is protected by the CSRF token.

**The admin owns the data.** The demo destinations and options are created once, on the first start. After that a restart never re-creates, overwrites or un-hides anything; only harmless repairs run (filling in missing fields, clearing known wrong photos). If you delete *every* demo destination, the demo data is restored on the next start, so hide them instead.
