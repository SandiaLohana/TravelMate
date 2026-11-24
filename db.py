"""
db.py - Travel Mate MongoDB Database Layer
==========================================
Handles PyMongo connection pooling, error handling, collection initialization,
schema index creation, and sample data seeding.

Only MongoDB is used for this ADBMS project (No SQL / MySQL).
"""

import os
import re
import logging
from datetime import datetime, date
from dotenv import load_dotenv
from pymongo import MongoClient, ASCENDING
from pymongo.errors import (
    ConnectionFailure,
    ServerSelectionTimeoutError,
    PyMongoError,
)
from bson import ObjectId
from pricing import hotel_category, transport_type, quantity_text, unit_kind, total_price

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] [%(levelname)s] [TravelMate-DB]: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("TravelMateDB")

# Load environment variables
load_dotenv()

# MongoDB Configuration from Environment Variables
DEFAULT_MONGO_URI = "mongodb://localhost:27017/"
DEFAULT_DB_NAME = "travel_mate"

MONGO_URI = os.getenv("MONGO_URI", DEFAULT_MONGO_URI)
MONGO_DB_NAME = os.getenv("MONGO_DB_NAME", DEFAULT_DB_NAME)

# Required collections as specified in ADBMS Project Requirements
REQUIRED_COLLECTIONS = [
    "users",
    "destinations",
    "trips",
    "travel_options",
    "bookings",
    "expenses",
    "itinerary_items",
]


# Canonical travel styles shown as browse chips (destinations carry these in `travel_styles`)
TRAVEL_STYLES = ["Adventure", "Nature", "Culture & Heritage", "Relaxation", "Family"]

# Price units that are charged per traveller (used to show an estimated group total)
PER_PERSON_UNIT_PREFIXES = ("per ticket", "per seat", "per person")

DEFAULT_DESTINATION_IMAGE = "https://images.unsplash.com/photo-1469854523086-cc02fe5d8800?auto=format&fit=crop&w=900&q=80"
DEFAULT_HOTEL_IMAGE = ""      # blank database value triggers the bundled local hotel fallback
DEFAULT_TRANSPORT_IMAGE = ""  # blank database value triggers the bundled local transport fallback

# Photos that were found not to match their listing. Any stored image equal to one of these
# is cleared at start-up so the bundled local fallback image is shown.
KNOWN_MISMATCHED_IMAGES = [
    "https://images.unsplash.com/photo-1566073771259-6a8506099945?auto=format&fit=crop&w=600&q=80",
    "https://images.unsplash.com/photo-1511919884226-fd3cad34687c?auto=format&fit=crop&w=600&q=80",
    "https://images.unsplash.com/photo-1527786356703-4b100091cd2c?auto=format&fit=crop&w=600&q=80",
]

# Image URLs stored in MongoDB (`image` field) at seed time. Replace the stored value
# (or point it to /static/images/...) to use your own photos.
DESTINATION_IMAGES = {
    "Skardu": "https://images.unsplash.com/photo-1589182373726-e4f658ab50f0?auto=format&fit=crop&w=900&q=80",
    "Hunza": "https://images.unsplash.com/photo-1506744038136-46273834b3fb?auto=format&fit=crop&w=900&q=80",
    "Murree": "https://images.unsplash.com/photo-1448375240586-882707db888b?auto=format&fit=crop&w=900&q=80",
    "Lahore": "https://images.unsplash.com/photo-1598890777032-bde835ba27c2?auto=format&fit=crop&w=900&q=80",
    "Karachi": "https://images.unsplash.com/photo-1507525428034-b723cf961d3e?auto=format&fit=crop&w=900&q=80",
    "Islamabad": "https://images.unsplash.com/photo-1513694203232-719a280e022f?auto=format&fit=crop&w=900&q=80",
}

TRAVEL_OPTION_IMAGES = {
    "Shangrila Resort Skardu": "https://images.unsplash.com/photo-1582719508461-905c673771fd?auto=format&fit=crop&w=600&q=80",
    "Karakoram Riverside Lodge": "https://images.unsplash.com/photo-1520250497591-112f2f40a3f4?auto=format&fit=crop&w=600&q=80",
    "4x4 Toyota Prado Jeep Safari": "https://images.unsplash.com/photo-1533473359331-0135ef1b58bf?auto=format&fit=crop&w=600&q=80",
    "Islamabad - Skardu Scenic Flight (PIA)": "https://images.unsplash.com/photo-1436491865332-7a61a109cc05?auto=format&fit=crop&w=600&q=80",
    "Pearl Continental Hotel Lahore": "https://images.unsplash.com/photo-1566073771259-6a8506099945?auto=format&fit=crop&w=600&q=80",
    "Heritage Luxury Suites Gulberg": "https://images.unsplash.com/photo-1590490360182-c33d57733427?auto=format&fit=crop&w=600&q=80",
    "Private Chauffeur AC Sedan (Corolla / Yaris)": "https://images.unsplash.com/photo-1549399542-7e3f8b79c341?auto=format&fit=crop&w=600&q=80",
    "Daewoo Express Intercity Luxury Bus (ISB-LHR)": "https://images.unsplash.com/photo-1544620347-c4fd4a3d5957?auto=format&fit=crop&w=600&q=80",
    "Serena Hotel Islamabad": "https://images.unsplash.com/photo-1542314831-068cd1dbfeeb?auto=format&fit=crop&w=600&q=80",
    "Envoy Continental Hotel Blue Area": "https://images.unsplash.com/photo-1551882547-ff40c63fe5fa?auto=format&fit=crop&w=600&q=80",
    "Capital City Rent-a-Car (Honda Civic)": "https://images.unsplash.com/photo-1550355291-bbee04a92027?auto=format&fit=crop&w=600&q=80",
    "Metro Bus & City Cab Transit Pass": "https://images.unsplash.com/photo-1570125909232-eb263c188f7e?auto=format&fit=crop&w=600&q=80",
    "Mövenpick Hotel Karachi": "https://images.unsplash.com/photo-1571896349842-33c89424de2d?auto=format&fit=crop&w=600&q=80",
    "Hotel Excelsior Saddar": "https://images.unsplash.com/photo-1561501900-3701fa6a0864?auto=format&fit=crop&w=600&q=80",
        "Hunza Serena Inn Karimabad": "https://images.unsplash.com/photo-1596394516093-501ba68a0ba6?auto=format&fit=crop&w=600&q=80",
    "Eagle's Nest Hotel Duikar": "https://images.unsplash.com/photo-1578683010236-d716f9a3f461?auto=format&fit=crop&w=600&q=80",
    "Hunza Valley Mountain Jeep 4WD": "https://images.unsplash.com/photo-1533473359331-0135ef1b58bf?auto=format&fit=crop&w=600&q=80",
    "Attabad Lake Jet Boat & Shuttle Ride": "https://images.unsplash.com/photo-1544551763-46a013bb70d5?auto=format&fit=crop&w=600&q=80",
    "Pearl Continental Hotel Bhurban": "https://images.unsplash.com/photo-1582719478250-c89cae4dc85b?auto=format&fit=crop&w=600&q=80",
    "Lockwood Hotel Murree": "https://images.unsplash.com/photo-1568495248636-6432b97bd949?auto=format&fit=crop&w=600&q=80",
    "Islamabad to Murree Return AC Cab": "https://images.unsplash.com/photo-1549399542-7e3f8b79c341?auto=format&fit=crop&w=600&q=80",
    "Patriata Chairlift & Cable Car VIP Pass": "https://images.unsplash.com/photo-1518684079-3c830dcef090?auto=format&fit=crop&w=600&q=80",
}

# Extra indicative demo hotels so sorting has a useful range of options.
# Names are generic on purpose; prices are demo values, not live market prices.
EXTRA_HOTELS = {
    "Skardu": [
        {"name": "Skardu Lakeside Guest House", "tier": "Budget Guest House", "price_pkr": 5500.0, "rating": 4.1,
         "amenities": ["Hot Water", "Home-cooked Breakfast", "Lake Walk"], "description": "Simple, friendly guest house a short walk from the lake."},
        {"name": "Kachura View Hotel", "tier": "Mid-range", "price_pkr": 16500.0, "rating": 4.4,
         "amenities": ["Valley View", "Restaurant", "Wi-Fi"], "description": "Comfortable rooms with open views toward Lower Kachura."},
    ],
    "Hunza": [
        {"name": "Karimabad Backpackers Guest House", "tier": "Budget Guest House", "price_pkr": 6000.0, "rating": 4.2,
         "amenities": ["Shared Lounge", "Hot Water", "Local Breakfast"], "description": "Budget rooms in the heart of Karimabad bazaar."},
        {"name": "Altit Valley Family Inn", "tier": "Mid-range", "price_pkr": 13500.0, "rating": 4.4,
         "amenities": ["Family Rooms", "Garden", "Restaurant"], "description": "Family-run inn near Altit Fort with terraced garden seating."},
    ],
    "Murree": [
        {"name": "Mall Road Budget Lodge", "tier": "Budget Guest House", "price_pkr": 6500.0, "rating": 4.0,
         "amenities": ["Central Location", "Heater", "Hot Water"], "description": "No-frills lodge within walking distance of Mall Road."},
        {"name": "Pine Ridge Cottage Resort", "tier": "Mid-range Resort", "price_pkr": 19500.0, "rating": 4.5,
         "amenities": ["Cottages", "Fireplace", "Restaurant"], "description": "Cottage-style stays set among pine trees above the town."},
    ],
    "Lahore": [
        {"name": "Walled City Budget Inn", "tier": "Budget Inn", "price_pkr": 5000.0, "rating": 4.0,
         "amenities": ["AC Rooms", "Wi-Fi", "Near Badshahi Mosque"], "description": "Basic AC rooms close to the Walled City sights."},
        {"name": "Gulberg Business Hotel", "tier": "Business / Mid-range", "price_pkr": 18500.0, "rating": 4.4,
         "amenities": ["Breakfast Included", "Gym", "Wi-Fi"], "description": "Modern business hotel in Gulberg with easy ring-road access."},
    ],
    "Karachi": [
        {"name": "Saddar Economy Lodge", "tier": "Economy", "price_pkr": 4500.0, "rating": 3.9,
         "amenities": ["AC Rooms", "Wi-Fi", "Near Bazaars"], "description": "Affordable rooms in the Saddar area."},
        {"name": "Clifton Bay Suites", "tier": "Mid-range Suites", "price_pkr": 21000.0, "rating": 4.4,
         "amenities": ["Sea-facing Rooms", "Breakfast Included", "Parking"], "description": "Serviced suites a few minutes from Clifton Beach."},
    ],
    "Islamabad": [
        {"name": "Blue Area Budget Rooms", "tier": "Budget", "price_pkr": 7000.0, "rating": 4.1,
         "amenities": ["Central Location", "Wi-Fi", "Hot Water"], "description": "Simple, clean rooms near the Blue Area business strip."},
        {"name": "F-7 Boutique Residency", "tier": "Boutique", "price_pkr": 21500.0, "rating": 4.5,
         "amenities": ["Breakfast Included", "Cafe", "Wi-Fi"], "description": "Small boutique hotel close to Jinnah Super Market."},
    ],
}

