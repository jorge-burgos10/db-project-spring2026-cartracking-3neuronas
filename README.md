# Car Tracking API — Phase III
**ICOM 5016 – Spring 2026**  
**Team: 3 Neuronas**

## Team Members & Contributions

### Jorge Burgos — Frontend & Data Visualization
- **Frontend & Data Visualization:** Streamlit pages (Signup, Parking Areas, Road Segments, Vehicle Pings, Breadcrumbs, Dashboards); JSON-to-UI tables; map utilities and bbox tracking.
- **Shared with the team:** ETL pipeline and backend architecture (Handlers and DAOs).
- **Solo, later addition (not part of the original project scope):** the conversational AI Assistant.

### Christian Perez — DevOps & Core Architecture
- DevOps & core architecture (`app.py` / session / API client, Docker, Render deploy), plus shared ETL/backend.

### Roberto Galarza — API Design & QA
- API design & QA (Postman, route testing, endpoint contracts), plus shared ETL/backend.

> The 28-endpoint REST API, FastAPI, and ETL pipeline were built collaboratively by the whole team.

## Live demo

- **Web Application (Streamlit + AI Assistant):** https://cartracking-web-ggyctp2uqq-ue.a.run.app
- **REST API & Swagger Docs:** https://cartracking-api-ggyctp2uqq-ue.a.run.app/docs
- **Deployment Guide:** [deploy.md](deploy.md) *(Google Cloud Always Free + Cloud Run)*

```mermaid
flowchart LR
    User["User Browser"] -->|HTTPS / WebSockets| Web["Cloud Run: cartracking-web (Streamlit, min=0, max=2)"]
    Web -->|HTTPS REST| Api["Cloud Run: cartracking-api (FastAPI, min=0, max=2)"]
    Web -->|Tool Calling + Rate Limit| Gemini["Gemini API (gemini-3.5-flash-lite)"]
    Api -->|Direct VPC Egress 10.10.0.0/24| VM["GCE e2-micro Always Free: PostGIS 17-3.5 (No Public IP)"]
    SM["Secret Manager (db-password, gemini-api-key)"] -.->|Least-Privilege IAM| Api
    SM -.->|Least-Privilege IAM| Web
    AR["Artifact Registry (us-east1, <= 0.5 GB)"] -.->|Container Images| Web
    AR -.->|Container Images| Api
    ETL["Admin / ETL Pipeline"] -->|IAP SSH Tunnel 35.235.240.0/20| VM
```

## Environment setup

Copy `.env.example` to `.env` and fill in values. Required for Docker Compose, local runs, ETL, and the AI Assistant (`GEMINI_API_KEY`).

## AI Assistant

In-app chat (**AI Assistant** page) that answers fleet questions using live API data via Gemini function calling.

### Features
- Natural-language queries about vehicles, trips, pings, parking areas, road segments, and statistics.
- Answers only Car Tracking project topics; refuses out-of-scope questions before calling the model.
- Protected with server-side per-IP 2-hour cooldown limits (`15` queries / 2h) and per-container minute/day rate limits for the public demo.

### Configuration (`.env`)
| Variable | Description |
|----------|-------------|
| `AI_ASSISTANT_ENABLED` | `true` (default) or `false` to disable the assistant |
| `GEMINI_API_KEY` | Gemini API key (required when enabled) |
| `GEMINI_MODEL` | Model name (default `gemini-3.5-flash-lite`) |
| `API_BASE_URL` | Internal or Cloud Run API URL |
| `PUBLIC_API_BASE_URL` | Optional public API URL override for tools |
| `AI_RATE_LIMIT_PER_MIN` | Max global requests/min per container (default `10`) |
| `AI_RATE_LIMIT_PER_DAY` | Max global requests/day per container (default `200`) |
| `AI_USER_MAX_REQUESTS` | Max requests per client IP per window (default `15`) |
| `AI_USER_WINDOW_SECONDS` | Per-IP rate limit window in seconds (default `7200` = 2h) |

In Docker Compose, the `web` service receives `GEMINI_API_KEY`, `GEMINI_MODEL`, and `AI_ASSISTANT_ENABLED` from `.env`.

### Architecture
- **`web_application/pages/7_AI_Assistant.py`** — Streamlit chat UI (login required, session limits & cooldown).
- **`web_application/services/ai_client.py`** — Gemini (`google-genai`) function-calling orchestration, scope validation, and rate limiting.
- **`web_application/services/fleet_tools.py`** — GET request execution against the REST API.
- **`web_application/services/fleet_mcp_server.py`** — Optional stdio MCP server exposing the same tools for local MCP clients.

## Database Credentials

Configure database access via environment variables (or Secret Manager + IAP tunnel in production; see [deploy.md](deploy.md)). Copy `.env.example` to `.env` and set `DB_HOST`, `DB_NAME`, `DB_USER`, and `DB_PASSWORD`.

