import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock
from urllib.parse import urlencode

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


class BrowseFilesTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.metadata = InMemoryMetadataStorage(
            SimpleNamespace(document_expiration_seconds=300)
        )
        self.documents = SimpleNamespace(
            get_download_link=AsyncMock(
                return_value="https://storage.example/file?signature=test"
            )
        )
        self.app = FastAPI()
        self.app.include_router(router)
        self.app.state.file_manager = FileManager(self.metadata, self.documents)

    async def get(self, path, **query):
        sent = []

        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message):
            sent.append(message)

        await self.app(
            {
                "type": "http",
                "asgi": {"version": "3.0"},
                "http_version": "1.1",
                "method": "GET",
                "scheme": "http",
                "path": path,
                "raw_path": path.encode(),
                "root_path": "",
                "query_string": urlencode(query).encode(),
                "headers": [],
                "server": ("test", 80),
                "client": ("test", 1234),
            },
            receive,
            send,
        )
        status = next(
            item["status"] for item in sent if item["type"] == "http.response.start"
        )
        body = b"".join(
            item.get("body", b"")
            for item in sent
            if item["type"] == "http.response.body"
        )
        return status, json.loads(body)

    async def test_empty_classes_and_unknown_class(self):
        self.assertEqual(await self.get("/api/v1/classes/"), (200, {"class_names": []}))
        self.assertEqual(
            await self.get("/api/v1/weeks/", class_name="Unknown"), (200, {"weeks": []})
        )

    async def test_classes_and_weeks_are_distinct_sorted_and_scoped(self):
        for name, week, filename in [
            ("Physics", 8, "a.md"),
            ("Calculus & Algebra", 10, "b.md"),
            ("Calculus & Algebra", 2, "c.md"),
            ("Calculus & Algebra", 2, "d.md"),
        ]:
            metadata = DocumentMetadata(name, week, filename, "checksum")
            await self.metadata.create_file(metadata)
            await self.metadata.mark_file_stored(metadata)
        self.assertEqual(
            await self.get("/api/v1/classes/"),
            (200, {"class_names": ["Calculus & Algebra", "Physics"]}),
        )
        self.assertEqual(
            await self.get("/api/v1/weeks/", class_name="Calculus & Algebra"),
            (200, {"weeks": [2, 10]}),
        )
        self.assertEqual(
            await self.get("/api/v1/files/", class_name="Calculus & Algebra", week=2),
            (200, {"filenames": ["c.md", "d.md"]}),
        )

    async def test_weeks_require_nonempty_class(self):
        self.assertEqual((await self.get("/api/v1/weeks/"))[0], 422)
        self.assertEqual((await self.get("/api/v1/weeks/", class_name=""))[0], 422)

    async def test_download_preserves_class_and_filename(self):
        result = await self.get(
            "/api/v1/files/download",
            class_name="Calculus & Algebra",
            week=2,
            filename="notes #1.md",
        )
        self.assertEqual(
            result,
            (200, {"download_url": "https://storage.example/file?signature=test"}),
        )
        self.documents.get_download_link.assert_awaited_once_with(
            object_key="Calculus & Algebra/2/notes #1.md"
        )

    async def test_mongo_distinct_queries(self):
        storage = object.__new__(MongoMetadataStorage)
        storage.collection = SimpleNamespace(
            distinct=AsyncMock(side_effect=[["Physics", "Calculus"], [10, 2]])
        )
        self.assertEqual(await storage.list_classes(), ["Calculus", "Physics"])
        storage.collection.distinct.assert_awaited_with(
            "class_name", {"status": "stored"}
        )
        self.assertEqual(await storage.list_weeks("Calculus"), [2, 10])
        storage.collection.distinct.assert_awaited_with(
            "week", {"class_name": "Calculus", "status": "stored"}
        )

    async def test_pending_and_expired_records_are_hidden_until_stored(self):
        stored = DocumentMetadata("Calculus", 2, "ready.md", "checksum")
        pending = DocumentMetadata("Calculus", 2, "pending.md", "checksum")
        pending_week = DocumentMetadata("Calculus", 10, "later.md", "checksum")
        pending_class = DocumentMetadata("Pending class", 1, "new.md", "checksum")
        expired = DocumentMetadata("Expired class", 1, "old.md", "checksum")
        for metadata in [stored, pending, pending_week, pending_class, expired]:
            await self.metadata.create_file(metadata)
        await self.metadata.mark_file_stored(stored)
        self.metadata._storage[
            ("Expired class", 1, "old.md")
        ].status = DocumentStatus.EXPIRED

        self.assertEqual(
            await self.get("/api/v1/classes/"), (200, {"class_names": ["Calculus"]})
        )
        self.assertEqual(
            await self.get("/api/v1/weeks/", class_name="Calculus"),
            (200, {"weeks": [2]}),
        )
        self.assertEqual(
            await self.get("/api/v1/files/", class_name="Calculus", week=2),
            (200, {"filenames": ["ready.md"]}),
        )
        self.assertEqual(
            await self.get("/api/v1/files/", class_name="Calculus", week=10),
            (200, {"filenames": []}),
        )
        # Pending metadata must remain available to finalization.
        self.assertEqual(
            await self.metadata.get_file("Calculus", 10, "later.md"), pending_week
        )
        await self.metadata.mark_file_stored(pending_week)
        self.assertEqual(
            await self.get("/api/v1/weeks/", class_name="Calculus"),
            (200, {"weeks": [2, 10]}),
        )
        self.assertEqual(
            await self.get("/api/v1/files/", class_name="Calculus", week=10),
            (200, {"filenames": ["later.md"]}),
        )

    async def test_mongo_file_query_requires_stored_status(self):
        async def documents():
            yield {"filename": "ready.md"}

        from unittest.mock import Mock

        storage = object.__new__(MongoMetadataStorage)
        storage.collection = SimpleNamespace(find=Mock(return_value=documents()))
        self.assertEqual(await storage.browse_files("Calculus", 2), ["ready.md"])
        storage.collection.find.assert_called_once_with(
            {"class_name": "Calculus", "week": 2, "status": "stored"},
            {"_id": 0, "filename": 1},
        )

    async def test_presigning_uses_public_client_and_verification_uses_internal_client(
        self,
    ):
        internal = SimpleNamespace(
            head_object=AsyncMock(
                return_value={
                    "ContentLength": 12,
                    "ChecksumSHA256": "checksum",
                }
            )
        )
        public = SimpleNamespace(
            generate_presigned_url=AsyncMock(
                return_value="http://localhost:8333/signed"
            )
        )
        config = SimpleNamespace(
            bucket="documents", upload_url_ttl=300, download_url_ttl=300
        )
        storage = S3DocumentStorage(internal, config, signing_client=public)
        upload = await storage.create_upload_link(
            "notes.md", "checksum", "text/markdown"
        )
        self.assertEqual(upload.url, "http://localhost:8333/signed")
        self.assertEqual(
            await storage.get_download_link("notes.md"), "http://localhost:8333/signed"
        )
        self.assertEqual(public.generate_presigned_url.await_count, 2)
        await storage.finalize_upload("notes.md", "checksum", 12)
        internal.head_object.assert_awaited_once_with(
            Bucket="documents", Key="notes.md", ChecksumMode="ENABLED"
        )
