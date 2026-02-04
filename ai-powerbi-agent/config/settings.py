"""
Application settings loaded from environment variables or .env file.

All sensitive values (keys, secrets, connection strings) are read from
environment variables — never hard-coded. A .env file is supported
for local development via python-dotenv.
"""

import os
from dataclasses import dataclass, field
from typing import Optional


def _load_dotenv() -> None:
    """Attempt to load .env file if python-dotenv is installed."""
    try:
        from dotenv import load_dotenv
        load_dotenv()
    except ImportError:
        pass


@dataclass
class Settings:
    """Centralised configuration for the AI Power BI Agent."""

    # ------------------------------------------------------------------
    # Security
    # ------------------------------------------------------------------
    master_encryption_key: str = ""
    vault_backend: str = "local"  # "local" or "azure"
    vault_path: str = ".credentials.vault"
    azure_vault_url: Optional[str] = None
    audit_log_dir: str = "audit_logs"

    # ------------------------------------------------------------------
    # Azure AD / Power BI
    # ------------------------------------------------------------------
    azure_tenant_id: str = ""
    azure_client_id: str = ""
    azure_client_secret: str = ""
    powerbi_workspace_id: Optional[str] = None

    # ------------------------------------------------------------------
    # LLM (OpenAI-compatible)
    # ------------------------------------------------------------------
    openai_api_key: str = ""
    openai_base_url: Optional[str] = None
    llm_model: str = "gpt-4o"

    def __post_init__(self):
        _load_dotenv()
        self._load_from_env()

    def _load_from_env(self) -> None:
        """Override defaults with environment variables when present."""
        env_map = {
            "MASTER_ENCRYPTION_KEY": "master_encryption_key",
            "VAULT_BACKEND": "vault_backend",
            "VAULT_PATH": "vault_path",
            "AZURE_VAULT_URL": "azure_vault_url",
            "AUDIT_LOG_DIR": "audit_log_dir",
            "AZURE_TENANT_ID": "azure_tenant_id",
            "AZURE_CLIENT_ID": "azure_client_id",
            "AZURE_CLIENT_SECRET": "azure_client_secret",
            "POWERBI_WORKSPACE_ID": "powerbi_workspace_id",
            "OPENAI_API_KEY": "openai_api_key",
            "OPENAI_BASE_URL": "openai_base_url",
            "LLM_MODEL": "llm_model",
        }
        for env_var, attr in env_map.items():
            value = os.getenv(env_var)
            if value is not None:
                setattr(self, attr, value)

    def validate(self) -> list:
        """
        Return a list of missing required settings.
        Returns an empty list if everything is configured.
        """
        issues = []

        if not self.master_encryption_key:
            issues.append("MASTER_ENCRYPTION_KEY is not set")
        if not self.azure_tenant_id:
            issues.append("AZURE_TENANT_ID is not set")
        if not self.azure_client_id:
            issues.append("AZURE_CLIENT_ID is not set")
        if not self.azure_client_secret:
            issues.append("AZURE_CLIENT_SECRET is not set")
        if not self.openai_api_key:
            issues.append("OPENAI_API_KEY is not set")

        return issues
