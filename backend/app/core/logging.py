"""
A9 — Structured JSON logging, secret redaction, request-ID correlation,
and bounded sliding-window rate limiting for VERIDEX-AI V2.
"""

from collections import deque
from contextvars import ContextVar
from datetime import datetime, timezone
import json
import logging
import re
import threading
import time
from typing import Deque, Dict, Optional, Tuple

request_id_var: ContextVar[str] = ContextVar("request_id", default="-")

_SAFE_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")

_REDACTION_PATTERNS: Tuple[Tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?i)(authorization\s*[:=]\s*bearer\s+)[A-Za-z0-9._\-+/=]+"), r"\1[REDACTED]"),
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._\-+/=]{12,}"), r"\1[REDACTED]"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"), "[REDACTED_JWT]"),
    (re.compile(r"(?i)(password|passwd|pwd|jwt_secret|secret_key|api_key|llm_api_key|gemini_api_key|access_token)(\s*[:=]\s*['\"]?)([^'\"\s,&;}]+)"), r"\1\2[REDACTED]"),
    (re.compile(r"(?i)(postgresql(?:\+\w+)?://[^:\s/]+:)([^@\s]+)(@)"), r"\1[REDACTED]\3"),
)


def sanitize_request_id(candidate: Optional[str]) -> Optional[str]:
    if not candidate or not isinstance(candidate, str):
        return None
    cleaned = candidate.strip()
    return cleaned if _SAFE_REQUEST_ID_RE.match(cleaned) else None


def redact_sensitive(text: str) -> str:
    """Scrubs JWTs, bearer tokens, passwords, API keys, and DB URI credentials."""
    if not text:
        return text
    sanitized = str(text)
    for pattern, repl in _REDACTION_PATTERNS:
        sanitized = pattern.sub(repl, sanitized)
    return sanitized


class SecretRedactionFilter(logging.Filter):
    """Logging filter that guarantees secrets/tokens never reach structured log sinks."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            rendered = record.getMessage()
            redacted = redact_sensitive(rendered)
            if redacted != rendered:
                record.msg = redacted
                record.args = ()
        except Exception:
            record.msg = "[LOG_REDACTION_ERROR]"
            record.args = ()
        return True


class JsonLogFormatter(logging.Formatter):
    """Minimal, deterministic single-line JSON log formatter with request-ID correlation."""

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "request_id": request_id_var.get("-"),
            "message": redact_sensitive(record.getMessage()),
        }
        return json.dumps(payload, separators=(",", ":"))


def configure_structured_logging(level: int = logging.INFO) -> logging.Logger:
    """Configures root logger with JSON formatting and secret redaction (idempotent)."""
    root = logging.getLogger("veridex")
    root.setLevel(level)
    if not any(isinstance(h.formatter, JsonLogFormatter) for h in root.handlers):
        handler = logging.StreamHandler()
        handler.setFormatter(JsonLogFormatter())
        handler.addFilter(SecretRedactionFilter())
        root.addHandler(handler)
    return root


class SlidingWindowRateLimiter:
    """
    Thread-safe bounded in-memory sliding-window rate limiter keyed by (client_key, path).
    Designed for single-process protection of sensitive endpoints (/api/auth/login, /api/ask).
    Multi-replica production deployments should supplement with a shared gateway/Redis store.
    """

    def __init__(self, max_requests: int = 30, window_seconds: int = 60, max_keys: int = 10000):
        self.max_requests = max(1, int(max_requests))
        self.window_seconds = max(1, int(window_seconds))
        self.max_keys = max(100, int(max_keys))
        self._lock = threading.Lock()
        self._buckets: Dict[Tuple[str, str], Deque[float]] = {}

    def check(self, client_key: str, path: str, now: Optional[float] = None) -> Tuple[bool, int]:
        """Returns (allowed, retry_after_seconds)."""
        ts = time.monotonic() if now is None else now
        cutoff = ts - self.window_seconds
        key = (client_key or "unknown", path)
        with self._lock:
            if len(self._buckets) >= self.max_keys and key not in self._buckets:
                # Evict oldest idle bucket to bound memory usage
                oldest_key = next(iter(self._buckets))
                self._buckets.pop(oldest_key, None)
            dq = self._buckets.setdefault(key, deque())
            while dq and dq[0] <= cutoff:
                dq.popleft()
            if len(dq) >= self.max_requests:
                retry_after = max(1, int(self.window_seconds - (ts - dq[0])) + 1)
                return False, retry_after
            dq.append(ts)
            return True, 0
