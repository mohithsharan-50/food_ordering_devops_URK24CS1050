# Food Ordering App (Monolith)

One Flask application, one SQLite database, one Docker image. All 8 features are modules (blueprints) inside the same deployable.

| # | Feature | File |
|---|---------|------|
| 1 | User account | `app/auth.py` |
| 2 | Food menus | `app/restaurants.py` |
| 3 | Restaurant listing | `app/restaurants.py` |
| 4 | Shopping cart | `app/cart.py` |
| 5 | Order placement | `app/orders.py` |
| 6 | Online payment (mock gateway) | `app/payments.py` |
| 7 | Order tracking | `app/orders.py` |
| 8 | Delivery management | `app/delivery.py` |

## Architecture (matches the diagram)

    Customer / Browser  ->  Food ordering application (accounts, restaurants, menus, cart, orders, payments, delivery)  ->  Shared database

The browser UI (`app/static/index.html`) is served by the same Flask process at `/`, so there is still one deployable unit.

## Run

    pip install -r requirements.txt
    python run.py                 # open http://localhost:5000 in the browser
    pytest -q                     # tests
    docker compose up --build     # containerised

Demo logins (seeded): `admin@food.local / admin123`, `agent1@food.local / agent123`.

## Order lifecycle

    PENDING_PAYMENT -> PLACED -> CONFIRMED -> PREPARING -> READY -> OUT_FOR_DELIVERY -> DELIVERED
                          \-> CANCELLED (customer, before CONFIRMED)

## Try it with curl

    # register (returns a token)
    curl -X POST localhost:5000/api/auth/register -H 'Content-Type: application/json' \
      -d '{"name":"Mohith","email":"m@x.com","password":"secret1","address":"Coimbatore"}'
    TOKEN=<paste token>

    curl localhost:5000/api/restaurants
    curl localhost:5000/api/restaurants/1/menu
    curl -X POST localhost:5000/api/cart/items -H "Authorization: Bearer $TOKEN" \
      -H 'Content-Type: application/json' -d '{"menu_item_id":1,"quantity":2}'
    curl -X POST localhost:5000/api/orders -H "Authorization: Bearer $TOKEN" \
      -H 'Content-Type: application/json' -d '{}'
    curl -X POST localhost:5000/api/payments -H "Authorization: Bearer $TOKEN" \
      -H 'Content-Type: application/json' -d '{"order_id":1,"method":"upi","upi_id":"me@upi"}'
    curl localhost:5000/api/orders/1/tracking -H "Authorization: Bearer $TOKEN"

Admin: `PATCH /api/orders/<id>/status` (x3 to reach READY), then `POST /api/delivery/assign/<id>`.
Agent: `PATCH /api/delivery/<id>/status` with `{"status":"PICKED_UP"}` then `{"status":"DELIVERED"}`.

## API summary

    POST /api/auth/register | /login      GET/PUT /api/auth/me
    GET  /api/restaurants[?q=&cuisine=]   GET /api/restaurants/<id>/menu
    POST/PUT/DELETE restaurants, menu     (admin)
    GET/DELETE /api/cart   POST /api/cart/items   PUT/DELETE /api/cart/items/<menu_item_id>
    POST /api/orders   GET /api/orders   GET /api/orders/<id>   POST /api/orders/<id>/cancel
    GET  /api/orders/<id>/tracking
    POST /api/payments   GET /api/payments/order/<id>
    GET  /api/delivery/agents   POST /api/delivery/assign/<order_id>   (admin)
    GET  /api/delivery/my       PATCH /api/delivery/<order_id>/status  (agent)
    GET  /health

## DevOps notes (for your report)

- **Monolith:** single codebase, single process, single DB -> one build, one deploy, one rollback.
- **CI:** `.github/workflows/ci.yml` runs tests, builds the image, and smoke-tests `/health`.
- **Config via env vars:** `SECRET_KEY`, `DATABASE`, `DELIVERY_FEE` (12-factor).
- **Trade-offs to discuss:** SQLite/1 worker is simple but doesn't scale horizontally; for production move to PostgreSQL and run multiple replicas behind a load balancer. The whole app must be redeployed for any change, and one bug can affect every feature.
- **Payments:** `charge()` is a mock. Replace with Razorpay/Stripe; never store full card numbers.
