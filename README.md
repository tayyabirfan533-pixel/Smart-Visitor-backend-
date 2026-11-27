# Smart Visitor & Facility Management System (FastAPI Backend)

## Tech Stack
- **Framework:** FastAPI + Uvicorn
- **Database:** PostgreSQL (`DATABASE_URL` supported automatically) with SQLite local fallback
- **Auth:** JWT (`python-jose` + `bcrypt`) with `Admin`, `Receptionist`, and `Employee` roles
- **QR Pass:** Base64 PNG QR code generation per visitor (`qrcode` + `Pillow`)
- **Real-Time:** Native FastAPI WebSockets (`/ws/reception` and `/ws/user_{id}`)

## Railway Deployment Instructions
1. Upload all root files (`main.py`, `models.py`, `database.py`, `auth.py`, `requirements.txt`, `Procfile`, `README.md`) to your GitHub repo root.
2. Create a new project on **Railway** from your GitHub repo.
3. Add a **PostgreSQL** service in the same Railway project and link `DATABASE_URL` to your FastAPI service.
4. Set `JWT_SECRET` in Railway Variables (optional, fallback secret included).
5. Railway automatically detects `Procfile` and runs:
   `uvicorn main:app --host 0.0.0.0 --port ${PORT:-8000}`

## Pre-Seeded Test Credentials
- **Admin:** `admin@facility.com` / `admin123`
- **Receptionist:** `reception@facility.com` / `reception123`
- **Employee:** `employee@facility.com` / `employee123`

## Interactive API Docs
Once running, open `/docs` (Swagger UI) for testing all REST endpoints.
