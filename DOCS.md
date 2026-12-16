# Application API

Set `DATABASE_URL`, `JWT_SECRET_KEY`, `JWT_ALGORITHM`,
`ACCESS_TOKEN_EXPIRE_MINUTES`, and `REFRESH_TOKEN_EXPIRE_DAYS` in `.env`; see
the repository's `.env.example`. `JWT_SECRET_KEY` must be a unique, long random
secret and is intentionally required rather than having a development fallback.

Note: you can use secret key from ci.yaml for development env.

Run migrations from the repository root with `uv run alembic upgrade head`, then
start the API with `uv run uvicorn app.main:app --reload` (ensure
`PYTHONPATH=services/app/src` is set when not using the provided environment).


## Authentication

Authentication endpoints are under `/api/v1/auth`:

- `POST /register` accepts `email`, `password`, `first_name`, and `last_name`.
- `POST /login` accepts `email` and `password`, returning access and refresh tokens.
- `POST /refresh` takes `{ "refresh_token": "..." }` and rotates it.
- `POST /logout` takes the same refresh-token body and revokes it. It does not
  revoke already issued stateless access tokens, which remain valid until expiry.
- `POST /change-password` requires a Bearer access token and accepts
  `current_password` and `new_password`.

Use the access token on protected endpoints such as `GET /api/v1/users/me`:
`Authorization: Bearer <access_token>`. OpenAPI documentation is available at
`/docs` while the service is running.

Public registration always creates a regular user. Provision an administrator
only through a reviewed, environment-controlled development seed or a managed
database operation; there is deliberately no public role-escalation endpoint.

## Catalog

Public endpoints are 
- `GET /api/v1/products`
- `GET /api/v1/products/{product_id}`
- `GET /api/v1/categories`

The products list supports `category_id`,`min_price`, `max_price`, `min_rating`, `sort`, `page`, 
and `page_size` query parameters. Valid `sort` values are `created_desc`, `price_asc`, `price_desc`,
and `rating_desc`.

Administrators can create, update, and deactivate products through
`POST`, `PATCH`, and `DELETE /api/v1/products`, and manage categories through
the corresponding `/api/v1/categories` endpoints. Category deletion returns
`409 Conflict` while products are still assigned to that category.

## Cart

- `POST /api/v1/cart` creates a cart (201) or returns the current cart (200).
- `GET /api/v1/cart` reads current contents and prices.
- `POST /api/v1/cart/items` accepts `product_id` and positive integer `quantity`;
  repeated additions increase the existing quantity.
- `PATCH /api/v1/cart/items/{item_id}` sets `quantity`.
- `DELETE /api/v1/cart/items/{item_id}` removes a position (204).
- `DELETE /api/v1/cart` clears positions, preserving the cart (204).
- `POST /api/v1/cart/merge` requires Bearer authentication and `X-Cart-Token`.

Guests receive `guest_token` only when creating a cart. Send it as `X-Cart-Token`
for subsequent requests; only its SHA-256 hash is stored. Guest carts expire after
30 days (410). A valid Bearer token takes precedence; invalid authentication
returns 401 even when a guest token is supplied.

## Orders

- `POST /api/v1/orders` checks out the current cart and returns the order (201).
  Send `contact_name`, `contact_email`, `contact_phone`, and `delivery_address`.
  Use Bearer authentication or, for guests, `X-Cart-Token`. A valid Bearer token
  takes precedence; invalid authentication returns 401.
- `GET /api/v1/orders` returns the authenticated user's history, newest first.
  Supports `page` (default 1) and `page_size` (default 20, maximum 100), with
  `total` and `pages` metadata.
- `GET /api/v1/orders/{order_id}` returns an owned order; missing or other users'
  orders return 404. Guests receive their order only in the checkout response.


## Promotions

