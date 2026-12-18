import asyncio
import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from botocore.exceptions import ClientError
from fastapi import FastAPI

from src.adapters import (
    DocumentStatus,
    InMemoryMetadataStorage,
    MongoMetadataStorage,
    S3DocumentStorage,
)
from src.api import router
from src.entities import DocumentMetadata
from src.use_cases import FileManager


class FinalizeUploadTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.metadata = InMemoryMetadataStorage(
            SimpleNamespace(document_expiration_seconds=300)
        )
        await self.metadata.create_file(
            DocumentMetadata("Calculus 1", 3, "notes.md", "saved-checksum")
        )
        self.client = SimpleNamespace(
            head_object=AsyncMock(
                return_value={
                    "ContentLength": 12,
                    "ChecksumSHA256": "saved-checksum",
                }
            )
        )
        self.storage = S3DocumentStorage(
            self.client, SimpleNamespace(bucket="documents")
        )
        self.app = FastAPI()
        self.app.include_router(router)
        self.app.state.file_manager = FileManager(self.metadata, self.storage)
        self.payload = {
            "class_name": "Calculus 1",
            "week": 3,
            "filename": "notes.md",
            "size": 12,
        }

    async def post(self, payload=None):
        body = json.dumps(self.payload if payload is None else payload).encode()
        sent = []
        received = False

        async def receive():
            nonlocal received
            if not received:
                received = True
                return {"type": "http.request", "body": body, "more_body": False}
            await asyncio.Future()

        async def send(message):
            sent.append(message)

        await self.app(
            {
                "type": "http",
                "asgi": {"version": "3.0"},
                "http_version": "1.1",
                "method": "POST",
                "scheme": "http",
                "path": "/api/v1/uploads/complete",
                "raw_path": b"/api/v1/uploads/complete",
                "root_path": "",
                "query_string": b"",
                "headers": [(b"content-type", b"application/json")],
                "server": ("test", 80),
                "client": ("test", 1234),
            },
            receive,
            send,
        )
        status = next(
            item["status"] for item in sent if item["type"] == "http.response.start"
        )
        result = json.loads(
            b"".join(
                item.get("body", b"")
                for item in sent
                if item["type"] == "http.response.body"
            )
        )
        return status, result

    def record(self):
        return self.metadata._storage[("Calculus 1", 3, "notes.md")]

    async def test_success_and_retry_use_saved_checksum(self):
        for _ in range(2):
            self.assertEqual(await self.post(), (200, {"status": "stored"}))
        self.client.head_object.assert_awaited_with(
            Bucket="documents",
            Key="Calculus 1/3/notes.md",
            ChecksumMode="ENABLED",
        )
        self.assertEqual(self.record().status, DocumentStatus.STORED)
        self.assertIsNone(self.record().expiration_date)

    async def test_unknown_upload_is_404(self):
        self.payload["filename"] = "missing.md"
        self.assertEqual((await self.post())[0], 404)
        self.client.head_object.assert_not_awaited()

    async def test_missing_object_is_conflict(self):
        self.client.head_object.side_effect = ClientError(
            {"Error": {"Code": "404"}},
            "HeadObject",
        )
        self.assertEqual((await self.post())[0], 409)
        self.assertEqual(self.record().status, DocumentStatus.PENDING)

    async def test_bad_size_checksum_or_missing_checksum_never_marks_stored(self):
        for info in [
            {"ContentLength": 99, "ChecksumSHA256": "saved-checksum"},
            {"ContentLength": 12, "ChecksumSHA256": "wrong"},
            {"ContentLength": 12},
        ]:
            self.client.head_object.return_value = info
            self.assertEqual((await self.post())[0], 422)
            self.assertEqual(self.record().status, DocumentStatus.PENDING)

    async def test_expired_status_cannot_be_finalized(self):
        self.record().status = DocumentStatus.EXPIRED
        self.assertEqual((await self.post())[0], 409)
        self.assertEqual(self.record().status, DocumentStatus.EXPIRED)

    async def test_storage_errors_are_service_unavailable(self):
        self.client.head_object.side_effect = ClientError(
            {"Error": {"Code": "AccessDenied"}},
            "HeadObject",
        )
        self.assertEqual((await self.post())[0], 503)
        self.assertEqual(self.record().status, DocumentStatus.PENDING)

    async def test_invalid_request_is_422(self):
        for patch in [{"size": -1}, {"week": 18}, {"filename": ""}]:
            self.assertEqual((await self.post(self.payload | patch))[0], 422)
        self.client.head_object.assert_not_awaited()

    async def test_mongo_transition_is_conditional_and_retry_safe(self):
        storage = object.__new__(MongoMetadataStorage)
        storage.collection = SimpleNamespace(
            update_one=AsyncMock(
                return_value=SimpleNamespace(matched_count=1, modified_count=0)
            )
        )
        metadata = DocumentMetadata("Calculus 1", 3, "notes.md", "saved-checksum")
        self.assertTrue(await storage.mark_file_stored(metadata))
        filters, update = storage.collection.update_one.call_args.args
        self.assertEqual(filters["checksum"], "saved-checksum")
        self.assertEqual(filters["status"], {"$in": ["pending", "stored"]})
        self.assertEqual(update["$unset"], {"expiration_date": ""})
        storage.collection.update_one.return_value.matched_count = 0
        self.assertFalse(await storage.mark_file_stored(metadata))


if __name__ == "__main__":
    unittest.main()
