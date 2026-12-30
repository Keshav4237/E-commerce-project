"""Aura Atelier — FastAPI + PostgreSQL (psycopg v3) e-commerce web application."""

from __future__ import annotations

import json
import math
import re
import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any
from urllib.parse import urlencode

from config import BASE_DIR, settings

import psycopg
from fastapi import Depends, FastAPI, Form, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from jinja2 import pass_context
from psycopg.types.json import Jsonb
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.sessions import SessionMiddleware

from db import close_pool, get_db, init_db, open_pool
from security import (
    add_flash,
    get_or_create_csrf_token,
    hash_password,
    is_safe_redirect_url,
    pop_flashes,
    verify_csrf,
    verify_password,
)
from seed import seed_database

ORDER_STATUSES = ("pending", "paid", "shipped", "delivered", "cancelled")

SORT_OPTIONS = {
    "featured": "p.is_featured DESC, p.created_at DESC, p.id DESC",
    "newest": "p.created_at DESC, p.id DESC",
    "price_asc": "p.price_cents ASC, p.name ASC",
    "price_desc": "p.price_cents DESC, p.name ASC",
    "name_asc": "p.name ASC",
}

AVAILABLE_IMAGES = [
    ("headphones.svg", "Headphones"),
    ("speaker.svg", "Speaker"),
    ("keyboard.svg", "Keyboard"),
    ("stand.svg", "Laptop Stand"),
    ("notebook.svg", "Notebook"),
    ("lamp.svg", "Desk Lamp"),
    ("mug.svg", "Ceramic Mug"),
    ("diffuser.svg", "Aroma Diffuser"),
    ("backpack.svg", "Daypack"),
    ("watch.svg", "Field Watch"),
    ("tote.svg", "Canvas Tote"),
    ("jacket.svg", "Overshirt"),
]

ALLOWED_IMAGE_SET = {filename for filename, _ in AVAILABLE_IMAGES}
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
SLUG_RE = re.compile(r"[^a-z0-9]+")

# Path parameter names per named FastAPI route (all other kwargs become query params).
ROUTE_PATH_PARAMS: dict[str, tuple[str, ...]] = {
    "static": ("path",),
    "product_detail": ("slug",),
    "add_review": ("slug",),
    "cart_update": ("item_id",),
    "cart_remove": ("item_id",),
    "order_success": ("order_number",),
    "order_detail": ("order_number",),
    "admin_product_edit": ("product_id",),
    "admin_product_delete": ("product_id",),
    "admin_order_status": ("order_id",),
}


def slugify(value: str) -> str:
    cleaned = SLUG_RE.sub("-", value.lower().strip()).strip("-")
    return cleaned or f"item-{secrets.token_hex(3)}"


def parse_price_to_cents(raw: str | None) -> int | None:
    if raw is None:
        return None
    text = raw.strip().replace("$", "").replace(",", "")
    if not text:
        return None
    try:
        value = float(text)
    except ValueError:
        return None
    if math.isnan(value) or math.isinf(value) or value < 0:
        return None
    return int(round(value * 100))


def parse_specs_text(raw: str) -> dict[str, str]:
    specs: dict[str, str] = {}
    for line in raw.splitlines():
        line = line.strip()
        if not line or ":" not in line:
            continue
        key, val = line.split(":", 1)
        key = key.strip()
        val = val.strip()
        if key and val:
            specs[key] = val
    return specs


def format_specs_text(specs_value: Any) -> str:
    data = specs_value
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except (TypeError, ValueError):
            return ""
    if not isinstance(data, dict):
        return ""
    return "\n".join(f"{k}: {v}" for k, v in data.items())


def build_url(request: Request, name: str, **params: Any) -> str:
    """Build a URL using Starlette's router, splitting path params vs query params."""
    if name == "static" and "filename" in params and "path" not in params:
        params["path"] = params.pop("filename")

    path_keys = ROUTE_PATH_PARAMS.get(name, ())
    path_params = {k: params[k] for k in path_keys if k in params}
    query_params = {
        k: v for k, v in params.items() if k not in path_keys and v is not None
    }
    url = str(request.url_for(name, **path_params))
    if query_params:
        url = f"{url}?{urlencode(query_params)}"
    return url


def current_path_with_query(request: Request) -> str:
    return request.url.path + (f"?{request.url.query}" if request.url.query else "")


def current_route_name(request: Request) -> str:
    route = request.scope.get("route")
    return getattr(route, "name", "") or ""


# ---------- Lifespan & App Setup ----------

@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    pool = open_pool(settings.DATABASE_URL)
    with pool.connection() as conn:
        init_db(conn)
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS cnt FROM categories")
            if cur.fetchone()["cnt"] == 0:
                seed_database(conn)
    try:
        yield
    finally:
        close_pool()


app = FastAPI(
    title=f"{settings.APP_NAME} API",
    description="FastAPI + PostgreSQL e-commerce storefront and JSON catalog API.",
    version="2.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    SessionMiddleware,
    secret_key=settings.SECRET_KEY,
    session_cookie=settings.SESSION_COOKIE_NAME,
    max_age=settings.SESSION_MAX_AGE,
    same_site="lax",
    https_only=settings.HTTPS_ONLY,
)

app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")

templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


# ---------- Template Filters & Globals ----------

def money_filter(cents: int | None) -> str:
    if cents is None:
        return "$0.00"
    sign = "-" if cents < 0 else ""
    return f"{sign}{settings.CURRENCY_SYMBOL}{abs(cents) / 100:,.2f}"


