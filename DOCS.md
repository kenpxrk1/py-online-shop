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

