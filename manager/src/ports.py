from abc import ABC, abstractmethod

from src.entities import DocumentMetadata


class MetadataStorage(ABC):
    @abstractmethod
    async def create_file(self, metadata: DocumentMetadata):
        pass

    @abstractmethod
    async def browse_files(self, class_name: str, week: int) -> list[str]:
        pass


class DocumentStorage(ABC):
    pass
