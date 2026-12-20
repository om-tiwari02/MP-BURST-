# MP BURST deployment

## Before public launch

Replace the MongoDB password, Groq API key and Gmail app password previously shared in chat in their provider consoles. Update the host's secret environment variables; never put credentials in a Docker image or source control. Generate a private SECRET_KEY locally (for example `python -c "import secrets; print(secrets.token_urlsafe(48))"`). Changing it signs everyone out and invalidates pending email codes.

Required environment variables:

```
DB_BACKEND=mongodb
MONGODB_URI=<new Atlas connection string>
MONGODB_DATABASE=mpburst
SECRET_KEY=<private random value>
APP_BASE_URL=https://your-domain.example
SMTP_USER=<sender address>
SMTP_PASSWORD=<new Gmail app password>
GROQ_API_KEY=<new key>
ACCESS_TOKEN_EXPIRE_MINUTES=720
FORWARDED_ALLOW_IPS=127.0.0.1
PORT=8000
```

Only trust the actual reverse proxy IP/network in FORWARDED_ALLOW_IPS. Do not use `*` for an exposed app port. Configure HTTPS at the host/reverse proxy, preserve Host and forward X-Forwarded-Proto. Restrict direct access to the backend port. APP_BASE_URL must match the browser's HTTPS origin. Requests that change data require that origin. Production cookies are Secure and HttpOnly. Logout revokes all existing sessions for that user; sessions expire after 12 hours by default.

## Run

Use Python 3.12. Install with `pip install -r requirements.lock`, then run `python -m scripts.serve`. On the existing Windows checkout, `npm start` uses its virtual environment. The production entry point uses no reload and one worker with the scheduler enabled. Run it under your host's restart policy. A Dockerfile is included; build with `docker build -t mpburst .` and supply secrets at runtime. The Docker build still needs verification on the deployment host.

Set APP_ENV=development for local `npm run dev`. On Vercel Hobby, the included cron is configured to run once per day at 00:00 UTC; Hobby may invoke it anywhere within that hour. This keeps deployment within the plan limit, but does not reliably start a practice test at its scheduled time. For tests to start close to the chosen time, upgrade to a plan that allows more frequent cron runs or host the app on a persistent service with its scheduler enabled. Do not run production against a disposable SQLite file. Existing import/answer-enrichment scripts still target local SQL; do not use them as cloud updates. Import on a separate staging copy and explicitly migrate/validate data before replacing a production bank.

## Scheduling behavior

The persistent server checks confirmed schedules every five seconds. On Vercel Hobby, the authenticated cron function checks once per day and may run at any time within its scheduled hour. As a result, Vercel Hobby does not meet the planner's scheduled-start behavior. A test's timer uses its saved due time once a session is created; missed tests are recorded as completed when their time has elapsed. Unconfirmed drafts never start. A genuinely active exam defers another schedule until it finishes. Any visible app page can open a running scheduled exam; a closed browser cannot be opened remotely.

## Verification and operations

Run `python -m unittest scripts.test_planner scripts.test_otp scripts.test_progress scripts.test_retest scripts.test_mongo scripts.test_security` against isolated test stores. `python -m scripts.check_services` checks Atlas, SMTP authentication (without sending mail), and one short Groq response. SMTP authentication does not prove inbox delivery: complete registration and password reset with a staging test account before launch.

`python -m scripts.check_mongo_live` creates a uniquely named temporary Atlas database, checks concurrent scheduled starts and transaction rollback, and removes that database. It does not write to the app database. The current validation passed: four simultaneous starts produced exactly one session and two attempts. Existing sessions created before the new issued-at requirement need to sign in again.

Monitor `/api/health` through the public HTTPS endpoint and restart the service on failure. Application logs record request status/duration and sanitized provider/scheduler failures, without passwords, tokens, OTPs, or provider response bodies. Set alerts for repeated 5xx responses and scheduler failures. Configure log retention on the host. Exercise concurrent test submission, autosave and scheduled starts against a separate Atlas staging database; offline Mongo tests do not emulate transactions.

Enable Atlas backups appropriate to the deployment tier, choose retention and restore targets, and test restoring to a separate staging database before launch. Keep the current database intact. Confirm restored user, question, attempt and schedule counts, then sign in and review a saved exam. Do not consider backups verified until that restore drill succeeds.

Session protections follow [OWASP session management guidance](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html). Production startup follows the no-reload model in [Uvicorn deployment guidance](https://www.uvicorn.org/deployment/).
