"""
Praxis — an agent architecture that learns in its weights (beats Hermes) and is
capability-secure by construction (beats OpenClaw), on a model-agnostic,
local-first, offline-runnable core.

Pillars:
  1. ExperienceEngine  — weight-level continual learning from verified experience
  2. CapabilityBroker + Registry — scoped/auditable trust gate, signed+scanned skills
  3. Reasoner (pluggable) + Orchestrator — model-agnostic perceive->...->learn loop
"""

from .capability import (CapabilityBroker, AuditLog, Decision, Capability,
                         is_narrower_or_equal)
from .registry import Registry, Skill, sign, scan
from .experience import ExperienceEngine, Policy
from .environments import ReachTarget, GameableReachTarget, MixedKindEnv
from .reasoner import Reasoner, MockReasoner, Plan
from .orchestrator import Orchestrator
from .governor import LearningGovernor
from .coordinator import Coordinator, SubTask, SubAgentRun
from .agency import Agency, Specialist, KINDS
from .router import Router, RouterStats
from .router_governor import RouterGovernor, EnsembleRouterGovernor
from .evidence import SignedCanary, sign_canary
from .claude_reasoner import ClaudeCLIReasoner
from .apprentice import Apprentice, featurize as apprentice_featurize, TOOLS as APPRENTICE_TOOLS
from .apprentice_reasoner import HybridReasoner
from .mcp_server import PraxisMCPServer
from .persistence import (save_apprentice, load_apprentice,
                          serialize_apprentice, deserialize_apprentice,
                          sign_blob, verify_blob)
from .quality_monitor import QualityMonitor

__version__ = "0.12.0"
__all__ = [
    "CapabilityBroker", "AuditLog", "Decision", "Capability", "is_narrower_or_equal",
    "Registry", "Skill", "sign", "scan",
    "ExperienceEngine", "Policy",
    "ReachTarget", "GameableReachTarget", "MixedKindEnv",
    "Reasoner", "MockReasoner", "Plan", "Orchestrator",
    "LearningGovernor",
    "Coordinator", "SubTask", "SubAgentRun",
    "Agency", "Specialist", "KINDS",
    "Router", "RouterStats", "RouterGovernor", "EnsembleRouterGovernor",
    "SignedCanary", "sign_canary",
    "ClaudeCLIReasoner",
    "Apprentice", "apprentice_featurize", "APPRENTICE_TOOLS", "HybridReasoner",
    "PraxisMCPServer",
    "save_apprentice", "load_apprentice",
    "serialize_apprentice", "deserialize_apprentice",
    "sign_blob", "verify_blob",
    "QualityMonitor",
]
