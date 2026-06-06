#!/usr/bin/env python3
# zone_node/scripts/create_zone_admin.py
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from dotenv import load_dotenv
load_dotenv()

from app import create_app
from app.models import db, LocalUser

app = create_app()
with app.app_context():
    print(f"=== SNRA Zone Admin Setup — Zone: {app.config['ZONE_CODE']} ===")
    username  = input("Username: ").strip()
    email     = input("Email: ").strip()
    full_name = input("Full Name: ").strip()
    password  = input("Password (min 8 chars): ").strip()

    if len(password) < 8:
        print("Password too short."); sys.exit(1)
    if LocalUser.query.filter_by(username=username).first():
        print("Username already exists."); sys.exit(1)

    user = LocalUser(
        username=username, email=email,
        full_name=full_name, role='zone_admin'
    )
    user.set_password(password)
    db.session.add(user)
    db.session.commit()
    print(f"\nZone admin '{username}' created.")
    print(f"Login at: http://<server-ip>/api/auth/login")
