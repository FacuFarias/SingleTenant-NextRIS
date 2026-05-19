# SingleTenant-NextRIS

Monorepo for NextRIS Medical Imaging System — Single Tenant deployment.

## Structure

```
SingleTenant-NextRIS/
├── backend/    # Flask API + SQLAlchemy + PostgreSQL
└── frontend/   # React 19 + Vite 7 + TypeScript
```

## Backend

Flask-based REST API serving on port 5001.

```bash
cd backend
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python run.py
```

## Frontend

React + Vite application serving on port 5173.

```bash
cd frontend
npm install
npm run dev
```

## Environment Variables

### Backend (`backend/.env`)
- `DB_USER`, `DB_PASS`, `DB_HOST`, `DB_PORT`, `DB_NAME` — PostgreSQL connection
- `JWT_SECRET_KEY` — JWT signing key
- `DEBUG` — Set `True` for debug mode

### Frontend (`frontend/.env`)
- `VITE_API_URL` — API base path (default: `/api`)
