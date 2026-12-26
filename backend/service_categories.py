"""Curated, original category metadata; no listings, prices or provider claims."""
from datetime import datetime, timezone
from hashlib import sha256
import re
from bson import ObjectId
from pymongo.errors import DuplicateKeyError

# Names are stable. Existing matching names (regardless of case) are preserved;
# the preset does not rewrite or migrate a category referenced by a listing.
PRESET = (
    ("Home Cleaning", "bubbles", ["Full-home cleaning", "Kitchen cleaning", "Bathroom cleaning", "Sofa and carpet cleaning", "Move-in and move-out cleaning"]),
    ("AC & Cooling", "snowflake", ["AC servicing", "AC repair", "AC installation", "Air cooler servicing"]),
    ("Home Appliance Repair", "plug", ["Washing machine repair", "Refrigerator repair", "Microwave repair", "Water purifier servicing", "Geyser repair", "Chimney servicing"]),
    ("Plumbing & Water", "droplets", ["Tap and leakage repair", "Drain cleaning", "Toilet repairs", "Water tank maintenance", "Pump servicing"]),
    ("Electrical & Lighting", "zap", ["Switch and socket repairs", "Fan installation", "Light fitting", "Wiring inspection", "Inverter servicing"]),
    ("Carpentry & Furniture", "hammer", ["Furniture repair", "Door and lock repairs", "Shelving", "Furniture assembly", "Cabinet fitting"]),
    ("Pest Control", "bug", ["General pest control", "Cockroach treatment", "Termite inspection", "Rodent control", "Mosquito control"]),
    ("Painting & Waterproofing", "paint-roller", ["Interior painting", "Exterior painting", "Wall preparation", "Waterproofing", "Touch-ups"]),
    ("Home Renovation & Interiors", "hard-hat", ["Before-work consultation", "Kitchen renovation", "Bathroom renovation", "Floor and tile work", "Interior fitting"]),
    ("Gardening & Outdoor Care", "sprout", ["Garden maintenance", "Lawn care", "Plant pruning", "Balcony garden setup"]),
    ("Laundry & Fabric Care", "shirt", ["Wash and fold", "Ironing", "Dry-cleaning collection", "Curtain cleaning"]),
    ("Salon & Grooming", "scissors", ["Haircut", "Hair styling", "Threading", "Facial grooming", "Manicure and pedicure"]),
    ("Wellness & Relaxation", "heart", ["Non-medical relaxation services", "Yoga instruction", "General fitness instruction"]),
    ("Car & Bike Care", "car", ["Car washing", "Interior detailing", "Bike washing", "Battery assistance", "Vehicle cleaning"]),
    ("Moving & Home Setup", "truck", ["Packing assistance", "Local shifting", "Furniture reassembly", "Home unpacking"]),
    ("Home Security & Smart Devices", "shield", ["CCTV installation", "Doorbell installation", "Smart lock fitting", "Wi-Fi device setup"]),
    ("Solar & Energy Equipment", "sun", ["Solar panel cleaning", "Solar system inspection", "Battery maintenance", "Energy equipment servicing"]),
    ("Home Maintenance & Handyman", "wrench", ["Minor fixture repairs", "Curtain rod fitting", "Wall mounting", "General household maintenance"]),
)

def home_service_categories():
    return [{"name": name, "description": " · ".join(examples[:3]),
             "icon": icon, "sub_services": list(examples)}
            for name, icon, examples in PRESET]

def preset_name(name):
    """Canonical preset label for matching only; never rewrite stored names."""
    normalized = name.strip().casefold()
    return next((label for label, *_ in PRESET if label.casefold() == normalized), None)

def same_preset_name(name):
    return {"name": {"$regex": r"^\s*" + re.escape(name) + r"\s*$", "$options": "i"}}

def stable_id(name):
    # Preserve IDs from the original preset version while matching case variants.
    canonical = preset_name(name) or name
    return ObjectId(sha256(("endless-path/home-categories/v1/" + canonical).encode()).hexdigest()[:24])

class CategoryNameConflict(Exception):
    """Matching preset category already exists, or its stable ID is occupied."""

async def insert_admin_category(db, payload):
    """Ordinary custom categories retain the existing insert semantics.
    Preset-matching admin labels use the same unique ID as preset installation.
    """
    canonical = preset_name(payload["name"])
    if canonical is None:
        return await db.categories.insert_one(payload)
    if await db.categories.find_one(same_preset_name(canonical)):
        raise CategoryNameConflict("A category with this name already exists")
    try:
        return await db.categories.insert_one(dict(payload, _id=stable_id(canonical)))
    except DuplicateKeyError as exc:
        raise CategoryNameConflict("A matching category already exists or its identifier is occupied") from exc

async def install_home_categories(db):
    """Add missing metadata only, preserving existing names, IDs and listings.
    Both matching admin inserts and preset inserts share the same unique ID.
    """
    added = existing = 0
    for category in home_service_categories():
        same_name = same_preset_name(category["name"])
        if await db.categories.find_one(same_name):
            existing += 1
            continue
        payload = dict(category, service_count=0, created_at=datetime.now(timezone.utc).isoformat())
        try:
            result = await db.categories.update_one({"_id": stable_id(category["name"])}, {"$setOnInsert": payload}, upsert=True)
        except DuplicateKeyError:
            # Another preset installer may have won the same unique _id.
            if not await db.categories.find_one({"_id": stable_id(category["name"]), **same_name}):
                raise
            existing += 1
            continue
        if result.upserted_id is not None:
            added += 1
        elif await db.categories.find_one({"_id": stable_id(category["name"]), **same_name}):
            existing += 1
        else:
            raise RuntimeError("Category identifier conflict; existing category preserved")
    return {"added": added, "existing": existing, "preset_total": len(PRESET)}