def parse_json_filter(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except (TypeError, ValueError):
        return {}


def short_date_filter(raw: Any) -> str:
    if not raw:
        return ""
    if isinstance(raw, datetime):
        return raw.strftime("%b %d, %Y")
    try:
        dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        return dt.strftime("%b %d, %Y")
    except ValueError:
        return str(raw)[:10]


def status_label_filter(status: str | None) -> str:
    return (status or "pending").replace("_", " ").title()


@pass_context
def jinja_url_for(ctx: dict[str, Any], name: str, **params: Any) -> str:
    return build_url(ctx["request"], name, **params)


templates.env.filters["money"] = money_filter
templates.env.filters["parse_json"] = parse_json_filter
templates.env.filters["short_date"] = short_date_filter
templates.env.filters["status_label"] = status_label_filter
templates.env.globals["url_for"] = jinja_url_for


# ---------- Data & Auth Helpers ----------

def get_current_user(request: Request, db: psycopg.Connection) -> dict[str, Any] | None:
    user_id = request.session.get("user_id")
    if user_id is None:
        return None
    with db.cursor() as cur:
        cur.execute(
            "SELECT id, full_name, email, role, created_at FROM users WHERE id = %s",
            (user_id,),
        )
        row = cur.fetchone()
    if row is None:
        request.session.pop("user_id", None)
        return None
    return row


def get_cart_owner_clause(
    request: Request, user: dict[str, Any] | None
) -> tuple[str, tuple[Any, ...]]:
    if user is not None:
        return "c.user_id = %s", (user["id"],)
    sid = request.session.get("cart_sid")
    if not sid:
        return "1 = 0", ()
    return "c.user_id IS NULL AND c.session_id = %s", (sid,)


def get_or_create_cart_sid(request: Request) -> str:
    sid = request.session.get("cart_sid")
    if not sid:
        sid = secrets.token_urlsafe(24)
        request.session["cart_sid"] = sid
    return sid


def get_cart_item_count(
    request: Request, db: psycopg.Connection, user: dict[str, Any] | None
) -> int:
    where_sql, params = get_cart_owner_clause(request, user)
    if where_sql == "1 = 0":
        return 0
    with db.cursor() as cur:
        cur.execute(
            f"SELECT COALESCE(SUM(c.quantity), 0) AS total FROM cart_items c WHERE {where_sql}",
            params,
        )
        row = cur.fetchone()
    return int(row["total"]) if row else 0


def fetch_cart_items(
    request: Request, db: psycopg.Connection, user: dict[str, Any] | None
) -> list[dict[str, Any]]:
    where_sql, params = get_cart_owner_clause(request, user)
    if where_sql == "1 = 0":
        return []
    with db.cursor() as cur:
        cur.execute(
            f"""
            SELECT
                c.id AS cart_item_id,
                c.quantity,
                p.id AS product_id,
                p.name,
                p.slug,
                p.price_cents,
                p.stock,
                p.image_filename,
                p.is_active,
                cat.name AS category_name
            FROM cart_items c
            JOIN products p ON p.id = c.product_id
            JOIN categories cat ON cat.id = p.category_id
            WHERE {where_sql}
            ORDER BY c.id DESC
            """,
            params,
        )
        rows = cur.fetchall()
    items: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        item["line_total_cents"] = item["price_cents"] * item["quantity"]
        items.append(item)
    return items


def compute_cart_totals(
    request: Request, db: psycopg.Connection, items: list[dict[str, Any]]
) -> dict[str, Any]:
    subtotal = sum(item["line_total_cents"] for item in items)
    coupon_code = request.session.get("coupon_code")
    applied_coupon = None
    discount = 0

    if coupon_code and subtotal > 0:
        with db.cursor() as cur:
            cur.execute(
                """
                SELECT code, discount_percent, min_subtotal_cents
                FROM coupons
                WHERE UPPER(code) = UPPER(%s) AND is_active = TRUE
                """,
                (coupon_code,),
            )
            row = cur.fetchone()
        if row and subtotal >= row["min_subtotal_cents"]:
            applied_coupon = dict(row)
            discount = int(round(subtotal * (row["discount_percent"] / 100.0)))
        else:
            request.session.pop("coupon_code", None)

    discounted_subtotal = max(0, subtotal - discount)
    if subtotal == 0:
        shipping = 0
    elif discounted_subtotal >= settings.FREE_SHIPPING_THRESHOLD_CENTS:
        shipping = 0
    else:
        shipping = settings.FLAT_SHIPPING_CENTS

    total = discounted_subtotal + shipping
    remaining = max(0, settings.FREE_SHIPPING_THRESHOLD_CENTS - discounted_subtotal)

    return {
        "items": items,
        "item_count": sum(item["quantity"] for item in items),
        "subtotal_cents": subtotal,
        "discount_cents": discount,
        "shipping_cents": shipping,
        "total_cents": total,
        "coupon": applied_coupon,
        "free_shipping_threshold_cents": settings.FREE_SHIPPING_THRESHOLD_CENTS,
        "remaining_for_free_shipping_cents": remaining,
    }


def merge_guest_cart_into_user(
    request: Request, db: psycopg.Connection, user_id: int
) -> None:
    guest_sid = request.session.get("cart_sid")
    if not guest_sid:
        return
    with db.cursor() as cur:
        cur.execute(
            """
            SELECT c.id, c.product_id, c.quantity, p.stock
            FROM cart_items c
            JOIN products p ON p.id = c.product_id
            WHERE c.user_id IS NULL AND c.session_id = %s
            """,
            (guest_sid,),
        )
        guest_items = cur.fetchall()
        for item in guest_items:
            cur.execute(
                "SELECT id, quantity FROM cart_items WHERE user_id = %s AND product_id = %s",
                (user_id, item["product_id"]),
            )
            existing = cur.fetchone()
            max_stock = max(1, int(item["stock"]))
            if existing:
                merged_qty = min(max_stock, int(existing["quantity"]) + int(item["quantity"]))
                cur.execute(
                    "UPDATE cart_items SET quantity = %s, updated_at = NOW() WHERE id = %s",
                    (merged_qty, existing["id"]),
                )
                cur.execute("DELETE FROM cart_items WHERE id = %s", (item["id"],))
            else:
                safe_qty = min(max_stock, int(item["quantity"]))
                cur.execute(
                    """
                    UPDATE cart_items
                    SET user_id = %s, session_id = NULL, quantity = %s, updated_at = NOW()
                    WHERE id = %s
                    """,
                    (user_id, safe_qty, item["id"]),
                )
    db.commit()


def upsert_cart_item(
    request: Request,
    db: psycopg.Connection,
    user: dict[str, Any] | None,
    product_id: int,
    add_qty: int,
    stock: int,
) -> int:
    with db.cursor() as cur:
        if user is not None:
            cur.execute(
                "SELECT id, quantity FROM cart_items WHERE user_id = %s AND product_id = %s",
                (user["id"], product_id),
            )
            existing = cur.fetchone()
            if existing:
                new_qty = min(stock, int(existing["quantity"]) + add_qty)
                cur.execute(
                    "UPDATE cart_items SET quantity = %s, updated_at = NOW() WHERE id = %s",
                    (new_qty, existing["id"]),
                )
            else:
                new_qty = min(stock, add_qty)
                cur.execute(
                    "INSERT INTO cart_items (user_id, session_id, product_id, quantity) VALUES (%s, NULL, %s, %s)",
                    (user["id"], product_id, new_qty),
                )
        else:
            sid = get_or_create_cart_sid(request)
            cur.execute(
                """
                SELECT id, quantity FROM cart_items
                WHERE user_id IS NULL AND session_id = %s AND product_id = %s
                """,
                (sid, product_id),
            )
            existing = cur.fetchone()
            if existing:
                new_qty = min(stock, int(existing["quantity"]) + add_qty)
                cur.execute(
                    "UPDATE cart_items SET quantity = %s, updated_at = NOW() WHERE id = %s",
                    (new_qty, existing["id"]),
                )
            else:
                new_qty = min(stock, add_qty)
                cur.execute(
                    "INSERT INTO cart_items (user_id, session_id, product_id, quantity) VALUES (NULL, %s, %s, %s)",
                    (sid, product_id, new_qty),
                )
    db.commit()
    return new_qty


def render(
    request: Request,
    db: psycopg.Connection,
    template_name: str,
    context: dict[str, Any] | None = None,
    status_code: int = 200,
    user: dict[str, Any] | None = None,
) -> HTMLResponse:
    """Render a Jinja2 template populated with shared storefront context."""
    active_user = user if user is not None else get_current_user(request, db)
    with db.cursor() as cur:
        cur.execute("SELECT id, name, slug FROM categories ORDER BY id ASC")
        nav_categories = cur.fetchall()

    csrf_token_value = get_or_create_csrf_token(request)
    shared = {
        "request": request,
        "app_name": settings.APP_NAME,
        "current_user": active_user,
        "cart_count": get_cart_item_count(request, db, active_user),
        "nav_categories": nav_categories,
        "csrf_token": lambda: csrf_token_value,
        "flashes": pop_flashes(request),
        "current_year": datetime.now().year,
        "endpoint": current_route_name(request),
        "current_full_path": current_path_with_query(request),
    }
    if context:
        shared.update(context)
    return templates.TemplateResponse(request, template_name, shared, status_code=status_code)


def render_error_safe(
    request: Request, code: int, title: str, message: str
) -> Response:
    """Render a clean error page without requiring a live DB connection."""
    if request.url.path.startswith("/api/"):
        return JSONResponse({"ok": False, "error": message}, status_code=code)
    csrf_token_value = ""
    try:
        csrf_token_value = get_or_create_csrf_token(request)
    except Exception:
        pass
    return templates.TemplateResponse(
        request,
        "error.html",
        {
            "request": request,
            "app_name": settings.APP_NAME,
            "current_user": None,
            "cart_count": 0,
            "nav_categories": [],
            "csrf_token": lambda: csrf_token_value,
            "flashes": [],
            "current_year": datetime.now().year,
            "endpoint": "",
            "current_full_path": request.url.path,
            "code": code,
            "title": title,
            "message": message,
        },
        status_code=code,
    )


def redirect_to(url: str) -> RedirectResponse:
    return RedirectResponse(url=url, status_code=303)


def require_user_or_redirect(
    request: Request, db: psycopg.Connection
) -> tuple[dict[str, Any] | None, RedirectResponse | None]:
    user = get_current_user(request, db)
    if user is None:
        add_flash(request, "Please sign in to continue.", "info")
        return None, redirect_to(build_url(request, "login", next=current_path_with_query(request)))
    return user, None


def require_admin(
    request: Request, db: psycopg.Connection
) -> tuple[dict[str, Any] | None, RedirectResponse | None]:
    user = get_current_user(request, db)
    if user is None:
        add_flash(request, "Please sign in with an admin account.", "info")
        return None, redirect_to(build_url(request, "login", next=current_path_with_query(request)))
    if user["role"] != "admin":
        raise HTTPException(status_code=403, detail="Administrator access is required for this page.")
    return user, None


# ---------- Exception Handlers ----------

@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException) -> Response:
    titles = {
        400: "Bad Request",
        403: "Access Denied",
        404: "Page Not Found",
        500: "Something Went Wrong",
    }
    message = exc.detail if isinstance(exc.detail, str) else "The requested resource could not be loaded."
    if exc.status_code == 404 and message == "Not Found":
        message = "The page or item you are looking for could not be found."
    return render_error_safe(
        request,
        exc.status_code,
        titles.get(exc.status_code, "Error"),
        message,
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, _exc: RequestValidationError) -> Response:
    return render_error_safe(request, 400, "Bad Request", "Invalid request parameters.")


