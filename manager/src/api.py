from typing import Annotated

from fastapi.routing import APIRouter
from fastapi import Depends, Header

from src.entities import DocumentMetadata, UploadInfo
from src.schemas import UploadRequest, BrowseFilesResponse
from src.adapters import get_file_manager


router = APIRouter(prefix="/api/v1")
uploads_router = APIRouter(prefix="/uploads")
files_router = APIRouter(prefix="/files")


@router.get("/health")
async def health_check():
    return {"status": "ok"}


@uploads_router.post("/")
async def create_bucket(
    upload_request: UploadRequest,
    key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=128)],
    file_manager=Depends(get_file_manager),
) -> UploadInfo:
    return await file_manager.create_file(
        metadata=DocumentMetadata(
            class_name=upload_request.class_name,
            week=upload_request.week,
            filename=upload_request.filename,
            checksum=upload_request.checksum,
        )
    )


@files_router.get("/", response_model=BrowseFilesResponse)
async def browse_files(
    class_name: str = "Calculus 1",
    week: int = 3,
    file_manager=Depends(get_file_manager),
):
    ids = await file_manager.browse_files(class_name=class_name, week=week)
    return BrowseFilesResponse(filenames=ids)


router.include_router(uploads_router)
router.include_router(files_router)
