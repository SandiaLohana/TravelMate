"""
set_image.py - attach your own photos to destinations, hotels and transport options
===================================================================================

1. Copy your photo into  static/images/   (for example  static/images/hunza-serena.jpg)
2. Run one of:

   python set_image.py list                       show every item and whether it has a photo
   python set_image.py list missing               show only items without a photo
   python set_image.py "Hunza Serena Inn" hunza-serena.jpg

The name must match exactly (capital letters do not matter). The photo path is saved in MongoDB,
so it stays after restarts. Items without a photo show a neutral placeholder.
"""
import os
import sys

from db import get_db

IMAGE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "images")
ALLOWED = (".jpg", ".jpeg", ".png", ".webp")


def _items(db):
    for d in db.destinations.find({}):
        yield "destinations", d, d["name"], "destination"
    for o in db.travel_options.find({}):
        dest = db.destinations.find_one({"_id": o["destination_id"]}) or {}
        yield "travel_options", o, o["name"], f'{o["type"]} in {dest.get("name", "?")}'


def list_items(db, only_missing=False):
    for _, doc, name, label in _items(db):
        has = bool(doc.get("image")) and not str(doc.get("image")).startswith("http")
        remote = str(doc.get("image", "")).startswith("http")
        status = "own photo" if has else ("web photo (unchecked)" if remote else "NO PHOTO")
        if only_missing and status != "NO PHOTO":
            continue
        print(f"{name:55} {label:22} {status}")


def set_image(db, name, filename):
    """Save /static/images/<filename> as the photo of the item called `name`. Returns a message."""
    if os.path.basename(filename) != filename or not filename.lower().endswith(ALLOWED):
        return "Use just a file name ending in .jpg, .jpeg, .png or .webp (the file must be in static/images/)."
    if not os.path.isfile(os.path.join(IMAGE_DIR, filename)):
        return f"File not found: static/images/{filename}"
    matches = [(coll, doc) for coll, doc, n, _ in _items(db) if n.lower() == name.strip().lower()]
    if not matches:
        return f"No destination or option is called '{name}'. Run:  python set_image.py list"
    if len(matches) > 1:
        return f"More than one item is called '{name}'. Please rename one of them first."
    coll, doc = matches[0]
    db[coll].update_one({"_id": doc["_id"]}, {"$set": {"image": f"/static/images/{filename}"}})
    return f"Done: '{doc['name']}' now uses /static/images/{filename}"


if __name__ == "__main__":
    database = get_db()
    args = sys.argv[1:]
    if args[:1] == ["list"]:
        list_items(database, only_missing=args[1:] == ["missing"])
    elif len(args) == 2:
        print(set_image(database, args[0], args[1]))
    else:
        print(__doc__)
