"""
keywords.py — Criticality keyword detection for risk scoring.

WHY KEYWORDS?
-------------
Some functions are inherently critical regardless of coverage or fan-in.
A function named `charge_card` or `authenticate_user` touching payment or
auth logic should ALWAYS be flagged — even if it has 0 callers and 100% coverage.

The keyword detector scans three places:
  1. The function name itself (e.g. "charge_card")
  2. The class name, if any (e.g. "PaymentProcessor")
  3. The file path (e.g. "src/payments/billing.py")

TWO TIERS:
  CRITICAL  — triggers max criticality weight (1.0) in risk formula
              e.g. payment, auth, password, security, billing, fraud
  HIGH      — triggers elevated weight (0.5) in risk formula
              e.g. send, notify, delete, deploy, migrate, publish

MATCHING:
  Case-insensitive substring match.
  "charge_card" contains "charge" → CRITICAL
  "send_notification" contains "send" → HIGH
"""

from __future__ import annotations

from enum import Enum


class KeywordTier(str, Enum):
    CRITICAL = "CRITICAL"
    HIGH     = "HIGH"
    NONE     = "NONE"


# ── Keyword lists ─────────────────────────────────────────────────────────────

CRITICAL_KEYWORDS: frozenset[str] = frozenset({
    # Payment & financial
    "pay", "payment", "charge", "billing", "invoice", "refund",
    "transaction", "stripe", "paypal", "checkout",
    # Authentication & secrets
    "auth", "authenticate", "login", "logout", "password", "passwd",
    "secret", "token", "credential", "oauth", "jwt", "session",
    # Security
    "security", "encrypt", "decrypt", "hash", "sign", "verify",
    "signature", "certificate", "tls", "ssl",
    # Fraud & compliance
    "fraud", "kyc", "aml", "compliance", "audit",
    # Critical data ops
    "pii", "gdpr", "personal",
})

HIGH_KEYWORDS: frozenset[str] = frozenset({
    # Communication
    "send", "email", "sms", "notify", "notification",
    "webhook", "push", "alert", "message",
    # Pub/sub & queues
    "publish", "subscribe", "enqueue", "dispatch", "emit",
    # Destructive operations
    "delete", "drop", "purge", "wipe", "remove", "truncate",
    # Infrastructure
    "migrate", "deploy", "rollback", "backup", "restore",
    "provision", "teardown",
    # External
    "request", "http", "api", "client", "upload", "download",
})


# ── Detector ──────────────────────────────────────────────────────────────────

class KeywordDetector:
    """
    Detect criticality keywords in function names, class names, and file paths.

    Usage
    -----
        detector = KeywordDetector()
        tier, matched = detector.detect("charge_card", class_name="PaymentProcessor")
        # tier == KeywordTier.CRITICAL, matched == ["charge", "payment"]
    """

    def __init__(
        self,
        critical: frozenset[str] = CRITICAL_KEYWORDS,
        high: frozenset[str] = HIGH_KEYWORDS,
    ) -> None:
        self._critical = critical
        self._high = high

    def detect(
        self,
        fn_name: str,
        class_name: str | None = None,
        file_path: str = "",
    ) -> tuple[KeywordTier, list[str]]:
        """
        Check all three sources for keywords.

        Returns
        -------
        (KeywordTier, list_of_matched_keywords)
        The list contains every keyword that matched, for the explanation vector.
        """
        # Combine all text to search, lowercased
        # Split qualified names like "PaymentProcessor.charge_card" into tokens
        tokens = self._tokenise(fn_name)
        if class_name:
            tokens.extend(self._tokenise(class_name))
        if file_path:
            tokens.extend(self._tokenise(file_path))

        text = " ".join(tokens).lower()

        matched_critical: list[str] = []
        matched_high: list[str] = []

        for kw in self._critical:
            if kw in text:
                matched_critical.append(kw)

        for kw in self._high:
            if kw in text:
                matched_high.append(kw)

        if matched_critical:
            return KeywordTier.CRITICAL, matched_critical

        if matched_high:
            return KeywordTier.HIGH, matched_high

        return KeywordTier.NONE, []

    @staticmethod
    def _tokenise(text: str) -> list[str]:
        """
        Split a camelCase / snake_case / dotted identifier into lowercase tokens.

        "PaymentProcessor" → ["payment", "processor"]
        "charge_card"      → ["charge", "card"]
        "src/payments/utils.py" → ["src", "payments", "utils", "py"]
        """
        import re
        # Split on non-alphanumeric characters (underscores, dots, slashes, etc.)
        parts = re.split(r"[^a-zA-Z0-9]+", text)
        result = []
        for part in parts:
            if not part:
                continue
            # Split camelCase: "chargeCard" → ["charge", "Card"]
            # Regex: find boundaries between lowercase and uppercase letters
            sub = re.sub(r"([a-z])([A-Z])", r"\1 \2", part)
            result.extend(sub.lower().split())
        return result

    def criticality_weight(
        self,
        fn_name: str,
        class_name: str | None = None,
        file_path: str = "",
    ) -> float:
        """
        Return the criticality weight to use in the risk formula:
          CRITICAL → 1.0
          HIGH     → 0.5
          NONE     → 0.0
        """
        tier, _ = self.detect(fn_name, class_name, file_path)
        if tier == KeywordTier.CRITICAL:
            return 1.0
        if tier == KeywordTier.HIGH:
            return 0.5
        return 0.0
