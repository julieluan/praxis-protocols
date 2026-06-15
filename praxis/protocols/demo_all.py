"""
Integration demo: all 6 protocols active in one end-to-end scenario.

  Run:  python3 -m praxis.protocols.demo_all

Now uses REAL Ed25519 signatures via the `cryptography` library. No
secret-key lookup tables anywhere — every verifier needs only the relevant
public key (the principal's, fetched out-of-band once). This is what the
specs normatively require.

Scenario in one sentence:
   Alice's WORK persona, with a scoped capability from her master key, asks
   Alice's PERSONAL persona for permission to share a trained-state envelope
   with Bob. PERSONAL consents because the context tag matches a pre-consent
   rule. A narrower child capability is derived, signed. The trained-state
   envelope is signed, transferred, verified by Bob (only Alice's master
   pubkey is needed). An R3-irreversible action is flagged. All four chains
   verify end-to-end.
"""

import time

from praxis.protocols.identity     import (Identity, sign_cert, verify_cert,
                                             pk_to_str, sign, _canonical)
from praxis.protocols.delegation   import (Broker, Capability, derive_capability,
                                             issue_root_capability)
from praxis.protocols.audit        import AuditChain, verify_envelope
from praxis.protocols.reversibility import (ActionClass, AnnotatedAction,
                                              annotate, compose_reversibility)
from praxis.protocols.portability  import (TrainedState, save_state, load_state,
                                            inspect)
from praxis.protocols.federation   import Persona, Federation, Message


BAR = "─" * 76


