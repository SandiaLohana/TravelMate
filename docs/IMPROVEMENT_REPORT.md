# Travel Mate — Improvement and Verification Report

## What changed in this version

1. Added a daily itinerary to each trip.
   - Add, edit and delete activities.
   - Each activity is linked to the signed-in user and trip.
   - Activity dates must be inside the trip dates.
   - End time must be after start time.
   - Overlapping activities on the same date are rejected.
   - Trip dates cannot be changed to exclude an existing activity.
   - Deleting a trip also deletes its itinerary items.
2. Added the `itinerary_items` MongoDB collection and indexes.
3. Fixed the comparison badge so only the cheapest option in a valid like-for-like comparison group is labelled “Lowest price”. Different categories or price units are not incorrectly labelled as comparable.
4. Set registration password minimum to 8 characters, matching admin account creation.
5. Changed the default Flask debug setting to `False`.
6. Added a Chart.js bar chart to the admin destination popularity section. The chart uses the existing MongoDB aggregation result.
7. Updated the homepage feature section to include budget alerts, price comparison, itinerary planning and destination insights.
8. Simplified some registration and page wording.
9. Added `.env.example` and `.gitignore`. No real `.env` file or credentials are included.
10. Updated the README and added itinerary checks to the existing trip test script.

## Code organization

The original project already separates responsibilities into `app.py`, `auth.py`, `admin.py`, `db.py`, `forms.py`, `budget.py` and `pricing.py`. Templates, static files and test scripts are also separated. This version keeps those module boundaries and filenames so existing imports and test commands are not needlessly broken. It does not merge the application into one large file.

## Static checks completed

- Python compilation: passed for all Python files.
- Python AST parsing: passed for all top-level Python files.
- Jinja syntax parsing: passed for all 30 HTML templates.
- Business-logic checks: passed for four budget thresholds and one mixed-category price comparison case.

## Checks not completed

A full Flask + MongoDB browser/runtime test could not be run in this environment. Flask, PyMongo and BSON were not installed, and package installation could not reach the package index. A MongoDB server and browser session were also not available here. The integration test scripts have been updated, but they still need to be run on the user's computer with MongoDB running and the dependencies installed.

## Run locally

1. Install MongoDB Community Server and start the MongoDB service.
2. Create and activate a Python virtual environment.
3. Run `pip install -r requirements.txt`.
4. Copy `.env.example` to `.env` and set a long random `SECRET_KEY`.
5. Run `python app.py` and open `http://127.0.0.1:5000/`.
6. Run the test scripts listed in `README.md`.

Do not commit or share `.env`.
