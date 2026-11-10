"""Verification extension point. Generic HMAC is an explicit ReconX protocol, not a branded provider algorithm."""
from abc import ABC, abstractmethod
from hashlib import sha256
from hmac import compare_digest, new
import os
import re
import time
from fastapi import HTTPException
from app.core.config import get_settings

class WebhookVerifier(ABC):
    @abstractmethod
    def verify(self, body: bytes, headers, policy: dict) -> str | None:
        """Validate authenticity and return a transport replay identity when supported."""

class ReconXHMACVerifier(WebhookVerifier):
    def verify(self, body, headers, policy):
        reference = policy.get('secret_env', '')
        if not re.fullmatch(r'[A-Z][A-Z0-9_]{0,127}', reference):
            raise HTTPException(503, 'Webhook verification is unavailable')
        secret = os.environ.get(reference)
        if not secret or len(secret) < 32:
            raise HTTPException(503, 'Webhook verification is unavailable')
        timestamp = headers.get('x-reconx-timestamp', '')
        signature = headers.get('x-reconx-signature', '')
        try:
            valid_time = abs(time.time() - int(timestamp)) <= min(int(policy.get('max_age_seconds', 300)), 900)
        except (ValueError, TypeError):
            valid_time = False
        expected = new(secret.encode(), timestamp.encode() + b'.' + body, sha256).hexdigest()
        if not valid_time or not compare_digest(expected.encode(), signature.encode()):
            raise HTTPException(401, 'Webhook signature or timestamp is invalid')
        return sha256((timestamp + ':' + expected).encode()).hexdigest()

VERIFIERS: dict[str, WebhookVerifier] = {'reconx_hmac_sha256': ReconXHMACVerifier()}

def verify(body, headers, policy):
    verifier = VERIFIERS.get(policy.get('verifier'))
    if verifier:
        return verifier.verify(body, headers, policy)
    if policy.get('mandatory', True) or get_settings().environment not in ['test', 'development']:
        raise HTTPException(503, 'Webhook verification is not configured')
    return None
