from enum import Enum
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from fastapi import Request
from pymongo import AsyncMongoClient, ASCENDING
from pymongo.errors import CollectionInvalid

from src.ports import MetadataStorage
from src.entities import DocumentMetadata
from src.config import MongoMetadataStorageConfig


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
    expiration_date: datetime
    checksum: str


class InMemoryMetadataStorage(MetadataStorage):
    def __init__(self, config: MongoMetadataStorageConfig):
        self._storage = {}
        self._config = config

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
        for k in self._storage.keys():
            if k[0] == class_name and k[1] == week:
                res.append(k[2])
        return res


class MongoMetadataStorage(MetadataStorage):
    def __init__(self, config: MongoMetadataStorageConfig):
        self.config = config
        self.client = AsyncMongoClient(
            f"mongodb://{self.config.mongo_addr}",
            username=self.config.username,
            password=self.config.password,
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
            {"class_name": class_name, "week": week}, {"_id": 0, "filename": 1}
        )
        return [doc["filename"] async for doc in cursor]


def get_metadata_storage(request: Request) -> MetadataStorage:
    return request.app.state.metadata_storage
