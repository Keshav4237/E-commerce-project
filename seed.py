"""Idempotent PostgreSQL seed script for Aura Atelier.

Run manually with:
    python seed.py
"""

from __future__ import annotations

from config import settings

import psycopg
from psycopg.types.json import Jsonb

from db import connect_direct, init_db
from security import hash_password

CATEGORIES = [
    ("Audio", "audio", "Precision headphones, speakers, and acoustic tools tuned for warm clarity."),
    ("Workspace", "workspace", "Tactile desk essentials engineered for focus and effortless posture."),
    ("Home & Lighting", "home-lighting", "Sculptural lamps, ceramics, and atmospheric objects for calm spaces."),
    ("Carry & Apparel", "carry-apparel", "Minimalist bags, watches, and outerwear crafted for everyday movement."),
]

PRODUCTS = [
    {
        "category_slug": "audio",
        "name": "Solace ANC Headphones",
        "slug": "solace-anc-headphones",
        "short_description": "Wireless studio headphones with adaptive noise cancellation and 40-hour battery.",
        "description": (
            "Designed for deep listening at home or in transit, the Solace ANC combines "
            "custom 40mm beryllium-coated drivers with breathable lambskin-style cushions. "
            "Hybrid active noise cancellation adapts seamlessly to your surroundings while "
            "preserving crisp midrange detail."
        ),
        "specs": {
            "Driver Size": "40 mm custom dynamic",
            "Battery Life": "Up to 40 hours (ANC on)",
            "Connectivity": "Bluetooth 5.3 + USB-C audio",
            "Weight": "262 g",
        },
        "price_cents": 28900,
        "compare_at_cents": 34000,
        "stock": 24,
        "image_filename": "headphones.svg",
        "is_featured": True,
    },
    {
        "category_slug": "audio",
        "name": "Resonance Studio Speaker",
        "slug": "resonance-studio-speaker",
        "short_description": "Compact walnut-trimmed Bluetooth speaker delivering rich room-filling sound.",
        "description": (
            "Wrapped in acoustic woven fabric and a chamfered aluminum shell, Resonance "
            "balances punchy low-end warmth with delicate treble. Pair two units wirelessly "
            "for true left-right stereo separation across living rooms and studios."
        ),
        "specs": {
            "Output Power": "45 W RMS",
            "Frequency Response": "48 Hz – 22 kHz",
            "Connectivity": "Bluetooth 5.3, AirPlay-ready AUX",
            "Dimensions": "240 × 140 × 115 mm",
        },
        "price_cents": 19500,
        "compare_at_cents": None,
        "stock": 18,
        "image_filename": "speaker.svg",
        "is_featured": True,
    },
    {
        "category_slug": "workspace",
        "name": "Tactile 75 Mechanical Keyboard",
        "slug": "tactile-75-keyboard",
        "short_description": "CNC aluminum 75% gasket-mounted keyboard with hot-swappable tactile switches.",
        "description": (
            "Built around a solid anodized aluminum chassis and multi-layer silicone dampening, "
            "the Tactile 75 delivers a satisfying, muted keystroke straight out of the box. "
            "Switch effortlessly between three paired devices over wireless or wired USB-C."
        ),
        "specs": {
            "Layout": "75% compact (82 keys)",
            "Switches": "Hot-swappable factory-lubed tactile",
            "Battery": "4000 mAh rechargeable",
            "Keycaps": "Double-shot PBT",
        },
        "price_cents": 17900,
        "compare_at_cents": 21000,
        "stock": 32,
        "image_filename": "keyboard.svg",
        "is_featured": True,
    },
    {
        "category_slug": "workspace",
        "name": "Arch Aluminum Laptop Stand",
        "slug": "arch-laptop-stand",
        "short_description": "Ergonomic anodized riser elevating displays to eye level with clean cable routing.",
        "description": (
            "Machined from a single arc of recycled aluminum, the Arch Stand raises laptops "
            "15 cm to relieve neck strain while opening airflow beneath the chassis. Soft "
            "silicone inlays keep devices secure and scratch-free."
        ),
        "specs": {
            "Material": "Recycled bead-blasted aluminum",
            "Compatibility": "11\" to 17\" laptops",
            "Elevation": "150 mm rear lift",
            "Weight": "740 g",
        },
        "price_cents": 6800,
        "compare_at_cents": None,
        "stock": 45,
        "image_filename": "stand.svg",
        "is_featured": False,
    },
    {
        "category_slug": "workspace",
        "name": "Linen Grid Studio Notebook",
        "slug": "linen-grid-notebook",
        "short_description": "Lay-flat hardcover notebook with 120gsm fountain-pen-friendly dot grid paper.",
        "description": (
            "Bound in natural bookcloth linen with Smyth-sewn signatures that open completely "
            "flat on your desk. Its archival ivory pages resist bleed-through from fountain "
            "pens, brush markers, and technical fineliners."
        ),
        "specs": {
            "Pages": "192 numbered dot-grid pages",
            "Paper Weight": "120 gsm acid-free ivory",
            "Cover": "Woven bookcloth linen",
            "Size": "A5 (148 × 210 mm)",
        },
        "price_cents": 2800,
        "compare_at_cents": None,
        "stock": 80,
        "image_filename": "notebook.svg",
        "is_featured": False,
    },
    {
        "category_slug": "home-lighting",
        "name": "Halo Ambient Desk Lamp",
        "slug": "halo-ambient-desk-lamp",
        "short_description": "Sculptural stepless dimmable LED lamp with warm-to-daylight color tuning.",
        "description": (
            "A minimalist ring of diffused LEDs casts even, glare-free illumination across "
            "your reading nook or workstation. Twist the weighted brass dial to glide smoothly "
            "between cozy evening amber (2700K) and crisp focus daylight (5000K)."
        ),
        "specs": {
            "Color Temp": "2700K – 5000K stepless",
            "Brightness": "Up to 800 lumens (CRI 97)",
            "Finish": "Matte sand & brushed brass",
            "Power": "12 W USB-C PD adapter included",
        },
        "price_cents": 12900,
        "compare_at_cents": 14900,
        "stock": 14,
        "image_filename": "lamp.svg",
        "is_featured": True,
    },
    {
        "category_slug": "home-lighting",
        "name": "Kiln Stoneware Espresso Mug",
        "slug": "kiln-stoneware-mug",
        "short_description": "Wheel-thrown matte ceramic mug with raw clay foot and ergonomic handle.",
        "description": (
            "Hand-glazed in small batches so no two rims are identical, this generous stoneware "
            "mug retains heat gently without burning fingertips. Dishwasher and microwave safe "
            "for unhurried daily rituals."
        ),
        "specs": {
            "Capacity": "320 ml / 10.8 oz",
            "Material": "High-fired speckled stoneware",
            "Care": "Dishwasher & microwave safe",
            "Origin": "Small-batch studio crafted",
        },
        "price_cents": 3200,
        "compare_at_cents": None,
        "stock": 60,
        "image_filename": "mug.svg",
        "is_featured": False,
    },
    {
        "category_slug": "home-lighting",
        "name": "Mist Ceramic Aroma Diffuser",
        "slug": "mist-ceramic-diffuser",
        "short_description": "Whisper-quiet ultrasonic essential oil diffuser housed in matte porcelain.",
        "description": (
            "Housed beneath a matte sculpted ceramic sleeve, the Mist Diffuser disperses fine "
            "aromatic vapor for up to eight hours without warming oils. Integrated auto-shutoff "
            "and a subtle night glow make it ideal for bedrooms and quiet studios."
        ),
        "specs": {
            "Tank Capacity": "180 ml",
            "Runtime": "4 hr continuous / 8 hr interval",
            "Noise Level": "< 22 dB",
            "Material": "Matte porcelain cover",
        },
        "price_cents": 7800,
        "compare_at_cents": None,
        "stock": 9,
        "image_filename": "diffuser.svg",
        "is_featured": False,
    },
    {
        "category_slug": "carry-apparel",
        "name": "Transit Waxed Daypack",
        "slug": "transit-waxed-daypack",
        "short_description": "Water-resistant 20L commuter backpack with suspended 16-inch laptop sleeve.",
        "description": (
            "Tailored from weather-shedding waxed cotton canvas and full-grain vegetable-tanned "
            "accents, Transit keeps work tech and weekend essentials organized. A contoured back "
            "panel and hidden passport pocket make airport days effortless."
        ),
        "specs": {
            "Volume": "20 liters",
            "Laptop Fit": "Up to 16\" suspended sleeve",
            "Fabric": "14 oz waxed organic canvas",
            "Weight": "980 g",
        },
        "price_cents": 16500,
        "compare_at_cents": 19500,
        "stock": 19,
        "image_filename": "backpack.svg",
        "is_featured": True,
    },
    {
        "category_slug": "carry-apparel",
        "name": "Meridian Field Watch",
        "slug": "meridian-field-watch",
        "short_description": "Ultra-slim 38mm stainless quartz timepiece with sapphire crystal and leather strap.",
        "description": (
            "Guided by mid-century instrument clarity, Meridian pairs crisp baton indices with "
            "an anti-reflective sapphire lens and brushed 316L steel case. Water-resistant to "
            "50 meters for everyday versatility."
        ),
        "specs": {
            "Case Diameter": "38 mm (7.8 mm slim)",
            "Crystal": "Domed sapphire, AR coated",
            "Movement": "Swiss Ronda quartz",
            "Water Resistance": "5 ATM / 50 meters",
        },
        "price_cents": 22500,
        "compare_at_cents": None,
        "stock": 12,
        "image_filename": "watch.svg",
        "is_featured": True,
    },
    {
        "category_slug": "carry-apparel",
        "name": "Heavyweight Canvas Tote",
        "slug": "heavyweight-canvas-tote",
        "short_description": "Structured organic cotton carryall with internal bottle loop and zip pocket.",
        "description": (
            "Cut from dense 18 oz unbleached duck canvas that holds its crisp silhouette upright "
            "while loading groceries, books, or a gym kit. Reinforced cross-stitched straps "
            "soften gracefully with years of daily wear."
        ),
        "specs": {
            "Material": "18 oz organic duck canvas",
            "Dimensions": "42 × 36 × 14 cm",
            "Pockets": "Inner zip + dual slip sleeves",
            "Strap Drop": "28 cm shoulder length",
        },
        "price_cents": 5400,
        "compare_at_cents": None,
        "stock": 38,
        "image_filename": "tote.svg",
        "is_featured": False,
    },
    {
        "category_slug": "carry-apparel",
        "name": "Shelter Technical Overshirt",
        "slug": "shelter-technical-overshirt",
        "short_description": "Breathable water-repellent stretch overshirt built for transitional weather.",
        "description": (
            "Equal parts tailored shirt and light jacket, the Shelter Overshirt layers cleanly "
            "over tees or knitwear. Hidden magnetic placket snaps, matte ripstop fabric, and "
            "zipped chest storage handle unpredictable city commutes."
        ),
        "specs": {
            "Shell": "DWR stretch nylon-cotton blend",
            "Fit": "Relaxed modern silhouette",
            "Closure": "Concealed matte snap placket",
            "Care": "Cold gentle machine wash",
        },
        "price_cents": 14800,
        "compare_at_cents": 17500,
        "stock": 6,
        "image_filename": "jacket.svg",
        "is_featured": False,
    },
]

