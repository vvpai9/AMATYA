"""
AMATYA Layered Memory Architecture & Memory Intelligence Engine (core/memory_engine.py)
========================================================================================
Implements Section 3 (Persistent Personal Memory) of AMATYA Phase 12:

Memory Layers:
  1. Working Memory    — Volatile scratchpad: active turn context, active task pointer, temporary entities.
  2. Episodic Memory   — Chronological log: task outcomes, user corrections, decisions, significant events.
  3. Semantic Memory   — Persistent facts, preferences, entities, relationships, confidence ratings, provenance.
  4. Procedural Memory — Reusable automation routines, trigger conditions, execution sequences.
  5. Active Task Store — Persistent task dependency graphs, step checkpoints, intermediate outputs.

Intelligence Features:
  - Provenance tracking: 'user_stated', 'observed', 'inferred', 'system'.
  - Classification: 'confirmed_fact', 'user_preference', 'assistant_inference', 'temporary_info'.
  - Contradiction Detection: Rejects or prompts when new data conflicts with confirmed facts.
  - Confidence Scoring: 0.0 to 1.0; inferences never masquerade as confirmed facts.
  - User Memory Controls: Inspect memories, correct facts, delete memory (purging all indexes),
    temporary memory disablement, and exclusion patterns.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from core.security import redact_secrets
from memory.config_manager import BASE_DIR

MEMORY_DIR = BASE_DIR / "memory"
WORKING_MEM_PATH = MEMORY_DIR / "working_memory.json"
EPISODIC_MEM_PATH = MEMORY_DIR / "episodic_memory.json"
SEMANTIC_MEM_PATH = MEMORY_DIR / "semantic_memory.json"
PROCEDURAL_MEM_PATH = MEMORY_DIR / "procedural_memory.json"
PROJECT_MEM_PATH = MEMORY_DIR / "project_memory.json"
ENGINEERING_MEM_PATH = MEMORY_DIR / "engineering_memory.json"
SENSITIVE_MEM_PATH = MEMORY_DIR / "sensitive_memory.enc"

EPISTEMIC_STATUSES = frozenset({
    "observed_fact",
    "user_assertion",
    "model_hypothesis",
    "experimentally_verified",
})

ENGINEERING_ENTITY_TYPES = frozenset({
    "circuit_project",
    "spec_revision",
    "topology_revision",
    "schematic_revision",
    "netlist_revision",
    "pdk",
    "simulator_config",
    "simulation_run",
    "test_result",
    "layout_revision",
})

_LOCK = threading.RLock()


def _atomic_write_text(path: Path, text: str, mode: int | None = None) -> None:
    """Crash-safe atomic write via optional POSIX flock + temp file + fsync + os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    lock_file = path.with_suffix(path.suffix + ".lock")
    fh_lock = None
    try:
        if os.name == "posix":
            import fcntl
            fh_lock = open(lock_file, "w", encoding="utf-8")
            fcntl.flock(fh_lock.fileno(), fcntl.LOCK_EX)
        tmp = path.with_suffix(path.suffix + f".tmp.{os.getpid()}.{threading.get_ident()}")
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        if mode is not None and os.name == "posix":
            try:
                os.chmod(tmp, mode)
            except OSError:
                pass
        os.replace(tmp, path)
    finally:
        if fh_lock is not None:
            try:
                import fcntl
                fcntl.flock(fh_lock.fileno(), fcntl.LOCK_UN)
                fh_lock.close()
            except Exception:
                pass


@dataclass
class SemanticFact:
    fact_id: str
    category: str  # preferences | identity | projects | relationships | technical | environment
    subject: str
    predicate: str
    object_value: str
    classification: str = "confirmed_fact"  # confirmed_fact | user_preference | assistant_inference | temporary_info
    provenance: str = "user_stated"         # user_stated | observed | inferred | system
    confidence: float = 1.0                 # 0.0 to 1.0
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    source_context: str = ""
    verified: bool = True
    expires_at: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class EpisodicEvent:
    event_id: str
    event_type: str  # task_completed | task_failed | user_correction | decision | preference_change
    summary: str
    details: dict[str, Any] = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)
    success: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class FactResult(dict):
    """Dictionary supporting property access for facts."""
    def to_dict(self) -> dict[str, Any]:
        return dict(self)

    @property
    def key(self) -> str:
        return self.get("predicate", "")

    @property
    def predicate(self) -> str:
        return self.get("predicate", "")

    @property
    def value(self) -> str:
        return self.get("object_value", "")

    @property
    def object_value(self) -> str:
        return self.get("object_value", "")

    @property
    def category(self) -> str:
        return self.get("category", "")

    @property
    def confidence(self) -> float:
        return float(self.get("confidence", 1.0))


