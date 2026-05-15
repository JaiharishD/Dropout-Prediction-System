# Deployment

This app is ready to deploy as a single Flask service. The frontend is served by `backend/app.py`, so you do not need a separate static frontend host.

## Recommended Host

Use a Python web service host such as Render, Railway, or a VPS.

## Build Command

```bash
pip install -r backend/requirements.txt
```

## Start Command

```bash
gunicorn backend.app:app
```

The included `Procfile` uses the same command.

## Required Environment Variables

Set these in your hosting dashboard:

```env
FLASK_SECRET_KEY=use-a-long-random-secret
SUPABASE_URL=https://YOUR_PROJECT_ID.supabase.co
SUPABASE_SERVICE_ROLE_KEY=YOUR_SERVICE_ROLE_KEY
```

Optional SMS variables:

```env
TWILIO_ACCOUNT_SID=...
TWILIO_AUTH_TOKEN=...
TWILIO_FROM_PHONE=...
```

## Before Deploying

1. Run the SQL schema from `README.md` in Supabase.
2. Add the environment variables above to the hosting service.
3. Deploy from the repository root.
4. Open `/login` and sign in with the seeded admin account.

Do not upload or commit `.env`; it is local only.