- `GET /api/v1/promotions` lists public promotions, ordered by start time.
- `GET /api/v1/promotions/{promotion_id}` returns a public promotion.
- `GET /api/v1/admin/promotions` lists all promotions, newest first. It accepts
  an optional `is_active` filter.
- `GET /api/v1/admin/promotions/{promotion_id}` returns a promotion with its full
  product list and current status.
- `POST /api/v1/promotions` creates an inactive promotion by default.
- `PATCH /api/v1/promotions/{promotion_id}` updates fields and replaces the product
  list when `product_ids` is supplied.
- `DELETE /api/v1/promotions/{promotion_id}` deactivates the promotion and keeps
  its product links.


## Order discounts

Run `uv run alembic upgrade head` before starting the updated app. Migration
`0003` preserves previous order totals and sets their discount to zero.
Order discounts are independent of product promotions and do not change cart prices.

- Admins use `POST /api/v1/admin/order-promotions` to create a campaign with
  `name`, `type`, `discount_percent`, `starts_at`, `ends_at` and optional
  `is_active` (default false). Only `public` campaigns require and accept a code.
  `GET` on the same path accepts `type`, `is_active`, `page` and `page_size`.
- `PATCH /api/v1/admin/order-promotions/{promotion_id}` updates a campaign.
  Its type and code are fixed. `DELETE` on that path deactivates it.
- `POST /api/v1/admin/order-promotions/{promotion_id}/assignments` accepts
  `user_ids` for a `personal` campaign. A missing or inactive user rejects the
  entire batch (409). Counts of `assigned` and `existing` use distinct users.
  Reassigning a used or revoked grant does not restore it.
- `DELETE /api/v1/admin/order-promotions/{promotion_id}/assignments/{user_id}`
  revokes an unused grant. Used grants return 409.
- `POST /api/v1/auth/register` grants at most one enabled, unexpired `welcome`
  campaign to a new user. Scheduled grants become available at their start time.
  `GET /api/v1/me/order-promotions` shows the signed-in user's grants with
  `is_available` and `is_used`.

At `POST /api/v1/orders`, a signed-in user can supply a reusable public
`promotion_code`. Codes ignore surrounding whitespace and case. An invalid or
inactive code returns 409 without applying a personal discount. Guests can
check out without a code. Supplying one as a guest returns 401.


## Product views

Run `uv run alembic upgrade head` before starting the API. Revision `0004`
keeps the most recent view per user and product. Downgrading removes the
unique constraint without restoring discarded duplicates.

Revision `0005` adds `product_view_events`. Each successful authenticated
product detail request appends one event in the same transaction that updates
the latest view. The journal starts empty and has no public endpoint.
Downgrading to `0004` drops the journal and preserves the latest views.

- `GET /api/v1/products/{product_id}` records the latest successful view for a
  signed-in user. Guest requests leave no history.
- `GET /api/v1/me/product-views` returns the caller's active products, newest
  view first. Each entry contains `product_id`, `viewed_at` and `product`.
  Pagination defaults to page 1 and 20 items, with a maximum of 100.

## Admin orders

All three routes require an ADMIN bearer token.

- `GET /api/v1/admin/orders` includes guest orders with a null `user_id`.
  Filter by `status` and `user_id`. Pagination uses `page` and `page_size`
  with the same limits as product views.
- `GET /api/v1/admin/orders/{order_id}` returns the customer details,
  delivery address, items and discount snapshot.
- `PATCH /api/v1/admin/orders/{order_id}/status` accepts a body such as
  `{"status":"confirmed"}`. Orders advance one step at a time through
  `pending → confirmed → processing → shipped → delivered`.
  Cancellation is allowed before shipping. Repeating the current status
  is harmless. Invalid transitions return 409 and unknown statuses return 422.
  Status changes preserve order amounts, inventory and discount usage.

Run `uv run pytest services/app/tests/api/e2e` to exercise the full customer
journey against PostgreSQL through the FastAPI HTTP endpoints.
