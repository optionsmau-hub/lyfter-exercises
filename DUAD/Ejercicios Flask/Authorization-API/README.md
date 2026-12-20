# Fruit Store API - Authorization & Caching Exercise

Flask API that extends the guided JWT authentication exercise with role-based
authorization (`admin` / `user`), a product CRUD, a purchase flow, an
invoice listing, a per-user contact book, short-lived access tokens with
refresh tokens, a login history log, and Redis caching on the product
("fruit") read endpoints. All database access goes through SQLAlchemy
(repository pattern), no raw SQL. Tokens are signed with **RS256**.

## Setup

```bash
python -m venv venv
venv\Scripts\activate          # on Windows
pip install -r requirements.txt
```

1. Generate the RSA key pair used to sign/verify tokens (creates
   `private_key.pem` and `public_key.pem`):

   ```bash
   python generate_keys.py
   ```

2. Seed the first admin user (public `/register` always creates a `user`,
   never an `admin`):

   ```bash
   python seed_admin.py
   ```

   This prints the admin credentials (`admin` / `admin123`). The database
   file `app.db` (SQLite) is created automatically the first time any script
   imports `db.py`.

3. Point the app at a Redis instance. Copy `.env.example` to `.env` and set
   `REDIS_URL` to your own instance (a local Redis, Docker container, or a
   hosted instance such as Redis Cloud/Upstash):

   ```bash
   cp .env.example .env
   # edit .env and replace the PLACEHOLDER values with your Redis URL
   ```

   `.env` is git-ignored, so real credentials never reach the repository.
   If `REDIS_URL` isn't set, it defaults to `redis://localhost:6379/0`.

4. Run the server:

   ```bash
   python app.py
   ```

   The API is available at `http://127.0.0.1:5000`.

## Error responses

Every endpoint error is returned as JSON (`{"error": "..."}`) with the matching HTTP
status: 400 for invalid input, 401 for a missing/invalid/expired token, 403
for the wrong role or someone else's resource, 404 for a missing resource,
and 500 for any unexpected server error. The 500 handler never exposes
internal details to the client; the traceback is only written to the server
log.

## Password hashing

Like in the guided exercise, passwords are hashed client-side with **MD5**
before being sent to the API (`password_generator.py` can generate a hash
for any plaintext password to use in request bodies).

## Roles

| Role  | Access                                                                 |
|-------|-------------------------------------------------------------------------|
| admin | Every endpoint: product CRUD, every user's contacts, and login history. |
| user  | `/register`, `/login`, `/me`, `/refresh-token`, purchasing products, `/invoices`, and only their own contacts. |

## Endpoints

| Endpoint                          | Method | Auth           | Description                                   |
|------------------------------------|--------|----------------|------------------------------------------------|
| `/liveness`                        | GET    | No             | Confirms the service is running.                |
| `/register`                        | POST   | No             | Creates a `user` and returns tokens.             |
| `/login`                           | POST   | No             | Validates credentials, logs the attempt, returns tokens. |
| `/me`                              | GET    | Any role       | Returns the authenticated user's data.           |
| `/refresh-token`                   | POST   | No (refresh token in body) | Returns a new token pair.      |
| `/products`                        | POST   | admin          | Creates a product.                               |
| `/products`                        | GET    | admin          | Lists all products.                              |
| `/products/<id>`                   | GET    | admin          | Gets a single product.                           |
| `/products/<id>`                   | PUT    | admin          | Updates a product.                               |
| `/products/<id>`                   | DELETE | admin          | Deletes a product.                               |
| `/products/<id>/purchase`          | POST   | Any role       | Buys a product, decreases stock, creates an invoice. |
| `/invoices`                        | GET    | Any role       | Lists the invoices of the authenticated user.    |
| `/contacts`                        | POST   | Any role       | Creates a contact owned by the authenticated user. |
| `/contacts`                        | GET    | Any role       | admin: every contact. user: only their own.      |
| `/contacts/<id>`                   | GET    | Any role (owner or admin) | Gets a single contact.              |
| `/contacts/<id>`                   | PUT    | Any role (owner or admin) | Updates a contact.                  |
| `/contacts/<id>`                   | DELETE | Any role (owner or admin) | Deletes a contact.                  |
| `/login-history`                   | GET    | admin          | Lists login attempts; `?user_id=<id>` filters to one user. |

## Tokens

Access tokens expire after **15 minutes** and refresh tokens after **7
days** (`jwt_manager.py`). `POST /refresh-token` exchanges a valid, non-expired
refresh token for a brand new access/refresh pair, without needing the
username/password again.

## Caching

`GET /products` and `GET /products/<id>` are cached in Redis
(`cache.py`), with two separate kinds of keys:

- `products:all` caches the serialized list returned by `GET /products`.
- `product:<id>` caches one serialized product, for `GET /products/<id>`.

The keys and the JSON (de)serialization live in a generic `EntityCache`
class that takes the entity's key prefix and list key, so products use
`EntityCache("product", "products:all")` and caching another entity only
needs a new instance (e.g. `EntityCache("invoice", "invoices:all")`).

Each cache entry expires on its own after `CACHE_TTL_SECONDS` (300 seconds /
5 minutes by default), but writes also invalidate it immediately so a
reader never sees stale data in between:

