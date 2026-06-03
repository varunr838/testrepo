"""
test_keywords.py — Tests for the criticality keyword detector.
"""

from __future__ import annotations

from ripple.risk.keywords import KeywordDetector, KeywordTier, CRITICAL_KEYWORDS, HIGH_KEYWORDS

detector = KeywordDetector()


def test_payment_keyword_is_critical():
    tier, matches = detector.detect("charge_card")
    assert tier == KeywordTier.CRITICAL
    assert "charge" in matches


def test_send_keyword_is_high():
    tier, matches = detector.detect("send_notification")
    assert tier == KeywordTier.HIGH
    assert "send" in matches


def test_no_keyword_is_none():
    tier, matches = detector.detect("calculate_average", file_path="src/math/helpers.py")
    assert tier == KeywordTier.NONE
    assert matches == []


def test_file_path_triggers_critical():
    """File path containing 'payment' should trigger CRITICAL even if fn name is neutral."""
    tier, matches = detector.detect("process_data", file_path="src/payments/billing.py")
    assert tier == KeywordTier.CRITICAL


def test_class_name_triggers_critical():
    tier, matches = detector.detect("run", class_name="AuthenticationManager")
    assert tier == KeywordTier.CRITICAL


def test_criticality_weight_critical():
    w = detector.criticality_weight("authenticate_user")
    assert w == 1.0


def test_criticality_weight_high():
    w = detector.criticality_weight("send_sms")
    assert w == 0.5


def test_criticality_weight_none():
    w = detector.criticality_weight("calculate_tax", file_path="src/math.py")
    assert w == 0.0


def test_camel_case_tokenised():
    """PaymentProcessor should tokenise to ['payment', 'processor'] → CRITICAL."""
    tier, _ = detector.detect("run", class_name="PaymentProcessor")
    assert tier == KeywordTier.CRITICAL


def test_keywords_are_frozensets():
    assert isinstance(CRITICAL_KEYWORDS, frozenset)
    assert isinstance(HIGH_KEYWORDS, frozenset)
    assert "pay" in CRITICAL_KEYWORDS
    assert "send" in HIGH_KEYWORDS
