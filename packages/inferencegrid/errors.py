class ServiceError(Exception):
    """Only fixed, public messages may cross the HTTP boundary."""

    def __init__(self, status: int, code: str, message: str) -> None:
        self.status = status
        self.code = code
        self.message = message
        super().__init__(code)
