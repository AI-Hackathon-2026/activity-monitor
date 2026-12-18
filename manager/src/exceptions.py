class UploadNotFoundError(Exception):
    pass


class UploadConflictError(Exception):
    pass


class UploadVerificationError(Exception):
    pass


class UploadStorageError(Exception):
    pass
