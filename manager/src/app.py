from contextlib import AsyncExitStack, asynccontextmanager

import uvicorn
import aioboto3
from botocore.config import Config
from fastapi import FastAPI

from src.api import router as api_router
from src.adapters import MongoMetadataStorage, S3DocumentStorage
from src.use_cases import FileManager
from src.config import Settings


settings = Settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    metadata_storage = MongoMetadataStorage(
        config=settings.mongo_metadata_storage,
    )
    s3_config = settings.s3_document_storage_config
    session = aioboto3.Session()
    try:
        await metadata_storage._init_db()

        async with AsyncExitStack() as stack:
            options = {
                "region_name": s3_config.region,
                "aws_access_key_id": s3_config.access_key,
                "aws_secret_access_key": s3_config.secret_key.get_secret_value(),
                "config": Config(
                    signature_version="s3v4", s3={"addressing_style": "path"}
                ),
            }
            client = await stack.enter_async_context(
                session.client("s3", endpoint_url=s3_config.url, **options)
            )
            signing_client = client
            if s3_config.public_url and s3_config.public_url != s3_config.url:
                signing_client = await stack.enter_async_context(
                    session.client("s3", endpoint_url=s3_config.public_url, **options)
                )
            await client.head_bucket(Bucket=s3_config.bucket)
            document_storage = S3DocumentStorage(client, s3_config, signing_client)

            app.state.file_manager = FileManager(
                metadata_storage=metadata_storage, document_storage=document_storage
            )
            yield
    finally:
        await metadata_storage.client.close()


app = FastAPI(lifespan=lifespan)
app.include_router(api_router)


if __name__ == "__main__":
    uvicorn.run(app, host=settings.host, port=settings.port)
