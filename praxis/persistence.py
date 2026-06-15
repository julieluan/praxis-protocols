"""
Persistence for Praxis trained state (v0.11) — JSON dump + HMAC signing.

The v0.9 promise that the user's subscription "gets cheaper over time" is hollow
if the apprentice is rebuilt fresh every process restart. v0.11 fixes that with
a tiny round-trippable JSON format and the same HMAC primitive as v0.7 — so a
trained apprentice survives restart, and can be moved between machines without
trusting the carrier.

  >>> save_apprentice(a, "state.json", key=MY_KEY)        # before exit
  >>> a = load_apprentice("state.json", verify_key=MY_KEY) # after restart

Format is small (~10 KB at hidden=24), deterministic JSON, and forward-versioned.
"""

import json
import hmac
import hashlib

from .apprentice import Apprentice, IN_DIM, TOOLS


APPRENTICE_FORMAT_VERSION = 1
DEFAULT_KEY = b"praxis-apprentice-trusted-publisher-key"


def serialize_apprentice(a):
    """Apprentice -> JSON-serializable dict (NO signature yet)."""
    return {
        "format_version": APPRENTICE_FORMAT_VERSION,
        "in_dim": a.in_dim,
        "hidden": a.hidden,
        "out_dim": a.out_dim,
        "tools": list(TOOLS),
        "lr": a.lr,
        "W1": a.W1,
        "b1": a.b1,
        "W2": a.W2,
        "b2": a.b2,
        "n_updates": a.n_updates,
        "classes_seen": sorted(a.classes_seen),
    }


def deserialize_apprentice(blob):
    """Dict -> Apprentice. Validates shape against the running code."""
    if blob.get("format_version") != APPRENTICE_FORMAT_VERSION:
        raise ValueError(f"unsupported format_version: {blob.get('format_version')}")
    if blob.get("tools") != list(TOOLS):
        raise ValueError("tool list mismatch — blob was trained on a different tool set")
    if blob.get("in_dim") != IN_DIM:
        raise ValueError(f"feature dim mismatch: blob {blob.get('in_dim')} vs current {IN_DIM}")
    a = Apprentice(hidden=blob["hidden"], lr=blob["lr"])
    a.W1 = [list(row) for row in blob["W1"]]
    a.b1 = list(blob["b1"])
    a.W2 = [list(row) for row in blob["W2"]]
    a.b2 = list(blob["b2"])
    a.n_updates = blob.get("n_updates", 0)
    a.classes_seen = set(blob.get("classes_seen", []))
    return a


# ---- HMAC signing (same primitive as v0.7 SignedCanary) ---------------------
def _canonical(blob_wo_sig):
    return json.dumps(blob_wo_sig, sort_keys=True).encode()

def sign_blob(blob, key):
    """Return a copy with a `signature` field added (HMAC-SHA256 over canonical)."""
    unsigned = {k: v for k, v in blob.items() if k != "signature"}
    sig = hmac.new(key, _canonical(unsigned), hashlib.sha256).hexdigest()
    return {**blob, "signature": sig}

def verify_blob(blob, key):
    if "signature" not in blob:
        return False
    unsigned = {k: v for k, v in blob.items() if k != "signature"}
    expected = hmac.new(key, _canonical(unsigned), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, blob["signature"])


# ---- file helpers ----------------------------------------------------------
def save_apprentice(apprentice, path, key=None):
    """Serialize → optionally sign → write."""
    blob = serialize_apprentice(apprentice)
    if key is not None:
        blob = sign_blob(blob, key)
    with open(path, "w") as f:
        json.dump(blob, f)

def load_apprentice(path, verify_key=None):
    """Read → optionally verify signature → deserialize. Raises ValueError on
    verification failure (tamper / wrong key / corrupt blob)."""
    with open(path, "r") as f:
        blob = json.load(f)
    if verify_key is not None:
        if not verify_blob(blob, verify_key):
            raise ValueError("signature verification failed — blob tampered with or wrong key")
    return deserialize_apprentice(blob)
