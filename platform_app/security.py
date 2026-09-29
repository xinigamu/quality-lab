import hashlib
import json
import re
from cryptography.fernet import Fernet


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def encrypt(values, settings):
    return Fernet(settings.encryption_key.encode()).encrypt(json.dumps(values).encode()).decode()


def decrypt(value, settings):
    return json.loads(Fernet(settings.encryption_key.encode()).decrypt(value.encode())) if value else {}


def redact(value, secrets=()):
    if isinstance(value, dict):
        return {k: '[REDACTED]' if re.search(r'password|token|secret|passwd', k, re.I) else redact(v, secrets) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v, secrets) for v in value]
    if not isinstance(value, str):
        return value
    for item in sorted((str(s) for s in secrets if s), key=len, reverse=True):
        value = value.replace(item, '[REDACTED]')
    return re.sub(r'(?i)((?:password|passwd|access_token|bearer|secret)\s*[=: ]\s*)[^\s,;\"<>]+', r'\1[REDACTED]', value)