# ---------- JSON REST API (documented automatically at /docs) ----------

@app.get("/api/health", tags=["API"])
def api_health(db: psycopg.Connection = Depends(get_db)):
    with db.cursor() as cur:
        cur.execute("SELECT 1 AS ok")
        cur.fetchone()
    return {"status": "ok", "database": "postgresql", "framework": "fastapi"}


@app.get("/api/categories", tags=["API"])
def api_categories(db: psycopg.Connection = Depends(get_db)):
    with db.cursor() as cur:
        cur.execute(
            """
            SELECT c.id, c.name, c.slug, c.description,
                   COUNT(p.id) AS product_count
            FROM categories c
            LEFT JOIN products p ON p.category_id = c.id AND p.is_active = TRUE
            GROUP BY c.id
            ORDER BY c.id ASC
            """
        )
        rows = cur.fetchall()
    return {"categories": rows}


@app.get("/api/products", tags=["API"])
def api_products(
    q: str = "",
    category: str = "",
    sort: str = "featured",
    in_stock: bool = False,
    limit: int = Query(default=24, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: psycopg.Connection = Depends(get_db),
):
    sort_sql = SORT_OPTIONS.get(sort, SORT_OPTIONS["featured"])
    clauses = ["p.is_active = TRUE"]
    params: list[Any] = []
    if q.strip():
        like = f"%{q.strip()}%"
        clauses.append("(p.name ILIKE %s OR p.short_description ILIKE %s OR c.name ILIKE %s)")
        params.extend([like, like, like])
    if category.strip():
        clauses.append("c.slug = %s")
        params.append(category.strip())
    if in_stock:
        clauses.append("p.stock > 0")
    where_sql = " AND ".join(clauses)

    with db.cursor() as cur:
        cur.execute(
            f"""
            SELECT p.id, p.name, p.slug, p.short_description, p.price_cents,
                   p.compare_at_cents, p.stock, p.image_filename, p.is_featured,
                   p.specs_json, c.name AS category_name, c.slug AS category_slug
            FROM products p
            JOIN categories c ON c.id = p.category_id
            WHERE {where_sql}
            ORDER BY {sort_sql}
            LIMIT %s OFFSET %s
            """,
            [*params, limit, offset],
        )
        products = cur.fetchall()
    return {"products": products, "count": len(products)}


@app.get("/api/products/{slug}", tags=["API"])
def api_product_detail(slug: str, db: psycopg.Connection = Depends(get_db)):
    with db.cursor() as cur:
        cur.execute(
            """
            SELECT p.*, c.name AS category_name, c.slug AS category_slug
            FROM products p
            JOIN categories c ON c.id = p.category_id
            WHERE p.slug = %s AND p.is_active = TRUE
            """,
            (slug,),
        )
        product = cur.fetchone()
        if product is None:
            raise HTTPException(status_code=404, detail="Product not found.")
        cur.execute(
            """
            SELECT r.id, r.rating, r.title, r.body, r.created_at, u.full_name AS author_name
            FROM product_reviews r
            JOIN users u ON u.id = r.user_id
            WHERE r.product_id = %s
            ORDER BY r.created_at DESC
            """,
            (product["id"],),
        )
        reviews = cur.fetchall()
    return {"product": product, "reviews": reviews}


# ---------- Storefront Routes ----------

@app.get("/", response_class=HTMLResponse, name="index")
def index(request: Request, db: psycopg.Connection = Depends(get_db)):
    with db.cursor() as cur:
        cur.execute(
            """
            SELECT p.*, c.name AS category_name, c.slug AS category_slug,
                   COALESCE(AVG(r.rating), 0) AS avg_rating,
                   COUNT(r.id) AS review_count
            FROM products p
            JOIN categories c ON c.id = p.category_id
            LEFT JOIN product_reviews r ON r.product_id = p.id
            WHERE p.is_active = TRUE AND p.is_featured = TRUE
            GROUP BY p.id, c.name, c.slug
            ORDER BY p.id ASC
            LIMIT 6
            """
        )
        featured_products = cur.fetchall()

        cur.execute(
            """
            SELECT c.id, c.name, c.slug, c.description,
                   COUNT(p.id) AS product_count
            FROM categories c
            LEFT JOIN products p ON p.category_id = c.id AND p.is_active = TRUE
            GROUP BY c.id
            ORDER BY c.id ASC
            """
        )
        categories = cur.fetchall()

    return render(
        request,
        db,
        "index.html",
        {"featured_products": featured_products, "categories": categories},
    )


@app.get("/shop", response_class=HTMLResponse, name="catalog")
def catalog(
    request: Request,
    q: str = "",
    category: str = "",
    sort: str = "featured",
    min_price: str = "",
    max_price: str = "",
    in_stock: str = "",
    page: int = 1,
    db: psycopg.Connection = Depends(get_db),
):
    query = q.strip()
    category_slug = category.strip()
    sort_key = sort.strip() if sort.strip() in SORT_OPTIONS else "featured"
    min_price_raw = min_price.strip()
    max_price_raw = max_price.strip()
    in_stock_only = in_stock == "1"
    page = max(1, page)

    clauses = ["p.is_active = TRUE"]
    params: list[Any] = []

    if query:
        like = f"%{query}%"
        clauses.append(
            "(p.name ILIKE %s OR p.short_description ILIKE %s OR p.description ILIKE %s OR c.name ILIKE %s)"
        )
        params.extend([like, like, like, like])

    active_category = None
    if category_slug:
        with db.cursor() as cur:
            cur.execute("SELECT * FROM categories WHERE slug = %s", (category_slug,))
            active_category = cur.fetchone()
        if active_category:
            clauses.append("c.slug = %s")
            params.append(category_slug)

    min_cents = parse_price_to_cents(min_price_raw) if min_price_raw else None
    max_cents = parse_price_to_cents(max_price_raw) if max_price_raw else None
    if min_cents is not None:
        clauses.append("p.price_cents >= %s")
        params.append(min_cents)
    if max_cents is not None:
        clauses.append("p.price_cents <= %s")
        params.append(max_cents)
    if in_stock_only:
        clauses.append("p.stock > 0")

    where_sql = " AND ".join(clauses)
    order_sql = SORT_OPTIONS[sort_key]

    with db.cursor() as cur:
        cur.execute(
            f"""
            SELECT COUNT(*) AS cnt
            FROM products p
            JOIN categories c ON c.id = p.category_id
            WHERE {where_sql}
            """,
            params,
        )
        total_count = int(cur.fetchone()["cnt"])

        per_page = settings.ITEMS_PER_PAGE
        total_pages = max(1, math.ceil(total_count / per_page))
        page = min(page, total_pages)
        offset = (page - 1) * per_page

        cur.execute(
            f"""
            SELECT p.*, c.name AS category_name, c.slug AS category_slug,
                   COALESCE(AVG(r.rating), 0) AS avg_rating,
                   COUNT(r.id) AS review_count
            FROM products p
            JOIN categories c ON c.id = p.category_id
            LEFT JOIN product_reviews r ON r.product_id = p.id
            WHERE {where_sql}
            GROUP BY p.id, c.name, c.slug
            ORDER BY {order_sql}
            LIMIT %s OFFSET %s
            """,
            [*params, per_page, offset],
        )
        products = cur.fetchall()

        cur.execute(
            """
            SELECT c.id, c.name, c.slug, COUNT(p.id) AS product_count
            FROM categories c
            LEFT JOIN products p ON p.category_id = c.id AND p.is_active = TRUE
            GROUP BY c.id
            ORDER BY c.id ASC
            """
        )
        categories = cur.fetchall()

    return render(
        request,
        db,
        "catalog.html",
        {
            "products": products,
            "categories": categories,
            "active_category": active_category,
            "query": query,
            "category_slug": category_slug,
            "sort_key": sort_key,
            "min_price": min_price_raw,
            "max_price": max_price_raw,
            "in_stock_only": in_stock_only,
            "total_count": total_count,
            "page": page,
            "total_pages": total_pages,
        },
    )


@app.get("/product/{slug}", response_class=HTMLResponse, name="product_detail")
def product_detail(request: Request, slug: str, db: psycopg.Connection = Depends(get_db)):
    user = get_current_user(request, db)
    with db.cursor() as cur:
        cur.execute(
            """
            SELECT p.*, c.name AS category_name, c.slug AS category_slug
            FROM products p
            JOIN categories c ON c.id = p.category_id
            WHERE p.slug = %s AND p.is_active = TRUE
            """,
            (slug,),
        )
        product = cur.fetchone()
        if product is None:
            raise HTTPException(status_code=404, detail="Product not found.")

        cur.execute(
            """
            SELECT r.*, u.full_name AS author_name
            FROM product_reviews r
            JOIN users u ON u.id = r.user_id
            WHERE r.product_id = %s
            ORDER BY r.created_at DESC
            """,
            (product["id"],),
        )
        reviews = cur.fetchall()

        cur.execute(
            """
            SELECT COALESCE(AVG(rating), 0) AS avg_rating, COUNT(*) AS count
            FROM product_reviews
            WHERE product_id = %s
            """,
            (product["id"],),
        )
        avg_row = cur.fetchone()

        user_review = None
        if user is not None:
            cur.execute(
                "SELECT * FROM product_reviews WHERE product_id = %s AND user_id = %s",
                (product["id"], user["id"]),
            )
            user_review = cur.fetchone()

        cur.execute(
            """
            SELECT p.*, c.name AS category_name
            FROM products p
            JOIN categories c ON c.id = p.category_id
            WHERE p.category_id = %s AND p.id != %s AND p.is_active = TRUE
            ORDER BY p.is_featured DESC, p.id ASC
            LIMIT 4
            """,
            (product["category_id"], product["id"]),
        )
        related = cur.fetchall()

    return render(
        request,
        db,
        "product_detail.html",
        {
            "product": product,
            "reviews": reviews,
            "avg_rating": float(avg_row["avg_rating"]),
            "review_count": int(avg_row["count"]),
            "user_review": user_review,
            "related": related,
        },
        user=user,
    )


@app.post("/product/{slug}/review", name="add_review")
def add_review(
    request: Request,
    slug: str,
    csrf_token: str = Form(default=""),
    rating: int = Form(default=5),
    title: str = Form(default=""),
    body: str = Form(default=""),
    db: psycopg.Connection = Depends(get_db),
):
    verify_csrf(request, csrf_token)
    user, redir = require_user_or_redirect(request, db)
    if redir:
        return redir

    with db.cursor() as cur:
        cur.execute(
            "SELECT id, slug FROM products WHERE slug = %s AND is_active = TRUE",
            (slug,),
        )
        product = cur.fetchone()
        if product is None:
            raise HTTPException(status_code=404, detail="Product not found.")

        title_clean = title.strip()
        body_clean = body.strip()
        if rating < 1 or rating > 5 or not title_clean or not body_clean:
            add_flash(request, "Please provide a star rating (1–5), headline, and review text.", "error")
            return redirect_to(build_url(request, "product_detail", slug=slug))

        cur.execute(
            """
            INSERT INTO product_reviews (product_id, user_id, rating, title, body)
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (product_id, user_id)
            DO UPDATE SET
                rating = EXCLUDED.rating,
                title = EXCLUDED.title,
                body = EXCLUDED.body,
                created_at = NOW()
            """,
            (product["id"], user["id"], rating, title_clean[:120], body_clean[:1500]),
        )
    db.commit()
    add_flash(request, "Thank you for sharing your review!", "success")
    return redirect_to(build_url(request, "product_detail", slug=slug) + "#reviews")


# ---------- Cart Routes ----------

@app.get("/cart", response_class=HTMLResponse, name="cart_view")
def cart_view(request: Request, db: psycopg.Connection = Depends(get_db)):
    user = get_current_user(request, db)
    cart = compute_cart_totals(request, db, fetch_cart_items(request, db, user))
    return render(request, db, "cart.html", {"cart": cart}, user=user)


@app.post("/cart/add", name="cart_add")
def cart_add(
    request: Request,
    csrf_token: str = Form(default=""),
    product_id: int = Form(default=0),
    quantity: int = Form(default=1),
    next: str = Form(default=""),
    db: psycopg.Connection = Depends(get_db),
):
    verify_csrf(request, csrf_token)
    user = get_current_user(request, db)
    wants_json = (
        request.headers.get("X-Requested-With") == "fetch"
        or "application/json" in request.headers.get("Accept", "")
    )
    qty = max(1, min(99, quantity))

    with db.cursor() as cur:
        cur.execute(
            "SELECT id, name, slug, stock, is_active FROM products WHERE id = %s",
            (product_id,),
        )
        product = cur.fetchone()

    if product is None or not product["is_active"]:
        if wants_json:
            return JSONResponse({"ok": False, "error": "Product not found."}, status_code=404)
        add_flash(request, "Product is no longer available.", "error")
        return redirect_to(build_url(request, "catalog"))

    if product["stock"] <= 0:
        if wants_json:
            return JSONResponse({"ok": False, "error": "This item is currently out of stock."}, status_code=400)
        add_flash(request, f"{product['name']} is currently out of stock.", "error")
        return redirect_to(build_url(request, "product_detail", slug=product["slug"]))

    upsert_cart_item(request, db, user, product["id"], qty, int(product["stock"]))
    new_count = get_cart_item_count(request, db, user)

    if wants_json:
        return JSONResponse({
            "ok": True,
            "message": f"Added {product['name']} to your bag.",
            "cart_count": new_count,
        })

    add_flash(request, f"Added {product['name']} to your bag.", "success")
    if is_safe_redirect_url(next):
        return redirect_to(next)
    return redirect_to(build_url(request, "cart_view"))


@app.post("/cart/update/{item_id}", name="cart_update")
def cart_update(
    request: Request,
    item_id: int,
    csrf_token: str = Form(default=""),
    quantity: int = Form(default=1),
    db: psycopg.Connection = Depends(get_db),
):
    verify_csrf(request, csrf_token)
    user = get_current_user(request, db)
    where_sql, params = get_cart_owner_clause(request, user)

    with db.cursor() as cur:
        cur.execute(
            f"""
            SELECT c.id, p.name, p.stock
            FROM cart_items c
            JOIN products p ON p.id = c.product_id
            WHERE c.id = %s AND {where_sql}
            """,
            (item_id, *params),
        )
        row = cur.fetchone()
        if row is None:
            add_flash(request, "Cart item not found.", "error")
            return redirect_to(build_url(request, "cart_view"))

        if quantity <= 0:
            cur.execute("DELETE FROM cart_items WHERE id = %s", (item_id,))
            add_flash(request, f"Removed {row['name']} from your bag.", "info")
        elif row["stock"] <= 0:
            cur.execute("DELETE FROM cart_items WHERE id = %s", (item_id,))
            add_flash(request, f"{row['name']} is out of stock and was removed.", "error")
        else:
            clamped = min(int(row["stock"]), quantity)
            cur.execute(
                "UPDATE cart_items SET quantity = %s, updated_at = NOW() WHERE id = %s",
                (clamped, item_id),
            )
            if clamped < quantity:
                add_flash(request, f"Only {row['stock']} units of {row['name']} are available.", "info")
            else:
                add_flash(request, "Bag updated.", "success")
    db.commit()
    return redirect_to(build_url(request, "cart_view"))


@app.post("/cart/remove/{item_id}", name="cart_remove")
def cart_remove(
    request: Request,
    item_id: int,
    csrf_token: str = Form(default=""),
    db: psycopg.Connection = Depends(get_db),
):
    verify_csrf(request, csrf_token)
    user = get_current_user(request, db)
    where_sql, params = get_cart_owner_clause(request, user)
    with db.cursor() as cur:
        cur.execute(
            f"DELETE FROM cart_items c WHERE c.id = %s AND {where_sql}",
            (item_id, *params),
        )
        deleted = cur.rowcount
    db.commit()
    if deleted:
        add_flash(request, "Item removed from your bag.", "info")
    return redirect_to(build_url(request, "cart_view"))


@app.post("/cart/coupon", name="apply_coupon")
def apply_coupon(
    request: Request,
    csrf_token: str = Form(default=""),
    coupon_code: str = Form(default=""),
    db: psycopg.Connection = Depends(get_db),
):
    verify_csrf(request, csrf_token)
    user = get_current_user(request, db)
    code = coupon_code.strip().upper()
    if not code:
        add_flash(request, "Enter a promo code to apply.", "error")
        return redirect_to(build_url(request, "cart_view"))

    cart = compute_cart_totals(request, db, fetch_cart_items(request, db, user))
    with db.cursor() as cur:
        cur.execute(
            "SELECT * FROM coupons WHERE UPPER(code) = UPPER(%s) AND is_active = TRUE",
            (code,),
        )
        row = cur.fetchone()
    if row is None:
        add_flash(request, f"Promo code '{code}' is not valid.", "error")
    elif cart["subtotal_cents"] < row["min_subtotal_cents"]:
        add_flash(
            request,
            f"Code {row['code']} requires a minimum subtotal of ${row['min_subtotal_cents'] / 100:,.2f}.",
            "error",
        )
    else:
        request.session["coupon_code"] = row["code"]
        add_flash(request, f"Applied {row['code']} for {row['discount_percent']}% off!", "success")
    return redirect_to(build_url(request, "cart_view"))


@app.post("/cart/coupon/remove", name="remove_coupon")
def remove_coupon(
    request: Request,
    csrf_token: str = Form(default=""),
):
    verify_csrf(request, csrf_token)
    request.session.pop("coupon_code", None)
    add_flash(request, "Promo code removed.", "info")
    return redirect_to(build_url(request, "cart_view"))


# ---------- Checkout & Orders ----------

@app.get("/checkout", response_class=HTMLResponse, name="checkout")
def checkout_get(request: Request, db: psycopg.Connection = Depends(get_db)):
    user, redir = require_user_or_redirect(request, db)
    if redir:
        return redir

    items = fetch_cart_items(request, db, user)
    if not items:
        add_flash(request, "Your bag is empty. Add a few items before checking out.", "info")
        return redirect_to(build_url(request, "catalog"))

    cart = compute_cart_totals(request, db, items)
    default_form = {
        "shipping_name": user["full_name"],
        "shipping_email": user["email"],
        "shipping_country": "United States",
        "payment_method": "demo_card",
    }
    return render(request, db, "checkout.html", {"cart": cart, "form": default_form}, user=user)


@app.post("/checkout", name="checkout_post")
def checkout_post(
    request: Request,
    csrf_token: str = Form(default=""),
    shipping_name: str = Form(default=""),
    shipping_email: str = Form(default=""),
    shipping_phone: str = Form(default=""),
    shipping_address: str = Form(default=""),
    shipping_city: str = Form(default=""),
    shipping_state: str = Form(default=""),
    shipping_postal: str = Form(default=""),
    shipping_country: str = Form(default="United States"),
    payment_method: str = Form(default="demo_card"),
    db: psycopg.Connection = Depends(get_db),
):
    verify_csrf(request, csrf_token)
    user, redir = require_user_or_redirect(request, db)
    if redir:
        return redir

    items = fetch_cart_items(request, db, user)
    if not items:
        add_flash(request, "Your bag is empty. Add a few items before checking out.", "info")
        return redirect_to(build_url(request, "catalog"))

    form_data = {
        "shipping_name": shipping_name.strip(),
        "shipping_email": shipping_email.strip(),
        "shipping_phone": shipping_phone.strip(),
        "shipping_address": shipping_address.strip(),
        "shipping_city": shipping_city.strip(),
        "shipping_state": shipping_state.strip(),
        "shipping_postal": shipping_postal.strip(),
        "shipping_country": shipping_country.strip() or "United States",
        "payment_method": payment_method if payment_method in ("demo_card", "cash_on_delivery") else "demo_card",
    }

    errors = []
    if not form_data["shipping_name"]:
        errors.append("Full name is required.")
    if not EMAIL_RE.match(form_data["shipping_email"]):
        errors.append("A valid email address is required.")
    if not (
        form_data["shipping_address"]
        and form_data["shipping_city"]
        and form_data["shipping_state"]
        and form_data["shipping_postal"]
    ):
        errors.append("Complete shipping address details are required.")

    if errors:
        cart = compute_cart_totals(request, db, items)
        for err in errors:
            add_flash(request, err, "error")
        return render(
            request,
            db,
            "checkout.html",
            {"cart": cart, "form": form_data},
            status_code=400,
            user=user,
        )

    # Atomic PostgreSQL transaction using row-level FOR UPDATE locks to prevent overselling.
    db.rollback()
    try:
        with db.cursor() as cur:
            cur.execute(
                """
                SELECT c.product_id, c.quantity, p.name, p.image_filename,
                       p.price_cents, p.stock, p.is_active
                FROM cart_items c
                JOIN products p ON p.id = c.product_id
                WHERE c.user_id = %s
                ORDER BY p.id ASC
                FOR UPDATE OF p
                """,
                (user["id"],),
            )
            live_items = cur.fetchall()
            if not live_items:
                raise ValueError("Your bag is empty.")

            subtotal = 0
            for item in live_items:
                if not item["is_active"]:
                    raise ValueError(f"{item['name']} is no longer available.")
                if item["stock"] < item["quantity"]:
                    raise ValueError(
                        f"Only {item['stock']} unit(s) of {item['name']} remain in stock."
                    )
                cur.execute(
                    "UPDATE products SET stock = stock - %s, updated_at = NOW() WHERE id = %s",
                    (item["quantity"], item["product_id"]),
                )
                subtotal += int(item["price_cents"]) * int(item["quantity"])

            coupon_code = request.session.get("coupon_code")
            applied_code = None
            discount = 0
            if coupon_code:
                cur.execute(
                    """
                    SELECT code, discount_percent, min_subtotal_cents
                    FROM coupons
                    WHERE UPPER(code) = UPPER(%s) AND is_active = TRUE
                    """,
                    (coupon_code,),
                )
                coupon_row = cur.fetchone()
                if coupon_row and subtotal >= coupon_row["min_subtotal_cents"]:
                    applied_code = coupon_row["code"]
                    discount = int(round(subtotal * (coupon_row["discount_percent"] / 100.0)))

            discounted_sub = max(0, subtotal - discount)
            shipping = (
                0
                if discounted_sub >= settings.FREE_SHIPPING_THRESHOLD_CENTS
                else settings.FLAT_SHIPPING_CENTS
            )
            total = discounted_sub + shipping
            status = "paid" if form_data["payment_method"] == "demo_card" else "pending"
            order_number = f"AUR-{datetime.now().year}-{secrets.randbelow(900000) + 100000}"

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
                    order_number, user["id"], status, subtotal, discount,
                    shipping, total, applied_code,
                    form_data["shipping_name"], form_data["shipping_email"], form_data["shipping_phone"],
                    form_data["shipping_address"], form_data["shipping_city"], form_data["shipping_state"],
                    form_data["shipping_postal"], form_data["shipping_country"], form_data["payment_method"],
                ),
            )
            order_id = cur.fetchone()["id"]

            for item in live_items:
                line_total = int(item["price_cents"]) * int(item["quantity"])
                cur.execute(
                    """
                    INSERT INTO order_items (
                        order_id, product_id, product_name, product_image,
                        unit_price_cents, quantity, line_total_cents
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        order_id, item["product_id"], item["name"],
                        item["image_filename"], item["price_cents"],
                        item["quantity"], line_total,
                    ),
                )

            cur.execute("DELETE FROM cart_items WHERE user_id = %s", (user["id"],))
        db.commit()
    except ValueError as exc:
        db.rollback()
        add_flash(request, str(exc), "error")
        return redirect_to(build_url(request, "cart_view"))
    except psycopg.Error:
        db.rollback()
        add_flash(request, "Could not complete your order due to a database error. Please try again.", "error")
        return redirect_to(build_url(request, "checkout"))

    request.session.pop("coupon_code", None)
    add_flash(request, f"Order {order_number} confirmed!", "success")
    return redirect_to(build_url(request, "order_success", order_number=order_number))


def _get_accessible_order(
    db: psycopg.Connection, user: dict[str, Any], order_number: str
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    with db.cursor() as cur:
        cur.execute("SELECT * FROM orders WHERE order_number = %s", (order_number,))
        order = cur.fetchone()
        if order is None:
            raise HTTPException(status_code=404, detail="Order not found.")
        if order["user_id"] != user["id"] and user["role"] != "admin":
            raise HTTPException(status_code=403, detail="You do not have permission to view this order.")
        cur.execute(
            "SELECT * FROM order_items WHERE order_id = %s ORDER BY id ASC",
            (order["id"],),
        )
        items = cur.fetchall()
    return order, items


@app.get("/orders/{order_number}/success", response_class=HTMLResponse, name="order_success")
def order_success(
    request: Request,
    order_number: str,
    db: psycopg.Connection = Depends(get_db),
):
    user, redir = require_user_or_redirect(request, db)
    if redir:
        return redir
    order, items = _get_accessible_order(db, user, order_number)
    return render(request, db, "order_success.html", {"order": order, "items": items}, user=user)


@app.get("/orders", response_class=HTMLResponse, name="my_orders")
def my_orders(request: Request, db: psycopg.Connection = Depends(get_db)):
    user, redir = require_user_or_redirect(request, db)
    if redir:
        return redir
    with db.cursor() as cur:
        cur.execute(
            """
            SELECT o.*,
                   (SELECT COALESCE(SUM(oi.quantity), 0) FROM order_items oi WHERE oi.order_id = o.id) AS item_count
            FROM orders o
            WHERE o.user_id = %s
            ORDER BY o.created_at DESC, o.id DESC
            """,
            (user["id"],),
        )
        orders = cur.fetchall()
    return render(request, db, "orders.html", {"orders": orders}, user=user)


@app.get("/orders/{order_number}", response_class=HTMLResponse, name="order_detail")
def order_detail(
    request: Request,
    order_number: str,
    db: psycopg.Connection = Depends(get_db),
):
    user, redir = require_user_or_redirect(request, db)
    if redir:
        return redir
    order, items = _get_accessible_order(db, user, order_number)
    return render(request, db, "order_detail.html", {"order": order, "items": items}, user=user)


# ---------- Authentication Routes ----------

@app.get("/login", response_class=HTMLResponse, name="login")
def login_get(request: Request, next: str = "", db: psycopg.Connection = Depends(get_db)):
    if get_current_user(request, db) is not None:
        return redirect_to(build_url(request, "index"))
    return render(request, db, "login.html", {"email": "", "next_url": next})


@app.post("/login", name="login_post")
def login_post(
    request: Request,
    csrf_token: str = Form(default=""),
    email: str = Form(default=""),
    password: str = Form(default=""),
    next: str = Form(default=""),
    db: psycopg.Connection = Depends(get_db),
):
    verify_csrf(request, csrf_token)
    email_clean = email.strip().lower()
    with db.cursor() as cur:
        cur.execute("SELECT * FROM users WHERE LOWER(email) = LOWER(%s)", (email_clean,))
        user = cur.fetchone()

    if user is None or not verify_password(password, user["password_hash"]):
        add_flash(request, "Invalid email or password.", "error")
        return render(
            request,
            db,
            "login.html",
            {"email": email_clean, "next_url": next},
            status_code=401,
        )

    old_cart_sid = request.session.get("cart_sid")
    old_coupon = request.session.get("coupon_code")
    request.session.clear()
    request.session["user_id"] = user["id"]
    if old_cart_sid:
        request.session["cart_sid"] = old_cart_sid
    if old_coupon:
        request.session["coupon_code"] = old_coupon
    request.session["csrf_token"] = secrets.token_urlsafe(32)
    merge_guest_cart_into_user(request, db, user["id"])
    request.session.pop("cart_sid", None)

    add_flash(request, f"Welcome back, {user['full_name'].split()[0]}!", "success")
    if is_safe_redirect_url(next):
        return redirect_to(next)
    if user["role"] == "admin":
        return redirect_to(build_url(request, "admin_dashboard"))
    return redirect_to(build_url(request, "index"))


@app.get("/register", response_class=HTMLResponse, name="register")
def register_get(request: Request, next: str = "", db: psycopg.Connection = Depends(get_db)):
    if get_current_user(request, db) is not None:
        return redirect_to(build_url(request, "index"))
    return render(request, db, "register.html", {"full_name": "", "email": "", "next_url": next})


@app.post("/register", name="register_post")
def register_post(
    request: Request,
    csrf_token: str = Form(default=""),
    full_name: str = Form(default=""),
    email: str = Form(default=""),
    password: str = Form(default=""),
    confirm_password: str = Form(default=""),
    next: str = Form(default=""),
    db: psycopg.Connection = Depends(get_db),
):
    verify_csrf(request, csrf_token)
    full_name_clean = full_name.strip()
    email_clean = email.strip().lower()

    errors = []
    if len(full_name_clean) < 2:
        errors.append("Please enter your full name.")
    if not EMAIL_RE.match(email_clean):
        errors.append("Please enter a valid email address.")
    if len(password) < 6:
        errors.append("Password must be at least 6 characters long.")
    if password != confirm_password:
        errors.append("Passwords do not match.")

    if not errors:
        with db.cursor() as cur:
            cur.execute("SELECT id FROM users WHERE LOWER(email) = LOWER(%s)", (email_clean,))
            if cur.fetchone():
                errors.append("An account with that email already exists.")

    if errors:
        for err in errors:
            add_flash(request, err, "error")
        return render(
            request,
            db,
            "register.html",
            {"full_name": full_name_clean, "email": email_clean, "next_url": next},
            status_code=400,
        )

    with db.cursor() as cur:
        cur.execute(
            """
            INSERT INTO users (full_name, email, password_hash, role)
            VALUES (%s, %s, %s, 'customer')
            RETURNING id
            """,
            (full_name_clean, email_clean, hash_password(password)),
        )
        new_user_id = cur.fetchone()["id"]
    db.commit()

    old_cart_sid = request.session.get("cart_sid")
    old_coupon = request.session.get("coupon_code")
    request.session.clear()
    request.session["user_id"] = new_user_id
    if old_cart_sid:
        request.session["cart_sid"] = old_cart_sid
    if old_coupon:
        request.session["coupon_code"] = old_coupon
    request.session["csrf_token"] = secrets.token_urlsafe(32)
    merge_guest_cart_into_user(request, db, new_user_id)
    request.session.pop("cart_sid", None)

    add_flash(request, "Account created! Happy shopping.", "success")
    if is_safe_redirect_url(next):
        return redirect_to(next)
    return redirect_to(build_url(request, "index"))


@app.post("/logout", name="logout")
def logout(request: Request, csrf_token: str = Form(default="")):
    verify_csrf(request, csrf_token)
    request.session.clear()
    add_flash(request, "You have been signed out.", "info")
    return redirect_to(build_url(request, "index"))


# ---------- Admin Routes ----------

@app.get("/admin", response_class=HTMLResponse, name="admin_dashboard")
def admin_dashboard(request: Request, db: psycopg.Connection = Depends(get_db)):
    user, redir = require_admin(request, db)
    if redir:
        return redir

    with db.cursor() as cur:
        cur.execute("SELECT COALESCE(SUM(total_cents), 0) AS val FROM orders WHERE status != 'cancelled'")
        revenue_cents = int(cur.fetchone()["val"])
        cur.execute("SELECT COUNT(*) AS val FROM orders")
        order_count = int(cur.fetchone()["val"])
        cur.execute("SELECT COUNT(*) AS val FROM products WHERE is_active = TRUE")
        product_count = int(cur.fetchone()["val"])
        cur.execute("SELECT COUNT(*) AS val FROM users WHERE role = 'customer'")
        customer_count = int(cur.fetchone()["val"])

        cur.execute(
            """
            SELECT p.*, c.name AS category_name
            FROM products p
            JOIN categories c ON c.id = p.category_id
            WHERE p.is_active = TRUE AND p.stock <= 10
            ORDER BY p.stock ASC, p.name ASC
            LIMIT 6
            """
        )
        low_stock_products = cur.fetchall()

        cur.execute(
            """
            SELECT o.*, u.full_name AS customer_name
            FROM orders o
            JOIN users u ON u.id = o.user_id
            ORDER BY o.created_at DESC, o.id DESC
            LIMIT 8
            """
        )
        recent_orders = cur.fetchall()

        cur.execute(
            """
            SELECT c.name, COUNT(p.id) AS product_count, COALESCE(SUM(p.stock), 0) AS total_units
            FROM categories c
            LEFT JOIN products p ON p.category_id = c.id AND p.is_active = TRUE
            GROUP BY c.id
            ORDER BY c.name ASC
            """
        )
        category_breakdown = cur.fetchall()

    return render(
        request,
        db,
        "admin/dashboard.html",
        {
            "stats": {
                "revenue_cents": revenue_cents,
                "order_count": order_count,
                "product_count": product_count,
                "customer_count": customer_count,
            },
            "low_stock_products": low_stock_products,
            "recent_orders": recent_orders,
            "category_breakdown": category_breakdown,
        },
        user=user,
    )


@app.get("/admin/products", response_class=HTMLResponse, name="admin_products")
def admin_products(request: Request, q: str = "", db: psycopg.Connection = Depends(get_db)):
    user, redir = require_admin(request, db)
    if redir:
        return redir

    query = q.strip()
    with db.cursor() as cur:
        if query:
            like = f"%{query}%"
            cur.execute(
                """
                SELECT p.*, c.name AS category_name
                FROM products p
                JOIN categories c ON c.id = p.category_id
                WHERE p.name ILIKE %s OR c.name ILIKE %s OR p.slug ILIKE %s
                ORDER BY p.is_active DESC, p.updated_at DESC, p.id DESC
                """,
                (like, like, like),
            )
        else:
            cur.execute(
                """
                SELECT p.*, c.name AS category_name
                FROM products p
                JOIN categories c ON c.id = p.category_id
                ORDER BY p.is_active DESC, p.updated_at DESC, p.id DESC
                """
            )
        products = cur.fetchall()

    return render(request, db, "admin/products.html", {"products": products, "q": query}, user=user)


def _render_product_form(
    request: Request,
    db: psycopg.Connection,
    user: dict[str, Any],
    form_state: dict[str, Any],
    product_id: int | None = None,
    status_code: int = 200,
) -> HTMLResponse:
    with db.cursor() as cur:
        cur.execute("SELECT * FROM categories ORDER BY name ASC")
        categories = cur.fetchall()
    return render(
        request,
        db,
        "admin/product_form.html",
        {
            "categories": categories,
            "images": AVAILABLE_IMAGES,
            "form": form_state,
            "is_edit": product_id is not None,
            "product_id": product_id,
        },
        status_code=status_code,
        user=user,
    )


def _handle_product_save(
    request: Request,
    db: psycopg.Connection,
    user: dict[str, Any],
    form: Any,
    product_id: int | None = None,
) -> Response:
    name = str(form.get("name", "")).strip()
    slug_raw = str(form.get("slug", "")).strip()
    slug = slugify(slug_raw or name)
    try:
        category_id = int(form.get("category_id", "0"))
        stock = int(form.get("stock", "0"))
    except ValueError:
        category_id, stock = 0, -1

    price_raw = str(form.get("price", ""))
    price_cents = parse_price_to_cents(price_raw)
    compare_raw = str(form.get("compare_at_price", "")).strip()
    compare_at_cents = parse_price_to_cents(compare_raw) if compare_raw else None
    short_description = str(form.get("short_description", "")).strip()
    description = str(form.get("description", "")).strip()
    specs_text = str(form.get("specs_text", ""))
    image_filename = str(form.get("image_filename", "headphones.svg")).strip()
    if image_filename not in ALLOWED_IMAGE_SET:
        image_filename = "headphones.svg"
    is_featured = form.get("is_featured") == "1"
    is_active = form.get("is_active") == "1"

    errors = []
    if not name:
        errors.append("Product name is required.")
    with db.cursor() as cur:
        cur.execute("SELECT id FROM categories WHERE id = %s", (category_id,))
        if not cur.fetchone():
            errors.append("Please choose a valid category.")
        if product_id is not None:
            cur.execute("SELECT id FROM products WHERE slug = %s AND id != %s", (slug, product_id))
        else:
            cur.execute("SELECT id FROM products WHERE slug = %s", (slug,))
        if cur.fetchone():
            errors.append(f"Slug '{slug}' is already used by another product.")

    if price_cents is None:
        errors.append("Please enter a valid price.")
    if stock < 0:
        errors.append("Stock cannot be negative.")
    if not short_description:
        errors.append("Short description is required.")

    form_state = {
        "name": name,
        "slug": slug,
        "category_id": category_id,
        "price": price_raw,
        "compare_at_price": compare_raw,
        "stock": max(0, stock) if stock >= 0 else 0,
        "short_description": short_description,
        "description": description,
        "specs_text": specs_text,
        "image_filename": image_filename,
        "is_featured": is_featured,
        "is_active": is_active,
    }

    if errors:
        for err in errors:
            add_flash(request, err, "error")
        return _render_product_form(request, db, user, form_state, product_id=product_id, status_code=400)

    specs_dict = parse_specs_text(specs_text)
    with db.cursor() as cur:
        if product_id is None:
            cur.execute(
                """
                INSERT INTO products (
                    category_id, name, slug, short_description, description,
                    specs_json, price_cents, compare_at_cents, stock,
                    image_filename, is_featured, is_active
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    category_id, name, slug, short_description, description,
                    Jsonb(specs_dict), price_cents, compare_at_cents, stock,
                    image_filename, is_featured, is_active,
                ),
            )
            add_flash(request, f"Created '{name}'.", "success")
        else:
            cur.execute(
                """
                UPDATE products
                SET category_id = %s, name = %s, slug = %s, short_description = %s,
                    description = %s, specs_json = %s, price_cents = %s,
                    compare_at_cents = %s, stock = %s, image_filename = %s,
                    is_featured = %s, is_active = %s, updated_at = NOW()
                WHERE id = %s
                """,
                (
                    category_id, name, slug, short_description, description,
                    Jsonb(specs_dict), price_cents, compare_at_cents, stock,
                    image_filename, is_featured, is_active, product_id,
                ),
            )
            add_flash(request, f"Updated '{name}'.", "success")
    db.commit()
    return redirect_to(build_url(request, "admin_products"))


