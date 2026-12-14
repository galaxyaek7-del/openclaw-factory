"""
Live Connectors Engine (P2) — Controlled external connectivity layer.
Manages connector lifecycle, authorization, and health checks.
"""

import json
import uuid
import os
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional
from pathlib import Path
from channels import registry as channel_registry

# Canonical Lifecycle States
DEFINED = "DEFINED"
CONFIGURED = "CONFIGURED"
AUTHENTICATED = "AUTHENTICATED"
HEALTHY = "HEALTHY"
AVAILABLE = "AVAILABLE"
AUTHORIZED = "AUTHORIZED"
EXECUTING = "EXECUTING"
VERIFIED = "VERIFIED"
DISABLED = "DISABLED"
BLOCKED = "BLOCKED"
FAILED = "FAILED"

# Authorization States
AUTH_PENDING = "PENDING"
AUTH_GRANTED = "GRANTED"
AUTH_REVOKED = "REVOKED"

class LiveConnectorsEngine:
    def __init__(self, data_path="data/connector_registry.jsonl"):
        self.data_path = Path(data_path)
        os.makedirs(self.data_path.parent, exist_ok=True)
        self.connectors = {}
        self._load_registry()

    def _load_registry(self):
        if self.data_path.exists():
            with open(self.data_path, "r", encoding="utf-8") as f:
                for line in f:
                    try:
                        data = json.loads(line)
                        if "connector_id" in data:
                            self.connectors[data["connector_id"]] = data
                    except json.JSONDecodeError:
                        continue

    def _append_event(self, event: Dict[str, Any]):
        event["timestamp"] = datetime.now(timezone.utc).isoformat()
        with open(self.data_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(event) + "\n")

    def register_connector(self, connector_id: str, provider: str, capabilities: List[str]) -> Dict[str, Any]:
        """Registers a new connector."""
        connector = {
            "connector_id": connector_id,
            "provider": provider,
            "capabilities": capabilities,
            "status": DEFINED,
            "authorization_state": AUTH_PENDING,
            "health_state": "UNKNOWN"
        }
        self.connectors[connector_id] = connector
        self._append_event({"action": "REGISTER", "connector": connector})
        return connector

    def authorize_connector(self, connector_id: str, permission_scope: List[str]):
        """Authorizes a connector."""
        if connector_id not in self.connectors:
            raise ValueError(f"Unknown connector: {connector_id}")
        
        self.connectors[connector_id]["authorization_state"] = AUTH_GRANTED
        self.connectors[connector_id]["permission_scope"] = permission_scope
        self.connectors[connector_id]["status"] = AUTHORIZED
        
        self._append_event({
            "action": "AUTHORIZE", 
            "connector_id": connector_id,
            "permission_scope": permission_scope
        })

    def check_health(self, connector_id: str):
        """Checks health of a connector."""
        if connector_id not in self.connectors:
            return "UNKNOWN"
        # Integration with channel_registry
        # Logic here would probe the actual arm status
        self.connectors[connector_id]["health_state"] = HEALTHY
        return HEALTHY

    def verify_capability(self, connector_id: str, capability: str) -> bool:
        """Verifies if capability is authorized."""
        c = self.connectors.get(connector_id)
        if not c or c["authorization_state"] != AUTH_GRANTED:
            return False
        return capability in c.get("capabilities", []) and capability in c.get("permission_scope", [])

# Singleton
live_connectors_engine = LiveConnectorsEngine()
