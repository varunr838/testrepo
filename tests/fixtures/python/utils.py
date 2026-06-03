"""
Fixture: utils.py — tests star imports and standalone helpers.
"""
from typing import Any
from os.path import *   # star import — hardest to resolve


def validate(value: Any) -> Any:
    """Generic validator — raises if value is falsy."""
    if not value:
        raise ValueError(f"Invalid value: {value!r}")
    return value


def http_post(url: str, payload: dict) -> dict:
    """Stub HTTP POST. Real implementation uses httpx."""
    return {"status": "ok", "url": url, "payload": payload}


def deep_nested():
    """Test: three levels of nesting."""
    def level_one():
        def level_two():
            return validate("deep")
        return level_two()
    return level_one()


class CacheManager:
    """Test: star-imported join() is used in a method."""

    def cache_key(self, *parts: str) -> str:
        return join(*parts)   # join is star-imported from os.path
