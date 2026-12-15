"""DataHub connection configuration."""

from __future__ import annotations

import os
from dataclasses import dataclass, field


def _environment_value(*names: str) -> str | None:
    for name in names:
        value = os.environ.get(name)
        if value is not None:
            return value
    return None


def _environment_bool(name: str, default: bool) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    normalized = value.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"{name} must be a boolean value")


@dataclass(frozen=True)
class DataHubConfig:
    """DataHub endpoint and authentication/TLS settings.

    Environment variables override constructor properties when set.
    """

    server: str = "http://localhost:8080"
    token: str | None = field(default=None, repr=False)
    ca_certificate_path: str | None = None
    client_certificate_path: str | None = None
    client_key_path: str | None = None
    disable_ssl_verification: bool = False

    def __post_init__(self) -> None:
        server = _environment_value("DATAHUB_GMS_URL", "DATAHUB_SERVER")
        token = _environment_value("DATAHUB_GMS_TOKEN", "DATAHUB_TOKEN")
        ca_certificate_path = _environment_value("DATAHUB_CA_CERTIFICATE_PATH")
        client_certificate_path = _environment_value(
            "DATAHUB_CLIENT_CERTIFICATE_PATH"
        )
        client_key_path = _environment_value("DATAHUB_CLIENT_KEY_PATH")

        if server is not None:
            object.__setattr__(self, "server", server)
        if token is not None:
            object.__setattr__(self, "token", token)
        if ca_certificate_path is not None:
            object.__setattr__(self, "ca_certificate_path", ca_certificate_path)
        if client_certificate_path is not None:
            object.__setattr__(
                self, "client_certificate_path", client_certificate_path
            )
        if client_key_path is not None:
            object.__setattr__(self, "client_key_path", client_key_path)
        object.__setattr__(
            self,
            "disable_ssl_verification",
            _environment_bool(
                "DATAHUB_DISABLE_SSL_VERIFICATION", self.disable_ssl_verification
            ),
        )

        if not self.server.strip():
            raise ValueError("DataHub server URL must not be empty")
        if bool(self.client_certificate_path) != bool(self.client_key_path):
            raise ValueError(
                "Client certificate and client key paths must be configured together"
            )

    @classmethod
    def from_env(cls) -> DataHubConfig:
        """Create configuration using DataHub environment-variable overrides."""
        return cls()

    def to_sink_config(self) -> dict[str, str | bool]:
        """Return the connection settings accepted by DataHub's REST sink."""
        config: dict[str, str | bool] = {
            "server": self.server,
            "disable_ssl_verification": self.disable_ssl_verification,
        }
        for key in (
            "token",
            "ca_certificate_path",
            "client_certificate_path",
            "client_key_path",
        ):
            value = getattr(self, key)
            if value is not None:
                config[key] = value
        return config
