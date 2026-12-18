from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings


class MongoMetadataStorageConfig(BaseSettings):
    mongo_addr: str = "localhost:27017"
    username: str = Field(default="app", validation_alias="MONGO_USER")
    password: SecretStr = Field(
        validation_alias="MONGO_PASSWORD"
    )  # TODO move to secrets
    auth_source: str = "admin"
    document_expiration_seconds: int = 60
    database_name: str = "ovs"
    collection_name: str = "document_metadata"


class S3DocumentStorageConfig(BaseSettings):
    url: str = "http://localhost:8333"
    public_url: str | None = Field(default=None, validation_alias="S3_PUBLIC_ENDPOINT")
    region: str = "us-east-1"
    bucket: str = "ovs-documents"
    access_key: str = Field(validation_alias="S3_ACCESS_KEY")
    secret_key: SecretStr = Field(validation_alias="S3_SECRET_KEY")
    upload_url_ttl: int = 300
    download_url_ttl: int = 300


class Settings(BaseSettings):
    mongo_metadata_storage: MongoMetadataStorageConfig = Field(
        default_factory=MongoMetadataStorageConfig
    )
    s3_document_storage_config: S3DocumentStorageConfig = Field(
        default_factory=S3DocumentStorageConfig
    )
    host: str = "127.0.0.1"
    port: int = 8000
