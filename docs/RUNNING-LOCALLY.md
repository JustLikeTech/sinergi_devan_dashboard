# Running Sawahku on this PC

This guide covers starting, opening and checking the Sawahku website and its database on Devan's Windows PC.
Run every command in a PowerShell terminal, for example the VS Code terminal opened in the `sinergi_devan` folder.

## What runs where

| Part | Where | Notes |
|---|---|---|
| PostgreSQL 16 (portable) | `E:\tools\pgsql16`, data in `E:\pgdata\sawahku` | Port 5432, database `sawahku` (tests use `sawahku_test`) |
| Website and API (FastAPI) | `backend/`, Python venv in `backend/venv` | http://127.0.0.1:8000 |
| Analysis worker | `backend/app/worker.py` | Processes the photo analysis queue |
| Frontend | `frontend/app` (pages) and `frontend/public` (CSS, JS) | Served by the backend; no build step |

Passwords and connection strings live in `backend/.env`. Never commit that file or paste its contents anywhere.

`ALLOWED_ORIGINS` is `[]` (same origin only). Open the site at the backend address, not through VS Code Live Server on another port: a request from another origin is refused with `bad_origin`. Only a cross-origin client needs to list its origin there.

## 1. Start everything (after a PC restart)

1. Start PostgreSQL. This is safe to run when it is already running.

   ```powershell
   .\scripts\pg-start.ps1
   ```

2. Start the website. Leave this terminal open. The server stops when you close the terminal or press Ctrl+C.

   ```powershell
   cd backend
   venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
   ```

   If it says the port is already in use, a server is already running, so just open the site.

3. Optional: start the analysis worker in a second terminal. Without it, uploaded photos stay at "Menunggu antrean".

   ```powershell
   cd backend
   venv\Scripts\python -m app.worker
   ```

   To process the queue once and exit, run `venv\Scripts\python -m app.worker --once`.

The server does not reload when the code changes. After you change Python code, stop the server with Ctrl+C and start it again.
Changes to HTML, CSS or JS only need a browser refresh. If the browser still shows the old version, press Ctrl+F5.

## 2. Check the frontend

Open http://127.0.0.1:8000 in a browser and log in.

| Page | URL |
|---|---|
| Home (public) | http://127.0.0.1:8000/ |
| Dasbor | http://127.0.0.1:8000/app/dasbor |
| Lahan & Petak | http://127.0.0.1:8000/app/lahan |
| Unggah Foto Drone | http://127.0.0.1:8000/app/unggah |
| Riwayat Analisis | http://127.0.0.1:8000/app/analisis |
| Hasil Analisis | http://127.0.0.1:8000/app/analisis/{id} |
| Kelompok Tani | http://127.0.0.1:8000/app/kelompok |
| Profil & Pengaturan | http://127.0.0.1:8000/app/profil |

The API docs are at http://127.0.0.1:8000/docs.

To see both modes, use the Amatir / Profesional switch at the top of the app.

### Accounts

- To get a normal account, register on the site.
- To create an admin account, run:

  ```powershell
  cd backend
  venv\Scripts\python -m app.cli create-admin
  ```

- To load sample drone photos for a user, run the command below. Add `--analyze` to queue an analysis for each photo.

  ```powershell
  cd backend
  venv\Scripts\python -m app.cli load-samples <folder> --user <username>
  ```

## 3. Check the database

### With psql (already installed)

```powershell
E:\tools\pgsql16\bin\psql.exe -h localhost -U sawahku_owner -d sawahku
```

psql asks for a password. Use the password on the `sawahku_owner` DATABASE_URL line in `backend/.env`.

Useful commands inside psql:

| Command | What it does |
|---|---|
| `\dt` | Lists the tables |
| `\d fields` | Shows the columns of a table |
| `SELECT id, username, role FROM users;` | Lists the accounts |
| `SELECT id, name FROM fields;` | Lists the fields (lahan) |
| `SELECT id, status, field_id, queued_at FROM ndvi_analyses ORDER BY id DESC LIMIT 10;` | Shows the latest analyses |
| `\q` | Quits psql |

Use psql only to read data. To change data, use the website or `app.cli`, so that the app's rules and audit log still apply.

### With a VS Code extension (optional)

Install the "PostgreSQL" extension by Microsoft, or "SQLTools" with its PostgreSQL driver. Then add a connection with these settings:

- Host `localhost`, port `5432`
- Database `sawahku`
- User `sawahku_owner`, with the password from `backend/.env`

## 4. Run the tests

```powershell
cd backend
venv\Scripts\python -m pytest -q
```

```powershell
cd frontend
node --test
node_modules\.bin\eslint .
```

The backend tests use the `sawahku_test` database, so PostgreSQL must be running.

## 5. Stop everything

- To stop the website and the worker, press Ctrl+C in their terminals.
- To stop PostgreSQL, run:

  ```powershell
  .\scripts\pg-stop.ps1
  ```

## Troubleshooting

| Problem | Fix |
|---|---|
| Site does not open | Make sure the server terminal is running. If it is not, start it (step 1.2). |
| "connection refused" to the database | Run `.\scripts\pg-start.ps1`. The PostgreSQL log is `E:\pgdata\log.txt`. |
| Photo stays at "Menunggu antrean" | Start the worker (step 1.3). |
| Old CSS or JS in the browser | Press Ctrl+F5. |
| Page asks to log in again | The session expired. Log in again. |