@app.get("/admin/products/new", response_class=HTMLResponse, name="admin_product_new")
def admin_product_new_get(request: Request, db: psycopg.Connection = Depends(get_db)):
    user, redir = require_admin(request, db)
    if redir:
        return redir
    with db.cursor() as cur:
        cur.execute("SELECT id FROM categories ORDER BY name ASC LIMIT 1")
        first_cat = cur.fetchone()
    form_state = {
        "name": "",
        "slug": "",
        "category_id": first_cat["id"] if first_cat else 0,
        "price": "",
        "compare_at_price": "",
        "stock": 10,
        "short_description": "",
        "description": "",
        "specs_text": "",
        "image_filename": "headphones.svg",
        "is_featured": False,
        "is_active": True,
    }
    return _render_product_form(request, db, user, form_state)


@app.post("/admin/products/new", name="admin_product_new_post")
async def admin_product_new_post(request: Request, db: psycopg.Connection = Depends(get_db)):
    form = await request.form()
    verify_csrf(request, str(form.get("csrf_token", "")))
    user, redir = require_admin(request, db)
    if redir:
        return redir
    return _handle_product_save(request, db, user, form, product_id=None)


@app.get("/admin/products/{product_id}/edit", response_class=HTMLResponse, name="admin_product_edit")
def admin_product_edit_get(
    request: Request,
    product_id: int,
    db: psycopg.Connection = Depends(get_db),
):
    user, redir = require_admin(request, db)
    if redir:
        return redir
    with db.cursor() as cur:
        cur.execute("SELECT * FROM products WHERE id = %s", (product_id,))
        existing = cur.fetchone()
    if existing is None:
        raise HTTPException(status_code=404, detail="Product not found.")
    form_state = {
        "name": existing["name"],
        "slug": existing["slug"],
        "category_id": existing["category_id"],
        "price": f"{existing['price_cents'] / 100:.2f}",
        "compare_at_price": (
            f"{existing['compare_at_cents'] / 100:.2f}"
            if existing["compare_at_cents"] is not None
            else ""
        ),
        "stock": existing["stock"],
        "short_description": existing["short_description"],
        "description": existing["description"],
        "specs_text": format_specs_text(existing["specs_json"]),
        "image_filename": existing["image_filename"],
        "is_featured": existing["is_featured"],
        "is_active": existing["is_active"],
    }
    return _render_product_form(request, db, user, form_state, product_id=product_id)


