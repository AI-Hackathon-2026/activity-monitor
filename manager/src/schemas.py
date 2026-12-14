from pydantic import BaseModel, Field


class UploadRequest(BaseModel):
    class_name: str = Field(
        ...,
        description="The name of the class to upload data for.",
        examples=["Calculus 1"],
    )
    week: int = Field(
        ...,
        description="The week number for which the data is being uploaded.",
        examples=[3],
        ge=1,
        le=17,
    )
    filename: str = Field(
        ...,
        description="The name of the file being uploaded.",
        examples=["assignment.md"],
    )
    checksum: str = Field(
        ...,
        description="The checksum SHA 256 of the file being uploaded.",
        examples=["LPJNul+wow4m6DsqxbninhsWHlwfp0JecwQzYpOLmCQ="],
    )


class BrowseFilesResponse(BaseModel):
    filenames: list[str] = Field(
        ...,
        description="The list of filenames for the given class and week.",
        examples=[["assignment1.md", "assignment2.md"]],
    )