class ContradictionOutcome(dict):
    """Contradiction result supporting dict keys, property access, and 2-tuple unpacking."""
    def __iter__(self):
        yield self.get("contradiction", False)
        yield self.get("existing_fact")

    @property
    def contradiction(self) -> bool:
        return bool(self.get("contradiction", False))

    @property
    def existing_value(self) -> str:
        return str(self.get("existing_value", ""))


class DeleteResult(tuple):
    def __bool__(self) -> bool:
        return bool(self[0])

    @property
    def ok(self) -> bool:
        return bool(self[0])

    @property
    def message(self) -> str:
        return str(self[1])


class MemoryEngine:
    """Central layered memory controller for AMATYA Phase 12."""

    def __init__(
        self,
        memory_dir: Path | str | None = None,
        storage_path: Path | str | None = None,
        storage_dir: Path | str | None = None,
    ) -> None:
        if storage_dir is not None:
            memory_dir = storage_dir
        if storage_path is not None:
            sp = Path(storage_path)
            memory_dir = sp.parent if sp.suffix else sp
        self.mem_dir = Path(memory_dir or MEMORY_DIR)
        self.mem_dir.mkdir(parents=True, exist_ok=True)
        self.working_path = self.mem_dir / "working_memory.json"
        self.episodic_path = self.mem_dir / "episodic_memory.json"
        self.semantic_path = self.mem_dir / "semantic_memory.json"
        self.procedural_path = self.mem_dir / "procedural_memory.json"
        self.project_path = self.mem_dir / "project_memory.json"
        self.engineering_path = self.mem_dir / "engineering_memory.json"
        self.sensitive_path = self.mem_dir / "sensitive_memory.enc"
        self.backups_dir = self.mem_dir / "backups"

        self._memory_enabled = True
        self._auto_extraction_enabled = True
        self._excluded_patterns: list[str] = [".env", "password", "token", "secret", "api_key", "credential"]

        self._working_memory: dict[str, Any] = {}
        self._episodic_memory: list[dict[str, Any]] = []
        self._semantic_memory: dict[str, dict[str, Any]] = {}
        self._procedural_memory: dict[str, dict[str, Any]] = {}
        self._project_memory: dict[str, dict[str, Any]] = {}
        self._engineering_memory: dict[str, Any] = {"artifacts": {}, "links": []}
        self._sensitive_memory: dict[str, dict[str, Any]] = {}

        self._load_all()

    def _load_all(self) -> None:
        with _LOCK:
            def _read_json(path: Path, default: Any) -> Any:
                if not path.exists():
                    return default
                try:
                    return json.loads(path.read_text(encoding="utf-8"))
                except Exception:
                    return default

            self._working_memory = _read_json(self.working_path, {})
            self._episodic_memory = _read_json(self.episodic_path, [])
            if self.semantic_path.exists():
                self._semantic_memory = _read_json(self.semantic_path, {})
            else:
                self._migrate_legacy_long_term_memory()
            self._procedural_memory = _read_json(self.procedural_path, {})
            self._project_memory = _read_json(self.project_path, {})
            eng = _read_json(self.engineering_path, {"artifacts": {}, "links": []})
            if not isinstance(eng, dict) or "artifacts" not in eng:
                eng = {"artifacts": {}, "links": []}
            self._engineering_memory = eng

            if self.sensitive_path.exists():
                try:
                    from core.security import decrypt_sensitive_data
                    dec = decrypt_sensitive_data(self.sensitive_path.read_text(encoding="utf-8"))
                    if isinstance(dec, dict):
                        self._sensitive_memory = dec
                except Exception:
                    self._sensitive_memory = {}

    def _save_semantic(self) -> None:
        with _LOCK:
            _atomic_write_text(self.semantic_path, json.dumps(self._semantic_memory, indent=2, ensure_ascii=False))

    def _save_episodic(self) -> None:
        with _LOCK:
            if len(self._episodic_memory) > 500:
                self._episodic_memory = self._episodic_memory[-500:]
            _atomic_write_text(self.episodic_path, json.dumps(self._episodic_memory, indent=2, ensure_ascii=False))

    def _save_working(self) -> None:
        with _LOCK:
            _atomic_write_text(self.working_path, json.dumps(self._working_memory, indent=2, ensure_ascii=False))

    def _save_procedural(self) -> None:
        with _LOCK:
            _atomic_write_text(self.procedural_path, json.dumps(self._procedural_memory, indent=2, ensure_ascii=False))

    def _save_projects(self) -> None:
        with _LOCK:
            _atomic_write_text(self.project_path, json.dumps(self._project_memory, indent=2, ensure_ascii=False))

    def _save_engineering(self) -> None:
        with _LOCK:
            _atomic_write_text(self.engineering_path, json.dumps(self._engineering_memory, indent=2, ensure_ascii=False))

    def _save_sensitive(self) -> None:
        with _LOCK:
            from core.security import encrypt_sensitive_data
            enc = encrypt_sensitive_data(self._sensitive_memory)
            _atomic_write_text(self.sensitive_path, enc, mode=0o600)

    def _migrate_legacy_long_term_memory(self) -> None:
        """Migrate existing legacy memory/long_term.json into structured semantic facts."""
        legacy_path = self.mem_dir / "long_term.json"
        if not legacy_path.exists():
            return
        try:
            legacy = json.loads(legacy_path.read_text(encoding="utf-8"))
            if not isinstance(legacy, dict):
                return
            for category, items in legacy.items():
                if not isinstance(items, dict):
                    continue
                for key, val_obj in items.items():
                    val = val_obj.get("value") if isinstance(val_obj, dict) else str(val_obj)
                    if not val:
                        continue
                    fid = f"{category}_{key}"
                    fact = SemanticFact(
                        fact_id=fid,
                        category=category,
                        subject="user",
                        predicate=key,
                        object_value=redact_secrets(str(val)),
                        classification="user_preference" if category == "preferences" else "confirmed_fact",
                        provenance="user_stated",
                        confidence=1.0,
                        verified=True,
                    )
                    self._semantic_memory[fid] = fact.to_dict()
            self._save_semantic()
        except Exception:
            pass

    # ── Memory Controls ────────────────────────────────────────────────────────

    def set_memory_enabled(self, enabled: bool) -> None:
        self._memory_enabled = bool(enabled)

    def is_memory_enabled(self) -> bool:
        return self._memory_enabled

    set_enabled = set_memory_enabled
    is_enabled = is_memory_enabled

    def set_auto_extraction(self, enabled: bool) -> None:
        self._auto_extraction_enabled = bool(enabled)

    def add_excluded_pattern(self, pattern: str) -> None:
        clean = (pattern or "").strip().lower()
        if clean and clean not in self._excluded_patterns:
            self._excluded_patterns.append(clean)

    # ── Semantic Memory Intelligence ───────────────────────────────────────────

    def detect_contradiction(
        self,
        subject_or_pred: str,
        predicate_or_val: str,
        new_value: str = "",
    ) -> ContradictionOutcome:
        """Check if proposed (subject, predicate, new_value) conflicts with an existing verified fact."""
        with _LOCK:
            if not new_value:
                # Called as detect_contradiction(predicate, new_value)
                sub = "user"
                pred = subject_or_pred.strip().lower()
                new_val = predicate_or_val.strip().lower()
            else:
                # Called as detect_contradiction(subject, predicate, new_value)
                sub = subject_or_pred.strip().lower()
                pred = predicate_or_val.strip().lower()
                new_val = new_value.strip().lower()

            for item in self._semantic_memory.values():
                if (
                    item.get("subject", "").lower() == sub
                    and item.get("predicate", "").lower() == pred
                    and item.get("verified", False)
                ):
                    existing_val = str(item.get("object_value", "")).strip()
                    if existing_val and existing_val.lower() != new_val:
                        return ContradictionOutcome({
                            "contradiction": True,
                            "existing_fact": item,
                            "existing_value": existing_val,
                        })
            return ContradictionOutcome({"contradiction": False, "existing_fact": None, "existing_value": ""})

    def store_fact(
        self,
        category: str = "general",
        predicate: str = "",
        object_value: str = "",
        subject: str = "user",
        classification: str = "confirmed_fact",
        provenance: str = "user_stated",
        confidence: float = 1.0,
        source_context: str = "",
        allow_overwrite: bool = True,
        # Keyword aliases:
        key: str = "",
        value: str = "",
    ) -> dict[str, Any]:
        """Store or update a semantic fact with contradiction checks and secret redaction."""
        pred = predicate or key
        val = object_value or value

        if not self._memory_enabled:
            return {"ok": False, "error": "Memory system is currently disabled.", "message": "Memory system is currently disabled."}

        # Check exclusion rules
        full_text = f"{category} {pred} {val} {source_context}".lower()
        if any(pat in full_text for pat in self._excluded_patterns):
            return {"ok": False, "error": "Memory rejected: matches configured exclusion patterns.", "message": "Memory rejected."}

        clean_value = redact_secrets(str(val).strip())
        clean_pred = re.sub(r"[^a-zA-Z0-9_]+", "_", pred.strip().lower()).strip("_")

        # Contradiction check
        contra = self.detect_contradiction(subject, clean_pred, clean_value)
        is_conflict = contra.contradiction
        existing = contra.get("existing_fact")

        if is_conflict and existing and not allow_overwrite:
            return {
                "ok": False,
                "conflict": True,
                "error": (
                    f"Contradiction detected: '{subject} {clean_pred}' is currently recorded as "
                    f"'{existing.get('object_value')}' ({existing.get('classification')}). "
                    f"Overwrite not allowed without explicit user confirmation."
                ),
                "message": "Contradiction detected.",
                "existing_fact": existing,
            }

        fact_id = f"{category}_{clean_pred}"
        fact = SemanticFact(
            fact_id=fact_id,
            category=category.strip().lower(),
            subject=subject.strip(),
            predicate=clean_pred,
            object_value=clean_value,
            classification=classification,
            provenance=provenance,
            confidence=max(0.0, min(1.0, float(confidence))),
            source_context=redact_secrets(source_context[:240]),
            verified=(classification in ("confirmed_fact", "user_preference")),
            updated_at=time.time(),
        )

        with _LOCK:
            self._semantic_memory[fact_id] = fact.to_dict()
            self._save_semantic()

            # Record event in episodic memory if updating an existing fact
            if is_conflict and existing:
                self.record_event(
                    event_type="user_correction",
                    summary=f"Updated '{clean_pred}' from '{existing.get('object_value')}' to '{clean_value}'.",
                    details={"old_value": existing.get("object_value"), "new_value": clean_value},
                )

        # Mirror update to legacy long_term.json for backward compatibility
        self._sync_to_legacy_store(fact)

        action = "updated" if is_conflict else "stored"
        return {
            "ok": True,
            "action": action,
            "message": f"Successfully {action} fact '{clean_pred}'.",
            "fact": fact.to_dict(),
            "conflict_resolved": bool(is_conflict),
        }

    def correct_fact(
        self,
        key: str = "",
        predicate: str = "",
        new_value: str = "",
        value: str = "",
        reason: str = "user_correction",
        subject: str = "user",
    ) -> dict[str, Any]:
        """Explicitly correct or overwrite a semantic fact."""
        pred = predicate or key
        val = new_value or value
        return self.store_fact(
            category="preferences",
            predicate=pred,
            object_value=val,
            subject=subject,
            classification="confirmed_fact",
            provenance="user_stated",
            confidence=1.0,
            source_context=reason,
            allow_overwrite=True,
        )

    def get_fact(self, predicate: str, subject: str = "user") -> FactResult | None:
        """Lookup a specific semantic fact by predicate."""
        with _LOCK:
            clean_pred = re.sub(r"[^a-zA-Z0-9_]+", "_", predicate.strip().lower()).strip("_")
            for item in self._semantic_memory.values():
                if item.get("predicate") == clean_pred and item.get("subject", "").lower() == subject.lower():
                    return FactResult(item)
            return None

    def search_memories(self, query: str, limit: int = 10, top_k: int | None = None) -> list[FactResult]:
        """Retrieve memories matching query keywords and semantic tokens."""
        if top_k is not None:
            limit = top_k
        if not self._memory_enabled:
            return []
        tokens = set(re.findall(r"\w{2,}", query.lower()))
        if not tokens:
            return [FactResult(v) for v in list(self._semantic_memory.values())[:limit]]

        scored: list[tuple[float, dict[str, Any]]] = []
        with _LOCK:
            for item in self._semantic_memory.values():
                haystack = f"{item.get('category')} {item.get('predicate')} {item.get('object_value')} {item.get('source_context')}".lower()
                matches = sum(1 for t in tokens if t in haystack)
                if matches > 0:
                    score = matches * float(item.get("confidence", 1.0))
                    scored.append((score, dict(item)))

        scored.sort(key=lambda x: x[0], reverse=True)
        return [FactResult(item) for _, item in scored[:limit]]

    def delete_memory(self, predicate_or_id: str) -> DeleteResult:
        """Delete a memory by id or predicate across all storage layers."""
        target = predicate_or_id.strip().lower()
        deleted_ids = []
        with _LOCK:
            for fid, item in list(self._semantic_memory.items()):
                if fid.lower() == target or item.get("predicate", "").lower() == target:
                    deleted_ids.append(fid)
                    del self._semantic_memory[fid]

            if deleted_ids:
                self._save_semantic()
                # Purge from legacy long_term.json as well
                self._purge_from_legacy_store(target)
                self.record_event(
                    event_type="memory_deleted",
                    summary=f"Purged memories: {', '.join(deleted_ids)}",
                )
                return DeleteResult((True, f"Deleted memory: {', '.join(deleted_ids)}"))
            return DeleteResult((False, f"Memory matching '{predicate_or_id}' not found."))

    def list_all_memories(self) -> dict[str, list[dict[str, Any]]]:
        """Group semantic memories by category for user inspection."""
        with _LOCK:
            grouped: dict[str, list[dict[str, Any]]] = {}
            for item in self._semantic_memory.values():
                cat = item.get("category", "general")
                grouped.setdefault(cat, []).append(dict(item))
            return grouped

    # ── Episodic Memory ────────────────────────────────────────────────────────

    def record_event(self, event_type: str, summary: str, details: dict[str, Any] | None = None, success: bool = True) -> dict[str, Any]:
        """Record an episodic event (task completion, error, decision, correction)."""
        ev = EpisodicEvent(
            event_id=uuid.uuid4().hex[:10],
            event_type=event_type,
            summary=redact_secrets(summary.strip()),
            details=details or {},
            timestamp=time.time(),
            success=success,
        )
        with _LOCK:
            self._episodic_memory.append(ev.to_dict())
            self._save_episodic()
        return ev.to_dict()

    def get_recent_episodes(self, limit: int = 15) -> list[dict[str, Any]]:
        with _LOCK:
            return list(self._episodic_memory[-limit:])

    # ── Working Memory ─────────────────────────────────────────────────────────

    def update_working_context(self, **kwargs: Any) -> dict[str, Any]:
        """Update volatile working memory context."""
        with _LOCK:
            for k, v in kwargs.items():
                if v is not None:
                    self._working_memory[k] = v
            self._working_memory["updated_at"] = time.time()
            self._save_working()
            return dict(self._working_memory)

    def get_working_context(self) -> dict[str, Any]:
        with _LOCK:
            return dict(self._working_memory)

    # ── Epistemic & Versioned Semantic Memory (Never Silent Overwrite) ────────

    def store_epistemic_fact(
        self,
        category: str,
        subject: str,
        predicate: str,
        value: str,
        epistemic_status: str = "observed_fact",
        source_ref: str = "",
        confidence: float = 0.9,
        force_update: bool = False,
    ) -> dict[str, Any]:
        """Store a versioned fact distinguishing observed facts, user assertions,
        model hypotheses, and experimentally verified facts. Never silently overwrites."""
        status = epistemic_status if epistemic_status in EPISTEMIC_STATUSES else "observed_fact"
        key = f"{category.strip().lower()}_{subject.strip().lower()}_{predicate.strip().lower()}"
        val_clean = redact_secrets(str(value).strip())
        now = time.time()

        with _LOCK:
            existing = self._semantic_memory.get(key)
            if existing:
                old_val = str(existing.get("object_value", ""))
                if old_val.lower() == val_clean.lower():
                    # Duplicate detection — bump confidence/verification timestamp without duplicating
                    existing["updated_at"] = now
                    existing["confidence"] = max(float(existing.get("confidence", 0.5)), float(confidence))
                    self._save_semantic()
                    return {"ok": True, "action": "deduplicated", "fact_id": key, "fact": dict(existing)}

                old_status = existing.get("epistemic_status", "user_assertion")
                # Never allow an unverified hypothesis to silently overwrite verified/user-asserted memory
                if status == "model_hypothesis" and old_status in ("experimentally_verified", "user_assertion") and not force_update:
                    return {
                        "ok": False,
                        "action": "contradiction_blocked",
                        "fact_id": key,
                        "existing_value": old_val,
                        "existing_status": old_status,
                        "proposed_value": val_clean,
                        "proposed_status": status,
                    }

                # Preserve full version history before updating
                history = list(existing.get("version_history", []))
                history.append({
                    "version": len(history) + 1,
                    "object_value": old_val,
                    "epistemic_status": old_status,
                    "confidence": existing.get("confidence", 1.0),
                    "source_ref": existing.get("source_ref", existing.get("source_context", "")),
                    "archived_at": now,
                })
                existing["version_history"] = history
                existing["object_value"] = val_clean
                existing["epistemic_status"] = status
                existing["source_ref"] = source_ref
                existing["confidence"] = float(confidence)
                existing["verified"] = status in ("experimentally_verified", "observed_fact", "user_assertion")
                existing["updated_at"] = now
                self._save_semantic()
                return {"ok": True, "action": "versioned_update", "fact_id": key, "fact": dict(existing)}

            entry = {
                "fact_id": key,
                "category": category.strip().lower(),
                "subject": subject.strip(),
                "predicate": predicate.strip(),
                "object_value": val_clean,
                "epistemic_status": status,
                "classification": "confirmed_fact" if status != "model_hypothesis" else "assistant_inference",
                "provenance": status,
                "source_ref": source_ref,
                "confidence": float(confidence),
                "verified": status in ("experimentally_verified", "observed_fact", "user_assertion"),
                "version_history": [],
                "created_at": now,
                "updated_at": now,
            }
            self._semantic_memory[key] = entry
            self._save_semantic()
            return {"ok": True, "action": "created", "fact_id": key, "fact": dict(entry)}

    # ── Domain 4: Procedural Memory ───────────────────────────────────────────

    def store_procedure(
        self,
        name: str,
        steps: list[str],
        domain: str = "general",
        verified: bool = False,
        source_ref: str = "",
    ) -> dict[str, Any]:
        """Store or version a learned procedural method/playbook."""
        pid = re.sub(r"[^a-z0-9_]+", "_", name.strip().lower()).strip("_") or f"proc_{uuid.uuid4().hex[:6]}"
        now = time.time()
        with _LOCK:
            existing = self._procedural_memory.get(pid)
            history = list(existing.get("version_history", [])) if existing else []
            if existing:
                history.append({
                    "version": len(history) + 1,
                    "steps": existing.get("steps", []),
                    "verified": existing.get("verified", False),
                    "archived_at": now,
                })
            rec = {
                "procedure_id": pid,
                "name": name.strip(),
                "domain": domain.strip().lower(),
                "steps": [redact_secrets(str(s)) for s in steps],
                "verified": bool(verified),
                "success_count": (existing.get("success_count", 0) if existing else 0) + (1 if verified else 0),
                "source_ref": source_ref,
                "version_history": history,
                "created_at": existing.get("created_at", now) if existing else now,
                "updated_at": now,
            }
            self._procedural_memory[pid] = rec
            self._save_procedural()
            return dict(rec)

    def get_procedure(self, name_or_id: str) -> dict[str, Any] | None:
        key = re.sub(r"[^a-z0-9_]+", "_", name_or_id.strip().lower()).strip("_")
        with _LOCK:
            if key in self._procedural_memory:
                return dict(self._procedural_memory[key])
            for rec in self._procedural_memory.values():
                if name_or_id.strip().lower() in rec.get("name", "").lower():
                    return dict(rec)
        return None

    # ── Domain 5: Project Memory & Continuity ─────────────────────────────────

    def save_project_state(
        self,
        project_id: str,
        objective: str,
        current_state: str,
        last_completed_actions: list[str] | None = None,
        decisions: list[str] | None = None,
        open_issues: list[str] | None = None,
        relevant_files: list[str] | None = None,
        execution_results: list[dict[str, Any]] | None = None,
        next_recommended_operation: str = "",
    ) -> dict[str, Any]:
        """Persist versioned project state for seamless continuity across restarts."""
        pid = re.sub(r"[^a-z0-9_\-]+", "_", project_id.strip().lower()).strip("_")
        now = time.time()
        with _LOCK:
            existing = self._project_memory.get(pid)
            history = list(existing.get("version_history", [])) if existing else []
            if existing:
                history.append({
                    "version": len(history) + 1,
                    "objective": existing.get("objective", ""),
                    "current_state": existing.get("current_state", ""),
                    "next_recommended_operation": existing.get("next_recommended_operation", ""),
                    "archived_at": now,
                })
            rec = {
                "project_id": pid,
                "objective": objective.strip(),
                "current_state": current_state.strip(),
                "last_completed_actions": list(last_completed_actions or (existing.get("last_completed_actions", []) if existing else [])),
                "decisions": list(decisions or (existing.get("decisions", []) if existing else [])),
                "open_issues": list(open_issues or (existing.get("open_issues", []) if existing else [])),
                "relevant_files": list(relevant_files or (existing.get("relevant_files", []) if existing else [])),
                "execution_results": list(execution_results or (existing.get("execution_results", []) if existing else [])),
                "next_recommended_operation": next_recommended_operation.strip(),
                "version_history": history,
                "created_at": existing.get("created_at", now) if existing else now,
                "updated_at": now,
            }
            self._project_memory[pid] = rec
            self._save_projects()
            return dict(rec)

    def resume_project(self, project_id: str) -> dict[str, Any] | None:
        """Retrieve complete project continuity dossier across application restarts."""
        pid = re.sub(r"[^a-z0-9_\-]+", "_", project_id.strip().lower()).strip("_")
        with _LOCK:
            rec = self._project_memory.get(pid)
            return dict(rec) if rec else None

    # ── Domain 6: Engineering Memory (Provenance & Revision Graph) ────────────

    def record_engineering_artifact(
        self,
        artifact_type: str,
        project_id: str,
        revision: str,
        data: dict[str, Any],
        parent_ids: list[str] | None = None,
        source_ref: str = "",
        epistemic_status: str = "experimentally_verified",
    ) -> dict[str, Any]:
        """Record a versioned engineering artifact with explicit parent provenance links."""
        atype = artifact_type.strip().lower()
        if atype not in ENGINEERING_ENTITY_TYPES:
            raise ValueError(f"Unsupported engineering artifact_type '{atype}'. Must be one of {sorted(ENGINEERING_ENTITY_TYPES)}")
        status = epistemic_status if epistemic_status in EPISTEMIC_STATUSES else "experimentally_verified"
        art_id = f"{project_id.strip().lower()}:{atype}:{revision.strip()}"
        now = time.time()

        with _LOCK:
            artifacts = self._engineering_memory.setdefault("artifacts", {})
            links = self._engineering_memory.setdefault("links", [])
            existing = artifacts.get(art_id)
            history = list(existing.get("version_history", [])) if existing else []
            if existing:
                history.append({"data": existing.get("data", {}), "archived_at": now})

            entry = {
                "artifact_id": art_id,
                "artifact_type": atype,
                "project_id": project_id.strip().lower(),
                "revision": revision.strip(),
                "data": data,
                "epistemic_status": status,
                "source_ref": source_ref,
                "version_history": history,
                "created_at": existing.get("created_at", now) if existing else now,
                "updated_at": now,
            }
            artifacts[art_id] = entry

            for parent in (parent_ids or []):
                edge = {"from": parent, "to": art_id, "relation": "derived_from", "timestamp": now}
                if not any(l["from"] == parent and l["to"] == art_id for l in links):
                    links.append(edge)

            self._save_engineering()
            return dict(entry)

    def get_engineering_lineage(self, project_id: str) -> dict[str, Any]:
        """Return all engineering artifacts and revision provenance links for a circuit project."""
        pid = project_id.strip().lower()
        with _LOCK:
            arts = {
                aid: dict(a)
                for aid, a in self._engineering_memory.get("artifacts", {}).items()
                if a.get("project_id") == pid
            }
            links = [
                dict(l)
                for l in self._engineering_memory.get("links", [])
                if l.get("to") in arts or l.get("from") in arts
            ]
            return {"project_id": pid, "artifacts": arts, "links": links, "count": len(arts)}

    # ── Encrypted Sensitive Records, Search, Consolidation, Forgetting & Backups ──

    def store_sensitive_record(self, key: str, payload: dict[str, Any], source_ref: str = "") -> dict[str, Any]:
        """Store an encrypted sensitive record at rest via Fernet (0o600 permissions)."""
        k = key.strip().lower()
        now = time.time()
        with _LOCK:
            self._sensitive_memory[k] = {"key": k, "payload": payload, "source_ref": source_ref, "updated_at": now}
            self._save_sensitive()
            return {"ok": True, "key": k, "encrypted": True}

    def get_sensitive_record(self, key: str) -> dict[str, Any] | None:
        k = key.strip().lower()
        with _LOCK:
            rec = self._sensitive_memory.get(k)
            return dict(rec) if rec else None

    def search_all_domains(self, query: str, domain: str | None = None, limit: int = 15) -> list[dict[str, Any]]:
        """Hybrid exact + keyword + token-overlap retrieval across all 6 memory domains."""
        q_low = (query or "").strip().lower()
        tokens = set(re.findall(r"[a-z0-9_]+", q_low))
        if not q_low:
            return []

        results: list[tuple[float, dict[str, Any]]] = []

        def _score(blob: str) -> float:
            b_low = blob.lower()
            exact_bonus = 2.0 + (len(q_low) / max(len(b_low), 1)) if q_low in b_low else 0.0
            btoks = re.findall(r"[a-z0-9_]+", b_low)
            if not btoks or not tokens:
                return exact_bonus
            # Cosine similarity on term-frequency vectors (semantic lexical vector match)
            q_counts = {t: 1.0 for t in tokens}
            b_counts: dict[str, float] = {}
            for bt in btoks:
                b_counts[bt] = b_counts.get(bt, 0.0) + 1.0
            dot = sum(q_counts[t] * b_counts.get(t, 0.0) for t in q_counts)
            if dot == 0.0:
                return exact_bonus
            norm_q = sum(v * v for v in q_counts.values()) ** 0.5
            norm_b = sum(v * v for v in b_counts.values()) ** 0.5
            cosine = dot / max(norm_q * norm_b, 1e-9)
            return exact_bonus + cosine

        with _LOCK:
            if domain in (None, "all", "semantic"):
                for fid, f in self._semantic_memory.items():
                    s = _score(json.dumps(f, default=str))
                    if s > 0:
                        results.append((s, {"domain": "semantic", "id": fid, "record": dict(f)}))
            if domain in (None, "all", "episodic"):
                for ev in self._episodic_memory:
                    s = _score(json.dumps(ev, default=str))
                    if s > 0:
                        results.append((s, {"domain": "episodic", "id": ev.get("event_id", ""), "record": dict(ev)}))
            if domain in (None, "all", "procedural"):
                for pid, pr in self._procedural_memory.items():
                    s = _score(json.dumps(pr, default=str))
                    if s > 0:
                        results.append((s, {"domain": "procedural", "id": pid, "record": dict(pr)}))
            if domain in (None, "all", "project"):
                for pid, pj in self._project_memory.items():
                    s = _score(json.dumps(pj, default=str))
                    if s > 0:
                        results.append((s, {"domain": "project", "id": pid, "record": dict(pj)}))
            if domain in (None, "all", "engineering"):
                for aid, art in self._engineering_memory.get("artifacts", {}).items():
                    s = _score(json.dumps(art, default=str))
                    if s > 0:
                        results.append((s, {"domain": "engineering", "id": aid, "record": dict(art)}))
            if domain in (None, "all", "working"):
                if self._working_memory:
                    s = _score(json.dumps(self._working_memory, default=str))
                    if s > 0:
                        results.append((s, {"domain": "working", "id": "active", "record": dict(self._working_memory)}))

        results.sort(key=lambda pair: pair[0], reverse=True)
        return [item for _, item in results[:limit]]

    def consolidate_memories(self) -> dict[str, int]:
        """Deduplicate identical episodic summaries and normalize memory stores."""
        with _LOCK:
            seen_ep: set[str] = set()
            deduped_ep: list[dict[str, Any]] = []
            removed = 0
            for ev in self._episodic_memory:
                sig = f"{ev.get('event_type', '')}:{str(ev.get('summary', '')).strip().lower()}"
                if sig in seen_ep:
                    removed += 1
                    continue
                seen_ep.add(sig)
                deduped_ep.append(ev)
            if removed:
                self._episodic_memory = deduped_ep
                self._save_episodic()
            return {"episodic_removed": removed, "episodic_remaining": len(self._episodic_memory)}

    def forget(self, target: str, domain: str = "all") -> dict[str, Any]:
        """User-controlled forgetting across all domains + encrypted sensitive store."""
        q = (target or "").strip().lower()
        removed = 0
        with _LOCK:
            if domain in ("all", "semantic"):
                for k in list(self._semantic_memory.keys()):
                    if q in k.lower() or q in str(self._semantic_memory[k].get("object_value", "")).lower():
                        del self._semantic_memory[k]
                        removed += 1
                if removed:
                    self._save_semantic()
            if domain in ("all", "project"):
                if q in self._project_memory:
                    del self._project_memory[q]
                    removed += 1
                    self._save_projects()
            if domain in ("all", "procedural"):
                if q in self._procedural_memory:
                    del self._procedural_memory[q]
                    removed += 1
                    self._save_procedural()
            if domain in ("all", "sensitive"):
                if q in self._sensitive_memory:
                    del self._sensitive_memory[q]
                    removed += 1
                    self._save_sensitive()
            if domain in ("all", "engineering"):
                arts = self._engineering_memory.get("artifacts", {})
                for aid in list(arts.keys()):
                    if q in aid.lower():
                        del arts[aid]
                        removed += 1
                if removed:
                    self._save_engineering()
        return {"ok": True, "removed": removed, "target": target}

    def create_backup(self, label: str = "") -> Path:
        """Create a timestamped atomic backup snapshot of all memory domain files."""
        ts = time.strftime("%Y%m%d_%H%M%S") + f"_{uuid.uuid4().hex[:4]}"
        bdir = self.backups_dir / (f"{ts}_{label}" if label else ts)
        bdir.mkdir(parents=True, exist_ok=True)
        with _LOCK:
            for p in (
                self.working_path, self.episodic_path, self.semantic_path,
                self.procedural_path, self.project_path, self.engineering_path,
                self.sensitive_path,
            ):
                if p.exists():
                    shutil.copy2(p, bdir / p.name)
        return bdir

    def recover_from_backup(self, backup_dir: Path | None = None) -> dict[str, Any]:
        """Restore memory stores from a specified or latest backup snapshot after crash/corruption."""
        with _LOCK:
            target = Path(backup_dir) if backup_dir else None
            if target is None:
                if not self.backups_dir.exists():
                    return {"ok": False, "error": "No backups directory found."}
                candidates = sorted([p for p in self.backups_dir.iterdir() if p.is_dir()], reverse=True)
                if not candidates:
                    return {"ok": False, "error": "No backup snapshots available."}
                target = candidates[0]
            restored = []
            for src in target.iterdir():
                if src.is_file():
                    shutil.copy2(src, self.mem_dir / src.name)
                    restored.append(src.name)
            self._load_all()
            return {"ok": True, "backup": str(target), "restored_files": sorted(restored)}

    # ── Legacy Synchronization Helpers ─────────────────────────────────────────

    def _sync_to_legacy_store(self, fact: SemanticFact) -> None:
        try:
            legacy_path = self.mem_dir / "long_term.json"
            data = json.loads(legacy_path.read_text(encoding="utf-8")) if legacy_path.exists() else {}
            cat = fact.category
            data.setdefault(cat, {})
            data[cat][fact.predicate] = {
                "value": fact.object_value,
                "updated": time.strftime("%Y-%m-%d"),
            }
            legacy_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass

    def _purge_from_legacy_store(self, target: str) -> None:
        try:
            legacy_path = self.mem_dir / "long_term.json"
            if not legacy_path.exists():
                return
            data = json.loads(legacy_path.read_text(encoding="utf-8"))
            changed = False
            for cat in list(data.keys()):
                if isinstance(data[cat], dict):
                    for k in list(data[cat].keys()):
                        if k.lower() == target or f"{cat}_{k}".lower() == target:
                            del data[cat][k]
                            changed = True
            if changed:
                legacy_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass


_ENGINE: MemoryEngine | None = None
_ENGINE_LOCK = threading.Lock()


def get_memory_engine(storage_dir: str | Path | None = None) -> MemoryEngine:
    global _ENGINE
    with _ENGINE_LOCK:
        if storage_dir is not None:
            return MemoryEngine(storage_dir=storage_dir)
        if _ENGINE is None:
            _ENGINE = MemoryEngine()
    return _ENGINE
