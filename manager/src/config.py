from pydantic import Field
from pydantic_settings import BaseSettings


class MongoMetadataStorageConfig(BaseSettings):
    mongo_addr: str = "localhost:27017"
    username: str = Field(default="app", validation_alias="MONGO_USER")
    password: str = Field(
        default="local-mongo-password", validation_alias="MONGO_PASSWORD"
    )  # TODO remove to secrets
    auth_source: str = "admin"
    document_expiration_seconds: int = 60
    database_name: str = "ovs"
    collection_name: str = "document_metadata"


class Settings(BaseSettings):
    mongo_metadata_storage: MongoMetadataStorageConfig = MongoMetadataStorageConfig()
    host: str = "127.0.0.1"
    port: int = 8000
