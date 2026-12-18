from dataclasses import dataclass
from enum import Enum


@dataclass
class DocumentMetadata:
    class_name: str
    week: int
    filename: str
    checksum: str


class RESTAPIMethods(Enum):
    PUT = "PUT"


@dataclass
class UploadInfo:
    url: str
    method: RESTAPIMethods
    headers: dict
