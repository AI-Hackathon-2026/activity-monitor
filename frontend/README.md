# Classroom uploader

Run the backend from `manager`, with its MongoDB and S3 environment variables:

```bash
uv run --env-file .env python -m src.app
```

From the repository root, start the frontend:

```bash
python3 frontend/serve.py
```

Open http://localhost:3000. No frontend packages or build step are needed.
Use `--backend http://127.0.0.1:8000 --port 3000` to customize the local proxy.
The server binds to loopback and is intended for local development.

The uploader calculates a Base64 SHA-256 checksum, requests an upload link via
`POST /api/v1/uploads/` with an `Idempotency-Key`, then uploads raw bytes directly
to the returned URL with its signed headers. Weeks must be between 1 and 17.
It does not call any completion endpoint. Browse is available at `/browse.html`. It loads class names and class-specific weeks, lists files, and requests a fresh presigned download URL when a filename is clicked.

## Browser access to storage

The storage endpoint used to sign URLs must be reachable from the browser.
For local development use `http://localhost:8333`, not a Docker service name.
Configure the bucket CORS policy to allow the frontend origin. For example,
using AWS CLI with credentials for the storage service:

```bash
AWS_ACCESS_KEY_ID="$S3_ACCESS_KEY" AWS_SECRET_ACCESS_KEY="$S3_SECRET_KEY" \
  aws --endpoint-url http://localhost:8333 s3api put-bucket-cors \
  --bucket ovs-documents --cors-configuration file://frontend/cors.json
```

The API uses the local frontend proxy, so API CORS is not needed for this setup.
The S3 PUT goes directly from the browser to storage and requires bucket CORS.
For remote deployment use HTTPS, a browser-reachable storage hostname, and
update the CORS origins and nginx policy accordingly.

## Docker

From the repository root run `docker compose up --build -d` with credentials in
root `.env`. Open http://localhost:3000. nginx forwards `/api/` to the backend
container; storage initialization configures browser CORS automatically. See the
root README for the full setup. `serve.py` remains available for optional host
Python development, but is not used by Compose.

## Browse API

- `GET /api/v1/classes/` returns `{ "class_names": [...] }`.
- `GET /api/v1/weeks/?class_name=...` returns `{ "weeks": [...] }`.
- `GET /api/v1/files/?class_name=...&week=...` returns filenames.
- `GET /api/v1/files/download?class_name=...&week=...&filename=...` returns `download_url`.

Classes, weeks, and files are listed only from MongoDB records with status `stored`. Pending and expired uploads stay hidden until successful finalization marks them stored. Downloads use browser navigation to S3 and require no extra S3 GET CORS policy.