def _safe_uri(uri: str) -> str:
    """Hide credentials (user:password@) before an URI is logged or returned."""
    return re.sub(r"//[^/@]+@", "//***@", uri or "")


# One extra transport option per destination so every destination has a like-for-like pair
# (same transport type and same price unit) to compare. Demo prices only.
EXTRA_TRANSPORT = {
    "Skardu": [{"name": "Skardu Valley 4x4 Jeep Hire", "vehicle_type": "4x4 Jeep", "price_pkr": 15500.0, "price_unit": "per day", "rating": 4.3,
                "capacity": "5-6 passengers", "driver_included": True, "description": "Local 4x4 with driver for Shigar, Deosai and Kachura day trips."}],
    "Hunza": [{"name": "Karimabad Local Jeep Hire", "vehicle_type": "4x4 Jeep", "price_pkr": 12500.0, "price_unit": "per day", "rating": 4.2,
               "capacity": "5-6 passengers", "driver_included": True, "description": "Local jeep with driver for Altit, Baltit and Attabad day trips."}],
    "Lahore": [{"name": "Lahore Daily Chauffeur Hatchback", "vehicle_type": "Hatchback", "price_pkr": 4800.0, "price_unit": "per day", "rating": 4.3,
                "capacity": "3-4 passengers", "driver_included": True, "description": "Compact AC car with driver for city sightseeing."}],
    "Karachi": [{"name": "Karachi Ride-hail Airport Transfer", "vehicle_type": "Standard Cab", "price_pkr": 3200.0, "price_unit": "per trip", "rating": 4.1,
                 "capacity": "3-4 passengers", "driver_included": True, "description": "Standard cab between the airport and the city."}],
    "Islamabad": [{"name": "Islamabad Self-drive Hatchback", "vehicle_type": "Hatchback", "price_pkr": 5500.0, "price_unit": "per day", "rating": 4.2,
                   "capacity": "4 passengers", "driver_included": False, "description": "Self-drive compact car rental per day."}],
    "Murree": [{"name": "Murree Standard Car Return", "vehicle_type": "Private Car", "price_pkr": 5500.0, "price_unit": "round trip", "rating": 4.1,
                "capacity": "4 passengers", "driver_included": True, "description": "Standard car with driver, Islamabad to Murree and back."}],
}

# Global reusable MongoClient instance (Singleton)
_client = None
_db = None


def get_client(uri: str = None) -> MongoClient:
    """
    Get or create a reusable MongoClient instance.
    Configured with a 3-second server selection timeout for quick error recovery.
    """
    global _client
    target_uri = uri or os.getenv("MONGO_URI", DEFAULT_MONGO_URI)
    if _client is None:
        try:
            logger.info("Initializing MongoClient with URI: %s", _safe_uri(target_uri))
            _client = MongoClient(
                target_uri,
                serverSelectionTimeoutMS=3000,
                connectTimeoutMS=3000,
                socketTimeoutMS=5000,
            )
        except Exception as e:
            logger.error("Failed to instantiate MongoClient: %s", str(e))
            raise e
    return _client


def get_db(db_name: str = None):
    """
    Get the MongoDB database instance.
    Uses the configured database name (default: travel_mate).
    """
    global _db
    target_db_name = db_name or os.getenv("MONGO_DB_NAME", DEFAULT_DB_NAME)
    if _db is None or _db.name != target_db_name:
        client = get_client()
        _db = client[target_db_name]
    return _db


def check_db_connection() -> dict:
    """
    Health check helper to verify MongoDB connectivity.
    Pings the admin database and reports status, latency, and collection stats.
    """
    client = get_client()
    db = get_db()
    result = {
        "connected": False,
        "database": db.name,
        "uri": _safe_uri(MONGO_URI),
        "collections": [],
        "collection_counts": {},
        "error": None,
        "timestamp": datetime.utcnow().isoformat() + "Z",
    }

    try:
        # Quick ping to test server responsiveness
        client.admin.command("ping")
        result["connected"] = True

        # Fetch existing collections and document counts
        existing_cols = db.list_collection_names()
        result["collections"] = existing_cols

        counts = {}
        for col_name in REQUIRED_COLLECTIONS:
            if col_name in existing_cols:
                counts[col_name] = db[col_name].count_documents({})
            else:
                counts[col_name] = 0
        result["collection_counts"] = counts

    except (ServerSelectionTimeoutError, ConnectionFailure) as conn_err:
        result["connected"] = False
        result["error"] = f"MongoDB connection failed: {str(conn_err)}"
        logger.error("Health check connection failure: %s", str(conn_err))
    except Exception as exc:
        result["connected"] = False
        result["error"] = f"Unexpected database error: {str(exc)}"
        logger.error("Health check general error: %s", str(exc))

    return result


def ensure_collections(db):
    """
    Ensure all required collections exist in the database.
    1. users
    2. destinations
    3. trips
    4. travel_options
    5. bookings
    6. expenses
    7. itinerary_items
    """
    existing = db.list_collection_names()
    for col_name in REQUIRED_COLLECTIONS:
        if col_name not in existing:
            try:
                db.create_collection(col_name)
                logger.info("Created collection: '%s'", col_name)
            except PyMongoError as e:
                # Collection might have been created concurrently or already present
                logger.debug("Collection '%s' notice: %s", col_name, e)


def create_database_indexes(db):
    """
    TASK 7: Database Indexes
    Create required indexes for optimal query performance and integrity:
    - users.email (unique)
    - trips.user_id
    - trips.destination_id
    - travel_options.destination_id
    - bookings.trip_id
    - expenses.trip_id
    """
    logger.info("Ensuring database indexes...")
    try:
        # 1. users.email (unique)
        db.users.create_index([("email", ASCENDING)], unique=True, name="idx_users_email_unique")
        logger.info("Index created/verified: users.email (unique)")

        # 2. trips.user_id
        db.trips.create_index([("user_id", ASCENDING)], name="idx_trips_user_id")
        logger.info("Index created/verified: trips.user_id")

        # 3. trips.destination_id
        db.trips.create_index([("destination_id", ASCENDING)], name="idx_trips_destination_id")
        logger.info("Index created/verified: trips.destination_id")

        # 4. travel_options.destination_id
        db.travel_options.create_index([("destination_id", ASCENDING)], name="idx_travel_options_destination_id")
        logger.info("Index created/verified: travel_options.destination_id")

        # 5. bookings.trip_id
        db.bookings.create_index([("trip_id", ASCENDING)], name="idx_bookings_trip_id")
        logger.info("Index created/verified: bookings.trip_id")

        # 6. expenses.trip_id
        db.expenses.create_index([("trip_id", ASCENDING)], name="idx_expenses_trip_id")
        logger.info("Index created/verified: expenses.trip_id")

        # 7. itinerary items by trip and date
        db.itinerary_items.create_index([("trip_id", ASCENDING), ("activity_date", ASCENDING), ("start_time", ASCENDING)], name="idx_itinerary_trip_date")
        db.itinerary_items.create_index([("user_id", ASCENDING)], name="idx_itinerary_user_id")

        # Bookings by user and expenses created from a booking
        db.bookings.create_index([("user_id", ASCENDING)], name="idx_bookings_user_id")
        logger.info("Index created/verified: bookings.user_id")
        db.expenses.create_index([("booking_id", ASCENDING)], name="idx_expenses_booking_id")
        logger.info("Index created/verified: expenses.booking_id")

        # Destination name index (helpful unique constraint)
        db.destinations.create_index([("name", ASCENDING)], unique=True, name="idx_destinations_name_unique")
        logger.info("Index created/verified: destinations.name (unique)")

        return True
    except PyMongoError as err:
        logger.error("Failed to create indexes: %s", str(err))
        return False


SEED_VERSION = 2


