# Application API

Set `DATABASE_URL`, `JWT_SECRET_KEY`, `JWT_ALGORITHM`,
`ACCESS_TOKEN_EXPIRE_MINUTES`, and `REFRESH_TOKEN_EXPIRE_DAYS` in `.env`; see
the repository's `.env.example`. `JWT_SECRET_KEY` must be a unique, long random
secret and is intentionally required rather than having a development fallback.

Note: you can use secret key from ci.yaml for development env.

Run migrations from the repository root with `uv run alembic upgrade head`, then
start the API with `uv run uvicorn app.main:app --reload` (ensure
`PYTHONPATH=services/app/src` is set when not using the provided environment).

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
