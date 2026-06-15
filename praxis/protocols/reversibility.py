"""
PROT-004 Reversibility Protocol — reference implementation.

Spec: specs/004-reversibility.md

Four reversibility classes (R0 trivial / R1 mediated / R2 logged / R3
irreversible). Workflow composition takes the worst-case class.
"""

import hashlib
import time
from dataclasses import dataclass, field, asdict
from typing import Optional, List, Callable, Iterable


# ---- enum-ish class -------------------------------------------------------
class ActionClass:
    R0_TRIVIAL      = "R0"      # agent-local state change, fully revertible
    R1_MEDIATED     = "R1"      # target system supports undo within deadline
    R2_LOGGED       = "R2"      # irreversible at target, but auditable for reconstruction
    R3_IRREVERSIBLE = "R3"      # cannot be undone by any party we know

    _ORDER = {R0_TRIVIAL: 0, R1_MEDIATED: 1, R2_LOGGED: 2, R3_IRREVERSIBLE: 3}

    @classmethod
    def worse(cls, a: str, b: str) -> str:
        return a if cls._ORDER[a] >= cls._ORDER[b] else b

    @classmethod
    def rank(cls, c: str) -> int:
        return cls._ORDER[c]


@dataclass
class AnnotatedAction:
    """Carries a reversibility annotation alongside an action description."""
    tool: str
    args: dict
    cls: str                                            # ActionClass.R0..R3
    undo_handle: Optional[str] = None
    undo_deadline: Optional[float] = None
    logged_payload: Optional[str] = None
    description: str = ""

    def to_audit_field(self) -> dict:
        return {
            "class":          self.cls,
            "undo_handle":    self.undo_handle,
            "undo_deadline":  self.undo_deadline,
            "logged_payload": self.logged_payload,
        }

    def is_actionable_now(self, now: Optional[float] = None) -> bool:
        """For R1: still within the undo window?"""
        if self.cls != ActionClass.R1_MEDIATED:
            return self.cls == ActionClass.R0_TRIVIAL
        if self.undo_deadline is None:
            return False
        return (now or time.time()) < self.undo_deadline


# ---- spec § 5.1 — annotate -----------------------------------------------
def annotate(tool: str, args: dict,
              *, baseline_class: str = ActionClass.R3_IRREVERSIBLE,
              undo_handle: Optional[str] = None,
              undo_deadline: Optional[float] = None,
              raw_payload: Optional[bytes] = None,
              description: str = "") -> AnnotatedAction:
    """Helper for tool servers: build an annotation. `raw_payload` is hashed
    automatically for R2."""
    cls = baseline_class
    payload_hash = None
    if raw_payload is not None and cls == ActionClass.R2_LOGGED:
        payload_hash = hashlib.sha256(raw_payload).hexdigest()
    return AnnotatedAction(
        tool=tool, args=dict(args), cls=cls,
        undo_handle=undo_handle, undo_deadline=undo_deadline,
        logged_payload=payload_hash, description=description,
    )


# ---- spec § 6 — composition ----------------------------------------------
def compose_reversibility(actions: Iterable[AnnotatedAction]) -> str:
    """Workflow class = worst class among constituents."""
    worst = ActionClass.R0_TRIVIAL
    for a in actions:
        worst = ActionClass.worse(worst, a.cls)
    return worst


# ---- spec § 5.2 — undo ---------------------------------------------------
class UndoRegistry:
    """Per-agent map: undo_handle → callable that performs the actual revert.
    The handle is what a tool server returns from a successful R1 call.
    `undo()` looks it up, calls it, and returns the result."""

    def __init__(self):
        self._handles: dict[str, Callable[[], str]] = {}

    def register(self, handle: str, undo_callable: Callable[[], str]):
        self._handles[handle] = undo_callable

    def undo(self, handle: str, agent: str,
              capability_authorizer: Callable[[str], bool],
              audit_hook: Optional[Callable] = None) -> tuple[bool, str]:
        """Spec § 5.2. `capability_authorizer(handle)` returns True iff this
        agent holds a PROT-002 cap for the original action (proves it didn't
        steal the handle)."""
        if not capability_authorizer(handle):
            if audit_hook:
                audit_hook("undo", handle=handle, decision="deny",
                            reason="no capability for original action")
            return False, "no capability authorizes undo of this action"
        fn = self._handles.get(handle)
        if fn is None:
            if audit_hook:
                audit_hook("undo", handle=handle, decision="deny",
                            reason="unknown undo handle")
            return False, "unknown undo handle"
        try:
            msg = fn() or "ok"
        except Exception as e:
            if audit_hook:
                audit_hook("undo", handle=handle, decision="deny",
                            reason=f"undo target failed: {e}")
            return False, f"undo target failed: {e}"
        if audit_hook:
            audit_hook("undo", handle=handle, decision="allow", reason=msg)
        return True, msg