def repair_demo_data(db):
    """
    Safe repairs that run on every start: fill in fields that older versions did not have and clear photos
    known to be wrong. Nothing is re-created and no value an admin has set is overwritten.
    """
    db.travel_options.update_many({"image": {"$in": KNOWN_MISMATCHED_IMAGES}}, {"$set": {"image": ""}})
    db.travel_options.update_many({"image": {"$exists": False}}, {"$set": {"image": ""}})
    db.destinations.update_many({"is_active": {"$exists": False}}, {"$set": {"is_active": True}})
    for d in db.destinations.find({"image": {"$exists": False}}):
        db.destinations.update_one({"_id": d["_id"]}, {"$set": {"image": DESTINATION_IMAGES.get(d["name"], DEFAULT_DESTINATION_IMAGE)}})
    for o in db.travel_options.find({"type": "hotel", "category": {"$exists": False}}):
        db.travel_options.update_one({"_id": o["_id"]}, {"$set": {"category": hotel_category(o.get("tier"))}})
    for o in db.travel_options.find({"type": "transport", "transport_type": {"$exists": False}}):
        db.travel_options.update_one({"_id": o["_id"]}, {"$set": {"transport_type": transport_type(o.get("vehicle_type"))}})


def seed_sample_data(db):
    """
    TASK 5: Sample Data
    Prepares sample documents for destinations:
    - Skardu
    - Lahore
    - Islamabad
    - Karachi
    - Hunza
    - Murree

    Prepares sample hotel and transport options with PKR prices.
    Uses ObjectId references (destination_id) to connect related records.
    Prevents duplicate sample records upon application restart.
    """
    logger.info("Checking and seeding sample destination & travel options data...")

    sample_destinations = [
        {
            "name": "Skardu",
            "province": "Gilgit-Baltistan",
            "country": "Pakistan",
            "category": "Mountain & Adventure",
            "travel_styles": ["Adventure", "Nature"],
            "description": "Gateway to the mighty Karakoram range, Shangrila Resort, Lower Kachura Lake, and cold desert landscapes of Deosai.",
            "popular_attractions": ["Shangrila Lake", "Deosai National Park", "Katpana Cold Desert", "Basho Valley"],
            "experiences": {
                "Adventure": "High-altitude 4x4 Jeep safaris across the Deosai National Park plateau and Katpana Cold Desert dune excursions.",
                "Nature": "Mesmerizing reflections at Shangrila Lower Kachura Lake, Upper Kachura Lake, and lush Basho Valley streams.",
                "Relaxation": "Peaceful alpine retreat surrounded by Karakoram mountain peaks and tranquil stargazing nights.",
                "Family": "Gentle boat rides on Lower Kachura Lake, family fruit orchard walks, and historic Shigar Fort day trips.",
            },
            "best_season": "May to October",
            "is_active": True,
            "created_at": datetime.utcnow(),
        },
        {
            "name": "Lahore",
            "province": "Punjab",
            "country": "Pakistan",
            "category": "Culture & Heritage",
            "travel_styles": ["Culture & Heritage", "Family"],
            "description": "The cultural capital of Pakistan renowned for Mughal landmarks, vibrant bazaars, historic walled city, and world-class culinary streets.",
            "popular_attractions": ["Badshahi Mosque", "Lahore Fort (Shahi Qila)", "Shalimar Gardens", "Anarkali Bazaar"],
            "experiences": {
                "Culture & Heritage": "Immerse yourself in Mughal grandeur at Badshahi Mosque, Lahore Fort (Shahi Qila), and the intricate frescoes of Wazir Khan Mosque.",
                "Family": "Vibrant food street dining overlooking historic domes, rickshaw rides in the Walled City, and cultural shopping in Anarkali.",
                "Relaxation": "Serene morning walks through historic Shalimar Gardens and leisurely evenings sipping Kashmiri chai.",
            },
            "best_season": "October to March",
            "is_active": True,
            "created_at": datetime.utcnow(),
        },
        {
            "name": "Islamabad",
            "province": "Islamabad Capital Territory",
            "country": "Pakistan",
            "category": "Modern & Nature",
            "travel_styles": ["Nature", "Family", "Culture & Heritage"],
            "description": "The serene federal capital nestled against the scenic Margalla Hills, known for modern architecture and peaceful greenery.",
            "popular_attractions": ["Faisal Mosque", "Daman-e-Koh", "Margalla Hills Trail 3", "Lok Virsa Heritage Museum"],
            "experiences": {
                "Nature": "Trekking shaded nature paths on Margalla Hills Trail 3 and watching sunsets over Rawal Lake.",
                "Relaxation": "Peaceful dining in tree-lined Kohsar Market and panoramic viewpoints from Daman-e-Koh.",
                "Culture & Heritage": "Exploring folk arts and regional traditions at Lok Virsa Museum and Saidpur historic village.",
                "Family": "Interactive museum visits, boating at Lake View Park, and visiting the iconic white Faisal Mosque.",
                "Adventure": "Challenging ridge hiking and rock climbing along the limestone cliffs of the Margallas.",
            },
            "best_season": "September to April",
            "is_active": True,
            "created_at": datetime.utcnow(),
        },
        {
            "name": "Karachi",
            "province": "Sindh",
            "country": "Pakistan",
            "category": "Coastal & Cosmopolitan",
            "travel_styles": ["Relaxation", "Family", "Culture & Heritage"],
            "description": "The bustling economic metropolis and City of Lights along the Arabian Sea, featuring beaches, historic colonial architecture, and lively seafood hubs.",
            "popular_attractions": ["Clifton Beach", "Mazar-e-Quaid", "Do Darya Seaside Dine", "Mohatta Palace"],
            "experiences": {
                "Adventure": "Water sports, camel rides along Clifton Beach, and offshore boating to Manora Island.",
                "Relaxation": "Open-air seaside dining at Do Darya with Arabian sea breezes and fresh seafood.",
                "Culture & Heritage": "Architectural discoveries at Mohatta Palace, Frere Hall, and homage at Mazar-e-Quaid.",
                "Family": "Sunset family walks on Seaview beach, Port Grand harbor dining, and vibrant bazaars.",
            },
            "best_season": "November to February",
            "is_active": True,
            "created_at": datetime.utcnow(),
        },
        {
            "name": "Hunza",
            "province": "Gilgit-Baltistan",
            "country": "Pakistan",
            "category": "Valley & Mountain",
            "travel_styles": ["Nature", "Culture & Heritage", "Adventure"],
            "description": "Enchanting mountain valley flanked by Rakaposhi and Ladyfinger peaks, with centuries-old forts and vibrant turquoise waters of Attabad Lake.",
            "popular_attractions": ["Baltit Fort", "Altit Fort", "Attabad Lake", "Eagle's Nest (Duikar)", "Passu Cones"],
            "experiences": {
                "Culture & Heritage": "Historic guided tours of 700-year-old Altit Fort and 900-year-old UNESCO-recognized Baltit Fort with ancient Silk Route heritage.",
                "Nature": "Spectacular panoramic views of Rakaposhi, Passu Cones, and the turquoise waters of Attabad Lake.",
                "Adventure": "High-altitude jeep excursions to Khunjerab Pass (Pakistan-China border) and Passu suspension bridge walks.",
                "Relaxation": "Serene sunrise gazing from Eagle's Nest (Duikar) overlooking 360-degree Karakoram mountain vistas.",
                "Family": "Strolling Karimabad bazaar, sampling authentic Hunza apricot jams, and family boat rides on Attabad Lake.",
            },
            "best_season": "April to October",
            "is_active": True,
            "created_at": datetime.utcnow(),
        },
        {
            "name": "Murree",
            "province": "Punjab",
            "country": "Pakistan",
            "category": "Hill Station",
            "travel_styles": ["Family", "Relaxation", "Nature"],
            "description": "The popular hill resort surrounded by fragrant pine forests, offering scenic chairlift rides, Mall Road shopping, and winter snowfall.",
            "popular_attractions": ["Mall Road", "Patriata (New Murree Chairlift)", "Bhurban", "Kashmir Point"],
            "experiences": {
                "Relaxation": "Peaceful evenings by log fires in colonial-era lodges surrounded by fragrant pine woods.",
                "Family": "Fun-filled Mall Road strolls, family chairlift adventures, and fresh seasonal corn treats.",
                "Nature": "Lush pine-canopied ridges, cool summer mountain breezes, and magical winter snowfalls.",
                "Adventure": "Patriata cable car rides over deep forested valleys and hiking scenic ridge trails.",
            },
            "best_season": "All Year (Snowfall: Dec-Feb, Summer Retreat: May-Aug)",
            "is_active": True,
            "created_at": datetime.utcnow(),
        },
    ]

    # Sample options defined by destination name (mapped to ObjectId at runtime)
    sample_options_by_dest = {
        "Skardu": [
            {
                "name": "Shangrila Resort Skardu",
                "type": "hotel",
                "tier": "Luxury",
                "price_pkr": 38000.0,
                "price_unit": "per night",
                "rating": 4.8,
                "amenities": ["Lakeside View", "Free Breakfast", "Restaurant", "Wi-Fi"],
                "description": "Iconic resort built around the picturesque Lower Kachura Lake.",
            },
            {
                "name": "Karakoram Riverside Lodge",
                "type": "hotel",
                "tier": "Budget / Mid-range",
                "price_pkr": 8500.0,
                "price_unit": "per night",
                "rating": 4.3,
                "amenities": ["Mountain View", "Hot Water", "Traditional Food"],
                "description": "Comfortable family lodge close to Skardu main bazaar.",
            },
            {
                "name": "4x4 Toyota Prado Jeep Safari",
                "type": "transport",
                "vehicle_type": "SUV 4WD",
                "price_pkr": 18000.0,
                "price_unit": "per day",
                "rating": 4.9,
                "driver_included": True,
                "capacity": "4-5 passengers",
                "description": "Rugged all-wheel-drive safari vehicle for Deosai Plains and Cold Desert.",
            },
            {
                "name": "Islamabad - Skardu Scenic Flight (PIA)",
                "type": "transport",
                "vehicle_type": "Commercial Flight",
                "price_pkr": 32000.0,
                "price_unit": "per ticket (one way)",
                "rating": 4.6,
                "driver_included": False,
                "capacity": "1 passenger",
                "description": "World-famous mountain flight providing views of K2 and Nanga Parbat.",
            },
        ],
        "Lahore": [
            {
                "name": "Pearl Continental Hotel Lahore",
                "type": "hotel",
                "tier": "5-Star Luxury",
                "price_pkr": 28000.0,
                "price_unit": "per night",
                "rating": 4.7,
                "amenities": ["Swimming Pool", "Multiple Fine-Dining Restaurants", "Gym", "Valet"],
                "description": "Premier luxury hotel situated in the heart of Lahore near the Mall.",
            },
            {
                "name": "Heritage Luxury Suites Gulberg",
                "type": "hotel",
                "tier": "Boutique / Suites",
                "price_pkr": 14000.0,
                "price_unit": "per night",
                "rating": 4.5,
                "amenities": ["Kitchenette", "Free Wi-Fi", "Continental Breakfast"],
                "description": "Contemporary serviced suites in bustling Gulberg III.",
            },
            {
                "name": "Private Chauffeur AC Sedan (Corolla / Yaris)",
                "type": "transport",
                "vehicle_type": "Sedan",
                "price_pkr": 6500.0,
                "price_unit": "per day",
                "rating": 4.8,
                "driver_included": True,
                "capacity": "3-4 passengers",
                "description": "Comfortable air-conditioned city car with experienced local driver.",
            },
            {
                "name": "Daewoo Express Intercity Luxury Bus (ISB-LHR)",
                "type": "transport",
                "vehicle_type": "Express Luxury Bus",
                "price_pkr": 2600.0,
                "price_unit": "per seat",
                "rating": 4.7,
                "driver_included": True,
                "capacity": "1 passenger",
                "description": "Comfortable motorway coach service connecting Islamabad and Lahore.",
            },
        ],
        "Islamabad": [
            {
                "name": "Serena Hotel Islamabad",
                "type": "hotel",
                "tier": "5-Star Luxury",
                "price_pkr": 44000.0,
                "price_unit": "per night",
                "rating": 4.9,
                "amenities": ["Spa & Wellness", "Heated Pool", "Gourmet Buffets", "Diplomatic Security"],
                "description": "World-renowned hotel combining Islamic architecture with modern luxury.",
            },
            {
                "name": "Envoy Continental Hotel Blue Area",
                "type": "hotel",
                "tier": "Business / Mid-range",
                "price_pkr": 12500.0,
                "price_unit": "per night",
                "rating": 4.2,
                "amenities": ["Central Location", "Free Breakfast", "Airport Shuttle"],
                "description": "Central business hotel with panoramic Margalla views.",
            },
            {
                "name": "Capital City Rent-a-Car (Honda Civic)",
                "type": "transport",
                "vehicle_type": "Premium Sedan",
                "price_pkr": 8000.0,
                "price_unit": "per day",
                "rating": 4.7,
                "driver_included": True,
                "capacity": "4 passengers",
                "description": "Smooth executive sedan for touring Islamabad and Rawalpindi.",
            },
            {
                "name": "Metro Bus & City Cab Transit Pass",
                "type": "transport",
                "vehicle_type": "Public & City Transit",
                "price_pkr": 1800.0,
                "price_unit": "per day",
                "rating": 4.4,
                "driver_included": True,
                "capacity": "1 passenger",
                "description": "Convenient day pass for Islamabad Metro and affiliated city feeder cabs.",
            },
        ],
        "Karachi": [
            {
                "name": "Mövenpick Hotel Karachi",
                "type": "hotel",
                "tier": "5-Star Luxury",
                "price_pkr": 32000.0,
                "price_unit": "per night",
                "rating": 4.6,
                "amenities": ["Outdoor Pool", "Executive Lounge", "Fitness Centre", "Pakistani & International Dining"],
                "description": "Upscale hotel ideally situated in Karachi's commercial center Club Road.",
            },
            {
                "name": "Hotel Excelsior Saddar",
                "type": "hotel",
                "tier": "Mid-range",
                "price_pkr": 9500.0,
                "price_unit": "per night",
                "rating": 4.3,
                "amenities": ["Free Wi-Fi", "Room Service", "Breakfast Included"],
                "description": "Convenient hotel in historic Saddar near shopping centres.",
            },
            {
                "name": "Coastal Group Passenger Van (Toyota Hiace Grand Cabin)",
                "type": "transport",
                "vehicle_type": "Passenger Van",
                "price_pkr": 16000.0,
                "price_unit": "per day",
                "rating": 4.7,
                "driver_included": True,
                "capacity": "10-12 passengers",
                "description": "Spacious AC high-roof van ideal for beach outings and city group travel.",
            },
            {
                "name": "Airport AC Taxi & City Shuttle",
                "type": "transport",
                "vehicle_type": "Cab / Shuttle",
                "price_pkr": 4500.0,
                "price_unit": "per trip",
                "rating": 4.4,
                "driver_included": True,
                "capacity": "3-4 passengers",
                "description": "Safe, punctual airport pick and drop service.",
            },
        ],
        "Hunza": [
            {
                "name": "Hunza Serena Inn Karimabad",
                "type": "hotel",
                "tier": "Luxury Heritage",
                "price_pkr": 39000.0,
                "price_unit": "per night",
                "rating": 4.9,
                "amenities": ["Rakaposhi View", "Terraced Gardens", "Local Organic Cuisine", "Wi-Fi"],
                "description": "Boutique heritage inn looking out onto Ultar peak and Baltit Fort.",
            },
            {
                "name": "Eagle's Nest Hotel Duikar",
                "type": "hotel",
                "tier": "Scenic Boutique",
                "price_pkr": 22000.0,
                "price_unit": "per night",
                "rating": 4.8,
                "amenities": ["360 Mountain Viewpoint", "Sunrise Deck", "Restaurant"],
                "description": "Famous high-altitude hotel at Duikar offering sunrise and sunset vistas.",
            },
            {
                "name": "Hunza Valley Mountain Jeep 4WD",
                "type": "transport",
                "vehicle_type": "4x4 Mountain Jeep",
                "price_pkr": 15000.0,
                "price_unit": "per day",
                "rating": 4.9,
                "driver_included": True,
                "capacity": "4-6 passengers",
                "description": "Expert mountain driver vehicle for Khunjerab Pass (China Border) & Hoper Glacier.",
            },
            {
                "name": "Attabad Lake Jet Boat & Shuttle Ride",
                "type": "transport",
                "vehicle_type": "Boat / Cruise",
                "price_pkr": 4500.0,
                "price_unit": "per excursion",
                "rating": 4.8,
                "driver_included": True,
                "capacity": "Up to 6 passengers",
                "description": "Speedboat excursion across the turquoise waters of Attabad Lake.",
            },
        ],
        "Murree": [
            {
                "name": "Pearl Continental Hotel Bhurban",
                "type": "hotel",
                "tier": "5-Star Mountain Resort",
                "price_pkr": 34000.0,
                "price_unit": "per night",
                "rating": 4.8,
                "amenities": ["Golf Course", "Spa", "Kids Zone", "Valley Balconies"],
                "description": "Iconic hillside resort nestled among pine clad hills of Bhurban.",
            },
            {
                "name": "Lockwood Hotel Murree",
                "type": "hotel",
                "tier": "Heritage Mid-range",
                "price_pkr": 11000.0,
                "price_unit": "per night",
                "rating": 4.3,
                "amenities": ["Colonial Charm", "Fireplace Lounge", "Walking Distance to Mall"],
                "description": "One of Murree's oldest heritage establishments near the Mall.",
            },
            {
                "name": "Islamabad to Murree Return AC Cab",
                "type": "transport",
                "vehicle_type": "Private AC Car",
                "price_pkr": 7500.0,
                "price_unit": "round trip",
                "rating": 4.7,
                "driver_included": True,
                "capacity": "4 passengers",
                "description": "Hassle-free return trip from Islamabad to Murree with scenic stops.",
            },
            {
                "name": "Patriata Chairlift & Cable Car VIP Pass",
                "type": "transport",
                "vehicle_type": "Chairlift / Cable Car",
                "price_pkr": 1500.0,
                "price_unit": "per ticket",
                "rating": 4.6,
                "driver_included": False,
                "capacity": "1 passenger",
                "description": "Breathtaking cable car ride gliding over Murree's tallest pine ridges.",
            },
        ],
    }

    # Demo data is created ONCE (and stamped with SEED_VERSION). After that the admin owns the data:
    # edits, hidden destinations and deletions are never undone at start-up. Only harmless repairs run every time.
    first_time = db.destinations.count_documents({"seed_version": SEED_VERSION}) == 0
    repair_demo_data(db)
    if not first_time:
        logger.info("Demo data already set up; existing records are left exactly as they are.")
        return

    # 1. Upsert Destinations (prevents duplicate documents, updates metadata)
    for d_data in sample_destinations:
        d_data["image"] = DESTINATION_IMAGES.get(d_data["name"], DEFAULT_DESTINATION_IMAGE)
    destination_id_map = {}
    for d_data in sample_destinations:
        name = d_data["name"]
        existing = db.destinations.find_one({"name": name})
        if not existing:
            insert_result = db.destinations.insert_one(d_data)
            dest_id = insert_result.inserted_id
            logger.info("Inserted new sample destination: '%s' (_id: %s)", name, dest_id)
        else:
            dest_id = existing["_id"]
            db.destinations.update_one(
                {"_id": dest_id},
                {
                    "$set": {
                        "category": d_data["category"],
                        "travel_styles": d_data["travel_styles"],
                        "experiences": d_data["experiences"],
                        "description": d_data["description"],
                        "popular_attractions": d_data["popular_attractions"],
                        "best_season": d_data["best_season"],
                        "province": d_data["province"],
                        "country": d_data.get("country", "Pakistan"),
                        "is_active": True,
                    }
                }
            )
            # Only fill the image when it is missing so later admin edits are never overwritten
            db.destinations.update_one(
                {"_id": dest_id, "image": {"$exists": False}},
                {"$set": {"image": d_data["image"]}},
            )
            logger.debug("Destination '%s' (_id: %s) updated with travel styles & experiences.", name, dest_id)
        destination_id_map[name] = dest_id

    # 2. Upsert Travel Options using ObjectId references to destinations
    options_inserted = 0
    for dest_name, options_list in sample_options_by_dest.items():
        dest_id = destination_id_map.get(dest_name)
        if not dest_id:
            continue

        extras = [dict(h, type="hotel", price_unit="per night") for h in EXTRA_HOTELS.get(dest_name, [])]
        extras += [dict(t, type="transport") for t in EXTRA_TRANSPORT.get(dest_name, [])]
        for opt in list(options_list) + extras:
            if opt["type"] == "hotel":
                comparable = {"category": hotel_category(opt.get("tier"))}
            else:
                comparable = {"transport_type": transport_type(opt.get("vehicle_type"))}
            default_img = DEFAULT_HOTEL_IMAGE if opt["type"] == "hotel" else DEFAULT_TRANSPORT_IMAGE
            opt_image = TRAVEL_OPTION_IMAGES.get(opt["name"], default_img)
            # Check for existing option by name, type, and destination_id
            existing_opt = db.travel_options.find_one({
                "destination_id": dest_id,
                "name": opt["name"],
                "type": opt["type"],
            })

            if existing_opt:
                db.travel_options.update_one(
                    {"_id": existing_opt["_id"], "image": {"$exists": False}},
                    {"$set": {"image": opt_image}},
                )
                for field, value in comparable.items():
                    db.travel_options.update_one({"_id": existing_opt["_id"], field: {"$exists": False}}, {"$set": {field: value}})
            if not existing_opt:
                doc = dict(opt)
                doc["image"] = opt_image
                doc.update(comparable)
                doc["destination_id"] = dest_id  # Reference to destinations._id via ObjectId
                doc["destination_name"] = dest_name
                doc["currency"] = "PKR"
                doc["created_at"] = datetime.utcnow()
                db.travel_options.insert_one(doc)
                options_inserted += 1

    if options_inserted > 0:
        logger.info("Inserted %d new sample travel options (Hotels/Transport).", options_inserted)
    else:
        logger.info("Sample travel options already present; no duplicates inserted.")

    db.destinations.update_many({"name": {"$in": list(destination_id_map)}}, {"$set": {"seed_version": SEED_VERSION}})