@app.post("/admin/products/{product_id}/edit", name="admin_product_edit_post")
async def admin_product_edit_post(
    request: Request,
    product_id: int,
    db: psycopg.Connection = Depends(get_db),
):
    form = await request.form()
    verify_csrf(request, str(form.get("csrf_token", "")))
    user, redir = require_admin(request, db)
    if redir:
        return redir
    with db.cursor() as cur:
        cur.execute("SELECT id FROM products WHERE id = %s", (product_id,))
        if not cur.fetchone():
            raise HTTPException(status_code=404, detail="Product not found.")
    return _handle_product_save(request, db, user, form, product_id=product_id)


@app.post("/admin/products/{product_id}/delete", name="admin_product_delete")
def admin_product_delete(
    request: Request,
    product_id: int,
    csrf_token: str = Form(default=""),
    db: psycopg.Connection = Depends(get_db),
):
    verify_csrf(request, csrf_token)
    user, redir = require_admin(request, db)
    if redir:
        return redir
    with db.cursor() as cur:
        cur.execute("DELETE FROM products WHERE id = %s RETURNING name", (product_id,))
        deleted = cur.fetchone()
    if deleted is None:
        raise HTTPException(status_code=404, detail="Product not found.")
    db.commit()
    add_flash(request, f"Deleted '{deleted['name']}'.", "info")
    return redirect_to(build_url(request, "admin_products"))