| Action                       | `product:<id>` invalidated | `products:all` invalidated |
|-------------------------------|-----------------------------|------------------------------|
| `POST /products` (create)     | n/a (didn't exist yet)      | yes                          |
| `PUT /products/<id>` (update)  | only that `<id>`             | yes                          |
| `DELETE /products/<id>`        | only that `<id>`             | yes                          |
| `POST /products/<id>/purchase` | only that `<id>` (quantity changes) | yes                   |

Invalidating one product's cache entry never touches another product's
entry — updating, deleting or purchasing product `5` has no effect on the
cached entry for product `3`. The list cache is coarser by nature (it's one
cached blob for the whole collection), so any write that changes a product
also clears it, since otherwise it would keep returning a stale copy of
that product embedded in the list.

A 404 (product not found) is never cached, only real data is.

If Redis is unreachable, every cache read/write/delete fails silently (logged
as a warning) and the request falls back to the database instead of
returning an error, so a Redis outage degrades performance but not
availability.

## Login history

Every call to `/login` is recorded in the `login_history` table (username,
IP address, whether it succeeded, and timestamp), even failed attempts where
the username doesn't exist. Only an admin can read it, via `/login-history`.

## Testing with curl

Replace `<ADMIN_TOKEN>` / `<USER_TOKEN>` with the `access_token` received
from `/login`.

```bash
# Health check
curl http://127.0.0.1:5000/liveness

# Login as admin (password hash for "admin123")
curl -X POST http://127.0.0.1:5000/login \
  -H "Content-Type: application/json" \
  -d '{"username":"admin","password":"0192023a7bbd73250516f069df18b500"}'

# Register a regular user (password hash for "user12345")
curl -X POST http://127.0.0.1:5000/register \
  -H "Content-Type: application/json" \
  -d '{"username":"johndoe","password":"80ec08504af83331911f5882349af59d"}'

# Who am I
curl http://127.0.0.1:5000/me -H "Authorization: Bearer <TOKEN>"

# Admin creates a product
curl -X POST http://127.0.0.1:5000/products \
  -H "Authorization: Bearer <ADMIN_TOKEN>" -H "Content-Type: application/json" \
  -d '{"name":"Banana","price":0.5,"entry_date":"2026-11-01","quantity":100}'

# A regular user trying the same -> 403 Forbidden
curl -X POST http://127.0.0.1:5000/products \
  -H "Authorization: Bearer <USER_TOKEN>" -H "Content-Type: application/json" \
  -d '{"name":"Banana","price":0.5,"entry_date":"2026-11-01","quantity":100}'

# User buys 5 units of product 1
curl -X POST http://127.0.0.1:5000/products/1/purchase \
  -H "Authorization: Bearer <USER_TOKEN>" -H "Content-Type: application/json" \
  -d '{"quantity":5}'

# User lists their own invoices
curl http://127.0.0.1:5000/invoices -H "Authorization: Bearer <USER_TOKEN>"

# No token -> 401
curl -i http://127.0.0.1:5000/me

# Nonexistent product -> 404
curl http://127.0.0.1:5000/products/999 -H "Authorization: Bearer <ADMIN_TOKEN>"

# Buying more than available stock -> 400
curl -X POST http://127.0.0.1:5000/products/1/purchase \
  -H "Authorization: Bearer <USER_TOKEN>" -H "Content-Type: application/json" \
  -d '{"quantity":999999}'

# User creates a contact
curl -X POST http://127.0.0.1:5000/contacts \
  -H "Authorization: Bearer <USER_TOKEN>" -H "Content-Type: application/json" \
  -d '{"name":"Jane Smith","phone":"+1 555 0100","email":"jane@example.com"}'

# User only sees their own contacts; admin sees everyone's
curl http://127.0.0.1:5000/contacts -H "Authorization: Bearer <USER_TOKEN>"
curl http://127.0.0.1:5000/contacts -H "Authorization: Bearer <ADMIN_TOKEN>"

# A different user trying to read/delete someone else's contact -> 403
curl http://127.0.0.1:5000/contacts/1 -H "Authorization: Bearer <OTHER_USER_TOKEN>"

# Exchange a refresh token for a new pair
curl -X POST http://127.0.0.1:5000/refresh-token \
  -H "Content-Type: application/json" \
  -d '{"refresh_token":"<REFRESH_TOKEN>"}'

# Admin reviews the login history (every user, or one user with ?user_id=)
curl http://127.0.0.1:5000/login-history -H "Authorization: Bearer <ADMIN_TOKEN>"
curl "http://127.0.0.1:5000/login-history?user_id=2" -H "Authorization: Bearer <ADMIN_TOKEN>"

# A regular user trying to read the login history -> 403
curl http://127.0.0.1:5000/login-history -H "Authorization: Bearer <USER_TOKEN>"

# Caching: the first call hits the DB and populates Redis, the second call
# is served straight from Redis (check your Redis instance with
# `redis-cli keys '*'` / `redis-cli get products:all` to see it)
curl http://127.0.0.1:5000/products -H "Authorization: Bearer <ADMIN_TOKEN>"
curl http://127.0.0.1:5000/products -H "Authorization: Bearer <ADMIN_TOKEN>"
curl http://127.0.0.1:5000/products/1 -H "Authorization: Bearer <ADMIN_TOKEN>"

# Updating a product invalidates only that product's entry and the list,
# so the very next GET repopulates the cache with the new data
curl -X PUT http://127.0.0.1:5000/products/1 \
  -H "Authorization: Bearer <ADMIN_TOKEN>" -H "Content-Type: application/json" \
  -d '{"quantity":42}'
curl http://127.0.0.1:5000/products/1 -H "Authorization: Bearer <ADMIN_TOKEN>"
```

All of the above cases were manually verified while building this exercise
(401 missing/invalid token, 403 wrong role, 404 missing resource, 400 bad
input / insufficient stock, 200/201/204 on success), including the caching
behavior (cache populated on miss, served on hit, invalidated per-product on
write, and the API staying up when Redis itself is unreachable).
