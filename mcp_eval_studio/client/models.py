from enum import Enum
from pydantic import BaseModel, model_validator


class TransportType(str, Enum):
    STDIO = "stdio"
    SSE = "sse"


class ServerConfig(BaseModel):
    name: str
    transport: TransportType
    # stdio fields
    command: str | None = None
    args: list[str] = []
    env: dict[str, str] | None = None
    # sse fields
    url: str | None = None

    @model_validator(mode="after")
    def _check_fields(self) -> "ServerConfig":
        if self.transport == TransportType.STDIO and not self.command:
            raise ValueError("command is required for stdio transport")
        if self.transport == TransportType.SSE and not self.url:
            raise ValueError("url is required for sse transport")
        return self
