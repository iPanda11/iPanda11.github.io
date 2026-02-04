"""
REST API data connector.

Securely calls external APIs with token-based authentication,
rate limiting, and response caching. All credentials are pulled
from the CredentialVault — never hard-coded.
"""

import time
from typing import Any, Dict, List, Optional

import pandas as pd
import requests

from .base import BaseConnector, ConnectionConfig
from security.encryption import EncryptionService
from security.audit import AuditLogger


class APIConnector(BaseConnector):
    """Fetch data from REST APIs with built-in security controls."""

    def __init__(
        self,
        config: ConnectionConfig,
        encryption: EncryptionService,
        audit: AuditLogger,
    ):
        super().__init__(config, encryption, audit)
        self._session: Optional[requests.Session] = None
        self._rate_limit_remaining: int = 100
        self._rate_limit_reset: float = 0

    def connect(self) -> None:
        self._session = requests.Session()

        # Set base URL
        base_url = self.config.params.get("base_url", "")
        if not base_url:
            raise ValueError("base_url is required in config params")
        self._base_url = base_url.rstrip("/")

        # Configure authentication
        auth_type = self.config.params.get("auth_type", "bearer")
        token = self.config.params.get("api_token", "")

        if auth_type == "bearer" and token:
            self._session.headers["Authorization"] = f"Bearer {token}"
        elif auth_type == "api_key":
            key_header = self.config.params.get("api_key_header", "X-API-Key")
            self._session.headers[key_header] = token
        elif auth_type == "basic":
            username = self.config.params.get("username", "")
            password = self.config.params.get("password", "")
            self._session.auth = (username, password)

        # Default headers
        self._session.headers.update({
            "Accept": "application/json",
            "User-Agent": "PowerBI-Agent/1.0",
        })

        # Set timeout defaults
        self._timeout = self.config.params.get("timeout", 30)

        self._connected = True
        self._audit.log(
            action="API_CONNECT",
            details={"base_url": self._base_url, "auth_type": auth_type},
        )

    def fetch_data(self, query: str, params: Optional[Dict] = None) -> pd.DataFrame:
        """
        Fetch data from an API endpoint.

        *query* is the endpoint path (appended to base_url).
        *params* are query string parameters.
        """
        if not self._connected or not self._session:
            raise RuntimeError("Not connected.")

        self._respect_rate_limit()

        url = f"{self._base_url}/{query.lstrip('/')}"
        response = self._session.get(url, params=params, timeout=self._timeout)
        response.raise_for_status()

        # Track rate limiting headers
        self._update_rate_limits(response)

        data = response.json()

        # Normalise nested JSON into a flat DataFrame
        if isinstance(data, list):
            df = pd.json_normalize(data)
        elif isinstance(data, dict):
            # Try common pagination patterns
            for key in ("data", "results", "items", "records", "value"):
                if key in data and isinstance(data[key], list):
                    df = pd.json_normalize(data[key])
                    break
            else:
                df = pd.json_normalize(data)
        else:
            df = pd.DataFrame([data])

        self._log_access(url, row_count=len(df))
        return df

    def fetch_paginated(
        self,
        query: str,
        params: Optional[Dict] = None,
        max_pages: int = 100,
        page_param: str = "page",
        per_page_param: str = "per_page",
        per_page: int = 100,
    ) -> pd.DataFrame:
        """Fetch all pages of a paginated API endpoint."""
        all_frames = []
        current_params = {**(params or {}), per_page_param: per_page}

        for page in range(1, max_pages + 1):
            current_params[page_param] = page
            df = self.fetch_data(query, current_params)
            if df.empty:
                break
            all_frames.append(df)
            if len(df) < per_page:
                break

        if not all_frames:
            return pd.DataFrame()
        return pd.concat(all_frames, ignore_index=True)

    def list_tables(self) -> List[str]:
        """For API connectors, tables = configured endpoints."""
        return self.config.params.get("endpoints", [])

    def get_schema(self, table: str) -> Dict[str, str]:
        """Fetch a small sample to infer column types."""
        df = self.fetch_data(table, {"per_page": "1", "limit": "1"})
        return {col: str(dtype) for col, dtype in df.dtypes.items()}

    def close(self) -> None:
        if self._session:
            self._session.close()
            self._connected = False
            self._audit.log(
                action="API_DISCONNECT",
                details={"base_url": self._base_url},
            )

    # ------------------------------------------------------------------
    # Rate limiting
    # ------------------------------------------------------------------

    def _update_rate_limits(self, response: requests.Response) -> None:
        remaining = response.headers.get("X-RateLimit-Remaining")
        reset_time = response.headers.get("X-RateLimit-Reset")
        if remaining is not None:
            self._rate_limit_remaining = int(remaining)
        if reset_time is not None:
            self._rate_limit_reset = float(reset_time)

    def _respect_rate_limit(self) -> None:
        if self._rate_limit_remaining <= 1:
            wait = max(0, self._rate_limit_reset - time.time())
            if wait > 0:
                self._audit.log(
                    action="RATE_LIMIT_WAIT",
                    details={"wait_seconds": wait},
                    severity="WARNING",
                )
                time.sleep(wait)
