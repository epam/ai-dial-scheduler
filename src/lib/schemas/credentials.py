from typing import Any, Literal

from pydantic import BaseModel, SecretStr


class OboCredentialsRequest(BaseModel):
    url: str
    owner_user_id: str


class OboCredentials(BaseModel):
    header_name: str
    header_value: SecretStr


class RunError(BaseModel):
    stage: Literal["credentials", "budget", "target", "target_host"]
    error_text: str
    credentials_response: dict[str, Any] | None = None
    budget_response: dict[str, Any] | None = None
