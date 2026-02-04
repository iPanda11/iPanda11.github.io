"""
Audit logging for tracking all agent operations.

Every data access, transformation, API call, and dashboard operation
is recorded with timestamps, user context, and operation metadata.
Logs are written to both a structured JSON log file and Python's
standard logging, and can optionally be forwarded to a SIEM.
"""

import json
import logging
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional


logger = logging.getLogger("powerbi_agent.audit")


class AuditLogger:
    """Structured audit logger with file and optional remote sinks."""

    def __init__(
        self,
        log_dir: str = "audit_logs",
        log_level: int = logging.INFO,
        enable_console: bool = True,
    ):
        self._log_dir = Path(log_dir)
        self._log_dir.mkdir(parents=True, exist_ok=True)

        self._log_file = self._log_dir / f"audit_{datetime.now(timezone.utc).strftime('%Y%m%d')}.jsonl"

        # Configure Python logger
        handler = logging.FileHandler(self._log_dir / "audit.log")
        handler.setLevel(log_level)
        formatter = logging.Formatter(
            "%(asctime)s | %(levelname)s | %(message)s",
            datefmt="%Y-%m-%dT%H:%M:%SZ",
        )
        handler.setFormatter(formatter)
        logger.addHandler(handler)
        logger.setLevel(log_level)

        if enable_console:
            console = logging.StreamHandler()
            console.setLevel(log_level)
            console.setFormatter(formatter)
            logger.addHandler(console)

    # ------------------------------------------------------------------
    # Core logging
    # ------------------------------------------------------------------

    def log(
        self,
        action: str,
        details: Optional[Dict[str, Any]] = None,
        user: Optional[str] = None,
        severity: str = "INFO",
        data_classification: Optional[str] = None,
    ) -> str:
        """
        Record an audit event.

        Returns the unique event_id for correlation.
        """
        event_id = str(uuid.uuid4())
        record = {
            "event_id": event_id,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "action": action,
            "user": user or os.getenv("USER", "system"),
            "severity": severity,
            "details": details or {},
        }
        if data_classification:
            record["data_classification"] = data_classification

        # Write structured JSON line
        with open(self._log_file, "a") as f:
            f.write(json.dumps(record) + "\n")

        # Also emit through Python logging
        log_fn = getattr(logger, severity.lower(), logger.info)
        log_fn(f"[{event_id}] {action} | {json.dumps(details or {})}")

        return event_id

    # ------------------------------------------------------------------
    # Convenience methods for common operations
    # ------------------------------------------------------------------

    def log_data_access(
        self,
        source: str,
        query_or_path: str,
        row_count: Optional[int] = None,
        user: Optional[str] = None,
        classification: str = "INTERNAL",
    ) -> str:
        """Log a data access event (query, file read, API call)."""
        return self.log(
            action="DATA_ACCESS",
            details={
                "source": source,
                "query": query_or_path,
                "row_count": row_count,
            },
            user=user,
            data_classification=classification,
        )

    def log_data_transform(
        self,
        operation: str,
        input_shape: Optional[tuple] = None,
        output_shape: Optional[tuple] = None,
        user: Optional[str] = None,
    ) -> str:
        """Log a data transformation step."""
        return self.log(
            action="DATA_TRANSFORM",
            details={
                "operation": operation,
                "input_shape": list(input_shape) if input_shape else None,
                "output_shape": list(output_shape) if output_shape else None,
            },
            user=user,
        )

    def log_dashboard_operation(
        self,
        operation: str,
        dashboard_id: Optional[str] = None,
        dataset_id: Optional[str] = None,
        user: Optional[str] = None,
    ) -> str:
        """Log a Power BI dashboard operation."""
        return self.log(
            action="DASHBOARD_OPERATION",
            details={
                "operation": operation,
                "dashboard_id": dashboard_id,
                "dataset_id": dataset_id,
            },
            user=user,
        )

    def log_auth_event(
        self,
        event: str,
        success: bool,
        user: Optional[str] = None,
        details: Optional[Dict] = None,
    ) -> str:
        """Log an authentication/authorization event."""
        return self.log(
            action="AUTH_EVENT",
            details={
                "event": event,
                "success": success,
                **(details or {}),
            },
            user=user,
            severity="INFO" if success else "WARNING",
        )

    def log_error(
        self,
        error: str,
        context: Optional[Dict] = None,
        user: Optional[str] = None,
    ) -> str:
        """Log an error event."""
        return self.log(
            action="ERROR",
            details={"error": str(error), **(context or {})},
            user=user,
            severity="ERROR",
        )

    # ------------------------------------------------------------------
    # Query / export
    # ------------------------------------------------------------------

    def get_recent_events(self, limit: int = 50) -> list:
        """Return the most recent audit events from today's log."""
        events = []
        if self._log_file.exists():
            with open(self._log_file, "r") as f:
                for line in f:
                    line = line.strip()
                    if line:
                        events.append(json.loads(line))
        return events[-limit:]

    def export_events(self, output_path: str, start_date: Optional[str] = None) -> int:
        """Export audit events to a single JSON file. Returns count."""
        all_events = []
        for log_file in sorted(self._log_dir.glob("audit_*.jsonl")):
            if start_date:
                file_date = log_file.stem.replace("audit_", "")
                if file_date < start_date.replace("-", ""):
                    continue
            with open(log_file, "r") as f:
                for line in f:
                    line = line.strip()
                    if line:
                        all_events.append(json.loads(line))

        with open(output_path, "w") as f:
            json.dump(all_events, f, indent=2)
        return len(all_events)
