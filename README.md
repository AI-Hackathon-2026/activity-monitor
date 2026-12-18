# Classroom files

FastAPI and MongoDB manage file metadata; SeaweedFS stores the bytes. A small
HTML/JavaScript frontend uploads files and browses finalized files by class and week.

## Run with Docker Compose

From this repository root:

```bash
cp .env.example .env
# Set MONGO_PASSWORD, S3_ACCESS_KEY, and S3_SECRET_KEY in .env.
docker compose up --build -d
```

If `.env` already exists, keep it: do not overwrite existing credentials. This
workspace already has a root `.env` populated from the former `manager/.env`.
Compose reads root `.env`; changes to `manager/.env` do not affect containers.
On an existing MongoDB/SeaweedFS volume, use the credentials already configured
for that volume. Changing initialization variables is not a user migration.

Stop any old terminal-run backend/frontend before starting Compose on the same
ports. Docker runs both application services; no Python or frontend tools are
needed on the host for normal use.

| Service | Address |
| --- | --- |
| Frontend | http://localhost:3000 |
| Browse | http://localhost:3000/browse.html |
| Backend API / Locust target | http://localhost:8000 |
| OpenAPI docs | http://localhost:8000/docs |
| S3 API | http://localhost:8333 |
| Mongo Express | http://localhost:8081 |

`BACKEND_PORT` and `FRONTEND_PORT` in root `.env` override the app ports.
`storage-init` waits for SeaweedFS, ensures the bucket exists, and configures
browser upload CORS for the chosen frontend port. It exits successfully after
setup; it is not a long-running service. The backend waits for this job and
MongoDB. The frontend waits for the backend healthcheck.

```bash
docker compose ps -a
docker compose logs -f backend frontend
docker compose up --build -d  # rebuild after code changes
docker compose down
```

Named volumes preserve MongoDB records and S3 files. `docker compose down -v`
removes those volumes and their data.

## S3 addresses

Inside Docker, the backend contacts `http://object-storage:8333` for S3 metadata
and verification requests. It uses `S3_PUBLIC_ENDPOINT` (default
`http://localhost:8333`) only to sign browser-reachable upload/download URLs.
The SDK must sign the final hostname: do not rewrite a signed URL afterward.

The default stack is for this computer and binds exposed services to loopback.
For remote clients configure HTTPS and a reachable S3 public endpoint, and update
frontend CSP and allowed CORS origins accordingly. No application authentication
or TLS was added by this Compose migration.

## Upload behavior

The uploader sends bytes directly to S3 using the signed headers. Its current
flow does not call completion. Browsing shows only `stored` records, so a client
must call `POST /api/v1/uploads/complete` after the upload to make a file visible.
The Locust write task performs the whole flow including completion.

## Load testing from the console

Locust stays outside Compose:

```bash
cd manager
uv run locust -f load_testing/locustfile.py --host http://localhost:8000 --tags write
# Or use --tags read to scan existing stored files by class and week.
```

The write task generates real 1 KiB Markdown files. Load-test data persists in
the same volumes as other files.

## Tests

```bash
cd manager
uv run python -m unittest discover -s tests -v
```

## Structure

- `manager/`: backend source, locked dependencies, tests, and backend Dockerfile.
- `frontend/`: uploader and browser pages, nginx config, and frontend Dockerfile.
- `compose.yaml`: application, database, storage, and storage-setup services.
- `.env.example`: root Compose environment template; real `.env` is ignored.
