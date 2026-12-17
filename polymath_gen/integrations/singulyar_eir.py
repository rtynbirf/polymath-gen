"""Thin AAPS bridge to the existing SINGULYAR EIR runtime.

This module deliberately does not implement a second policy engine, ledger, retry
engine, or task scheduler. It adapts POLYMATH-GEN's existing Orchestrator to the
Runtime, Capability, Intent, and SQLiteEvidenceLedger already implemented in
polymath-os/runtime.
"""
from __future__ import annotations

import importlib
import json
import os
import sys
import uuid
from pathlib import Path
from typing import Any, Dict, Optional, Tuple


def discover_eir_runtime(explicit: Optional[str] = None) -> Optional[Path]:
    """Find an existing polymath-os/runtime checkout without guessing its contents."""
    candidates = []
    if explicit:
        candidates.append(Path(explicit))
    if os.environ.get("POLYMATH_OS_RUNTIME"):
        candidates.append(Path(os.environ["POLYMATH_OS_RUNTIME"]))

    project_root = Path(__file__).resolve().parents[2]
    candidates.append(project_root.parent / "polymath-os" / "runtime")

    for candidate in candidates:
        root = candidate.expanduser().resolve()
        required = (
            root / "src" / "singulyar_runtime.py",
            root / "src" / "sqlite_ledger.py",
            root / "schemas" / "intent.schema.json",
        )
        if all(path.is_file() for path in required):
            return root
    return None


def _load_eir(runtime_root: Path):
    """Load the real EIR modules from the supplied checkout, refusing path drift."""
    src = (runtime_root / "src").resolve()
    expected_runtime = (src / "singulyar_runtime.py").resolve()
    existing = sys.modules.get("singulyar_runtime")
    if existing is not None:
        loaded_from = Path(getattr(existing, "__file__", "")).resolve()
        if loaded_from != expected_runtime:
            raise RuntimeError(
                "A different singulyar_runtime is already imported: "
                f"{loaded_from}; expected {expected_runtime}"
            )
    else:
        sys.path.insert(0, str(src))

    runtime = importlib.import_module("singulyar_runtime")
    if Path(runtime.__file__).resolve() != expected_runtime:
        raise RuntimeError("Loaded SINGULYAR EIR from an unexpected path")

    ledger = importlib.import_module("sqlite_ledger")
    expected_ledger = (src / "sqlite_ledger.py").resolve()
    if Path(ledger.__file__).resolve() != expected_ledger:
        raise RuntimeError("Loaded SQLite ledger from an unexpected path")
    return runtime, ledger