@app.get("/admin/orders", response_class=HTMLResponse, name="admin_orders")
def admin_orders(request: Request, status: str = "", db: psycopg.Connection = Depends(get_db)):
    user, redir = require_admin(request, db)
    if redir:
        return redir

    status_filter = status.strip()
    with db.cursor() as cur:
        if status_filter in ORDER_STATUSES:
            cur.execute(
                """
                SELECT o.*, u.full_name AS customer_name,
                       (SELECT COALESCE(SUM(oi.quantity), 0) FROM order_items oi WHERE oi.order_id = o.id) AS item_count
                FROM orders o
                JOIN users u ON u.id = o.user_id
                WHERE o.status = %s
                ORDER BY o.created_at DESC, o.id DESC
                """,
                (status_filter,),
            )
        else:
            status_filter = ""
            cur.execute(
                """
                SELECT o.*, u.full_name AS customer_name,
                       (SELECT COALESCE(SUM(oi.quantity), 0) FROM order_items oi WHERE oi.order_id = o.id) AS item_count
                FROM orders o
                JOIN users u ON u.id = o.user_id
                ORDER BY o.created_at DESC, o.id DESC
                """
            )
        orders = cur.fetchall()

    return render(
        request,
        db,
        "admin/orders.html",
        {
            "orders": orders,
            "status_filter": status_filter,
            "order_statuses": ORDER_STATUSES,
        },
        user=user,
    )


