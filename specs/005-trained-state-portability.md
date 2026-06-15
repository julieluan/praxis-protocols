# PROT-005 — Trained State Portability (TSP)

**Status:** Draft v0.1
**Date:** 2026-06

## 1. Problem

Once an agent has been trained, fine-tuned, or persistently personalized,
that trained state has economic value. Today it is **vendor-locked by file
format**, not by deliberate intent:

- A Hermes Skills directory cannot be loaded into OpenClaw.
- A LoRA adapter trained against one vendor's base model has no portable
  manifest declaring what base model or modality it targets.
- A prompt-cache / RAG index built by Cursor cannot be transferred to
  Continue.dev.
- A user's accumulated Anthropic "Projects" context cannot be exported to
  test against another vendor.

The 2026 user complaint, increasingly: *I trained my agent for 6 months. I
want to take it with me.* TSP standardizes the envelope so that "taking it
with you" becomes a copy command, not a custom export pipeline.

## 2. Existing approaches and why they're insufficient

| Approach | Limitation |
|----------|------------|
| Hugging Face safetensors | Standardizes the weight container; doesn't say what the weights mean or how they were trained. |
| ONNX | Standardizes inference graphs; doesn't address per-user fine-tunes. |
| Vendor "export" buttons | Inconsistent fields; no signature; recipient can't verify provenance. |
| Per-tool plugin formats | Hermes SKILL.md, OpenClaw skill bundle, Claude Skills — all different. |

## 3. TSP overview

A **TrainedState envelope** is a JSON object that wraps one of several
state-type payloads with a signed provenance header:

```json
{
  "v":              1,
  "format":         "praxis.trained_state.v1",
  "state_type":     "lora_adapter" | "skill_library" | "rag_index" |
                    "preference_set" | "softmax_classifier" | "free_form",
  "base_model": {                                // for adapter-style states
    "vendor":       "anthropic" | "meta" | "mistral" | ...,
    "family":       "claude-opus-4" | "llama-4-8b" | ...,
    "min_version":  "4.7"
  },
  "modality":       ["text"],                    // text | vision | audio | code
  "metadata": {
    "human_readable_name": "my coding apprentice",
    "training_summary":    "online distillation from Claude Code traces, June 2026",
    "n_examples":          1024,
    "tools_seen":          ["net.smtp", "fs.read", "cpu.transform"],
    "created_at":          1718500000.0
  },
  "payload_format": "json" | "safetensors" | "tar.gz",
  "payload_encoding":"inline_base64" | "external_uri",
  "payload":        "...",                        // bytes or URI
  "payload_sha256": "...",                        // hex
  "issuer_cert":    { /* PROT-001 cert */ },     // who trained / owns this
  "signature":      "..."                         // over canonical(all-except-sig)
}
```

## 4. The `state_type` enum (spec-fixed)

| state_type           | Payload semantics |
|----------------------|-------------------|
| `lora_adapter`       | Safetensors / .npz of LoRA matrices. `base_model` is required. |
| `skill_library`      | Tar of named skill files (SKILL.md format or arbitrary). |
| `rag_index`          | Vector index in a portable format (FAISS dump, plain JSON of `[vec, doc]` pairs). |
| `preference_set`     | List of `(situation, preferred_action)` tuples for in-context prefixing. |
| `softmax_classifier` | A from-scratch small classifier's weights (the Praxis v0.9 Apprentice format). |
| `free_form`          | Vendor-specific bag. Verifier can verify the signature but no semantic guarantees. |

A conforming consumer MUST:

1. Verify the signature against `issuer_cert`.
2. Check `payload_sha256` against the decoded payload.
3. Reject the envelope if the `state_type` is not in the spec's enum AND not
   prefixed with a registered vendor namespace.

## 5. Operations

### 5.1 `save(state_obj, *, identity, state_type, base_model, ...) → envelope`

Serializes `state_obj` according to its type, computes the hash, signs with
the identity's agent key.

### 5.2 `load(envelope, *, trusted_principal_pubkey) → state_obj`

Verifies signature + hash, then deserializes. Raises if untrusted.

### 5.3 `inspect(envelope) → metadata`

Read-only: returns the metadata block + verification status, without
deserializing the payload. Useful for consent UIs ("agent X wants to import
the apprentice 'my coding apprentice' trained by Y on June 2026 — accept?").

## 6. Cross-vendor compatibility table

| From → To | `lora_adapter` | `skill_library` | `softmax_classifier` |
|-----------|---------------|----------------|---------------------|
| Hermes → OpenClaw       | adapter import (if base model matches) | skill dir = tar | n/a |
| OpenClaw → Hermes       | n/a (OpenClaw has no adapter) | tar = skill dir | n/a |
| Praxis Apprentice → ... | n/a | n/a | weights array fit any TSP consumer |
| Cursor RAG → Continue   | n/a | n/a | rag_index works |

Vendor mapping tables are non-normative; this spec only standardizes the
envelope.

## 7. Security considerations

- **Compromised issuer**: a signed envelope is only trustworthy if you trust
  the principal. Consumers SHOULD pin trusted principal pubkeys explicitly
  (out-of-band exchange).
- **Payload poisoning**: signature + hash protect bytes in transit. They do
  NOT protect against malicious data inside a valid signature (e.g. a LoRA
  trained to leak prompts). Consumers SHOULD evaluate untrusted payloads in
  sandboxed inference.
- **Privacy leakage**: trained state often encodes the training data. Sharing
  envelopes between humans is a privacy-grade action; UIs MUST surface this.

## 8. Reference implementation

`praxis/protocols/portability.py` (~165 lines). Real Ed25519 envelope
signatures via the `cryptography` library; `load_state()` needs only the
trusted principal's public key. Generalizes Praxis v0.11 `persistence.py`
(signed apprentice JSON) from one `state_type` (`softmax_classifier`) to
all six.

## 9. Open questions

- Differential transfer (apply LoRA delta on top of a remote base without
  ever exposing the base).
- Tomorrow's modalities (multimodal context, agent-resident world models).
- Encrypted envelopes for cross-org sharing without revealing payloads to
  intermediaries.
