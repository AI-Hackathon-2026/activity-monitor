# Backend implementation guide and proposed API

Status: the direct-to-S3 upload flow is selected. The detailed contract below is a proposal for review, not a description of features already implemented. No backend implementation is included in this document.

The goal is a small app with predictable production behavior: upload teacher assignments or named student submissions for a class and week, list them, and download them.

## 1. Architecture and responsibilities

```text
Browser ── JSON requests ──> Nginx ──> Backend ──> MongoDB
   │                                    │
   └──── file upload / download ──> S3 <─┘
                                        ↑
                                Recovery worker
```

- **Frontend:** collects input, computes a checksum, requests an upload URL, sends bytes to S3, calls finalization, and displays status. It can disappear at any point.
- **Backend:** authenticates and authorizes requests, validates metadata, allocates object keys, signs URLs, verifies stored objects, and decides when a file becomes visible.
- **MongoDB:** stores upload state, ownership, file metadata, and the reference to the published object version.
- **S3 provider:** stores file bytes in a private, versioned bucket. RustFS is the local provider; verify the required S3 behavior against the provider used in deployment.
- **Recovery worker:** retries unfinished work and removes abandoned objects. It uses the same verification and state-transition logic as the API.

The bucket is created during deployment, once per environment. A request to “create an upload” allocates a unique object inside that bucket. It does not create a bucket per file. The browser never receives storage credentials or permission to list the bucket.

Use a single PUT for this app's small files. Multipart uploads and resumable chunks are outside this contract.

## 2. What makes an upload published?

```text
                     verified size + checksum + version
                ┌────────────────────────────────────────> ready
pending ────────┤
                └────────────────────────────────────────> expired
                          upload deadline reached
```

- `pending`: an upload is reserved; a file may or may not already exist in S3.
- `ready`: the backend verified the file and atomically saved its exact S3 version in MongoDB.
- `expired`: the upload deadline passed before publication. This state cannot become ready.

Only `ready` documents appear in file listings and can receive download URLs. The object can physically exist in S3 while its MongoDB document is still pending.