- **Host:** see `DB_HOST` in your `.env` (or VM private IP via Direct VPC egress)
- **Database / User / Password:** see `.env`
- **Port:** `5432`

## API Base URL
https://cartracking-api-ggyctp2uqq-ue.a.run.app

## Web Application URL
https://cartracking-web-ggyctp2uqq-ue.a.run.app

## API Documentation
Interactive Swagger docs available at:
https://cartracking-api-ggyctp2uqq-ue.a.run.app/docs

## Base Path
All endpoints are prefixed with `/api/v1`

## Endpoints Summary

### Vehicles
| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/v1/vehicles` | Create a vehicle |
| GET | `/api/v1/vehicles` | List vehicles (paginated, filterable) |
| GET | `/api/v1/vehicles/{vehicle_id}` | Get vehicle by ID |
| PUT | `/api/v1/vehicles/{vehicle_id}` | Update vehicle (partial or full) |
| DELETE | `/api/v1/vehicles/{vehicle_id}` | Delete vehicle |
| GET | `/api/v1/vehicles/{vehicle_id}/current-location` | Get most recent location |
| GET | `/api/v1/vehicles/{vehicle_id}/pings` | Get pings for a vehicle |
| GET | `/api/v1/vehicles/{vehicle_id}/trips` | Get trips for a vehicle |
| GET | `/api/v1/vehicles/{vehicle_id}/breadcrumb` | Get vehicle route (breadcrumb) for a time range |

### Road Segments
| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/v1/road-segments` | Create a road segment |
| GET | `/api/v1/road-segments` | List road segments (filterable by name, speed, bbox) |
| GET | `/api/v1/road-segments/map` | List road segments for map display (GeoJSON, filterable) |
| GET | `/api/v1/road-segments/{road_id}` | Get road segment by ID |
| PUT | `/api/v1/road-segments/{road_id}` | Update road segment |
| DELETE | `/api/v1/road-segments/{road_id}` | Delete road segment |

### Parking Areas
| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/v1/parking-areas` | Create a parking area |
| GET | `/api/v1/parking-areas` | List parking areas (filterable by name, bbox) |
| GET | `/api/v1/parking-areas/map` | List parking areas for map display (GeoJSON, filterable) |
| GET | `/api/v1/parking-areas/{parking_area_id}` | Get parking area by ID |
| PUT | `/api/v1/parking-areas/{parking_area_id}` | Update parking area |
| DELETE | `/api/v1/parking-areas/{parking_area_id}` | Delete parking area |

### Location Pings
| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/v1/location-pings` | Create a location ping |
| GET | `/api/v1/location-pings` | List pings (filterable by vehicle, time range, bbox) |
| GET | `/api/v1/location-pings/latest` | Get latest ping per vehicle (filterable by bbox) |
| GET | `/api/v1/location-pings/{ping_id}` | Get ping by ID |
| PUT | `/api/v1/location-pings/{ping_id}` | Update ping |
| DELETE | `/api/v1/location-pings/{ping_id}` | Delete ping |

### Trips
| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/v1/trips` | Create a trip |
| GET | `/api/v1/trips` | List trips (filterable by vehicle, time range) |
| GET | `/api/v1/trips/{trip_id}` | Get trip by ID |
| PUT | `/api/v1/trips/{trip_id}` | Update trip |
| DELETE | `/api/v1/trips/{trip_id}` | Delete trip |

### Users
| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/v1/users/signup` | Register a new user |
| POST | `/api/v1/users/login` | Authenticate user |

### Stats
| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/v1/stats/pings-per-day` | Get ping count per day (filterable by time range) |

## Technical Stack
- **Framework:** FastAPI
- **Database:** PostgreSQL 17 + PostGIS
- **Driver:** psycopg2
- **Hosting:** Google Cloud Run + Compute Engine (`us-east1`)
- **Architecture:** Handler/DAO pattern (MVC)
- **Geometry:** GeoJSON (Point, LineString, Polygon) — SRID 4326
- **API Docs:** Swagger/OpenAPI (`/docs`)

### Web Application
- **Framework:** Streamlit
- **Maps:** Folium + streamlit-folium
- **Charts:** Plotly
- **HTTP Client:** requests
- **Data:** pandas
- **AI Assistant:** Gemini API (`google-genai`) + local MCP (`mcp`)
- **Env:** python-dotenv

### ETL
- **Pipeline:** Python (extract / transform / load)
- **Libraries:** pandas, pyarrow, tqdm

### DevOps
- **Containerization:** Docker + Docker Compose
- **Services:** postgres (`e2-micro`), api (Cloud Run), web (Cloud Run)
- **Hosting:** Google Cloud Platform (`deploy.md`)
- **Python:** 3.11
