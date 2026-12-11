# Food Ordering App - Microservices

Separate codebase from the monolith. Matches the "Activity 5" slide: Customer / Mobile App -> API Gateway -> 8 services.

    Customer / Mobile App
            |
        API Gateway   (JWT check, routing, hides internal endpoints)
            |
    user | restaurant | menu | cart | order | payment | delivery | notification
    (each service has its own code, its own port and its own database)

| Slide box | Folder | Owns (own DB) | Public API prefix |
|---|---|---|---|
| User Service | `services/user-service` | accounts, login, JWT | `/api/auth` |
| Restaurant Service | `services/restaurant-service` | restaurants | `/api/restaurants` |
| Menu Service | `services/menu-service` | food items | `/api/menu` |
| Cart Service | `services/cart-service` | shopping carts | `/api/cart` |
| Order Service | `services/order-service` | orders, tracking timeline | `/api/orders` |
| Payment Service | `services/payment-service` | payments (mock gateway) | `/api/payments` |
| Delivery Service | `services/delivery-service` | agent assignment, delivery status | `/api/delivery` |
| Notification Service | `services/notification-service` | alerts | `/api/notifications` |
| API Gateway | `gateway` | nothing (stateless) | `/api/*`, `/health/all`, UI at `/` |

## Run

    pip install -r requirements.txt
    python run_local.py                # starts 9 processes; open http://localhost:8000
    pytest -q tests                    # end-to-end tests through the gateway (in a second terminal)

Ports: gateway 8000, user 5001, restaurant 5002, menu 5003, cart 5004, order 5005, payment 5006, delivery 5007, notification 5008.
Each service can also be started alone: `cd services/menu-service && python app.py`.

Demo logins: `admin@food.local / admin123`, `agent1@food.local / agent123`. Demo card ending `0000` is declined.

## How the services talk

- Clients only reach the **gateway** (the only published port). It validates the JWT and forwards `X-User-Id` / `X-User-Role` headers; any client-supplied `X-User-*` header is dropped.
- Services call each other over HTTP on localhost (`http://127.0.0.1:5003` for menu-service). Override with `MENU_SERVICE_URL` etc.
- Paths containing `internal` (e.g. `/orders/internal/5/status`) work only service-to-service; the gateway returns 404 for them.
- **Database per service**: no shared tables and no cross-DB foreign keys. Orders store a snapshot of item names/prices; deliveries store a snapshot of the agent's name/phone.

Order flow: `cart` -> `POST /orders` (order-service reads the cart, creates the order, clears the cart) -> `POST /payments` (payment-service verifies the order, charges, tells order-service `PLACED`) -> admin advances `CONFIRMED/PREPARING/READY` -> admin assigns an agent (delivery-service) -> agent marks picked up / delivered (delivery-service updates order-service). Every step sends an alert via notification-service.

## DevOps notes (for your report)

- **Independent deploy:** every service has its own code, requirements and health check (`/health`). CI starts all services and runs the e2e tests (`.github/workflows/ci.yml`).
- **Fault isolation (tested):** with notification-service stopped, ordering and payment still succeed (alerts are best-effort), and `GET /health/all` reports which service is down.
- **Independent scaling:** run more copies of one service on other ports behind a load balancer (needs a real DB instead of SQLite).
- **Trade-offs to discuss:** more moving parts (9 processes vs 1), network latency and failure between services, no ACID transaction across services (see the comment in `payment-service` about sagas/outbox), duplicated helper code (`common.py` is copied into each service on purpose), harder debugging (needs centralised logs and tracing).
- **Production upgrades:** PostgreSQL per service, a message broker (Kafka/RabbitMQ) for events like order-placed, containers/Kubernetes, secrets manager for `SECRET_KEY`, rate limiting at the gateway.
