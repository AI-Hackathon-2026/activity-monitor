from typing import Annotated

from fastapi.routing import APIRouter
from fastapi import Depends, Header, HTTPException, Query

from src.entities import DocumentMetadata, UploadInfo
from src.schemas import (
    UploadRequest,
    BrowseFilesResponse,
    FinalizeUploadRequest,
    FinalizeUploadResponse,
    ListClassesResponse,
    ListWeeksResponse,
)
from src.exceptions import (
    UploadNotFoundError,
    UploadConflictError,
    UploadVerificationError,
    UploadStorageError,
)
from src.adapters import get_file_manager


router = APIRouter(prefix="/api/v1")
uploads_router = APIRouter(prefix="/uploads")
files_router = APIRouter(prefix="/files")


@router.get("/health")
async def health_check():
    return {"status": "ok"}


@router.get("/classes/", response_model=ListClassesResponse)
async def list_classes(file_manager=Depends(get_file_manager)):
    return ListClassesResponse(class_names=await file_manager.list_classes())


@router.get("/weeks/", response_model=ListWeeksResponse)
async def list_weeks(
    class_name: Annotated[str, Query(min_length=1)],
    file_manager=Depends(get_file_manager),
):
    return ListWeeksResponse(weeks=await file_manager.list_weeks(class_name))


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


@uploads_router.post("/complete", response_model=FinalizeUploadResponse)
async def finalize_upload(
    payload: FinalizeUploadRequest,
    file_manager=Depends(get_file_manager),
):
    try:
        await file_manager.finalize_upload(
            class_name=payload.class_name,
            week=payload.week,
            filename=payload.filename,
            size=payload.size,
        )
    except UploadNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error

    except UploadConflictError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except UploadVerificationError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except UploadStorageError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    return FinalizeUploadResponse()


@files_router.get("/", response_model=BrowseFilesResponse)
async def browse_files(
    class_name: str = "Calculus 1",
    week: int = 3,
    file_manager=Depends(get_file_manager),
):
    ids = await file_manager.browse_files(class_name=class_name, week=week)
    return BrowseFilesResponse(filenames=ids)


@files_router.get("/download")
async def get_download_link(
    class_name: str = "Calculus 1",
    week: int = 3,
    filename: str = "assignment.md",
    file_manager=Depends(get_file_manager),
):
    url = await file_manager.get_download_link(
        class_name=class_name, week=week, filename=filename
    )
    return {"download_url": url}


router.include_router(uploads_router)
router.include_router(files_router)
