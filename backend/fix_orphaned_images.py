"""
fix_orphaned_images.py — Null-out field_id on images that point to another user's field.

Run once after the find_matching_field fix:
    cd backend && venv\Scripts\activate && python fix_orphaned_images.py
"""
import sys, os
sys.path.insert(0, os.path.dirname(__file__))

from database import SessionLocal
from models import Image, Field

db = SessionLocal()
try:
    images = db.query(Image).filter(Image.field_id != None).all()
    fixed = 0
    for img in images:
        field = db.query(Field).filter(Field.id == img.field_id).first()
        if field and field.user_id != img.user_id:
            print(f"Image {img.id} ({img.original_filename}) -> field {img.field_id} belongs to user {field.user_id}, image user is {img.user_id} -> clearing field_id")
            img.field_id = None
            img.auto_linked = "false"
            fixed += 1
    if fixed:
        db.commit()
        print(f"Fixed {fixed} orphaned image(s).")
    else:
        print("No orphaned images found.")
finally:
    db.close()
