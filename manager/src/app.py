from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI

from src.api import router as api_router
from src.adapters import MongoMetadataStorage
from src.config import Settings


settings = Settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    metadata_storage = MongoMetadataStorage(
        config=settings.mongo_metadata_storage,
    )
    try:
        await metadata_storage._init_db()
        app.state.metadata_storage = metadata_storage
        yield
    finally:
        await metadata_storage.client.close()


app = FastAPI(lifespan=lifespan)
app.include_router(api_router)


if __name__ == "__main__":
    uvicorn.run(app, host=settings.host, port=settings.port)
