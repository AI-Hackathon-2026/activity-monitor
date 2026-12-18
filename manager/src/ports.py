from abc import ABC, abstractmethod

from src.entities import DocumentMetadata, UploadInfo


class MetadataStorage(ABC):
    @abstractmethod
    async def list_classes(self) -> list[str]:
        pass

    @abstractmethod
    async def list_weeks(self, class_name: str) -> list[int]:
        pass

    @abstractmethod
    async def get_file(
        self, class_name: str, week: int, filename: str
    ) -> DocumentMetadata | None:
        pass

    @abstractmethod
    async def mark_file_stored(self, metadata: DocumentMetadata) -> bool:
        pass

    @abstractmethod
    async def create_file(self, metadata: DocumentMetadata):
        pass

    @abstractmethod
    async def browse_files(self, class_name: str, week: int) -> list[str]:
        pass


class DocumentStorage(ABC):
    @abstractmethod
    async def create_upload_link(
        self, object_key: str, checksum: str, content_type: str
    ) -> UploadInfo:
        pass

    @abstractmethod
    async def finalize_upload(
        self, object_key: str, expected_checksum: str, expected_size: int
    ):
        pass

    @abstractmethod
    async def get_download_link(self, object_key: str) -> str:
        pass
