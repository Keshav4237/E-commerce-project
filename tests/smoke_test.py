"""End-to-end smoke tests for FastAPI + PostgreSQL using TestClient.

Requires a running PostgreSQL database matching DATABASE_URL (see docker-compose.yml).
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient

from main import app


def extract_csrf(html: str) -> str:
    match = re.search(r'name="csrf-token"\s+content="([^"]+)"', html)
    assert match, "CSRF meta tag not found in response HTML"
    return match.group(1)


def run_smoke_tests() -> None:
    with TestClient(app) as client:
        # 1. JSON API health & catalog checks
        health = client.get("/api/health")
        assert health.status_code == 200
        assert health.json()["database"] == "postgresql"

        api_cats = client.get("/api/categories")
        assert api_cats.status_code == 200
        assert len(api_cats.json()["categories"]) >= 4

        api_prods = client.get("/api/products?sort=price_asc&in_stock=true")
        assert api_prods.status_code == 200
        assert len(api_prods.json()["products"]) >= 1

        # 2. Homepage & catalog load
        home = client.get("/")
        assert home.status_code == 200
        assert "Aura Atelier" in home.text
        csrf = extract_csrf(home.text)

        shop = client.get("/shop?sort=price_asc&in_stock=1")
        assert shop.status_code == 200
        assert "Solace ANC Headphones" in shop.text

        # 3. Product detail loads (JSONB specs)
        detail = client.get("/product/solace-anc-headphones")
        assert detail.status_code == 200
        assert "40 mm custom dynamic" in detail.text

        # 4. Guest adds to cart via AJAX JSON endpoint
        res = client.post(
            "/cart/add",
            data={"product_id": "1", "quantity": "2", "csrf_token": csrf},
            headers={"X-Requested-With": "fetch", "Accept": "application/json"},
        )
        assert res.status_code == 200
        payload = res.json()
        assert payload["ok"] is True and payload["cart_count"] >= 2

        # 5. Customer login merges guest cart
        login_res = client.post(
            "/login",
            data={"email": "claire@example.com", "password": "Shop123!", "csrf_token": csrf},
            follow_redirects=True,
        )
        assert login_res.status_code == 200
        csrf = extract_csrf(login_res.text)

        # 6. Apply promo code
        coupon_res = client.post(
            "/cart/coupon",
            data={"coupon_code": "WELCOME10", "csrf_token": csrf},
            follow_redirects=True,
        )
        assert coupon_res.status_code == 200
        assert "WELCOME10" in coupon_res.text

        # 7. Checkout creates order atomically using FOR UPDATE lock
        checkout_res = client.post(
            "/checkout",
            data={
                "csrf_token": csrf,
                "shipping_name": "Claire Bennett",
                "shipping_email": "claire@example.com",
                "shipping_phone": "555-0192",
                "shipping_address": "100 Main St",
                "shipping_city": "Seattle",
                "shipping_state": "WA",
                "shipping_postal": "98101",
                "shipping_country": "United States",
                "payment_method": "demo_card",
            },
            follow_redirects=True,
        )
        assert checkout_res.status_code == 200
        assert "Order Confirmed" in checkout_res.text

        # 8. Customer cannot access admin dashboard (403)
        assert client.get("/admin").status_code == 403

        # 9. Admin sign-in & console views work
        client.post("/logout", data={"csrf_token": csrf})
        fresh_login = client.get("/login")
        csrf = extract_csrf(fresh_login.text)

        admin_login = client.post(
            "/login",
            data={"email": "admin@aura.local", "password": "Admin123!", "csrf_token": csrf},
            follow_redirects=True,
        )
        assert admin_login.status_code == 200
        assert "Store Overview" in admin_login.text

        for route in ("/admin/products", "/admin/orders", "/admin/users"):
            r = client.get(route)
            assert r.status_code == 200, f"Expected 200 for {route}, got {r.status_code}"

        # 10. OpenAPI Swagger UI loads
        assert client.get("/docs").status_code == 200

        print("All FastAPI + PostgreSQL smoke tests passed!")


if __name__ == "__main__":
    run_smoke_tests()