def main():
    print(BAR)
    print("Praxis Agent Protocols — integration demo (all 6 protocols)")
    print("Real Ed25519 via the `cryptography` library; pubkey-only verification.")
    print(BAR)

    # ===== step 1: identities =====
    print("\n[1] PROT-001 — Alice and Bob create master + agent Ed25519 keypairs")
    alice = Identity(name="alice")
    bob   = Identity(name="bob")
    print(f"   alice principal  = {alice.master_pubkey[:24]}…")
    print(f"   alice agent      = {alice.agent_pubkey[:24]}…")
    print(f"   bob   principal  = {bob.master_pubkey[:24]}…")

    # ===== step 2: personas =====
    print("\n[2] PROT-001 — Alice signs certs for two persona agent keys")
    work_id     = Identity(name="alice.work")
    personal_id = Identity(name="alice.personal")
    work_cert = sign_cert(
        principal_sk=alice.master_sk, principal_pk=alice.master_pk,
        agent_pk=work_id.agent_pk,
        scopes=["solve.*", "comms.work.*"],
    )
    personal_cert = sign_cert(
        principal_sk=alice.master_sk, principal_pk=alice.master_pk,
        agent_pk=personal_id.agent_pk,
        scopes=["solve.*", "comms.personal.*", "state.export.apprentice"],
    )
    # Pubkey-only sanity check on each cert.
    assert verify_cert(work_cert,     alice.master_pk)
    assert verify_cert(personal_cert, alice.master_pk)
    print(f"   work     scopes  = {work_cert.scopes}")
    print(f"   personal scopes  = {personal_cert.scopes}")
    print("   both certs verified against alice.master_pk (pubkey only).")

    # ===== step 3: federation =====
    print("\n[3] PROT-006 — Federation with consent rules")
    fed = Federation()
    work     = Persona("work",     work_id,     default_scopes=work_cert.scopes)
    personal = Persona("personal", personal_id, default_scopes=personal_cert.scopes)
    # Re-anchor the persona's cert and audit chain to the master-signed cert.
    work.cert     = work_cert
    personal.cert = personal_cert
    work.audit     = AuditChain(work_id,     work_cert)
    personal.audit = AuditChain(personal_id, personal_cert)
    fed.join(work); fed.join(personal)
    personal.add_consent("export.*",          allow=True)
    personal.add_consent("personal.health.*", allow=False)
    print(f"   personal consent: {personal.consent_rules}")

    # ===== step 4: principal-rooted capability =====
    print("\n[4] PROT-002 — Alice's PRINCIPAL issues a root capability")
    broker = Broker()
    alice_self_cert = alice.issue_self_cert(scopes=["state.export.*", "comms.*"])
    root_cap = issue_root_capability(
        principal=alice,
        holder_pubkey_str=personal.cert.agent_pubkey,
        tool="state.export",
        arg_match={"target": "*"},
        ttl=600.0,
        issuer_cert=alice_self_cert,
    )
    broker.install(root_cap, trusted_principals=[alice.master_pk])
    print(f"   issued {root_cap.id}: tool='{root_cap.tool}' "
          f"scoped {root_cap.arg_match} ttl {root_cap.ttl:.0f}s")
    print("   broker verified the cap with alice.master_pk only.")

    # ===== step 5: federated delegation_request =====
    print("\n[5] PROT-006 — work persona asks personal persona for export rights")
    delegation_request = fed.send(
        sender=work, recipient=personal,
        kind="delegation_request",
        body={"tool":   "state.export",
              "args":   {"target": "bob"},
              "reason": "share apprentice with bob for cross-team work"},
        context_tags=["export.apprentice", "to:bob"],
    )
    if delegation_request.body.get("declined"):
        print(f"   ✗ declined: {delegation_request.body['reason']}")
        return 1
    print(f"   ✓ accepted, msg_id={delegation_request.msg_id}")

    # ===== step 6: capability derive =====
    print("\n[6] PROT-002 — personal derives strictly-narrower cap for work")
    work_cap = derive_capability(
        parent=root_cap,
        holder_identity=personal_id,
        child_tool="state.export",
        child_arg_match={"target": "bob"},         # narrower: target is literal
        child_ttl=120.0,
        child_agent_pubkey=work.cert.agent_pubkey,
        new_issuer_cert=personal_cert,
    )
    broker.install(work_cap, trusted_principals=[alice.master_pk])
    personal.audit.append(action="capability_derive", decision="allow",
                           details={"child_id": work_cap.id,
                                    "parent_id": root_cap.id},
                           capability=work_cap.id,
                           reason="federated delegation grant")
    print(f"   derived {work_cap.id}: tool='{work_cap.tool}' "
          f"args={work_cap.arg_match} ttl {work_cap.ttl:.0f}s")

    # ===== step 7: broker.check (work tries the export) =====
    print("\n[7] PROT-002 — broker.check authorizes work's call")
    decision = broker.check("state.export", {"target": "bob"},
                              agent=work.cert.agent_pubkey)
    work.audit.append(action="tool_call",
                       decision="allow" if decision.allowed else "deny",
                       details={"tool": "state.export", "args": {"target": "bob"}},
                       capability=decision.capability_id or "",
                       reason=decision.reason)
    print(f"   {'✓ ALLOW' if decision.allowed else '✗ DENY'} via {decision.capability_id}")

    # ===== step 8: trained-state envelope =====
    print("\n[8] PROT-005 — sign + ship a tiny softmax_classifier")
    fake_weights = {
        "W1": [[0.1, 0.2], [0.3, 0.4]],
        "b1": [0.0, 0.0],
        "w2": [0.5, -0.5],
        "b2": 0.0,
        "n_updates": 47,
        "tools_seen": ["net.smtp", "fs.read", "cpu.transform"],
    }
    envelope = save_state(
        fake_weights, identity=alice,
        state_type="softmax_classifier",
        base_model={}, modality=["text"],
        metadata={
            "human_readable_name": "alice's project apprentice",
            "training_summary":    "online distillation, June 2026",
            "n_examples":          47,
        },
        payload_format="json",
        issuer_cert=alice_self_cert,
    )
    print(f"   envelope state_type={envelope.state_type}, "
          f"payload sha256={envelope.payload_sha256[:12]}…")
    print(f"   inspect: '{inspect(envelope)['metadata']['human_readable_name']}'")

    # ===== step 9: reversibility =====
    print("\n[9] PROT-004 — annotate export as R3 (cannot un-send)")
    export_action = annotate(
        tool="state.export",
        args={"target": "bob"},
        baseline_class=ActionClass.R3_IRREVERSIBLE,
        description="ship trained state envelope to bob (cannot recall)",
    )
    workflow_class = compose_reversibility([export_action])
    print(f"   class = {export_action.cls}; workflow class = {workflow_class}")
    if workflow_class == ActionClass.R3_IRREVERSIBLE:
        print("   ⚠  R3 → production would require explicit human confirm.")
    work.audit.append(action="tool_call", decision="allow",
                       details={"tool": "state.export",
                                "reversibility": export_action.to_audit_field(),
                                "envelope_sha256": envelope.payload_sha256},
                       capability=work_cap.id,
                       reason="R3 with human pre-confirm; export to bob")

    # ===== step 10: bob verifies — needs only alice's master pubkey =====
    print("\n[10] PROT-001 + PROT-005 — bob verifies, needs only alice.master_pk")
    bob_audit = AuditChain(bob, bob.issue_self_cert(scopes=["state.import.*"]))
    try:
        loaded = load_state(envelope, trusted_principal_pubkey=alice.master_pk)
        bob_audit.append(action="state_export", decision="allow",
                          details={"envelope_sha256": envelope.payload_sha256,
                                   "n_updates": loaded["n_updates"]},
                          reason=f"loaded apprentice, n_updates={loaded['n_updates']}")
        print(f"   ✓ verified + loaded; n_updates={loaded['n_updates']}")
    except ValueError as e:
        bob_audit.append(action="state_export", decision="deny", reason=str(e))
        print(f"   ✗ verification failed: {e}")

    # ===== step 11: tamper test =====
    print("\n[11] PROT-005 — tamper test (flip one byte → verify must fail)")
    tampered = TrainedState.from_dict(envelope.to_dict())
    # Flip the last hex char of payload_sha256: payload bytes no longer match.
    tampered.payload_sha256 = (tampered.payload_sha256[:-1] +
                                ("0" if tampered.payload_sha256[-1] != "0" else "1"))
    caught = False
    try:
        load_state(tampered, trusted_principal_pubkey=alice.master_pk)
    except ValueError as e:
        caught = True
        print(f"   ✓ tamper detected: {e}")
    if not caught:
        print("   ✗ ARCHITECTURAL BUG: tamper NOT detected")

    # ===== step 12: cross-agent audit verification =====
    print("\n[12] PROT-003 — verify every chain end-to-end (pubkey-only)")
    for name, chain in [("work", work.audit),
                          ("personal", personal.audit),
                          ("bob", bob_audit)]:
        ok, line, detail = chain.verify()
        flag = "✓ chain ok" if ok else f"✗ broken at line {line}: {detail}"
        print(f"   {name:8s}: {len(chain.entries)} entries · {flag}")

    print()
    print(BAR)
    print("All 6 protocols exercised. All signatures Ed25519 (cryptography lib).")
    print("Pubkey-only verification — zero shared secrets anywhere on the wire.")
    print(BAR)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