def find_user_by_email(email: str):
    """Find a user document in the users collection by normalized email address."""
    if not email:
        return None
    db = get_db()
    return db.users.find_one({"email": email.strip().lower()})


def find_user_by_id(user_id):
    """Find a user document in the users collection by its ObjectId or string id."""
    if not user_id:
        return None
    db = get_db()
    try:
        if isinstance(user_id, str):
            user_id = ObjectId(user_id)
        return db.users.find_one({"_id": user_id})
    except Exception as e:
        logger.error("Invalid user ObjectId '%s': %s", user_id, str(e))
        return None


def create_user(name: str, email: str, password_hash: str, role: str = "user"):
    """
    Insert a new user document into the users collection.
    Enforces normalized lowercase email, hashed password, and default role 'user'.
    """
    db = get_db()
    normalized_email = email.strip().lower()
    user_doc = {
        "name": name.strip(),
        "email": normalized_email,
        "password_hash": password_hash,
        "role": role or "user",
        "is_active": True,
        "created_at": datetime.utcnow(),
    }
    result = db.users.insert_one(user_doc)
    logger.info("Created new user: %s (id: %s)", normalized_email, result.inserted_id)
    return result.inserted_id


DESTINATION_ORDER = ["Skardu", "Hunza", "Murree", "Lahore", "Karachi", "Islamabad"]


