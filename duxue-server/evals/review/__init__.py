"""Local evidence and human review of Langfuse dataset items."""

import hashlib
import json


def digest(value):
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest()
