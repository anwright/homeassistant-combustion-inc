"""Base Response."""


class Response:
    HEADER_LENGTH = 7
    command_type: int | None = None

    def __init__(self, success, payload_length, *, command_type: int | None = None):
        self.success = success
        self.payload_length = payload_length
        if command_type is not None:
            self.command_type = command_type