def get_all_destinations(style=None):
    """
    Retrieve active destinations in showcase order.
    Optionally restrict to destinations that offer a given travel style.
    """
    db = get_db()
    query = {"is_active": {"$ne": False}}
    if style:
        query["travel_styles"] = style
    raw = list(db.destinations.find(query))
    raw.sort(key=lambda d: DESTINATION_ORDER.index(d["name"]) if d.get("name") in DESTINATION_ORDER else 999)
    return raw


def get_style_counts():
    """
    Aggregation: how many active destinations offer each travel style.
    Only styles that at least one destination offers are returned, so a
    style chip can never lead to an empty list.
    """
    db = get_db()
    pipeline = [
        {"$match": {"is_active": {"$ne": False}}},
        {"$unwind": "$travel_styles"},
        {"$group": {"_id": "$travel_styles", "count": {"$sum": 1}}},
    ]
    counts = {row["_id"]: row["count"] for row in db.destinations.aggregate(pipeline)}
    return [{"name": s, "count": counts[s]} for s in TRAVEL_STYLES if counts.get(s)]


def get_hotel_price_summary():
    """
    Aggregation: cheapest / most expensive hotel per night for every destination.
    Returns {destination_id: {"min_price": x, "max_price": y, "count": n}} for destination cards.
    """
    db = get_db()
    pipeline = [
        {"$match": {"type": "hotel"}},
        {"$group": {
            "_id": "$destination_id",
            "min_price": {"$min": "$price_pkr"},
            "max_price": {"$max": "$price_pkr"},
            "count": {"$sum": 1},
        }},
    ]
    return {row["_id"]: row for row in db.travel_options.aggregate(pipeline)}


def get_destination_by_id(dest_id):
    """
    Find a single destination by its BSON ObjectId or string id.
    Falls back to destination name lookup if needed.
    """
    if not dest_id:
        return None
    db = get_db()
    try:
        if isinstance(dest_id, ObjectId):
            return db.destinations.find_one({"_id": dest_id})
        elif isinstance(dest_id, str) and ObjectId.is_valid(dest_id):
            return db.destinations.find_one({"_id": ObjectId(dest_id)})
    except Exception as e:
        logger.debug("ObjectId lookup error for '%s': %s", dest_id, str(e))

    # Name fallback (case-insensitive exact match)
    return db.destinations.find_one({
        "name": {"$regex": f"^{re.escape(str(dest_id).strip())}$", "$options": "i"}
    })


def get_travel_options_for_destination(dest_id, option_type=None):
    """
    Retrieve travel options belonging exclusively to a specific destination ObjectId.
    Optionally filter by type ('hotel' or 'transport').
    Guarantees no options from other destinations are returned.
    """
    if not dest_id:
        return []
    db = get_db()
    try:
        target_id = ObjectId(dest_id) if isinstance(dest_id, str) and ObjectId.is_valid(dest_id) else dest_id
    except Exception:
        target_id = dest_id

    query = {"destination_id": target_id}
    if option_type:
        query["type"] = option_type
    return list(db.travel_options.find(query))


def is_per_person_unit(price_unit):
    """True when a price unit is charged per traveller (ticket, seat, person)."""
    return bool(price_unit) and str(price_unit).lower().startswith(PER_PERSON_UNIT_PREFIXES)


HOTEL_SORTS = {
    "popular": [("rating", -1), ("price_pkr", 1)],
    "price_asc": [("price_pkr", 1), ("rating", -1)],
    "price_desc": [("price_pkr", -1), ("rating", -1)],
    "rating": [("rating", -1), ("price_pkr", 1)],
}


def get_hotels_for_destination(dest_id, sort="popular"):
    """Return every hotel for ONE destination, ordered using the selected sort."""
    db = get_db()
    query = {"destination_id": dest_id, "type": "hotel"}
    return list(db.travel_options.find(query).sort(HOTEL_SORTS.get(sort, HOTEL_SORTS["popular"])))


def get_transports_for_destination(dest_id):
    """
    Transport options of ONE destination. Units differ (per day, per ticket, per trip...),
    so they are never ranked by price against each other; they are listed by rating.
    """
    db = get_db()
    return list(db.travel_options.find({"destination_id": dest_id, "type": "transport"}).sort([("rating", -1), ("name", 1)]))


def search_stays(destination, sort="popular"):
    """Search one destination and return all its hotels and transport options."""
    result = {"destination": None, "hotels": [], "transports": []}
    if not destination or not str(destination).strip():
        return result

    dest = get_destination_by_id(str(destination).strip())
    if not dest:
        return result

    db = get_db()
    result["destination"] = dest
    result["hotels"] = get_hotels_for_destination(dest["_id"], sort)
    result["transports"] = get_transports_for_destination(dest["_id"])
    return result