COUPONS = [
    ("WELCOME10", 10, 0),
    ("SAVE20", 20, 20000),
]

REVIEWS = [
    ("solace-anc-headphones", "claire@example.com", 5, "Warmest wireless sound I have owned",
     "Battery life easily lasts my entire work week, and the clamping force stays comfortable during 4-hour flights."),
    ("tactile-75-keyboard", "claire@example.com", 5, "Solid acoustic feel",
     "Zero hollow ping straight out of the box. The aluminum body makes it feel far more expensive than it is."),
    ("halo-ambient-desk-lamp", "claire@example.com", 4, "Lovely evening glow",
     "The brass dimmer dial feels super smooth. I wish the USB-C cord were slightly longer, otherwise flawless."),
]


def seed_database(conn: psycopg.Connection) -> None:
    """Populate PostgreSQL tables with sample data only where records are missing."""
    with conn.cursor() as cur:
        # Demo users
        demo_users = [
            ("Admin User", "admin@aura.local", "Admin123!", "admin"),
            ("Claire Bennett", "claire@example.com", "Shop123!", "customer"),
        ]
        for full_name, email, raw_pw, role in demo_users:
            cur.execute(
                """
                INSERT INTO users (full_name, email, password_hash, role)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (LOWER(email)) DO NOTHING
                """,
                (full_name, email, hash_password(raw_pw), role),
            )

        # Categories
        for name, slug, desc in CATEGORIES:
            cur.execute(
                """
                INSERT INTO categories (name, slug, description)
                VALUES (%s, %s, %s)
                ON CONFLICT (slug) DO NOTHING
                """,
                (name, slug, desc),
            )

        cur.execute("SELECT id, slug FROM categories")
        category_map = {row["slug"]: row["id"] for row in cur.fetchall()}

        # Products
        for p in PRODUCTS:
            cur.execute(
                """
                INSERT INTO products (
                    category_id, name, slug, short_description, description,
                    specs_json, price_cents, compare_at_cents, stock,
                    image_filename, is_featured, is_active
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, TRUE)
                ON CONFLICT (slug) DO NOTHING
                """,
                (
                    category_map[p["category_slug"]],
                    p["name"],
                    p["slug"],
                    p["short_description"],
                    p["description"],
                    Jsonb(p["specs"]),
                    p["price_cents"],
                    p["compare_at_cents"],
                    p["stock"],
                    p["image_filename"],
                    p["is_featured"],
                ),
            )

        # Coupons
        for code, percent, min_sub in COUPONS:
            cur.execute(
                """
                INSERT INTO coupons (code, discount_percent, min_subtotal_cents, is_active)
                VALUES (%s, %s, %s, TRUE)
                ON CONFLICT (UPPER(code)) DO NOTHING
                """,
                (code, percent, min_sub),
            )

        # Reviews
        for slug, email, rating, title, body in REVIEWS:
            cur.execute("SELECT id FROM products WHERE slug = %s", (slug,))
            prod = cur.fetchone()
            cur.execute("SELECT id FROM users WHERE LOWER(email) = LOWER(%s)", (email,))
            usr = cur.fetchone()
            if prod and usr:
                cur.execute(
                    """
                    INSERT INTO product_reviews (product_id, user_id, rating, title, body)
                    VALUES (%s, %s, %s, %s, %s)
                    ON CONFLICT (product_id, user_id) DO NOTHING
                    """,
                    (prod["id"], usr["id"], rating, title, body),
                )

        # One sample order for demo customer
        cur.execute("SELECT COUNT(*) AS cnt FROM orders")
        existing_orders = cur.fetchone()["cnt"]
        cur.execute("SELECT id, full_name, email FROM users WHERE LOWER(email) = LOWER(%s)", ("claire@example.com",))
        claire = cur.fetchone()
        cur.execute(
            "SELECT id, name, image_filename, price_cents FROM products WHERE slug = %s",
            ("solace-anc-headphones",),
        )
        headphones = cur.fetchone()
        cur.execute(
            "SELECT id, name, image_filename, price_cents FROM products WHERE slug = %s",
            ("kiln-stoneware-mug",),
        )
        mug = cur.fetchone()

        if existing_orders == 0 and claire and headphones and mug:
            subtotal = headphones["price_cents"] + mug["price_cents"] * 2
            discount = round(subtotal * 0.10)
            shipping = 0
            total = subtotal - discount + shipping
            cur.execute(
                """
                INSERT INTO orders (
                    order_number, user_id, status, subtotal_cents, discount_cents,
                    shipping_cents, total_cents, coupon_code,
                    shipping_name, shipping_email, shipping_phone,
                    shipping_address, shipping_city, shipping_state,
                    shipping_postal, shipping_country, payment_method
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (
                    "AUR-2026-100001",
                    claire["id"],
                    "delivered",
                    subtotal,
                    discount,
                    shipping,
                    total,
                    "WELCOME10",
                    claire["full_name"],
                    claire["email"],
                    "555-0192",
                    "420 Market Street, Suite 4B",
                    "San Francisco",
                    "CA",
                    "94105",
                    "United States",
                    "demo_card",
                ),
            )
            order_id = cur.fetchone()["id"]
            cur.execute(
                """
                INSERT INTO order_items (
                    order_id, product_id, product_name, product_image,
                    unit_price_cents, quantity, line_total_cents
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    order_id, headphones["id"], headphones["name"], headphones["image_filename"],
                    headphones["price_cents"], 1, headphones["price_cents"],
                ),
            )
            cur.execute(
                """
                INSERT INTO order_items (
                    order_id, product_id, product_name, product_image,
                    unit_price_cents, quantity, line_total_cents
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    order_id, mug["id"], mug["name"], mug["image_filename"],
                    mug["price_cents"], 2, mug["price_cents"] * 2,
                ),
            )

    conn.commit()


if __name__ == "__main__":
    with connect_direct(settings.DATABASE_URL) as connection:
        init_db(connection)
        seed_database(connection)
        with connection.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS cnt FROM categories")
            cat_count = cur.fetchone()["cnt"]
            cur.execute("SELECT COUNT(*) AS cnt FROM products")
            prod_count = cur.fetchone()["cnt"]
        print(f"PostgreSQL seeded successfully: {cat_count} categories, {prod_count} products.")
        print("Demo admin   : admin@aura.local / Admin123!")
        print("Demo customer: claire@example.com / Shop123!")
