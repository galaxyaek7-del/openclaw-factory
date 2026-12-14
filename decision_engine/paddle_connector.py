"""
Paddle Connector (P2) — Secure, isolated wrapper for Paddle distribution/revenue integration.
Enforces P2 governance: PREVIEW / SIMULATION mode by default.
"""

import json
import uuid
import os
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional
from pathlib import Path
from channels import registry as channel_registry

# Lifecycle States
DEFINED = "DEFINED"
AUTHENTICATED = "AUTHENTICATED"
HEALTHY = "HEALTHY"
AVAILABLE = "AVAILABLE"
AUTHORIZED = "AUTHORIZED"
BLOCKED = "BLOCKED"
FAILED = "FAILED"

# Execution Modes
DRY_RUN = "DRY_RUN"
SIMULATED = "SIMULATED"
EXEC_AUTHORIZED = "AUTHORIZED"

# Payment States (do NOT auto-convert UNKNOWN -> COMPLETED)
PAYMENT_INITIATED = "INITIATED"
PAYMENT_PENDING = "PENDING"
PAYMENT_COMPLETED = "COMPLETED"
PAYMENT_FAILED = "FAILED"
PAYMENT_REFUNDED = "REFUNDED"
PAYMENT_CANCELLED = "CANCELLED"
PAYMENT_UNKNOWN = "UNKNOWN"
PAYMENT_VERIFIED = "VERIFIED"
PAYMENT_INVALID = "INVALID"

# Verification outcomes
VERIFY_VERIFIED = "VERIFIED"
VERIFY_INVALID = "INVALID"
VERIFY_UNKNOWN = "UNKNOWN"
VERIFY_FAILED = "FAILED"
VERIFY_DUPLICATE_SUPPRESSED = "DUPLICATE_SUPPRESSED"