There is no shared transaction between MongoDB and S3. The publication point is one conditional MongoDB update. Single-document writes are atomic; including the expected state in the update filter protects against concurrent transitions. [MongoDB atomicity documentation](https://www.mongodb.com/docs/manual/core/write-operations-atomicity/)

Never keep a database transaction open while a browser uploads. Never delete an S3 object merely because a database request timed out: the database write might have succeeded.

## 3. Proposed API conventions

Keep the existing `/api` prefix. All backend bodies are JSON; file bytes go only to S3. Timestamps are UTC RFC 3339 strings such as `2026-12-12T10:00:00Z`. Public identifiers use `id`, not MongoDB's `_id`.

Suggested starting limits, configurable by deployment:

| Setting                      | Initial value            |
| ---------------------------- | ------------------------ |
| Maximum file size            | 20 MiB: 20,971,520 bytes |
| Signed PUT lifetime          | Up to 15 minutes         |
| Upload-session lifetime      | 1 hour                   |
| Signed download lifetime     | Up to 5 minutes          |
| List page size               | Default 50, maximum 100  |
| Idempotency record retention | At least 24 hours        |

The URL deadline and session deadline are different. The backend can issue a fresh URL for a pending session, but cannot extend its original session deadline.

### Identity and access

Production requests require an authenticated identity. The authentication mechanism can be chosen separately; the API must receive a trusted user ID and class memberships. If using cookies, protect state-changing requests against CSRF.

Proposed visibility policy: teachers can see all files in their classes; students can see assignments and their own submissions. Sharing student submissions with classmates would be a separate product decision.

- The backend resolves `class_name` to a provisioned class in the user's school/tenant and active academic term. Store the stable class ID internally. Reject ambiguous or unknown names; do not silently create classes from spelling mistakes.
- Only a teacher for that class may set `is_assignment: true`.
- A student upload belongs to the authenticated user. `student_name` is a display label, never proof of identity.
- Only the upload owner can get its status, renew its URL, or finalize it. The trusted worker is an internal exception.
- Use the same class and visibility checks for listing and download.
- Return `404` for another user's inaccessible upload/file to avoid revealing whether its ID exists.

Authentication, class provisioning, and user management endpoints are outside this file-upload contract. A local demo may temporarily use a fixed test identity; it must not claim to enforce production access rules.

### Endpoint overview

| Method | Path                           | Purpose                                        |
| ------ | ------------------------------ | ---------------------------------------------- |
| GET    | `/api/config`                | Read upload limits                             |
| POST   | `/api/uploads`               | Reserve an upload and get a signed PUT URL     |
| GET    | `/api/uploads/{id}`          | Recover upload status after a retry or reload  |
| POST   | `/api/uploads/{id}/url`      | Issue a fresh PUT URL for a pending upload     |
| POST   | `/api/uploads/{id}/complete` | Verify S3 and publish the file                 |
| GET    | `/api/files`                 | List visible, published files                  |
| GET    | `/api/files/{id}/download`   | Authorize and redirect to S3                   |
| GET    | `/api/health/live`           | Check whether the backend process is alive     |
| GET    | `/api/health/ready`          | Check whether required dependencies are usable |

## 4. Reserve an upload

```http
POST /api/uploads
Content-Type: application/json
Idempotency-Key: 6f462a3d-5d11-4f69-901e-0c0306028d22
```

```json
{
  "class_name": "Mathematics 101",
  "week": 7,
  "is_assignment": false,
  "student_name": "Alex",
  "filename": "hello.txt",
  "size": 5,
  "checksum_sha256": "LPJNul+wow4m6DsqxbninhsWHlwfp0JecwQzYpOLmCQ="
}
```

The checksum is base64-encoded SHA-256 of the entire file, not a hexadecimal string. The example is the checksum of the five bytes `hello`.

Validate the class and access first. Require week 1–53, a nonempty filename, and size within the limit. Trim class/student names. Require a student display name for submissions; ignore it for teacher assignments. Strip directory components and control characters from the download filename. Generate the S3 key independently of the filename.

The backend inserts a `pending` document before returning the URL. If MongoDB cannot durably acknowledge that reservation, return an error and do not return upload credentials.

Response: `201 Created`, with `Location: /api/uploads/u_123`:

```json
{
  "id": "u_123",
  "status": "pending",
  "expires_at": "2026-12-12T11:00:00Z",
  "upload_url": "https://storage.example.test/classroom/uploads/u_123?...",
  "upload_url_expires_at": "2026-12-12T10:15:00Z",
  "upload_headers": {
    "Content-Type": "application/octet-stream",
    "x-amz-checksum-sha256": "LPJNul+wow4m6DsqxbninhsWHlwfp0JecwQzYpOLmCQ="
  }
}
```

Use `Cache-Control: no-store` for responses containing signed URLs. The signed request binds the key, declared content length, and checksum. The browser sends the returned headers; it must not set `Content-Length` manually, because the browser controls that header. Test this with the actual browser and S3 provider.

S3 supports checksum validation on upload. Confirm that the chosen compatible provider enforces the same checksum behavior rather than assuming compatibility. [S3 integrity documentation](https://docs.aws.amazon.com/AmazonS3/latest/userguide/checking-object-integrity-upload.html)

### Duplicate requests

The frontend generates one idempotency key for each deliberate upload action and retains it through retries. A newly selected upload action gets a new key even if the filename is identical.

Enforce a unique MongoDB index on `(owner_id, idempotency_key)`. Save a hash of the normalized request fields in that same document.

- Same user, same key, same metadata: return `200` with the original ID, not another document. For a live pending session, a new signed URL may be generated within its original deadline.
- Same key with different metadata: return `409 IDEMPOTENCY_CONFLICT`.
- Original upload already ready: return `200` with its ID, `status: ready`, and `upload_url: null`; the frontend retrieves its status instead of uploading again.
- Original session expired: return `410 UPLOAD_EXPIRED`; a new upload needs a new key.
- Concurrent duplicate inserts: catch the unique-index conflict, read the winning document, and apply these same rules.

## 5. Upload directly to S3

The browser sends the file bytes to `upload_url` using `PUT` and exactly the returned `upload_headers`. Application cookies or bearer tokens are not sent to S3.

Configure storage CORS to allow the exact frontend origin, `PUT`, and the required checksum/content-type headers. CORS is a browser permission mechanism; it is not storage authorization.

The signed URL authorizes the operation. Treat it as a temporary secret and omit it from logs, analytics, and error reports. It can be reused until it expires, so successful upload does not revoke it. [S3 presigned URL documentation](https://docs.aws.amazon.com/AmazonS3/latest/userguide/using-presigned-url.html)

The frontend only proceeds after a successful S3 response. A timeout is ambiguous: S3 may already have stored the object. The frontend can request finalization to find out, instead of immediately creating a second upload.

## 6. Finalize and publish

```http
POST /api/uploads/u_123/complete
```

No body is needed. The frontend does not choose the storage key or report an authoritative size, checksum, or version during finalization.

Backend algorithm:

1. Load the upload and check ownership and current class access.
2. If already ready, return the existing file. This is safe even if the pending-session deadline has since passed.
3. If expired, return `410 UPLOAD_EXPIRED`.
4. Read the stored object's metadata from S3, including size, checksum, and version ID. Enable checksum retrieval where the SDK/provider requires it.
5. If the object is missing, return `409 UPLOAD_NOT_FINISHED` and keep it pending. A provider outage is `503`, not “missing.”
6. Require the exact declared size and SHA-256 checksum. A mismatch returns `409 UPLOAD_MISMATCH` and stays pending so the client can upload the correct bytes before expiry.
7. Require a real version ID. If the provider cannot supply the required integrity/version information, fail closed with `503 STORAGE_VERIFICATION_UNAVAILABLE`. Do not silently skip verification.
8. Atomically update the document, filtering by ID, `status: pending`, and a deadline still in the future. Save `status: ready`, the verified version ID, and `ready_at` together.
9. If the update matched nothing, reread the document: another finalizer may have succeeded, or cleanup may have expired it. Return that result rather than overwriting it.

Read metadata for one object version and pin that same version. Never verify one version and subsequently select “latest” for the download. The checksum signed into the upload also prevents the same URL being used for different file bytes.

If checksums are unavailable from `HEAD`, an explicitly implemented alternative is to read that exact version server-side and compute its checksum. Do not treat ETag as a universal SHA-256 checksum. [S3 HeadObject API](https://docs.aws.amazon.com/AmazonS3/latest/API/API_HeadObject.html)

Response: `200 OK`, both on first completion and successful retries:

```json
{
  "id": "u_123",
  "status": "ready",
  "class_name": "Mathematics 101",
  "week": 7,
  "is_assignment": false,
  "student_name": "Alex",
  "filename": "hello.txt",
  "size": 5,
  "created_at": "2026-12-12T10:00:00Z",
  "ready_at": "2026-12-12T10:00:06Z"
}
```

Do not return the bucket, object key, internal version ID, owner ID, or idempotency record in public file metadata.

## 7. Recover status or renew an upload URL

`GET /api/uploads/{id}` returns the owner's upload status, without a signed URL. Pending responses contain `id`, `status`, `created_at`, and `expires_at`. Ready responses use the file representation above. Expired responses return `200` with `status: expired`; operations attempting to use that expired session return `410`.

`POST /api/uploads/{id}/url` returns the reservation response with a fresh URL and `200`, provided the session is pending, the user remains authorized, and its deadline has not passed. Ready sessions return `409 ALREADY_READY`; expired sessions return `410`. Apply rate limits and do not extend the session deadline.

The frontend stores the upload ID and idempotency key across reloads, scoped to the current account. Clear that state on logout and completion. Signed URLs do not need to be persisted. Local browser state helps recovery but is never authoritative.

## 8. List and download files

```http
GET /api/files?class_name=Mathematics%20101&week=7&limit=50
```

Return `200` with an envelope:

```json
{
  "items": [],
  "next_cursor": null
}
```

`items` contains the public ready-file representation. Apply class permissions and the visibility policy before returning results. Sort by `(created_at DESC, id DESC)` so ties have a stable order. An opaque cursor carries the last tuple and is validated against the same filters; return it as `next_cursor` when more results exist. Reject a cursor reused with different filters.

MongoDB serves this request without S3 calls. The frontend groups items by `is_assignment` and offers a “Load more” action when `next_cursor` is present.

`GET /api/files/{id}/download` checks the same visibility rules, requires `ready`, and returns `303 See Other` with a signed S3 GET URL in `Location`. Generate it for the saved version ID, not the latest object. Set attachment disposition with a safely encoded original filename and `Cache-Control: no-store`.

The browser follows the redirect and receives bytes directly from S3. A signed URL can be shared until it expires; subsequent access revocation does not immediately invalidate an already-issued URL. Keep its lifetime short. If immediate revocation becomes mandatory, use an authenticated download proxy instead.

## 9. Database model and durability

Keep the upload session and published file in one MongoDB document. This avoids needing a multi-document transaction for publication.

| Fields                                                        | Purpose                                                |
| ------------------------------------------------------------- | ------------------------------------------------------ |
| `_id`, `status`                                           | Upload/file identity and state                         |
| `tenant_id`, `class_id`, `owner_id`                     | Trusted scope and ownership                            |
| `class_name`, `week`, `is_assignment`, `student_name` | Display and grouping metadata                          |
| `filename`, `size`, `checksum_sha256`                   | Expected file metadata                                 |
| `bucket`, `key`, `version_id`                           | Internal storage reference; version set on publication |
| `created_at`, `expires_at`, `ready_at`                  | Session deadline and audit timestamps                  |
| `idempotency_key`, `request_hash`                         | Duplicate-request protection                           |
| `cleanup_completed_at`                                      | Records successful cleanup of an expired upload        |

Initial indexes:

- Unique `(owner_id, idempotency_key)` for reservation retries.
- `(tenant_id, class_id, week, status, created_at DESC, _id DESC)` for listing.
- `(status, expires_at)` for expiration/recovery work.

Deploy MongoDB as a replica set, typically managed, with majority write concern for reservations and publication. Use primary reads with majority read concern for recovery decisions. A database acknowledgement timeout means “outcome unknown,” not “the operation definitely failed.” Preserve the same ID/key and retry or reread it.

Do not put a TTL index directly on `expires_at`: MongoDB would remove the record without deleting S3 data, and a published file still has its original session deadline. Explicit cleanup must respect state. Back up MongoDB and storage with compatible retention; versioning alone is not a backup strategy.

## 10. Recovery and cleanup belong to the backend

Proposed recovery policy: requesting an upload expresses intent to publish. Therefore a worker may finalize a pending upload after the object is fully present and valid, even if the browser never calls `/complete`. This is not a separate user confirmation step. If the product later needs draft uploads with an explicit publish button, change this policy and add a draft state.

A small scheduled worker is sufficient; a message broker is not required initially. Storage events can later reduce polling latency, but must tolerate duplicates and are not the only recovery mechanism.

- Regularly inspect live pending sessions and call the same verification/publication operation used by `/complete`.
- A missing object before its deadline remains pending. Retry dependency outages with bounded backoff.
- After the deadline, claim expiration using a conditional `pending → expired` update. Finalization must use a competing conditional update, so both transitions cannot win.
- Clean up only expired uploads and known unreferenced versions. Never delete the version referenced by a ready document.
- Expire the session before deleting its data. Preserve the expired record until cleanup succeeds, so failures can be retried.
- A PUT already in flight can finish after a deadline. Use a grace period and repeated orphan sweeps; do not assume one delete immediately after expiry removes every possible late object.
- Removing extra versions from ready upload keys must preserve their published version and account for still-valid upload URLs and in-flight requests. Avoid a blanket noncurrent-version lifecycle rule: the published version might be noncurrent.

| Failure                                | Correct behavior                                              |
| -------------------------------------- | ------------------------------------------------------------- |
| Reservation succeeds; response is lost | Retry POST with the same idempotency key                      |
| Browser closes before PUT              | Pending session eventually expires and is cleaned up          |
| PUT succeeds; browser closes           | Worker verifies and publishes before the session deadline     |
| PUT times out                          | Try finalization/status; the object may already exist         |
| Object missing or wrong checksum       | Keep pending; allow corrected upload before expiry            |
| S3 verification is unavailable         | Return/retry `503`; do not publish                          |
| MongoDB publication times out          | Reread/retry the same upload; never blindly delete the object |
| Two finalizers race                    | One publication wins; both return the canonical ready record  |
| Finalization races with expiration     | One conditional state transition wins                         |
| Cleanup fails halfway                  | Expired record remains, and cleanup retries                   |

For files requiring malware scanning, add a verification/scanning stage before `ready`. The minimal contract here includes integrity verification, not a malware-scanning promise.

## 11. Error contract

Backend errors use a consistent JSON shape:

```json
{
  "error": {
    "code": "UPLOAD_NOT_FINISHED",
    "message": "The file is not available in storage yet.",
    "request_id": "r_456"
  }
}
```

| HTTP status | Meaning / example                                                               |
| ----------- | ------------------------------------------------------------------------------- |
| 401         | Authentication required                                                         |
| 403         | Known class operation is forbidden, such as a student uploading an assignment   |
| 404         | Unknown or inaccessible upload/file/class                                       |
| 409         | Idempotency conflict, upload missing/mismatched, or already ready when renewing |
| 410         | Upload session expired                                                          |
| 422         | Invalid metadata, including declared size outside limits                        |
| 429         | Rate limit or quota exceeded                                                    |
| 503         | Required dependency unavailable or verification unsupported                     |

Convert framework validation errors to this envelope too. Use `Retry-After` where appropriate for `429`/temporary `503`. Log request IDs and upload IDs, not credentials or signed URL query strings. S3 PUT failures come directly from the storage provider and may have XML bodies; the frontend must not expect the backend's JSON error envelope for those requests.

## 12. Implementation order and acceptance checks

Implement in small steps:

1. Define request/response models and settle the proposed contract.
2. Add identity/class access checks and the MongoDB document/indexes.
3. Implement idempotent reservation and signed upload generation.
4. Implement one shared finalization operation with version/checksum verification and conditional publication.
5. Add status, URL renewal, paginated listing, and version-pinned downloads.
6. Add the recovery/cleanup worker using the same operations.
7. Connect the frontend and test failure paths against real MongoDB and the chosen S3 provider.

Keep route parsing, application operations, and storage integration separate. You can use the current module boundaries as a starting point; there is no need to introduce a framework of abstract interfaces.

Acceptance checks:

- Teacher and student uploads both appear under the correct class/week after publication.
- A student cannot upload an assignment, finalize someone else's upload, or download a forbidden submission.
- Invalid inputs never produce usable upload credentials.
- Concurrent/retried reservations produce one document per idempotency key.
- Wrong size/checksum cannot become ready; a correct retry can still succeed before expiry.
- A reused PUT URL cannot alter the published download bytes.
- Repeated/concurrent completion returns one canonical ready record.
- A lost MongoDB acknowledgement does not cause deletion of a committed file.
- A browser closing after PUT is recovered by the worker.
- Expiration races cannot publish a file whose data cleanup has claimed.
- Cleanup retries do not delete published versions.
- Pagination has no duplicates on an unchanged dataset, including equal creation timestamps.
- Real-browser CORS, signed content length, checksum verification, and version-specific GET work with the deployed provider.
- Readiness fails on dependency outages; liveness does not fail merely because MongoDB/S3 is briefly unavailable.

## 13. Difference from the current starter

The current frontend and backend implement the basic reserve → direct PUT → complete flow. They do not yet implement this full proposal.

| Current starter                               | Proposed production contract                           |
| --------------------------------------------- | ------------------------------------------------------ |
| Anonymous requests and arbitrary class labels | Trusted identities, provisioned classes, authorization |
| Size check and version pinning                | Size plus SHA-256 verification and version pinning     |
| Every reservation creates an ID               | Idempotent reservation                                 |
| In-memory retry ID in the frontend            | Recoverable status and URL renewal                     |
| No deadline check during completion           | Separate URL/session deadlines and expiration state    |
| No worker                                     | Backend reconciliation and cleanup                     |
| Single MongoDB container                      | Replica set and explicit durability policy             |
| Raw array, capped at 200 files                | Paginated response envelope                            |
| Public metadata includes `_id`              | Stable public `id` representation                    |
| Framework/default error shapes                | Consistent error envelope                              |

The existing frontend will need changes for the new checksum/header requirements, persisted retry state, pagination, public IDs, and error envelope. Those changes should follow the contract review. This guide changes no application code.
