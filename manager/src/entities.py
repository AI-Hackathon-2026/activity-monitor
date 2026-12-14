from dataclasses import dataclass


@dataclass
class DocumentMetadata:
    class_name: str
    week: int
    filename: str
    checksum: str
