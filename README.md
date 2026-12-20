# MPPSC exam practice

The local bank covers GS1 from 2017 through 2026 and CSAT from 2024 and 2025. It contains 1,186 scorable items. Use the dashboard for year, subject, topic, custom and timed mock practice. Topic counts describe the imported papers. Available counts exclude questions already assigned to the signed-in user.

## Run on Windows

If the Python environment is already set up, run **npm run dev** from the project root to start FastAPI at http://localhost:8000. Press Ctrl+C to stop the server. The npm shortcut uses the existing Windows virtual environment. For a first-time setup, install the Python dependencies below.

Use Python 3.10 or newer. Create a local .env from .env.example with DATABASE_URL=sqlite:///./data/sql_app.db and a unique SECRET_KEY. Configure GEMINI_API_KEY and GROQ_API_KEY for online features. Never commit credentials.

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

Open http://localhost:8000 and register or sign in. On a fresh empty SQLite database only, run `.venv\Scripts\python.exe scripts/restore_bank.py` to load data/answer_key.json. The export contains answers, so keep it outside the static folder.

Registration requires email OTP verification. Sign-in uses email and password; users who forget their password can request a reset code from the login page. A successful password reset invalidates existing sessions.

## MongoDB Atlas

Set `MONGODB_URI` and `MONGODB_DATABASE=mpburst` in the private .env file. Give the database user read/write access to that database and allow the server IP in the Atlas project. Use an empty destination database. The local SQLite file remains available as a pre-migration backup.

Stop the server before migration. With `MONGODB_MIGRATION_PENDING=1`, running `npm.cmd run dev` tries the import before starting the web app. If the initial connection fails, the app keeps using SQLite. To run the migration explicitly, use `npm.cmd run db:migrate` with the server stopped. Only a verified copy enables `DB_BACKEND=mongodb`. The migration refuses to overwrite differing records. Check `/api/health` for the active backend. After activation, MongoDB outages return an error to prevent divergent local writes.

The web app stores accounts, hashed login challenges, questions, schedules, sessions and answers in MongoDB. Progress is calculated from submitted answers. Expired login challenges are omitted once their hourly limit window has passed. The PDF and key preparation scripts still work against the local SQLite source. For offline integration tests install `mongomock` in the virtual environment and run `.venv\Scripts\python.exe -m unittest scripts.test_mongo`.

## Timing and results

Practice allows 72 seconds per question. A single paper has 100 questions in 120 minutes. The full mock runs GS1 and CSAT consecutively with separate 120-minute limits. Submitting GS1 starts CSAT. The server enforces deadlines and saves selections as you go. Review, the JSON key and the AI tutor unlock after submission.

All modes use +3 for correct, −1 for incorrect and 0 for skipped answers. Multiple letters in a key mean any listed letter earns credit. The app excludes deleted entries. The total is a practice score, not a selection or qualification result.

## Sources and maintenance

- data/key_sources.json lists the reference PDFs. data/booklets.json encodes keyed answers in booklet order. scripts/import_keys.py expands special symbols for multi-answer questions and handles removed items. The 2017 source is a solved paper. The 2019, 2022 and 2025 keys are provisional. Explanations are AI-written study notes and may contain errors.
- CSAT scans came from Sanskriti IAS for [2024](https://www.sanskritiias.com/uploaded_files/pdf/Mppsc_Prelims_2024-_Previous_Years_Question_%28paper-2%29.pdf) and [2025](https://www.sanskritiias.com/uploaded_files/pdf/Mppsc_Prelims_2025-_Previous_Years_Question_%28paper-2%29.pdf). scripts/render_figures.py renders the diagram regions.
- For new papers use data/pyq_raw/YYYY-GS1.pdf or YYYY-CSAT.pdf. scripts/ingest_pdfs.py sends PDFs to Gemini and caches numbered results in data/extraction. Check the booklet and printed numbering before adding a matching key. The bundled key import and corrections are specific to these papers.
- scripts/verify_answers.py uses Gemini Search for unkeyed questions. The --references option instead uses Groq with Wikipedia excerpts. scripts/explain_keys.py fills missing English and Hindi notes from sourced options. These scripts make external requests and refresh the answer export. Review source matches and explanations before relying on them.
- scripts/complete_bank.py applies the bundled bilingual corrections and recalculates submitted scores. Avoid running maintenance scripts concurrently against the same database.
