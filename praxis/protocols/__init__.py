"""
Praxis Agent Protocols — reference implementations for the six draft specs.

Each module is a small (~150-250 line) implementation of one protocol from
specs/. All use HMAC-SHA256 as a stand-in for Ed25519 to remain stdlib-only;
production deployments should swap in real signature schemes.

See specs/README.md for the protocol overview.
See demo_all.py in this directory for an end-to-end scenario exercising all six.
"""

from .identity      import Identity, Cert, sign_cert, verify_cert
from .delegation    import Capability, Broker, derive_capability, narrower_or_equal
from .audit         import AuditChain, AuditEntry, AuditEnvelope
from .reversibility import ActionClass, AnnotatedAction, compose_reversibility
from .portability   import TrainedState, save_state, load_state
from .federation    import Persona, Federation, Message
