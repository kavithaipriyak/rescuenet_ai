# RescueNet AI — Member 1 Backend: Local Setup & Run Guide

## Prerequisites

| Tool | Version |
|------|---------|
| Python | 3.11 or 3.12 |
| Docker + Docker Compose | 24+ |
| pip | latest |

---

## 1. Install Python dependencies

```bash
pip install -r requirements.txt
```

---

## 2. Start PostgreSQL (Docker)

```bash
docker-compose up -d postgres
```

Verify it's ready:
```bash
docker-compose ps
# postgres should show: "healthy"
```

---

## 3. Configure environment

```bash
# Windows
copy .env.example .env

# Mac/Linux
cp .env.example .env
```

Edit `.env` if your Postgres credentials differ. The defaults match `docker-compose.yml`.

---

## 4. Apply database migrations

```bash
alembic upgrade head
```

This creates all 10 tables in the `rescuenet` database.

---

## 5. Start the FastAPI server

```bash
uvicorn backend.main:app --reload --host 0.0.0.0 --port 8000
```

The server will:
- Connect to PostgreSQL and verify all tables exist
- Initialise all three AI agents (FoodAnalysis, Matching, Notification)
- Register 20 API routes

---

## 6. Verify startup

Open in your browser:
- **API Docs (Swagger UI):** http://localhost:8000/docs
- **ReDoc:**                  http://localhost:8000/redoc
- **Health probe:**           http://localhost:8000/

---

## 7. Member 1 API endpoints

### Food Intake

| Method | Path | Description |
|--------|------|-------------|
| POST | `/api/v1/restaurant` | Register a restaurant |
| GET  | `/api/v1/restaurant/{id}` | Get restaurant by ID |
| GET  | `/api/v1/restaurant` | List restaurants |
| **POST** | **`/api/v1/donation`** | **Submit food donation + auto safety check** |
| **GET**  | **`/api/v1/donation/{id}`** | **Get donation record by ID** |
| GET  | `/api/v1/donation` | List donations |

### Food Safety

| Method | Path | Description |
|--------|------|-------------|
| **POST** | **`/api/v1/food-safety`** | **Run FoodAnalysisAgent on a donation** |
| POST | `/api/v1/food-safety/analyze` | Ad-hoc analysis (no DB required) |
| GET  | `/api/v1/food-safety/{id}` | Get safety result for a donation |

### Demand Prediction

| Method | Path | Description |
|--------|------|-------------|
| **POST** | **`/api/v1/predict-demand`** | **Run demand prediction for a donation** |
| GET  | `/api/v1/predict-demand/{id}` | Get latest prediction for a donation |
| GET  | `/api/v1/predict-demand` | List predictions |

### Authentication

| Method | Path | Description |
|--------|------|-------------|
| POST | `/api/v1/auth/register` | Create account |
| POST | `/api/v1/auth/login` | Login (returns JWT) |
| POST | `/api/v1/auth/refresh` | Refresh access token |
| GET  | `/api/v1/auth/me` | Current user |
| POST | `/api/v1/auth/donate` | Authenticated donation (orchestrates + persists) |

---

## 8. Quick smoke test (PowerShell)

```powershell
$BASE = "http://localhost:8000"

# 1. Health
Invoke-RestMethod "$BASE/"

# 2. Register a restaurant
$r = Invoke-RestMethod "$BASE/api/v1/restaurant" -Method POST -ContentType "application/json" `
  -Body '{"name":"Test Kitchen","email":"kitchen@test.com","city":"Chennai","latitude":13.08,"longitude":80.27}'
$restaurantId = $r.id

# 3. Submit a food donation (triggers FoodAnalysisAgent automatically)
$d = Invoke-RestMethod "$BASE/api/v1/donation" -Method POST -ContentType "application/json" `
  -Body "{`"food_name`":`"Dal Makhani`",`"description`":`"Fresh cooked lentils`",`"quantity_kg`":5.0,`"pickup_lat`":13.08,`"pickup_lon`":80.27,`"run_safety_check`":true}"
$donationId = $d.id
Write-Host "Donation: $donationId  Safety: $($d.safety_rating)"

# 4. Get donation by ID
Invoke-RestMethod "$BASE/api/v1/donation/$donationId"

# 5. Run food safety check
Invoke-RestMethod "$BASE/api/v1/food-safety" -Method POST -ContentType "application/json" `
  -Body "{`"donation_id`":`"$donationId`"}"

# 6. Run demand prediction
Invoke-RestMethod "$BASE/api/v1/predict-demand" -Method POST -ContentType "application/json" `
  -Body "{`"donation_id`":`"$donationId`",`"city`":`"Chennai`"}"

# 7. Register a user
Invoke-RestMethod "$BASE/api/v1/auth/register" -Method POST -ContentType "application/json" `
  -Body '{"name":"Test Donor","email":"donor@test.com","password":"Str0ng!Pass","role":"DONOR"}'
```

---

## 9. Reset the database

```bash
alembic downgrade base   # drop all tables
alembic upgrade head     # recreate from scratch
```

---

## 10. PgAdmin (optional GUI)

```bash
docker-compose --profile tools up -d pgadmin
```

Open http://localhost:5050 — login: `admin@rescuenet.ai` / `admin123`
Add a server: host=`postgres`, port=`5432`, user=`rescuenet`, pass=`rescuenet123`
