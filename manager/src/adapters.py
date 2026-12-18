from enum import Enum
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from fastapi import Request
from pymongo import AsyncMongoClient, ASCENDING
from pymongo.errors import CollectionInvalid
from botocore.exceptions import ClientError, BotoCoreError

from src.ports import MetadataStorage, DocumentStorage
from src.use_cases import FileManager
from src.entities import DocumentMetadata, UploadInfo, RESTAPIMethods
from src.config import MongoMetadataStorageConfig, S3DocumentStorageConfig
from src.exceptions import (
    UploadConflictError,
    UploadVerificationError,
    UploadStorageError,
)


class DocumentStatus(Enum):
    PENDING = "pending"
    STORED = "stored"
    EXPIRED = "expired"


@dataclass
class MetadataSchema:
    class_name: str
    week: int
    filename: str
    status: DocumentStatus
    expiration_date: datetime | None
    checksum: str


class InMemoryMetadataStorage(MetadataStorage):
    async def list_classes(self) -> list[str]:
        return sorted(
            {
                key[0]
                for key, record in self._storage.items()
                if record.status == DocumentStatus.STORED
            }
        )

    async def list_weeks(self, class_name: str) -> list[int]:
        return sorted(
            {
                key[1]
                for key, record in self._storage.items()
                if key[0] == class_name and record.status == DocumentStatus.STORED
            }
        )

    def __init__(self, config: MongoMetadataStorageConfig):
        self._storage = {}
        self._config = config

    async def get_file(
        self, class_name: str, week: int, filename: str
    ) -> DocumentMetadata | None:
        record = self._storage.get((class_name, week, filename))
        if record is None:
            return None
        return DocumentMetadata(class_name, week, filename, record.checksum)

    async def mark_file_stored(self, metadata: DocumentMetadata) -> bool:
        record = self._storage.get(
            (metadata.class_name, metadata.week, metadata.filename)
        )
        if (
            record is None
            or record.checksum != metadata.checksum
            or record.status not in (DocumentStatus.PENDING, DocumentStatus.STORED)
        ):
            return False
        record.status = DocumentStatus.STORED
        record.expiration_date = None
        return True

    async def create_file(self, metadata: DocumentMetadata):
        key = (metadata.class_name, metadata.week, metadata.filename)
        metadata_schema = MetadataSchema(
            class_name=metadata.class_name,
            week=metadata.week,
            filename=metadata.filename,
            status=DocumentStatus.PENDING,
            expiration_date=datetime.now()
            + timedelta(seconds=self._config.document_expiration_seconds),
            checksum=metadata.checksum,
        )
        self._storage[key] = metadata_schema

    async def browse_files(self, class_name: str, week: int) -> list[str]:
        res = []
        for k, record in self._storage.items():
            if (
                k[0] == class_name
                and k[1] == week
                and record.status == DocumentStatus.STORED
            ):
                res.append(k[2])
        return res


