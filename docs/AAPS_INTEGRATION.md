# AAPS integration: POLYMATH-GEN × SINGULYAR EIR

## Purpose

This is the first executable integration slice for the animation/media production
workflow. POLYMATH-GEN remains the owner of media planning, prompt construction,
generation backends, visual criticism, montage, and run artifacts. SINGULYAR EIR
remains the owner of intent admission, capability/policy checks, operation state,
postcondition verification, and the durable evidence ledger.

The bridge is intentionally an adapter, not a second runtime.

## Reuse map

| Concern | Existing owner | Integration |
|---|---|---|
| Human media task and shot planning | `polymath-gen` | Existing `TaskSpec` and `Orchestrator` |
| Image/video execution | `polymath-gen` backends | Existing backend registry |
| Intent, policy, capability, state machine | `polymath-os/runtime` (SINGULYAR EIR) | Imported from the configured checkout |
| Durable evidence history | `polymath-os/runtime/src/sqlite_ledger.py` | Existing `SQLiteEvidenceLedger` |
| Postcondition verification | SINGULYAR EIR | Adapter exposes artifact readback as an EIR Observation |

No EIR source, ledger implementation, or policy engine is copied into this repository.

## Enable it

Keep `polymath-os` checked out beside `polymath-gen`, or point to its runtime:

```bash
export POLYMATH_OS_RUNTIME=/path/to/polymath-os/runtime
python -m polymath_gen.cli examples/task.demo_storyboard.yaml --require-eir
```

Equivalent explicit option:

```bash
python -m polymath_gen.cli examples/task.demo.yaml \
  --eir-runtime /path/to/polymath-os/runtime \
  --require-eir
```

If EIR is found beside the project, the CLI discovers it automatically. Without
EIR, legacy direct execution remains available unless `--require-eir` is set.

## Safety and completion semantics

- A media run is a non-idempotent operation. The EIR capability is therefore
  registered as `idempotent=False`; an uncertain run is never blindly repeated.
- The adapter reads the durable `state.json` and verifies that the required
  deliverable exists and is non-empty.
- Image mode requires an image artifact; video mode requires `video.mp4`;
  storyboard mode requires `storyboard.mp4`.
- Media files without a readable `state.json` produce `UNAVAILABLE`, not
  `ABSENT`: a process may have failed after creating an effect.
- A partial or missing deliverable is not reported as `CONFIRMED`.
- EIR evidence is stored at `<out>/_aaps/<intent-id>/evidence.sqlite`; each
  non-idempotent media operation has an isolated ledger, avoiding concurrent
  writers against the EIR runtime.

The adapter uses the existing EIR state machine and SQLite ledger. It does not
claim to attach the GENESIS production gates, browser-side SINGULYAR contracts,
or Task Graph Engine yet.

## Verification

The unit tests in `tests/test_singulyar_eir.py` exercise artifact readback:
confirmed image, missing video, missing storyboard render, corrupt state, and
the crash window where media exists but `state.json` does not.

Run:

```bash
python -m unittest discover -s tests -p 'test_singulyar_eir.py'
```

The EIR runtime checkout must satisfy the Python version and dependencies
declared by its own README. This bridge does not install or vendor that runtime.
