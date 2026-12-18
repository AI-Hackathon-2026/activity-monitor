from src.ports import MetadataStorage, DocumentStorage
from src.entities import DocumentMetadata, UploadInfo
from src.exceptions import UploadNotFoundError, UploadConflictError


class FileManager:
    def __init__(
        self, metadata_storage: MetadataStorage, document_storage: DocumentStorage
    ):
        self.metadata_storage = metadata_storage
        self.document_storage = document_storage

    @staticmethod
    def _filename_to_content_type(filename: str):
        if filename.endswith(".md"):
            return "text/markdown"
        return "application/octet-stream"

    @staticmethod
    def _create_object_key(class_name: str, week: int, filename: str) -> str:
        return f"{class_name}/{week}/{filename}"

    async def create_file(self, metadata: DocumentMetadata) -> UploadInfo:
        object_key = self._create_object_key(
            class_name=metadata.class_name,
            week=metadata.week,
            filename=metadata.filename,
        )
        await self.metadata_storage.create_file(metadata=metadata)
        return await self.document_storage.create_upload_link(
            object_key=object_key,
            checksum=metadata.checksum,
            content_type=self._filename_to_content_type(metadata.filename),
        )

    async def browse_files(self, class_name: str, week: int) -> list[str]:
        res = await self.metadata_storage.browse_files(class_name=class_name, week=week)
        return res

    async def list_classes(self) -> list[str]:
        return await self.metadata_storage.list_classes()

    async def list_weeks(self, class_name: str) -> list[int]:
        return await self.metadata_storage.list_weeks(class_name)

    async def finalize_upload(
        self, class_name: str, week: int, filename: str, size: int
    ):
        metadata = await self.metadata_storage.get_file(class_name, week, filename)
        if metadata is None:
            raise UploadNotFoundError("Upload metadata was not found")

        await self.document_storage.finalize_upload(
            object_key=self._create_object_key(class_name, week, filename),
            expected_checksum=metadata.checksum,
            expected_size=size,
        )
        if not await self.metadata_storage.mark_file_stored(metadata):
            raise UploadConflictError("Upload metadata changed or is no longer pending")

    async def get_download_link(self, class_name: str, week: int, filename: str) -> str:
        object_key = self._create_object_key(class_name, week, filename)
        url = await self.document_storage.get_download_link(object_key=object_key)
        return url