class MongoMetadataStorage(MetadataStorage):
    async def list_classes(self) -> list[str]:
        return sorted(
            await self.collection.distinct(
                "class_name", {"status": DocumentStatus.STORED.value}
            )
        )

    async def list_weeks(self, class_name: str) -> list[int]:
        return sorted(
            await self.collection.distinct(
                "week",
                {"class_name": class_name, "status": DocumentStatus.STORED.value},
            )
        )

    async def get_file(
        self, class_name: str, week: int, filename: str
    ) -> DocumentMetadata | None:
        record = await self.collection.find_one(
            {"class_name": class_name, "week": week, "filename": filename}
        )
        if record is None:
            return None
        return DocumentMetadata(class_name, week, filename, record["checksum"])

    async def mark_file_stored(self, metadata: DocumentMetadata) -> bool:
        result = await self.collection.update_one(
            {
                "class_name": metadata.class_name,
                "week": metadata.week,
                "filename": metadata.filename,
                "checksum": metadata.checksum,
                "status": {
                    "$in": [DocumentStatus.PENDING.value, DocumentStatus.STORED.value]
                },
            },
            {
                "$set": {"status": DocumentStatus.STORED.value},
                "$unset": {"expiration_date": ""},
            },
        )
        return result.matched_count == 1

    def __init__(self, config: MongoMetadataStorageConfig):
        self.config = config
        self.client = AsyncMongoClient(
            f"mongodb://{self.config.mongo_addr}",
            username=self.config.username,
            password=self.config.password.get_secret_value(),
            authSource=self.config.auth_source,
            serverSelectionTimeoutMS=5000,
        )
        self.collection = None

    async def _init_db(self):
        client = self.client
        await client.admin.command("ping")
        db = client[self.config.database_name]
        try:
            await db.create_collection(self.config.collection_name)
        except CollectionInvalid:
            pass

        self.collection = db[self.config.collection_name]
        await self.collection.create_index(
            [("class_name", ASCENDING), ("week", ASCENDING), ("filename", ASCENDING)],
            unique=True,
            name="unique_class_week_filename",
        )

    async def create_file(self, metadata: DocumentMetadata):
        await self.collection.insert_one(
            {
                "class_name": metadata.class_name,
                "week": metadata.week,
                "filename": metadata.filename,
                "checksum": metadata.checksum,
                "status": DocumentStatus.PENDING.value,
                "expiration_date": datetime.now(timezone.utc)
                + timedelta(seconds=self.config.document_expiration_seconds),
            }
        )

    async def browse_files(self, class_name: str, week: int) -> list[str]:
        cursor = self.collection.find(
            {
                "class_name": class_name,
                "week": week,
                "status": DocumentStatus.STORED.value,
            },
            {"_id": 0, "filename": 1},
        )
        return [doc["filename"] async for doc in cursor]


class S3DocumentStorage(DocumentStorage):
    def __init__(self, client, config: S3DocumentStorageConfig, signing_client=None):
        self.config = config
        self.client = client
        self.signing_client = signing_client if signing_client is not None else client

    async def create_upload_link(
        self, object_key: str, checksum: str, content_type: str
    ) -> UploadInfo:
        url = await self.signing_client.generate_presigned_url(
            ClientMethod="put_object",
            Params={
                "Bucket": self.config.bucket,
                "Key": object_key,
                "ContentType": content_type,
                "ChecksumSHA256": checksum,
            },
            ExpiresIn=self.config.upload_url_ttl,
            HttpMethod="PUT",
        )
        return UploadInfo(
            url=url,
            method=RESTAPIMethods.PUT,
            headers={
                "Content-Type": content_type,
                "x-amz-checksum-sha256": checksum,
            },
        )

    async def finalize_upload(
        self,
        object_key: str,
        expected_checksum: str,
        expected_size: int,
    ):
        try:
            info = await self.client.head_object(
                Bucket=self.config.bucket,
                Key=object_key,
                ChecksumMode="ENABLED",
            )
        except ClientError as error:
            if error.response.get("Error", {}).get("Code") in (
                "404",
                "NoSuchKey",
                "NotFound",
            ):
                raise UploadConflictError(
                    "File has not been uploaded to storage"
                ) from error
            raise UploadStorageError(
                "Could not verify the object in storage"
            ) from error
        except BotoCoreError as error:
            raise UploadStorageError("Could not reach object storage") from error

        if info["ContentLength"] != expected_size:
            raise UploadVerificationError(
                f"Uploaded file size does not match. Hint: {info['ContentLength']}"
            )

        if info.get("ChecksumSHA256") != expected_checksum:
            raise UploadVerificationError("Uploaded file checksum does not match")

        return info

    async def get_download_link(self, object_key: str) -> str:
        url = await self.signing_client.generate_presigned_url(
            ClientMethod="get_object",
            Params={
                "Bucket": self.config.bucket,
                "Key": object_key,
                "ResponseContentDisposition": "attachment",
            },
            ExpiresIn=self.config.download_url_ttl,
            HttpMethod="GET",
        )
        return url

    async def delete_file(self, object_key: str):
        await self.client.delete_object(
            Bucket=self.config.bucket,
            Key=object_key,
        )


def get_file_manager(request: Request) -> FileManager:
    return request.app.state.file_manager
