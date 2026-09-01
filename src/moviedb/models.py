from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class ApiEnvelope(BaseModel):
    success: int | bool
    action: str | None = None
    message: str | None = None
    data: Any = None

    @property
    def ok(self) -> bool:
        s = self.success
        if isinstance(s, bool):
            return s
        if isinstance(s, (int, float)):
            return s != 0
        if isinstance(s, str):
            return s in {"1", "true", "True"}
        return False


class ClientConfig(BaseModel):
    base_url: str = "https://apidd.spthgb.com"
    platform: str = "android"
    app_channel: str = "official"
    app_version: str = "1.9.35"
    app_version_number: str = "10935"
    user_agent: str = "Dart/3.4 (dart:io)"
    accept_language: str = "zh"
    timeout: float = 30.0
    system_version: str = "13"
    device_model: str = "Pixel 6"
    device_name: str = "Pixel"
    device_uuid: str = Field(default_factory=lambda: "moviedb-dev-device-001")


class AuthState(BaseModel):
    token: str
    username: str | None = None
    saved_at: int
    device_uuid: str | None = None
