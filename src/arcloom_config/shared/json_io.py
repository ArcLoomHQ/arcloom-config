"""One JSON boundary for recipes, declarations and content digests."""

from hashlib import sha256
import json
from pathlib import Path


def reject_duplicate_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate key: {key}")
        result[key] = value
    return result


def parse_json(text):
    """Decode JSON without silently accepting repeated object keys."""
    return json.loads(text, object_pairs_hook=reject_duplicate_keys)


def read(path):
    """Read a UTF-8 JSON file, accepting an optional byte order mark."""
    return parse_json(Path(path).read_text(encoding="utf-8-sig"))


def canonical_json(value):
    """Serialize finite JSON deterministically for portable definitions."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def json_digest(value):
    """Return the SHA-256 digest of a canonical UTF-8 document."""
    return sha256(canonical_json(value).encode("utf-8")).hexdigest()
