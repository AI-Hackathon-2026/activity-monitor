# Classroom files

A small file-sharing app: choose a class and week, upload a teacher assignment or a named student submission, and download either.

For the proposed production API and guidance on implementing the backend yourself, see [Backend implementation guide](docs/backend-guide.md). It describes a future contract; the differences from this starter are listed in the guide.

## Run

```sh
cp .env.example .env
docker compose up --build -d
```

Open http://localhost:8080. RustFS's console is at http://localhost:9001; use the S3 credentials in `.env`.

```sh
docker compose logs -f backend
docker compose down
```

MongoDB and RustFS use named volumes, so stopping the stack preserves files. `docker compose down -v` deletes all data.

## Structure

- `frontend/`: plain HTML, CSS, JavaScript; Nginx serves the page and proxies `/api`.
- `backend/`: FastAPI, PyMongo, and boto3. Interactive API docs: http://localhost:8080/api/docs.
- `db`: MongoDB for metadata. No multi-document transactions are needed.
- `s3`: private, versioned RustFS bucket for file contents.

The backend is organized into small modules:

- `app.py`: FastAPI setup and shared error handling.
- `routes.py`: HTTP endpoints and query validation.
- `schemas.py`: upload request validation.
- `services.py`: upload, finalization, listing, and download logic.
- `storage.py`: MongoDB/S3 clients, startup, shutdown, and health checks.
- `config.py`: environment settings.

## Upload consistency

1. `POST /api/uploads` validates metadata, inserts a pending document, and returns a 15-minute presigned PUT URL.
2. The browser uploads directly to RustFS under a generated key.
3. `POST /api/uploads/{id}/complete` checks the stored size and atomically marks the document ready, recording the exact object version.
4. Listings and downloads only include ready documents. Downloads use five-minute signed URLs pinned to that version.

Finalization is idempotent. If its response is lost, the browser can retry without creating another submission. Reusing the upload URL cannot replace the published version. The database and object store do not share an atomic transaction; a failed or abandoned upload stays pending and hidden. Pending records and unused object versions need periodic cleanup; this starter does not run a cleanup worker. Browser retry state lasts until the page reloads.

The API limits declared file size, binds the upload URL to that content length, and verifies stored size before publication. Rate limits and per-user quotas are still needed to prevent repeated uploads from exhausting storage.

## Deployment scope

This is a local, production-shaped starter, not a highly available deployment. The database is a single MongoDB instance, and all containers run on one host. The teacher checkbox labels files; it does not authenticate anyone. Anyone who can reach the app can list and download submissions and upload assignments.

Before public deployment, add authentication and class authorization, TLS, backups and upload quotas; use least-privilege storage/database credentials instead of the local administrative accounts. Pin reviewed image digests and dependencies for your release. The S3 provider uses the official RustFS image; the application talks to its S3-compatible API.

If changing ports or hostnames, update `FRONTEND_ORIGIN`, `S3_PUBLIC_ENDPOINT`, and the frontend's `connect-src` policy in `frontend/nginx.conf`. The S3 public endpoint must be reachable by the browser; `http://s3:9000` is internal to Compose. `FRONTEND_ORIGIN` controls RustFS's upload CORS setting.

## Verify

With the stack running, execute `python3 -m unittest discover -s tests -v`. The integration tests exercise real MongoDB and RustFS, including retries, rejected uploads, and immutable downloads. They create a unique test class and leave its small files in storage.
