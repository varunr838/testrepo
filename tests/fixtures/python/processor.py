"""
Fixture: payments/processor.py
Tests: basic functions, class methods, decorators, async, nested functions.
"""
import functools
from payments import utils
from .validators import validate_card
from typing import Optional


# ── Decorator example ─────────────────────────────────────────────────────────

def retry(max_attempts=3):
    """Simple retry decorator factory."""
    def decorator(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            for attempt in range(max_attempts):
                try:
                    return fn(*args, **kwargs)
                except Exception:
                    if attempt == max_attempts - 1:
                        raise
        return wrapper
    return decorator


# ── Top-level function ────────────────────────────────────────────────────────

def parse_amount(raw: str) -> float:
    """Convert a raw string amount to float, stripping currency symbols."""
    cleaned = raw.strip().lstrip("$£€")
    return float(cleaned)


# ── Class with methods ────────────────────────────────────────────────────────

class PaymentProcessor:
    """Handles payment charging and refunds."""

    def __init__(self, gateway_url: str, api_key: str) -> None:
        self.gateway_url = gateway_url
        self.api_key = api_key

    @retry(max_attempts=3)
    def charge_card(self, amount: float, card_token: str) -> dict:
        """
        Charge a card via the payment gateway.
        Line 42–67 in the spec example.
        """
        validated_amount = utils.validate(amount)
        card_ok = validate_card(card_token)
        if not card_ok:
            raise ValueError("Invalid card token")
        result = self._call_gateway("charge", validated_amount, card_token)
        return result

    def refund(self, transaction_id: str, amount: Optional[float] = None) -> dict:
        return self._call_gateway("refund", transaction_id, amount)

    @staticmethod
    def supported_currencies() -> list[str]:
        return ["USD", "EUR", "GBP"]

    def _call_gateway(self, action: str, *args) -> dict:
        """Internal: makes the HTTP call to the gateway."""
        # Nested function example
        def build_payload(action, args):
            return {"action": action, "args": list(args), "key": self.api_key}

        payload = build_payload(action, args)
        response = utils.http_post(self.gateway_url, payload)
        return response


# ── Async function ────────────────────────────────────────────────────────────

async def process_batch(transactions: list[dict]) -> list[dict]:
    """Process multiple transactions asynchronously."""
    results = []
    for txn in transactions:
        amount = parse_amount(txn["amount"])
        results.append({"id": txn["id"], "amount": amount})
    return results