def inspect_run_artifacts(run_root: str, mode: str) -> Tuple[str, Optional[Dict[str, Any]], int]:
    """Read back generated artifacts; never infer success from process exit alone.

    Returns the EIR observation triple (status, value, count). If media exists
    without a durable state.json, the result is UNAVAILABLE rather than ABSENT:
    a crash may have happened after the effect.
    """
    root = Path(run_root)
    if not root.exists():
        return "ABSENT", None, 0
    if not root.is_dir():
        return "UNAVAILABLE", None, 0

    state_files = sorted(root.glob("*/state.json"))
    media_files = [
        path for path in root.rglob("*")
        if path.is_file() and path.suffix.lower() in {".png", ".jpg", ".jpeg", ".mp4", ".webm"}
    ]

    if not state_files:
        return ("UNAVAILABLE", None, 0) if media_files else ("ABSENT", None, 0)

    latest = state_files[-1]
    try:
        report = json.loads(latest.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return "UNAVAILABLE", None, 0

    outputs = report.get("outputs")
    if not isinstance(outputs, list):
        return "PRESENT", {"status": "partial", "reason": "outputs is not a list"}, 1

    resolved_outputs = []
    for item in outputs:
        if not isinstance(item, str) or not item:
            return "PRESENT", {"status": "partial", "reason": "invalid output path"}, 1
        path = Path(item)
        if not path.is_absolute():
            path = Path.cwd() / path
        if not path.is_file() or path.stat().st_size <= 0:
            return "PRESENT", {"status": "partial", "reason": f"missing output: {item}"}, 1
        resolved_outputs.append(str(path.resolve()))

    basenames = {Path(path).name for path in resolved_outputs}
    if mode == "video":
        required = "video.mp4"
        has_required = required in basenames
    elif mode == "storyboard":
        required = "storyboard.mp4"
        has_required = required in basenames
    else:
        has_required = any(Path(path).suffix.lower() in {".png", ".jpg", ".jpeg}
                           for path in resolved_outputs)

    if not resolved_outputs or not has_required:
        return "PRESENT", {
            "status": "partial",
            "reason": "required deliverable is missing",
            "outputs": resolved_outputs,
        }, 1

    return "PRESENT", {
        "status": "complete",
        "run_dir": str(latest.parent.resolve()),
        "outputs": resolved_outputs,
    }, 1


class PolymathGenAdapter:
    """EIR adapter around the existing POLYMATH-GEN Orchestrator."""

    adapter_id = "polymath-gen"

    def __init__(self, llm, options: Dict[str, Any]):
        self.llm = llm
        self.options = dict(options)
        self.report = None

    def execute(self, intent, idempotency_key: str):
        from ..core.task import parse_task
        from ..core.orchestrator import Orchestrator

        payload = intent.payload
        spec = parse_task(payload["task"])
        options = self.options
        orchestrator = Orchestrator(
            llm=self.llm,
            out_dir=payload["run_root"],
            rounds=options["rounds"],
            threshold=options["threshold"],
            image_backend=options["image_backend"],
            video_backend=options["video_backend"],
            critic_enabled=options["critic_enabled"],
            comfy_workflow=options["comfy_workflow"],
        )
        self.report = orchestrator.run(spec)
        return {"accepted": True, "intent_id": intent.intent_id}

    def read_state(self, intent, idempotency_key: str):
        from ..core.task import parse_task

        mode = parse_task(intent.payload["task"]).mode
        status, value, count = inspect_run_artifacts(intent.payload["run_root"], mode)
        runtime, _ = _load_eir(Path(intent.payload["eir_runtime"]))
        return runtime.Observation(status, value, count)


def run_with_eir(spec, *, llm=None, out_dir="runs", rounds=2, threshold=7,
                 image_backend="auto", video_backend="auto", critic_enabled=True,
                 comfy_workflow=None, runtime_path=None) -> Dict[str, Any]:
    """Execute one media task through the existing durable SINGULYAR EIR runtime."""
    runtime_root = discover_eir_runtime(runtime_path)
    if runtime_root is None:
        raise RuntimeError(
            "SINGULYAR EIR not found. Set --eir-runtime or POLYMATH_OS_RUNTIME "
            "to the existing polymath-os/runtime directory."
        )

    eir, ledger_module = _load_eir(runtime_root)
    intent_id = uuid.uuid4().hex
    run_root = (Path(out_dir).resolve() / "_aaps" / intent_id)
    run_root.mkdir(parents=True, exist_ok=True)
    ledger_path = Path(out_dir).resolve() / "_aaps" / "evidence.sqlite"
    ledger_path.parent.mkdir(parents=True, exist_ok=True)

    adapter = PolymathGenAdapter(llm, {
        "rounds": rounds,
        "threshold": threshold,
        "image_backend": image_backend,
        "video_backend": video_backend,
        "critic_enabled": critic_enabled,
        "comfy_workflow": comfy_workflow,
    })
    ledger = ledger_module.SQLiteEvidenceLedger(ledger_path)
    try:
        capability = eir.Capability(
            capability_id="polymath-gen-media-v1",
            operation="generate_media",
            adapter_id=adapter.adapter_id,
            risk_ceiling="medium",
            offline=False,
            idempotent=False,
            local_only=False,
            priority=10,
        )
        policy = eir.Policy({"generate_media"})
        runtime = eir.Runtime(
            [capability],
            [adapter],
            policy,
            ledger=ledger,
            max_attempts=1,
        )
        intent = eir.Intent(
            intent_id=intent_id,
            description="Generate the human-requested media deliverable",
            operation="generate_media",
            payload={
                "task": spec.to_dict(),
                "run_root": str(run_root),
                "eir_runtime": str(runtime_root),
            },
            expected={"status": "complete"},
            risk="medium",
            requires_consent=False,
            constraints={},
        )
        state = runtime.run(intent)
        if state == eir.State.UNKNOWN:
            # Readback only. EIR will not repeat this non-idempotent media operation.
            state = runtime.recover(intent)

        return {
            "report": adapter.report,
            "governance": {
                "runtime": "SINGULYAR EIR",
                "state": state.value,
                "intent_id": intent_id,
                "ledger": str(ledger_path),
                "ledger_verified": bool(ledger.verify()),
            },
        }
    finally:
        ledger.close()