# ---------------------------------------------------------------------------
# Trips, expenses and dashboard (all queries are scoped to ONE user)
# ---------------------------------------------------------------------------
TRIP_STATUSES = ("Planned", "Completed", "Cancelled")


def to_object_id(value):
    """ObjectId from a string, or None when it is not a valid id."""
    try:
        return ObjectId(str(value))
    except Exception:
        return None


def _midnight(d):
    return datetime(d.year, d.month, d.day)


def _today_midnight():
    return _midnight(date.today())


def create_trip(user_id, destination_id, departure_date, return_date, travellers, total_budget, notes=""):
    now = datetime.utcnow()
    doc = {
        "user_id": user_id,
        "destination_id": destination_id,
        "departure_date": _midnight(departure_date),
        "return_date": _midnight(return_date),
        "travellers": int(travellers),
        "total_budget": float(total_budget),
        "status": "Planned",
        "notes": notes or "",
        "created_at": now,
        "updated_at": now,
    }
    return get_db().trips.insert_one(doc).inserted_id


def sync_trip_statuses(user_id):
    """A Planned trip whose return date has passed becomes Completed."""
    get_db().trips.update_many(
        {"user_id": user_id, "status": "Planned", "return_date": {"$lt": _today_midnight()}},
        {"$set": {"status": "Completed", "updated_at": datetime.utcnow()}},
    )


def get_user_trips(user_id, status=None):
    """
    All trips of one user with their destination and the amount spent so far.
    One aggregation: $match -> $lookup destinations -> $lookup expenses -> $addFields (sum).
    Upcoming (Planned) trips come first, soonest departure first; the rest newest first.
    """
    match = {"user_id": user_id}
    if status in TRIP_STATUSES:
        match["status"] = status
    pipeline = [
        {"$match": match},
        {"$lookup": {"from": "destinations", "localField": "destination_id", "foreignField": "_id", "as": "destination"}},
        {"$unwind": {"path": "$destination", "preserveNullAndEmptyArrays": True}},
        {"$lookup": {"from": "expenses", "localField": "_id", "foreignField": "trip_id", "as": "exp"}},
        {"$addFields": {"spent": {"$sum": "$exp.amount"}}},
        {"$project": {"exp": 0}},
    ]
    trips = list(get_db().trips.aggregate(pipeline))
    planned = sorted((t for t in trips if t["status"] == "Planned"), key=lambda t: t["departure_date"])
    others = sorted((t for t in trips if t["status"] != "Planned"), key=lambda t: t["departure_date"], reverse=True)
    return planned + others


def get_trip(trip_id, user_id):
    """One trip, only if it belongs to `user_id` (ownership is part of the query)."""
    oid = to_object_id(trip_id)
    if oid is None:
        return None
    trip = get_db().trips.find_one({"_id": oid, "user_id": user_id})
    if trip:
        trip["destination"] = get_db().destinations.find_one({"_id": trip["destination_id"]}) or {}
    return trip


def update_trip(trip_id, user_id, fields):
    data = dict(fields)
    for key in ("departure_date", "return_date"):
        if key in data and not isinstance(data[key], datetime):
            data[key] = _midnight(data[key])
    data["updated_at"] = datetime.utcnow()
    return get_db().trips.update_one({"_id": trip_id, "user_id": user_id}, {"$set": data}).matched_count == 1


def set_trip_status(trip_id, user_id, status):
    if status not in TRIP_STATUSES:
        raise ValueError("Unknown trip status")
    return update_trip(trip_id, user_id, {"status": status})


def delete_trip(trip_id, user_id):
    """Delete a trip together with its expenses and bookings (no orphan records are left behind)."""
    db = get_db()
    if db.trips.delete_one({"_id": trip_id, "user_id": user_id}).deleted_count != 1:
        return False
    db.expenses.delete_many({"trip_id": trip_id, "user_id": user_id})
    db.bookings.delete_many({"trip_id": trip_id, "user_id": user_id})
    db.itinerary_items.delete_many({"trip_id": trip_id, "user_id": user_id})
    return True


def list_itinerary_items(trip_id, user_id):
    """Return one user's itinerary items for a trip, ordered by date and start time."""
    return list(get_db().itinerary_items.find(
        {"trip_id": trip_id, "user_id": user_id}
    ).sort([("activity_date", ASCENDING), ("start_time", ASCENDING)]))


def itinerary_time_conflict(trip_id, user_id, activity_date, start_time, end_time, exclude_id=None):
    """Check whether a new time range overlaps an existing activity on the same date."""
    query = {"trip_id": trip_id, "user_id": user_id, "activity_date": _midnight(activity_date)}
    if exclude_id is not None:
        query["_id"] = {"$ne": exclude_id}
    for item in get_db().itinerary_items.find(query, {"start_time": 1, "end_time": 1}):
        if start_time < item["end_time"] and end_time > item["start_time"]:
            return True
    return False


def add_itinerary_item(user_id, trip_id, activity_date, activity_name, location, start_time, end_time, notes=""):
    doc = {
        "user_id": user_id, "trip_id": trip_id, "activity_date": _midnight(activity_date),
        "activity_name": activity_name.strip(), "location": (location or "").strip(),
        "start_time": start_time, "end_time": end_time, "notes": (notes or "").strip(),
        "created_at": datetime.utcnow(), "updated_at": datetime.utcnow(),
    }
    return get_db().itinerary_items.insert_one(doc).inserted_id


def update_itinerary_item(item_id, user_id, trip_id, fields):
    oid = to_object_id(item_id)
    if oid is None:
        return False
    data = dict(fields)
    if "activity_date" in data:
        data["activity_date"] = _midnight(data["activity_date"])
    data["updated_at"] = datetime.utcnow()
    return get_db().itinerary_items.update_one(
        {"_id": oid, "user_id": user_id, "trip_id": trip_id}, {"$set": data}
    ).matched_count == 1


def delete_itinerary_item(item_id, user_id, trip_id):
    oid = to_object_id(item_id)
    if oid is None:
        return False
    return get_db().itinerary_items.delete_one(
        {"_id": oid, "user_id": user_id, "trip_id": trip_id}
    ).deleted_count == 1


def add_expense(user_id, trip_id, category, amount, description, expense_date):
    doc = {
        "user_id": user_id,
        "trip_id": trip_id,
        "category": category,
        "amount": float(amount),
        "description": description or "",
        "expense_date": _midnight(expense_date),
        "created_at": datetime.utcnow(),
    }
    return get_db().expenses.insert_one(doc).inserted_id


def get_expense(expense_id, trip_id, user_id):
    oid = to_object_id(expense_id)
    if oid is None:
        return None
    return get_db().expenses.find_one({"_id": oid, "trip_id": trip_id, "user_id": user_id})


def update_expense(expense_id, trip_id, user_id, category, amount, description, expense_date):
    result = get_db().expenses.update_one(
        {"_id": expense_id, "trip_id": trip_id, "user_id": user_id, "booking_id": {"$exists": False}},
        {"$set": {"category": category, "amount": float(amount), "description": description or "",
                  "expense_date": _midnight(expense_date)}},
    )
    return result.matched_count == 1


def delete_expense(expense_id, trip_id, user_id):
    return get_db().expenses.delete_one({"_id": expense_id, "trip_id": trip_id, "user_id": user_id, "booking_id": {"$exists": False}}).deleted_count == 1


def list_expenses(trip_id, user_id):
    return list(get_db().expenses.find({"trip_id": trip_id, "user_id": user_id}).sort([("expense_date", -1), ("created_at", -1)]))


def get_trip_budget_summary(trip_id, user_id):
    """
    Aggregation ($match -> $facet -> $group): total spent, number of expenses and the
    per-category totals of ONE trip.
    """
    pipeline = [
        {"$match": {"trip_id": trip_id, "user_id": user_id}},
        {"$facet": {
            "by_category": [
                {"$group": {"_id": "$category", "total": {"$sum": "$amount"}, "count": {"$sum": 1}}},
                {"$sort": {"total": -1}},
            ],
            "overall": [{"$group": {"_id": None, "total": {"$sum": "$amount"}, "count": {"$sum": 1}}}],
        }},
    ]
    result = list(get_db().expenses.aggregate(pipeline))
    facets = result[0] if result else {"by_category": [], "overall": []}
    overall = facets["overall"][0] if facets["overall"] else {"total": 0, "count": 0}
    return {
        "total": overall["total"],
        "count": overall["count"],
        "by_category": [{"category": r["_id"], "total": r["total"], "count": r["count"]} for r in facets["by_category"]],
    }



# ---------------------------------------------------------------------------
# Travel options and bookings (a booking is an internal planning record, never a real reservation)
# ---------------------------------------------------------------------------
BOOKING_STATUSES = ("Saved", "Cancelled")


def get_travel_option(option_id):
    oid = to_object_id(option_id)
    if oid is None:
        return None
    return get_db().travel_options.find_one({"_id": oid})


def get_travel_options_by_ids(option_ids):
    """The options for a list of ids, in the same order. Unknown ids are simply missing from the result."""
    found = {o["_id"]: o for o in get_db().travel_options.find({"_id": {"$in": list(option_ids)}})}
    return [found[i] for i in option_ids if i in found]


