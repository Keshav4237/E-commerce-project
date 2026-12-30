# Aura Atelier — FastAPI & PostgreSQL E-Commerce Website

A full-stack e-commerce web application built with **Python (FastAPI)**, **PostgreSQL (`psycopg` v3 connection pool)**, **Jinja2**, and clean responsive **HTML / CSS / JavaScript**, complete with interactive **REST API documentation** at `/docs`.

## Features

- **Storefront & Catalog**: Editorial homepage, category browsing, case-insensitive PostgreSQL `ILIKE` search, price range filtering, in-stock toggle, allowlisted sorting, and pagination.
- **Product Details & Reviews**: Specifications stored natively as PostgreSQL `JSONB`, live stock badges, sale pricing, related items, and authenticated customer reviews (`ON CONFLICT ... DO UPDATE`).
- **PostgreSQL-Backed Shopping Cart**: Supports both guest shoppers (session-scoped SQL rows) and signed-in customers with automatic cart merge on login/registration.
- **Promo Codes & Free Shipping**: Database-backed coupons (`WELCOME10`, `SAVE20`) with a live free-shipping progress bar ($150 threshold).
- **Concurrency-Safe Atomic Checkout**: Uses PostgreSQL row-level locking (`SELECT ... FOR UPDATE OF p`) inside a transaction to re-verify stock and decrement inventory without overselling.
- **Accounts & Security**: Memory-hard `hashlib.scrypt` password hashing (constant-time verification), Starlette signed `SessionMiddleware`, CSRF tokens on every `POST`, parameterized `%s` SQL queries, and open-redirect checks.
- **Admin Console (`/admin`)**: Revenue & KPI overview, low-stock alerts, category inventory breakdown, full product CRUD with live SVG preview, order status updates, and customer lifetime spend (`GROUP BY`).
- **JSON REST API (`/docs`)**: Auto-documented OpenAPI / Swagger UI endpoints:
  - `GET /api/health`
  - `GET /api/categories`
  - `GET /api/products`
  - `GET /api/products/{slug}`
- **Offline-Ready Artwork**: 12 custom studio SVG product illustrations plus favicon under `static/images/`.

## Tech Stack

- **Backend**: Python 3.10+ / FastAPI / Uvicorn
- **Database**: PostgreSQL 16 (via `psycopg` v3 + `psycopg_pool`)
- **Schema**: `schema.sql` using `SERIAL`, `TIMESTAMPTZ`, `JSONB`, `BOOLEAN`, `CHECK`, and partial unique indexes
- **Frontend**: Server-rendered Jinja2 templates, modern CSS Grid design system, progressive AJAX cart JS

## Quick Start

### 1. Start PostgreSQL

**Option A — Docker Compose (recommended):**
```powershell
cd C:\Users\Soham\.gemini\antigravity\scratch\pyshop-ecommerce
docker compose up -d
```
*(This starts PostgreSQL 16 on port `5432` and automatically loads `schema.sql`.)*

**Option B — Local PostgreSQL installation:**
Create a database and user matching `.env.example`, then copy `.env.example` to `.env`:
```sql
CREATE USER aura WITH PASSWORD 'aura_secret';
CREATE DATABASE aura_ecommerce OWNER aura;
```
```powershell
Copy-Item .env.example .env
```

### 2. Install Python Dependencies & Run FastAPI

*(Install Python 3.10+ first if needed: `winget install Python.Python.3.12`)*

```powershell
cd C:\Users\Soham\.gemini\antigravity\scratch\pyshop-ecommerce
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn main:app --reload
```

On startup, the FastAPI lifespan hook automatically ensures all PostgreSQL tables exist and seeds sample data if the database is empty.

- **Storefront**: http://127.0.0.1:8000
- **Interactive API Docs (Swagger UI)**: http://127.0.0.1:8000/docs

*(Optional)* Run the idempotent seed script manually:
```powershell
python seed.py
```

*(Optional)* Run the end-to-end smoke tests (requires running PostgreSQL):
```powershell
python tests/smoke_test.py
```

## Demo Credentials & Promo Codes

| Role | Email | Password |
| :--- | :--- | :--- |
| **Admin** | `admin@aura.local` | `Admin123!` |
| **Customer** | `claire@example.com` | `Shop123!` |

| Coupon Code | Discount | Minimum Subtotal |
| :--- | :--- | :--- |
| `WELCOME10` | 10% off | None |
| `SAVE20` | 20% off | $200.00 |

> **Note:** Checkout is a demo simulation—no real card or payment gateway is charged.

## Project Structure

```
pyshop-ecommerce/
├── main.py                 # FastAPI application, HTML routes & JSON REST API
├── config.py               # Settings loaded from .env / environment variables
├── db.py                   # psycopg v3 ConnectionPool & schema initializer
├── security.py             # scrypt hashing, CSRF, flash & redirect helpers
├── schema.sql              # Relational PostgreSQL schema (JSONB, TIMESTAMPTZ, indexes)
├── seed.py                 # Idempotent PostgreSQL seed script
├── docker-compose.yml      # Local PostgreSQL 16 container setup
├── .env.example            # Example DATABASE_URL and SECRET_KEY
├── requirements.txt        # FastAPI, Uvicorn, psycopg[binary,pool], Jinja2, etc.
├── tests/
│   └── smoke_test.py       # End-to-end TestClient verification
├── static/
│   ├── css/styles.css      # Responsive editorial stylesheet
│   ├── js/main.js          # Progressive AJAX cart, steppers & UX helpers
│   └── images/*.svg        # 12 studio product illustrations + favicon
└── templates/              # Jinja2 templates (storefront, account & admin/)
```