@app.post("/admin/orders/{order_id}/status", name="admin_order_status")
def admin_order_status(
    request: Request,
    order_id: int,
    csrf_token: str = Form(default=""),
    status: str = Form(default=""),
    db: psycopg.Connection = Depends(get_db),
):
    verify_csrf(request, csrf_token)
    user, redir = require_admin(request, db)
    if redir:
        return redir

    new_status = status.strip()
    if new_status not in ORDER_STATUSES:
        add_flash(request, "Invalid order status.", "error")
        return redirect_to(build_url(request, "admin_orders"))

    with db.cursor() as cur:
        cur.execute(
            "UPDATE orders SET status = %s, updated_at = NOW() WHERE id = %s RETURNING order_number",
            (new_status, order_id),
        )
        updated = cur.fetchone()
    if updated is None:
        raise HTTPException(status_code=404, detail="Order not found.")
    db.commit()
    add_flash(request, f"Order {updated['order_number']} updated to {new_status.title()}.", "success")
    return redirect_to(build_url(request, "admin_orders"))


@app.get("/admin/users", response_class=HTMLResponse, name="admin_users")
def admin_users(request: Request, db: psycopg.Connection = Depends(get_db)):
    user, redir = require_admin(request, db)
    if redir:
        return redir
    with db.cursor() as cur:
        cur.execute(
            """
            SELECT u.id, u.full_name, u.email, u.role, u.created_at,
                   COUNT(o.id) AS order_count,
                   COALESCE(SUM(CASE WHEN o.status != 'cancelled' THEN o.total_cents ELSE 0 END), 0) AS total_spent_cents
            FROM users u
            LEFT JOIN orders o ON o.user_id = u.id
            GROUP BY u.id
            ORDER BY u.created_at DESC
            """
        )
        users = cur.fetchall()
    return render(request, db, "admin/users.html", {"users": users}, user=user)