class PaddleConnector:
    def __init__(self, data_path="data/paddle_connector.jsonl"):
        self.data_path = Path(data_path)
        os.makedirs(self.data_path.parent, exist_ok=True)
        self.arm = None
        self._seen_event_ids = set()
        self._initialize_arm()

    def _initialize_arm(self):
        # Retrieve the existing PaddleArm instance
        try:
            self.arm = channel_registry.get("paddle")
        except Exception:
            self.arm = None

    def _append_event(self, event: Dict[str, Any]):
        event["timestamp"] = datetime.now(timezone.utc).isoformat()
        with open(self.data_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(event) + "\n")

    def get_status(self) -> Dict[str, Any]:
        """Returns connector status."""
        if not self.arm:
            return {"status": BLOCKED, "reason": "Arm not registered"}
        return {"status": AVAILABLE, "health": self.arm.status().value}

    def simulate_checkout(self, product_id: str, amount: float, currency: str = "USD") -> Dict[str, Any]:
        """Simulates checkout process without real financial impact."""
        event = {
            "action": "SIMULATE_CHECKOUT",
            "checkout_id": f"CO-{uuid.uuid4().hex[:10]}",
            "product_id": product_id,
            "amount": amount,
            "currency": currency,
            "result": "SUCCESS",
            "reality_state": "SIMULATED",
            "payment_state": PAYMENT_INITIATED
        }
        self._append_event(event)
        return event

    def validate_mapping(self, product_id: str, price: float, currency: str = "USD") -> Dict[str, Any]:
        """Validates that the proposed paddle mapping matches the product truth.

        Returns BLOCKED on any mismatch — never silently mutates price/currency.
        """
        rec = self._read_product_record(product_id)
        if rec is None:
            return {"status": "BLOCKED", "reason": "Product record not found", "reality_state": "UNKNOWN"}
        expected_price = rec.get("price")
        expected_currency = rec.get("currency", "USD")
        if expected_price is None:
            return {"status": "BLOCKED", "reason": "Product price UNKNOWN", "reality_state": "UNKNOWN"}
        if abs(float(expected_price) - float(price)) > 1e-9:
            return {"status": "BLOCKED", "reason": f"Price mismatch {expected_price} != {price}", "reality_state": "UNKNOWN"}
        if expected_currency != currency:
            return {"status": "BLOCKED", "reason": f"Currency mismatch {expected_currency} != {currency}", "reality_state": "UNKNOWN"}
        return {"status": "PASS", "product_id": product_id, "price": price, "currency": currency, "reality_state": "SIMULATED"}

    def _read_product_record(self, product_id: str) -> Optional[Dict[str, Any]]:
        # Read from the generation log to obtain real product truth (read-only).
        try:
            with open("books/_generation_log.jsonl", encoding="utf-8") as f:
                text = f.read()
            import re
            # Find the production_id occurrence and capture nearby price/currency
            idx = text.find(f'"production_id": "{product_id}"')
            if idx == -1:
                return None
            window = text[idx-800:idx+800]
            price_m = re.search(r'"price":\s*([0-9.]+)', window)
            cur_m = re.search(r'"currency":\s*"([^"]+)"', window)
            return {
                "production_id": product_id,
                "price": float(price_m.group(1)) if price_m else None,
                "currency": cur_m.group(1) if cur_m else "USD",
            }
        except Exception:
            return None

    def simulate_payment(self, checkout_id: str, product_id: str, amount: float,
                         currency: str = "USD", status: str = PAYMENT_COMPLETED,
                         signature_valid: bool = True, event_id: Optional[str] = None) -> Dict[str, Any]:
        """Simulates a payment event. Idempotent by event_id (one logical transaction)."""
        event_id = event_id or f"EVT-{uuid.uuid4().hex[:12]}"
        if event_id in self._seen_event_ids:
            existing = {
                "action": "SIMULATE_PAYMENT",
                "event_id": event_id,
                "duplicate": True,
                "result": VERIFY_DUPLICATE_SUPPRESSED,
                "reality_state": "SIMULATED",
            }
            self._append_event(existing)
            return existing
        event = {
            "action": "SIMULATE_PAYMENT",
            "event_id": event_id,
            "checkout_id": checkout_id,
            "product_id": product_id,
            "amount": amount,
            "currency": currency,
            "status": status,
            "signature_valid": signature_valid,
            "payment_state": status,
            "reality_state": "SIMULATED",
        }
        self._append_event(event)
        self._seen_event_ids.add(event_id)
        return event

    def verify_payment_event(self, event: Dict[str, Any]) -> str:
        """Deterministic verification. Never converts UNKNOWN into PAID."""
        required = ["event_id", "product_id", "amount", "currency", "status"]
        if any(event.get(k) is None for k in required):
            return VERIFY_INVALID
        if not event.get("signature_valid", True):
            return VERIFY_INVALID
        status = event.get("status")
        if status == PAYMENT_COMPLETED:
            return VERIFY_VERIFIED
        if status == PAYMENT_FAILED:
            return VERIFY_FAILED
        if status == PAYMENT_REFUNDED:
            return PAYMENT_REFUNDED
        # UNKNOWN or any unrecognized status stays UNKNOWN — never PAID/VERIFIED
        return VERIFY_UNKNOWN

    def is_duplicate(self, event_id: str) -> bool:
        return event_id in self._seen_event_ids

    def simulate_refund(self, event_id: str, amount: float) -> Dict[str, Any]:
        """Simulates a refund event. Distinct from sale; never mutates real ledger."""
        refund = {
            "action": "SIMULATE_REFUND",
            "ref_event_id": event_id,
            "amount": amount,
            "payment_state": PAYMENT_REFUNDED,
            "reality_state": "SIMULATED",
        }
        self._append_event(refund)
        return refund

    def authorize_execution(self, mode: str):
        """Authorizes live execution if allowed."""
        if mode != EXEC_AUTHORIZED:
            raise ValueError("Only AUTHORIZED mode allowed here")
        # Explicit Founder Action Required for full authorization
        # Placeholder for audit trail
        self._append_event({"action": "AUTHORIZE", "mode": mode})

# Singleton
paddle_connector = PaddleConnector()
