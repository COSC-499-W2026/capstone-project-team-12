"""Response models shared by several routers."""

from pydantic import BaseModel


class StatusResponse(BaseModel):
    status: str = "ok"