def create_booking(user_id, trip, option, quantity, nights=None, rooms=None):
    """
    Save an option to a trip. Two linked documents are written:
    * bookings: the saved option (price and name are copied so the record stays readable if the option changes)
    * expenses: the cost, so the trip's budget and alerts include it (expense.booking_id -> bookings._id)
    """
    db = get_db()
    now = datetime.utcnow()
    kind = unit_kind(option["price_unit"])
    total = total_price(option["price_pkr"], quantity)
    destination = db.destinations.find_one({"_id": option["destination_id"]}) or {}
    booking = {
        "user_id": user_id,
        "trip_id": trip["_id"],
        "travel_option_id": option["_id"],
        "booking_type": option["type"],
        "option_name": option["name"],
        "option_category": option.get("category") or option.get("transport_type") or "",
        "destination_id": option["destination_id"],
        "destination_name": destination.get("name", ""),
        "price": float(option["price_pkr"]),
        "price_unit": option["price_unit"],
        "quantity": int(quantity),
        "nights": nights,
        "rooms": rooms,
        "total_price": total,
        "status": "Saved",
        "created_at": now,
        "cancelled_at": None,
    }
    booking_id = db.bookings.insert_one(booking).inserted_id
    db.expenses.insert_one({
        "user_id": user_id,
        "trip_id": trip["_id"],
        "category": "Accommodation" if option["type"] == "hotel" else "Transport",
        "amount": total,
        "description": f"{option['name']} · {quantity_text(option['type'], kind, option['price_unit'], quantity, nights, rooms)}",
        "expense_date": _today_midnight(),
        "created_at": now,
        "booking_id": booking_id,
    })
    return booking_id


def cancel_booking(booking_id, user_id):
    """Mark a Saved booking Cancelled and remove the expense it created. Returns True when something changed."""
    db = get_db()
    result = db.bookings.update_one(
        {"_id": booking_id, "user_id": user_id, "status": "Saved"},
        {"$set": {"status": "Cancelled", "cancelled_at": datetime.utcnow()}},
    )
    if result.modified_count != 1:
        return False
    db.expenses.delete_many({"booking_id": booking_id, "user_id": user_id})
    return True


def get_user_bookings(user_id, status=None):
    """A user's bookings with their trip ($lookup), newest first."""
    match = {"user_id": user_id}
    if status in BOOKING_STATUSES:
        match["status"] = status
    pipeline = [
        {"$match": match},
        {"$lookup": {"from": "trips", "localField": "trip_id", "foreignField": "_id", "as": "trip"}},
        {"$unwind": {"path": "$trip", "preserveNullAndEmptyArrays": True}},
        {"$sort": {"created_at": -1}},
    ]
    return list(get_db().bookings.aggregate(pipeline))


def get_booking(booking_id, user_id):
    """One booking with its trip and (if it still exists) its option. Only the owner can read it."""
    oid = to_object_id(booking_id)
    if oid is None:
        return None
    db = get_db()
    booking = db.bookings.find_one({"_id": oid, "user_id": user_id})
    if booking:
        booking["trip"] = db.trips.find_one({"_id": booking["trip_id"], "user_id": user_id}) or {}
        booking["option"] = db.travel_options.find_one({"_id": booking["travel_option_id"]})
    return booking


def get_trip_bookings(trip_id, user_id):
    return list(get_db().bookings.find({"trip_id": trip_id, "user_id": user_id}).sort("created_at", -1))


def get_dashboard_data(user_id):
    """Everything the dashboard shows, calculated from the user's own records in MongoDB."""
    db = get_db()

    status_counts = {s: 0 for s in TRIP_STATUSES}
    for row in db.trips.aggregate([{"$match": {"user_id": user_id}}, {"$group": {"_id": "$status", "n": {"$sum": 1}}}]):
        status_counts[row["_id"]] = row["n"]

    spent_rows = list(db.expenses.aggregate([{"$match": {"user_id": user_id}}, {"$group": {"_id": None, "total": {"$sum": "$amount"}}}]))
    total_spent = spent_rows[0]["total"] if spent_rows else 0.0

    by_category = [
        {"category": r["_id"], "total": r["total"]}
        for r in db.expenses.aggregate([
            {"$match": {"user_id": user_id}},
            {"$group": {"_id": "$category", "total": {"$sum": "$amount"}}},
            {"$sort": {"total": -1}},
        ])
    ]

    # Remaining budget of upcoming trips: $lookup the expenses of every Planned trip and sum them
    planned_rows = list(db.trips.aggregate([
        {"$match": {"user_id": user_id, "status": "Planned"}},
        {"$lookup": {"from": "expenses", "localField": "_id", "foreignField": "trip_id", "as": "exp"}},
        {"$addFields": {"spent": {"$sum": "$exp.amount"}}},
        {"$group": {"_id": None, "budget": {"$sum": "$total_budget"}, "spent": {"$sum": "$spent"}}},
    ]))
    planned_budget = planned_rows[0]["budget"] if planned_rows else 0.0
    planned_spent = planned_rows[0]["spent"] if planned_rows else 0.0

    booking_rows = list(db.bookings.aggregate([
        {"$match": {"user_id": user_id, "status": "Saved"}},
        {"$group": {"_id": None, "n": {"$sum": 1}, "total": {"$sum": "$total_price"}}},
    ]))
    bookings_count = booking_rows[0]["n"] if booking_rows else 0
    bookings_total = booking_rows[0]["total"] if booking_rows else 0.0

    next_trip = db.trips.find_one({"user_id": user_id, "status": "Planned"}, sort=[("departure_date", 1)])
    if next_trip:
        next_trip["destination"] = db.destinations.find_one({"_id": next_trip["destination_id"]}) or {}
        next_trip["spent"] = get_trip_budget_summary(next_trip["_id"], user_id)["total"]

    # Recent activity: latest trips created and latest expenses added, newest first
    names = {d["_id"]: d["name"] for d in db.destinations.find({}, {"name": 1})}
    activity = []
    for t in db.trips.find({"user_id": user_id}).sort("created_at", -1).limit(5):
        activity.append({"kind": "trip", "when": t["created_at"], "trip_id": t["_id"],
                         "text": f"Planned a trip to {names.get(t['destination_id'], 'a destination')}"})
    for e in db.expenses.find({"user_id": user_id}).sort("created_at", -1).limit(5):
        trip = db.trips.find_one({"_id": e["trip_id"]}, {"destination_id": 1})
        place = names.get(trip["destination_id"], "a trip") if trip else "a trip"
        activity.append({"kind": "expense", "when": e["created_at"], "trip_id": e["trip_id"],
                         "text": f"Added PKR {e['amount']:,.0f} for {e['category']} on your {place} trip"})
    for b in db.bookings.find({"user_id": user_id}).sort("created_at", -1).limit(5):
        activity.append({"kind": "booking", "when": b["created_at"], "trip_id": b["trip_id"],
                         "text": f"Saved {b['option_name']} to your {b.get('destination_name') or 'trip'} trip"})
    activity.sort(key=lambda a: a["when"], reverse=True)

    return {
        "total_trips": sum(status_counts.values()),
        "status_counts": status_counts,
        "total_spent": total_spent,
        "bookings_count": bookings_count,
        "bookings_total": bookings_total,
        "planned_budget": planned_budget,
        "planned_spent": planned_spent,
        "remaining_budget": planned_budget - planned_spent,
        "by_category": by_category,
        "next_trip": next_trip,
        "activity": activity[:6],
    }



# ---------------------------------------------------------------------------
# Admin: statistics, users, destinations, travel options, bookings
# ---------------------------------------------------------------------------
ADMIN_PAGE_SIZE = 15


def _page(page):
    try:
        return max(int(page), 1)
    except (TypeError, ValueError):
        return 1


def get_destination_popularity(limit=None):
    """
    Aggregation: how many trips each destination has. Cancelled trips are not counted.
    $match (Planned + Completed) -> $group by destination -> $lookup destination -> $project -> $sort
    """
    pipeline = [
        {"$match": {"status": {"$in": ["Planned", "Completed"]}}},
        {"$group": {"_id": "$destination_id", "trips": {"$sum": 1}}},
        {"$lookup": {"from": "destinations", "localField": "_id", "foreignField": "_id", "as": "destination"}},
        {"$unwind": "$destination"},
        {"$project": {"_id": 0, "destination_id": "$_id", "name": "$destination.name", "province": "$destination.province", "trips": 1}},
        {"$sort": {"trips": -1, "name": 1}},
    ]
    if limit:
        pipeline.append({"$limit": int(limit)})
    return list(get_db().trips.aggregate(pipeline))


def get_admin_overview():
    db = get_db()

    def grouped(collection, field):
        return {row["_id"]: row["n"] for row in collection.aggregate([{"$group": {"_id": "$" + field, "n": {"$sum": 1}}}])}

    trips = grouped(db.trips, "status")
    bookings = grouped(db.bookings, "status")
    options = grouped(db.travel_options, "type")
    return {
        "users_total": db.users.count_documents({}),
        "users_active": db.users.count_documents({"is_active": {"$ne": False}}),
        "admins": db.users.count_documents({"role": "admin"}),
        "trips_total": sum(trips.values()),
        "trips_by_status": {s: trips.get(s, 0) for s in TRIP_STATUSES},
        "bookings_total": sum(bookings.values()),
        "bookings_saved": bookings.get("Saved", 0),
        "destinations_total": db.destinations.count_documents({}),
        "destinations_active": db.destinations.count_documents({"is_active": {"$ne": False}}),
        "hotels": options.get("hotel", 0),
        "transports": options.get("transport", 0),
        "popular": get_destination_popularity(limit=5),
    }


