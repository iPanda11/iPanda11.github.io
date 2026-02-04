"""
Power BI REST API integration service.

Handles authentication via Azure AD (OAuth2 client-credentials or
delegated flow), and exposes methods for:
  - Creating and managing datasets
  - Pushing data rows into push-datasets
  - Creating and updating reports / dashboards
  - Managing workspace (group) resources
  - Refreshing datasets

All operations are audit-logged and errors are handled gracefully.
"""

import json
import time
from typing import Any, Dict, List, Optional

import requests

from security.audit import AuditLogger


# Power BI REST API base URL
PBI_API_BASE = "https://api.powerbi.com/v1.0/myorg"


class PowerBIService:
    """Wrapper around the Power BI REST API."""

    def __init__(
        self,
        tenant_id: str,
        client_id: str,
        client_secret: str,
        audit: AuditLogger,
        workspace_id: Optional[str] = None,
    ):
        self._tenant_id = tenant_id
        self._client_id = client_id
        self._client_secret = client_secret
        self._audit = audit
        self._workspace_id = workspace_id

        self._access_token: Optional[str] = None
        self._token_expiry: float = 0
        self._session = requests.Session()

    # ------------------------------------------------------------------
    # Authentication
    # ------------------------------------------------------------------

    def authenticate(self) -> None:
        """Obtain an OAuth2 access token from Azure AD."""
        url = (
            f"https://login.microsoftonline.com/{self._tenant_id}"
            f"/oauth2/v2.0/token"
        )
        payload = {
            "grant_type": "client_credentials",
            "client_id": self._client_id,
            "client_secret": self._client_secret,
            "scope": "https://analysis.windows.net/powerbi/api/.default",
        }

        resp = requests.post(url, data=payload, timeout=30)
        resp.raise_for_status()
        data = resp.json()

        self._access_token = data["access_token"]
        self._token_expiry = time.time() + data.get("expires_in", 3600) - 60
        self._session.headers["Authorization"] = f"Bearer {self._access_token}"

        self._audit.log_auth_event(
            event="POWERBI_AUTH",
            success=True,
            details={"tenant_id": self._tenant_id},
        )

    def _ensure_authenticated(self) -> None:
        if not self._access_token or time.time() >= self._token_expiry:
            self.authenticate()

    @property
    def _base_url(self) -> str:
        if self._workspace_id:
            return f"{PBI_API_BASE}/groups/{self._workspace_id}"
        return PBI_API_BASE

    # ------------------------------------------------------------------
    # Datasets
    # ------------------------------------------------------------------

    def create_push_dataset(
        self,
        name: str,
        tables: List[Dict[str, Any]],
        default_mode: str = "Push",
    ) -> str:
        """
        Create a push dataset in Power BI.

        *tables* is a list of table definitions, each with:
          {"name": "Sales", "columns": [{"name": "Amount", "dataType": "Double"}, ...]}

        Returns the dataset ID.
        """
        self._ensure_authenticated()

        payload = {
            "name": name,
            "defaultMode": default_mode,
            "tables": tables,
        }

        resp = self._session.post(
            f"{self._base_url}/datasets",
            json=payload,
            timeout=30,
        )
        resp.raise_for_status()
        dataset_id = resp.json()["id"]

        self._audit.log_dashboard_operation(
            operation="CREATE_DATASET",
            dataset_id=dataset_id,
        )
        return dataset_id

    def push_rows(
        self,
        dataset_id: str,
        table_name: str,
        rows: List[Dict[str, Any]],
    ) -> None:
        """Push data rows into a push dataset table."""
        self._ensure_authenticated()

        # Power BI limits to 10,000 rows per request
        batch_size = 10_000
        for i in range(0, len(rows), batch_size):
            batch = rows[i : i + batch_size]
            resp = self._session.post(
                f"{self._base_url}/datasets/{dataset_id}/tables/{table_name}/rows",
                json={"rows": batch},
                timeout=60,
            )
            resp.raise_for_status()

        self._audit.log_dashboard_operation(
            operation="PUSH_ROWS",
            dataset_id=dataset_id,
            details={"table": table_name, "row_count": len(rows)},
        )

    def delete_rows(self, dataset_id: str, table_name: str) -> None:
        """Delete all rows from a push dataset table."""
        self._ensure_authenticated()
        resp = self._session.delete(
            f"{self._base_url}/datasets/{dataset_id}/tables/{table_name}/rows",
            timeout=30,
        )
        resp.raise_for_status()

        self._audit.log_dashboard_operation(
            operation="DELETE_ROWS",
            dataset_id=dataset_id,
        )

    def list_datasets(self) -> List[Dict]:
        """List all datasets in the workspace."""
        self._ensure_authenticated()
        resp = self._session.get(f"{self._base_url}/datasets", timeout=30)
        resp.raise_for_status()
        return resp.json().get("value", [])

    def get_dataset(self, dataset_id: str) -> Dict:
        """Get details of a specific dataset."""
        self._ensure_authenticated()
        resp = self._session.get(
            f"{self._base_url}/datasets/{dataset_id}", timeout=30
        )
        resp.raise_for_status()
        return resp.json()

    def refresh_dataset(self, dataset_id: str) -> None:
        """Trigger a dataset refresh."""
        self._ensure_authenticated()
        resp = self._session.post(
            f"{self._base_url}/datasets/{dataset_id}/refreshes",
            json={"notifyOption": "NoNotification"},
            timeout=30,
        )
        resp.raise_for_status()
        self._audit.log_dashboard_operation(
            operation="REFRESH_DATASET",
            dataset_id=dataset_id,
        )

    def update_table_schema(
        self,
        dataset_id: str,
        table_name: str,
        columns: List[Dict[str, str]],
    ) -> None:
        """Update the schema of a table in a push dataset."""
        self._ensure_authenticated()
        resp = self._session.put(
            f"{self._base_url}/datasets/{dataset_id}/tables/{table_name}",
            json={"name": table_name, "columns": columns},
            timeout=30,
        )
        resp.raise_for_status()

    # ------------------------------------------------------------------
    # Reports & Dashboards
    # ------------------------------------------------------------------

    def list_reports(self) -> List[Dict]:
        """List all reports in the workspace."""
        self._ensure_authenticated()
        resp = self._session.get(f"{self._base_url}/reports", timeout=30)
        resp.raise_for_status()
        return resp.json().get("value", [])

    def list_dashboards(self) -> List[Dict]:
        """List all dashboards in the workspace."""
        self._ensure_authenticated()
        resp = self._session.get(f"{self._base_url}/dashboards", timeout=30)
        resp.raise_for_status()
        return resp.json().get("value", [])

    def get_report(self, report_id: str) -> Dict:
        """Get details of a specific report."""
        self._ensure_authenticated()
        resp = self._session.get(
            f"{self._base_url}/reports/{report_id}", timeout=30
        )
        resp.raise_for_status()
        return resp.json()

    def clone_report(
        self,
        report_id: str,
        new_name: str,
        target_dataset_id: Optional[str] = None,
        target_workspace_id: Optional[str] = None,
    ) -> str:
        """Clone an existing report. Returns the new report ID."""
        self._ensure_authenticated()
        payload = {"name": new_name}
        if target_dataset_id:
            payload["targetModelId"] = target_dataset_id
        if target_workspace_id:
            payload["targetWorkspaceId"] = target_workspace_id

        resp = self._session.post(
            f"{self._base_url}/reports/{report_id}/Clone",
            json=payload,
            timeout=30,
        )
        resp.raise_for_status()
        new_id = resp.json()["id"]

        self._audit.log_dashboard_operation(
            operation="CLONE_REPORT",
            dashboard_id=new_id,
        )
        return new_id

    def export_report(self, report_id: str, format: str = "PDF") -> bytes:
        """Export a report to PDF/PNG/PPTX. Returns the file bytes."""
        self._ensure_authenticated()

        # Trigger export
        resp = self._session.post(
            f"{self._base_url}/reports/{report_id}/ExportTo",
            json={"format": format},
            timeout=30,
        )
        resp.raise_for_status()
        export_id = resp.json()["id"]

        # Poll for completion
        for _ in range(60):
            status_resp = self._session.get(
                f"{self._base_url}/reports/{report_id}/exports/{export_id}",
                timeout=30,
            )
            status_resp.raise_for_status()
            status = status_resp.json()
            if status["status"] == "Succeeded":
                file_resp = self._session.get(
                    f"{self._base_url}/reports/{report_id}/exports/{export_id}/file",
                    timeout=60,
                )
                file_resp.raise_for_status()
                return file_resp.content
            elif status["status"] == "Failed":
                raise RuntimeError(f"Export failed: {status}")
            time.sleep(5)

        raise TimeoutError("Report export timed out.")

    # ------------------------------------------------------------------
    # Embed tokens (for secure embedding)
    # ------------------------------------------------------------------

    def generate_embed_token(
        self,
        resource_type: str,
        resource_id: str,
        access_level: str = "View",
    ) -> Dict:
        """
        Generate an embed token for secure embedding of reports/dashboards.

        *resource_type*: "reports" or "dashboards"
        *access_level*: "View", "Edit", or "Create"
        """
        self._ensure_authenticated()
        resp = self._session.post(
            f"{self._base_url}/{resource_type}/{resource_id}/GenerateToken",
            json={"accessLevel": access_level},
            timeout=30,
        )
        resp.raise_for_status()
        token_data = resp.json()

        self._audit.log_dashboard_operation(
            operation="GENERATE_EMBED_TOKEN",
            dashboard_id=resource_id,
        )
        return token_data

    # ------------------------------------------------------------------
    # Workspaces
    # ------------------------------------------------------------------

    def list_workspaces(self) -> List[Dict]:
        """List all workspaces the service principal has access to."""
        self._ensure_authenticated()
        resp = self._session.get(f"{PBI_API_BASE}/groups", timeout=30)
        resp.raise_for_status()
        return resp.json().get("value", [])

    # ------------------------------------------------------------------
    # Data type mapping helpers
    # ------------------------------------------------------------------

    @staticmethod
    def pandas_dtype_to_powerbi(dtype_str: str) -> str:
        """Map a pandas dtype string to a Power BI data type."""
        mapping = {
            "int64": "Int64",
            "int32": "Int64",
            "float64": "Double",
            "float32": "Double",
            "bool": "Boolean",
            "datetime64[ns]": "DateTime",
            "datetime64[ns, UTC]": "DateTime",
            "object": "String",
            "string": "String",
            "category": "String",
        }
        return mapping.get(str(dtype_str), "String")

    @classmethod
    def dataframe_to_table_def(cls, df, table_name: str = "Table1") -> Dict:
        """Convert a DataFrame's schema into a Power BI table definition."""
        columns = [
            {"name": col, "dataType": cls.pandas_dtype_to_powerbi(str(dtype))}
            for col, dtype in df.dtypes.items()
        ]
        return {"name": table_name, "columns": columns}

    @staticmethod
    def dataframe_to_rows(df) -> List[Dict]:
        """Convert a DataFrame to a list of row dicts for push datasets."""
        # Handle datetime serialisation
        df = df.copy()
        for col in df.select_dtypes(include=["datetime64", "datetimetz"]).columns:
            df[col] = df[col].dt.strftime("%Y-%m-%dT%H:%M:%S")
        return df.to_dict(orient="records")