# ---- users ----
def list_users(search="", role="", page=1, per_page=ADMIN_PAGE_SIZE):
    db = get_db()
    query = {}
    if search and search.strip():
        rx = {"$regex": re.escape(search.strip()), "$options": "i"}
        query["$or"] = [{"name": rx}, {"email": rx}]
    if role in ("user", "admin"):
        query["role"] = role
    total = db.users.count_documents(query)
    page = _page(page)
    users = list(db.users.find(query).sort([("created_at", -1), ("_id", -1)]).skip((page - 1) * per_page).limit(per_page))
    counts = {row["_id"]: row["n"] for row in db.trips.aggregate([
        {"$match": {"user_id": {"$in": [u["_id"] for u in users]}}},
        {"$group": {"_id": "$user_id", "n": {"$sum": 1}}},
    ])}
    for u in users:
        u["trip_count"] = counts.get(u["_id"], 0)
    return users, total


def set_user_active(user_id, active):
    return get_db().users.update_one({"_id": user_id}, {"$set": {"is_active": bool(active)}}).matched_count == 1


def get_user_admin_detail(user_id):
    user = get_db().users.find_one({"_id": user_id})
    if not user:
        return None
    return {"user": user, "stats": get_dashboard_data(user_id), "trips": get_user_trips(user_id)[:10]}


# ---- destinations ----
def get_destination_admin(dest_id):
    oid = to_object_id(dest_id)
    return get_db().destinations.find_one({"_id": oid}) if oid else None


def list_destinations_admin():
    """Every destination, hidden ones included, with how many trips and travel options each has."""
    db = get_db()
    dests = list(db.destinations.find({}))
    dests.sort(key=lambda d: (DESTINATION_ORDER.index(d["name"]) if d["name"] in DESTINATION_ORDER else 999, d["name"].lower()))
    trips = {r["_id"]: r["n"] for r in db.trips.aggregate([{"$group": {"_id": "$destination_id", "n": {"$sum": 1}}}])}
    options = {r["_id"]: r["n"] for r in db.travel_options.aggregate([{"$group": {"_id": "$destination_id", "n": {"$sum": 1}}}])}
    for d in dests:
        d["trip_count"] = trips.get(d["_id"], 0)
        d["option_count"] = options.get(d["_id"], 0)
    return dests


def destination_name_taken(name, exclude_id=None):
    query = {"name": {"$regex": "^" + re.escape(name.strip()) + "$", "$options": "i"}}
    if exclude_id:
        query["_id"] = {"$ne": exclude_id}
    return get_db().destinations.count_documents(query) > 0


def destination_usage(dest_id):
    db = get_db()
    return {
        "trips": db.trips.count_documents({"destination_id": dest_id}),
        "bookings": db.bookings.count_documents({"destination_id": dest_id}),
        "options": db.travel_options.count_documents({"destination_id": dest_id}),
    }


def create_destination(fields):
    doc = dict(fields)
    doc.update({"is_active": True, "created_at": datetime.utcnow()})
    return get_db().destinations.insert_one(doc).inserted_id


def update_destination(dest_id, fields):
    db = get_db()
    result = db.destinations.update_one({"_id": dest_id}, {"$set": dict(fields)})
    if "name" in fields:
        db.travel_options.update_many({"destination_id": dest_id}, {"$set": {"destination_name": fields["name"]}})
    return result.matched_count == 1


def set_destination_active(dest_id, active):
    return get_db().destinations.update_one({"_id": dest_id}, {"$set": {"is_active": bool(active)}}).matched_count == 1


def delete_destination(dest_id):
    """
    Delete a destination only when it is safe: no trip and no booking may refer to it.
    Its travel options are deleted with it. Returns (deleted, reason).
    """
    db = get_db()
    use = destination_usage(dest_id)
    if use["trips"] or use["bookings"]:
        parts = []
        if use["trips"]:
            parts.append(f"{use['trips']} trip{'s' if use['trips'] != 1 else ''}")
        if use["bookings"]:
            parts.append(f"{use['bookings']} booking{'s' if use['bookings'] != 1 else ''}")
        return False, " and ".join(parts)
    db.travel_options.delete_many({"destination_id": dest_id})
    return db.destinations.delete_one({"_id": dest_id}).deleted_count == 1, ""


# ---- travel options ----
def get_option_admin(option_id):
    oid = to_object_id(option_id)
    return get_db().travel_options.find_one({"_id": oid}) if oid else None


def list_options_admin(destination_id=None, option_type="", search="", page=1, per_page=ADMIN_PAGE_SIZE):
    db = get_db()
    query = {}
    if destination_id:
        query["destination_id"] = destination_id
    if option_type in ("hotel", "transport"):
        query["type"] = option_type
    if search and search.strip():
        query["name"] = {"$regex": re.escape(search.strip()), "$options": "i"}
    total = db.travel_options.count_documents(query)
    page = _page(page)
    items = list(db.travel_options.find(query).sort([("destination_name", 1), ("type", 1), ("price_pkr", 1)]).skip((page - 1) * per_page).limit(per_page))
    return items, total


def option_name_taken(destination_id, option_type, name, exclude_id=None):
    query = {"destination_id": destination_id, "type": option_type,
             "name": {"$regex": "^" + re.escape(name.strip()) + "$", "$options": "i"}}
    if exclude_id:
        query["_id"] = {"$ne": exclude_id}
    return get_db().travel_options.count_documents(query) > 0


def create_option(fields):
    doc = dict(fields)
    doc["created_at"] = datetime.utcnow()
    return get_db().travel_options.insert_one(doc).inserted_id


def update_option(option_id, fields):
    return get_db().travel_options.update_one({"_id": option_id}, {"$set": dict(fields)}).matched_count == 1


def delete_option(option_id):
    """Existing bookings keep working: they carry a copy of the option's name, price and unit."""
    return get_db().travel_options.delete_one({"_id": option_id}).deleted_count == 1


# ---- bookings ----
def list_bookings_admin(status="", search="", page=1, per_page=ADMIN_PAGE_SIZE):
    """All users' bookings with the user ($lookup), newest first, paginated in the database ($facet)."""
    match = {}
    if status in BOOKING_STATUSES:
        match["status"] = status
    pipeline = [
        {"$match": match},
        {"$lookup": {"from": "users", "localField": "user_id", "foreignField": "_id", "as": "user"}},
        {"$unwind": {"path": "$user", "preserveNullAndEmptyArrays": True}},
    ]
    if search and search.strip():
        rx = {"$regex": re.escape(search.strip()), "$options": "i"}
        pipeline.append({"$match": {"$or": [{"option_name": rx}, {"destination_name": rx}, {"user.email": rx}, {"user.name": rx}]}})
    page = _page(page)
    pipeline += [
        {"$sort": {"created_at": -1, "_id": -1}},
        {"$facet": {"items": [{"$skip": (page - 1) * per_page}, {"$limit": per_page}], "total": [{"$count": "n"}]}},
    ]
    result = list(get_db().bookings.aggregate(pipeline))[0]
    return result["items"], (result["total"][0]["n"] if result["total"] else 0)


def get_booking_admin(booking_id):
    oid = to_object_id(booking_id)
    if oid is None:
        return None
    db = get_db()
    booking = db.bookings.find_one({"_id": oid})
    if booking:
        booking["user"] = db.users.find_one({"_id": booking["user_id"]}) or {}
        booking["trip"] = db.trips.find_one({"_id": booking["trip_id"]}) or {}
        booking["option"] = db.travel_options.find_one({"_id": booking["travel_option_id"]})
    return booking


def admin_cancel_booking(booking_id):
    """Admin override: cancel a Saved booking (whatever the trip's status) and remove its expense."""
    booking = get_db().bookings.find_one({"_id": booking_id})
    if not booking:
        return False
    return cancel_booking(booking_id, booking["user_id"])


def init_db(app=None):
    """
    Complete database initialization routine:
    1. Connects to MongoDB with error handling.
    2. Ensures all 7 required collections exist.
    3. Builds indexes.
    4. Seeds initial sample data idempotently.
    """
    logger.info("Connecting to MongoDB: %s (Database: %s)", _safe_uri(MONGO_URI), MONGO_DB_NAME)
    try:
        client = get_client()
        # Verify connection
        client.admin.command("ping")
        db = get_db()
        logger.info("Successfully connected to MongoDB database: '%s'", db.name)

        # Ensure collections exist
        ensure_collections(db)

        # Create indexes
        create_database_indexes(db)

        # Seed sample data
        seed_sample_data(db)

        return db
    except (ServerSelectionTimeoutError, ConnectionFailure) as err:
        logger.error("Could not connect to MongoDB at %s. Please check that mongod is running. Error: %s", _safe_uri(MONGO_URI), str(err))
        raise err
    except Exception as exc:
        logger.error("Unexpected error initializing MongoDB: %s", str(exc))
        raise exc


# Standalone runner to test or seed the database directly via `python db.py`
if __name__ == "__main__":
    print("=" * 60)
    print("Travel Mate — MongoDB Initialization & Verification")
    print("=" * 60)
    try:
        db_instance = init_db()
        status = check_db_connection()
        print("\nConnection Status: OK")
        print(f"Database: {status['database']}")
        print(f"Collections: {', '.join(status['collections'])}")
        print("\nDocument Counts per Collection:")
        for col, count in status["collection_counts"].items():
            print(f"  - {col:15}: {count} documents")
        print("\nSample Destinations in MongoDB:")
        for dest in db_instance.destinations.find():
            print(f"  * {dest['name']} ({dest.get('province')}) - ID: {dest['_id']}")
        print("=" * 60)
    except Exception as e:
        print(f"\n[ERROR] Initialization failed: {e}")

