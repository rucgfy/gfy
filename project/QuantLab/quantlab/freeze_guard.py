"""Freeze records for verified development runs and freeze validation guards.

A freeze record locks the identity of a completed, verified ``--stage dev``
run: its artifact hashes, effective configuration, code fingerprint and input
snapshot.  ``validate_freeze`` re-checks the record against the frozen run,
against the caller's intended configuration/source/snapshot/history and
against the code currently on disk before a holdout/final run may use it.

Synthetic-data note: freeze records produced from the synthetic path are
engineering-verification artifacts only; they are not evidence of real-market
performance.  This module never writes into a run directory directly, but it
does call ``verify_run``, which refreshes ``verification.json`` in the
verified run directory (that file is excluded from manifest output hashes).

Error contract
--------------
* ``build_freeze_record``: invalid input/eligibility (missing run, malformed
  manifest, non-dev stage) raises :class:`InputError`; a failed independent
  verification raises :class:`VerificationError`; an existing freeze id with
  different content raises :class:`RunConflictError`.
* ``validate_freeze``: every missing/tampered/mismatched condition raises
  :class:`VerificationError`.  The message starts with a stable error code
  (see the ``E_*`` constants) and the exception also exposes ``.code``
  (plus `.checks`; verification failures also expose `.verification`).

Design choices
--------------
* The record exposes ``schema_version`` (currently 1).  ``record_digest`` is
  the canonical SHA-256 of every record field except ``record_digest`` itself.
  It detects manual edits of the freeze file; it is not a signature.
* ``manifest_outputs`` is the run manifest's ``outputs`` map and
  ``outputs_digest`` is its canonical hash.  Artifact bytes themselves are
  re-hashed by ``verify_run``; this module defers that work to the independent
  verifier rather than duplicating it.
* ``created_utc`` is excluded from the idempotency comparison: rebuilding the
  same freeze id for the same content returns the existing record unchanged
  (same ``created_utc`` and digest); any content difference is a conflict.
* ``history`` is the development snapshot id that a final run must carry
  (``--history``).  It is matched against the frozen dev snapshot, so a final
  run can call ``validate_freeze(..., history=history, require_history=True)``.
  When a matching ``history`` is supplied, ``snapshot`` may name the new
  evaluation snapshot (final stage) and differ from the frozen dev snapshot;
  without a matching ``history``, ``snapshot`` is a strict assertion that
  must equal the frozen dev snapshot.
* ``config`` may be an effective-config mapping (e.g. from ``load_config``),
  a JSON config path (matched by canonical effective config) or a TOML path
  (matched by raw ``config_sha256`` and canonical effective config).
* The frozen ``code_fingerprint`` is taken from the run manifest.  Building
  records provenance; validation requires that fingerprint to equal the
  package/config fingerprint of the code currently on disk.  Any later edit to
  ``quantlab/**/*.py`` or ``configs/*.toml`` therefore invalidates old freezes
  by design (run dev after the code is frozen, then freeze, then run final).
"""

from __future__ import annotations

import json
import os
import uuid
from pathlib import Path
from typing import Any, Mapping, Optional, Union

from .artifacts import (
    PROJECT_ROOT,
    canonical_json,
    hash_object,
    read_json,
    sha256_file,
    utc_now_iso,
    write_json,
)
from .config import config_for_manifest
from .errors import InputError, RunConflictError, VerificationError

__all__ = [
    "SCHEMA_VERSION",
    "SUPPORTED_SCHEMA_VERSIONS",
    "REQUIRED_FIELDS",
    "E_FREEZE_NOT_FOUND",
    "E_FREEZE_UNREADABLE",
    "E_FREEZE_SCHEMA",
    "E_FREEZE_SCHEMA_UNSUPPORTED",
    "E_FREEZE_ID_MISMATCH",
    "E_FREEZE_DIGEST",
    "E_RUN_ID_MISMATCH",
    "E_RUN_NOT_FOUND",
    "E_MANIFEST_INVALID",
    "E_STAGE_NOT_DEV",
    "E_VERIFY_FAILED",
    "E_OUTPUTS_MISMATCH",
    "E_OUTPUTS_DIGEST",
    "E_INPUT_SNAPSHOT",
    "E_CONFIG",
    "E_CONFIG_INVALID",
    "E_SOURCE",
    "E_SNAPSHOT",
    "E_HISTORY",
    "E_HISTORY_REQUIRED",
    "E_CODE",
    "E_CONFLICT",
    "E_INVALID_ID",
    "build_freeze_record",
    "validate_freeze",
    "freeze_path",
    "code_fingerprint",
    "verify_run",
]

SCHEMA_VERSION = 1
SUPPORTED_SCHEMA_VERSIONS = (1,)

# Fields that must exist in every persisted freeze record.  The persisted
# record may contain additional fields in a future schema; because
# record_digest covers every field except itself, extra fields are still
# protected against manual edits.
REQUIRED_FIELDS = (
    "freeze_id",
    "run_id",
    "created_utc",
    "config_sha256",
    "config_canonical_sha256",
    "code_fingerprint",
    "snapshot",
    "source_kind",
    "input_snapshot",
    "manifest_outputs",
    "outputs_digest",
    "schema_version",
    "record_digest",
)

# Stable error codes.  Each raised error message begins with "<CODE>: ".
E_FREEZE_NOT_FOUND = "FREEZE_NOT_FOUND"
E_FREEZE_UNREADABLE = "FREEZE_UNREADABLE"
E_FREEZE_SCHEMA = "FREEZE_SCHEMA_INVALID"
E_FREEZE_SCHEMA_UNSUPPORTED = "FREEZE_SCHEMA_UNSUPPORTED"
E_FREEZE_ID_MISMATCH = "FREEZE_ID_MISMATCH"
E_FREEZE_DIGEST = "FREEZE_RECORD_DIGEST_MISMATCH"
E_RUN_ID_MISMATCH = "FREEZE_RUN_ID_MISMATCH"
E_RUN_NOT_FOUND = "FREEZE_RUN_NOT_FOUND"
E_MANIFEST_INVALID = "FREEZE_MANIFEST_INVALID"
E_STAGE_NOT_DEV = "FREEZE_STAGE_NOT_DEV"
E_VERIFY_FAILED = "FREEZE_VERIFY_FAILED"
E_OUTPUTS_MISMATCH = "FREEZE_MANIFEST_OUTPUTS_MISMATCH"
E_OUTPUTS_DIGEST = "FREEZE_OUTPUTS_DIGEST_MISMATCH"
E_INPUT_SNAPSHOT = "FREEZE_INPUT_SNAPSHOT_MISMATCH"
E_CONFIG = "FREEZE_CONFIG_MISMATCH"
E_CONFIG_INVALID = "FREEZE_CONFIG_INVALID"
E_SOURCE = "FREEZE_SOURCE_MISMATCH"
E_SNAPSHOT = "FREEZE_SNAPSHOT_MISMATCH"
E_HISTORY = "FREEZE_HISTORY_MISMATCH"
E_HISTORY_REQUIRED = "FREEZE_HISTORY_REQUIRED"
E_CODE = "FREEZE_CODE_FINGERPRINT_MISMATCH"
E_CONFLICT = "FREEZE_CONFLICT"
E_INVALID_ID = "FREEZE_INVALID_ID"

_FORBIDDEN_ID_CHARS = frozenset('\\/:*?"<>|')
_STRING_FIELDS = (
    "freeze_id",
    "run_id",
    "created_utc",
    "config_sha256",
    "config_canonical_sha256",
    "code_fingerprint",
    "snapshot",
    "source_kind",
    "outputs_digest",
    "record_digest",
)


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _error(
    exc_type: type[Exception],
    code: str,
    message: str,
    *,
    checks: Optional[list[dict[str, Any]]] = None,
    verification: Any = None,
) -> Exception:
    """Create an error whose string begins with the stable error code."""

    exc = exc_type(f"{code}: {message}")
    setattr(exc, "code", code)
    if checks is not None:
        setattr(exc, "checks", [*checks, {"name": code, "passed": False, "detail": message}])
    if verification is not None:
        setattr(exc, "verification", verification)
    return exc


def _ok(checks: list[dict[str, Any]], name: str, detail: Any = "") -> None:
    checks.append({"name": name, "passed": True, "detail": str(detail)})


def _root(value: Optional[Union[str, os.PathLike[str]]], default_name: str) -> Path:
    return Path(value) if value is not None else PROJECT_ROOT / default_name


def _valid_id(value: Any) -> bool:
    return (
        isinstance(value, str)
        and bool(value)
        and value not in {".", ".."}
        and value == value.strip()
        and not any(ch in _FORBIDDEN_ID_CHARS or ord(ch) < 32 for ch in value)
    )


def _check_id(value: Any, label: str, *, exc_type: type[Exception] = InputError) -> str:
    if not _valid_id(value):
        raise _error(exc_type, E_INVALID_ID, f"invalid {label}: {value!r}")
    return value


def code_fingerprint() -> str:
    """Return the current package/config fingerprint.

    Thin lazy wrapper around :func:`quantlab.artifacts.code_fingerprint` so
    that tests can monkeypatch either this module attribute or
    ``quantlab.artifacts.code_fingerprint``.
    """

    from .artifacts import code_fingerprint as _impl

    return _impl()


def verify_run(
    run_id: str,
    compare_run_id: Optional[str] = None,
    *,
    runs_root: Optional[Union[str, os.PathLike[str]]] = None,
) -> dict[str, Any]:
    """Run the independent verifier for ``run_id``.

    Thin lazy wrapper around :func:`quantlab.reporting.verify.verify_run` so
    that tests may monkeypatch either this module attribute or the verifier
    module's function.
    """

    from .reporting.verify import verify_run as _impl

    root = Path(runs_root) if runs_root is not None else None
    if compare_run_id is None:
        return _impl(run_id, runs_root=root)
    return _impl(run_id, compare_run_id, runs_root=root)


def _freeze_path(
    freeze_id: Any,
    freezes_root: Optional[Union[str, os.PathLike[str]]],
    *,
    exc_type: type[Exception] = InputError,
) -> Path:
    _check_id(freeze_id, "freeze id", exc_type=exc_type)
    return _root(freezes_root, "freezes") / f"{freeze_id}.json"


def freeze_path(
    freeze_id: str,
    *,
    freezes_root: Optional[Union[str, os.PathLike[str]]] = None,
) -> Path:
    """Return the on-disk path of a freeze record (validating the id)."""

    return _freeze_path(freeze_id, freezes_root, exc_type=InputError)


def _compute_record_digest(record: Mapping[str, Any]) -> str:
    return hash_object({k: v for k, v in record.items() if k != "record_digest"})


def _write_record_file(path: Path, record: Mapping[str, Any]) -> None:
    """Atomically publish a freeze record so readers never see partial JSON."""

    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        write_json(tmp, record)
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:  # pragma: no cover - best-effort cleanup
                pass


# ---------------------------------------------------------------------------
# Manifest / freeze-file loading
# ---------------------------------------------------------------------------


class _ManifestProblem(Exception):
    """Internal: manifest does not satisfy the fields a freeze record needs."""


def _load_manifest(run_dir: Path) -> tuple[Optional[dict[str, Any]], Optional[str], str]:
    if not run_dir.is_dir():
        return None, E_RUN_NOT_FOUND, f"run directory not found: {run_dir}"
    manifest_path = run_dir / "manifest.json"
    if not manifest_path.is_file():
        return None, E_MANIFEST_INVALID, f"manifest.json not found in run directory: {run_dir}"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception as exc:  # malformed JSON / permission / decode error
        return None, E_MANIFEST_INVALID, f"manifest.json unreadable: {exc}"
    if not isinstance(manifest, dict):
        return None, E_MANIFEST_INVALID, "manifest.json must contain a JSON object"
    return manifest, None, ""


def _valid_output_key(key: Any) -> bool:
    if not isinstance(key, str) or not key or key != key.strip():
        return False
    if "\\" in key or key.startswith("/") or ":" in key:
        return False
    return all(part not in {"", ".", ".."} for part in key.split("/"))


def _need_field(mapping: Mapping[str, Any], key: str, label: str) -> Any:
    value = mapping.get(key)
    if not isinstance(value, str) or not value.strip():
        raise _ManifestProblem(f"{label} must be a non-empty string")
    return value


def _manifest_facts(manifest: Mapping[str, Any]) -> dict[str, Any]:
    """Extract and validate every manifest field a freeze record depends on."""

    run_id = manifest.get("run_id")
    if not _valid_id(run_id):
        raise _ManifestProblem(f"manifest.run_id is missing or not a safe run id: {run_id!r}")
    stage = _need_field(manifest, "stage", "manifest.stage")
    source_kind = _need_field(manifest, "source_kind", "manifest.source_kind")
    snapshot = _need_field(manifest, "snapshot", "manifest.snapshot")
    config_sha256 = _need_field(manifest, "config_sha256", "manifest.config_sha256")

    config = manifest.get("config")
    if not isinstance(config, Mapping):
        raise _ManifestProblem("manifest.config must be a JSON object")
    # Round-trip through config_for_manifest so local-only path fields cannot
    # leak into the canonical configuration hash.
    try:
        config = config_for_manifest(config)
    except Exception as exc:
        raise _ManifestProblem(f"manifest.config cannot be normalized: {exc}") from exc

    code_version = manifest.get("code_version")
    if not isinstance(code_version, Mapping):
        raise _ManifestProblem("manifest.code_version must be a JSON object")
    fingerprint = _need_field(code_version, "fingerprint", "manifest.code_version.fingerprint")

    input_snapshot = manifest.get("input_snapshot", {})
    if not isinstance(input_snapshot, Mapping):
        raise _ManifestProblem("manifest.input_snapshot must be a JSON object")
    if "files" in input_snapshot and not isinstance(input_snapshot["files"], Mapping):
        raise _ManifestProblem("manifest.input_snapshot.files must be a JSON object")
    for key in ("source", "snapshot"):
        if key in input_snapshot and input_snapshot[key] is not None and not isinstance(input_snapshot[key], str):
            raise _ManifestProblem(f"manifest.input_snapshot.{key} must be a string")
    if input_snapshot.get("source") is not None and input_snapshot.get("source") != source_kind:
        raise _ManifestProblem("manifest.input_snapshot.source disagrees with manifest.source_kind")
    if input_snapshot.get("snapshot") is not None and input_snapshot.get("snapshot") != snapshot:
        raise _ManifestProblem("manifest.input_snapshot.snapshot disagrees with manifest.snapshot")

    outputs = manifest.get("outputs")
    if not isinstance(outputs, Mapping):
        raise _ManifestProblem("manifest.outputs must be a JSON object")
    clean_outputs: dict[str, str] = {}
    for rel, digest in outputs.items():
        if not _valid_output_key(rel):
            raise _ManifestProblem(f"manifest.outputs has an unsafe relative path: {rel!r}")
        if not isinstance(digest, str) or not digest.strip():
            raise _ManifestProblem(f"manifest.outputs[{rel!r}] must be a non-empty hash string")
        clean_outputs[rel] = digest

    return {
        "run_id": run_id,
        "stage": stage,
        "source_kind": source_kind,
        "snapshot": snapshot,
        "config": dict(config),
        "config_sha256": config_sha256,
        "code_fingerprint": fingerprint,
        "input_snapshot": dict(input_snapshot),
        "outputs": clean_outputs,
    }


def _load_freeze_file(path: Path) -> tuple[Optional[dict[str, Any]], Optional[str], str]:
    if not path.exists():
        return None, E_FREEZE_NOT_FOUND, f"freeze record not found: {path}"
    if not path.is_file():
        return None, E_FREEZE_UNREADABLE, f"freeze record is not a regular file: {path}"
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        return None, E_FREEZE_UNREADABLE, f"freeze record is not readable JSON ({path}): {exc}"
    if not isinstance(record, dict):
        return None, E_FREEZE_SCHEMA, f"freeze record must be a JSON object: {path}"
    return record, None, ""


def _schema_problem(record: Mapping[str, Any], freeze_id: str) -> Optional[tuple[str, str]]:
    if not isinstance(record, Mapping):
        return E_FREEZE_SCHEMA, "freeze record must be a JSON object"
    missing = [field for field in REQUIRED_FIELDS if field not in record]
    if missing:
        return E_FREEZE_SCHEMA, f"freeze record is missing required fields: {missing}"

    schema_version = record.get("schema_version")
    if isinstance(schema_version, bool) or not isinstance(schema_version, int):
        return E_FREEZE_SCHEMA, f"schema_version must be an integer, got {schema_version!r}"
    if schema_version not in SUPPORTED_SCHEMA_VERSIONS:
        return (
            E_FREEZE_SCHEMA_UNSUPPORTED,
            f"unsupported schema_version {schema_version!r}; supported={list(SUPPORTED_SCHEMA_VERSIONS)}",
        )

    for field in _STRING_FIELDS:
        value = record.get(field)
        if not isinstance(value, str) or not value:
            return E_FREEZE_SCHEMA, f"field {field!r} must be a non-empty string"

    if record["freeze_id"] != freeze_id:
        return (
            E_FREEZE_ID_MISMATCH,
            f"record freeze_id {record['freeze_id']!r} differs from requested freeze id {freeze_id!r}",
        )
    if not _valid_id(record["run_id"]):
        return E_FREEZE_SCHEMA, f"field 'run_id' is not a safe run id: {record['run_id']!r}"

    input_snapshot = record.get("input_snapshot")
    if not isinstance(input_snapshot, Mapping):
        return E_FREEZE_SCHEMA, "field 'input_snapshot' must be a JSON object"
    outputs = record.get("manifest_outputs")
    if not isinstance(outputs, Mapping):
        return E_FREEZE_SCHEMA, "field 'manifest_outputs' must be a JSON object"
    for rel, digest in outputs.items():
        if not isinstance(rel, str) or not rel or not isinstance(digest, str) or not digest:
            return E_FREEZE_SCHEMA, "field 'manifest_outputs' must map relative paths to hash strings"
    return None


# ---------------------------------------------------------------------------
# Configuration matching
# ---------------------------------------------------------------------------


def _canonical_config_sha(config: Mapping[str, Any]) -> str:
    return hash_object(config_for_manifest(config))


def _resolve_config_path(path_arg: Union[str, os.PathLike[str]]) -> Path:
    path = Path(path_arg)
    if not path.is_absolute() and not path.exists():
        candidate = PROJECT_ROOT / path
        if candidate.exists():
            return candidate
    return path


def _config_argument_problem(
    record: Mapping[str, Any],
    config: Any,
) -> Optional[tuple[str, str]]:
    """Compare a caller-supplied config with the frozen record.

    Returns ``None`` when consistent, else ``(code, message)``.
    """

    if config is None:
        return None

    if isinstance(config, Mapping):
        try:
            effective_sha = _canonical_config_sha(config)
        except Exception as exc:
            return E_CONFIG_INVALID, f"caller config cannot be normalized: {exc}"
        if effective_sha != record["config_canonical_sha256"]:
            return (
                E_CONFIG,
                "caller config canonical hash "
                f"{effective_sha} differs from frozen config_canonical_sha256 "
                f"{record['config_canonical_sha256']}",
            )
        supplied_sha = config.get("config_sha256")
        if supplied_sha is not None and supplied_sha != record["config_sha256"]:
            return (
                E_CONFIG,
                f"caller config_sha256 {supplied_sha!r} differs from frozen config_sha256 "
                f"{record['config_sha256']!r}",
            )
        return None

    if isinstance(config, (str, os.PathLike)):
        path = _resolve_config_path(config)
        if not path.is_file():
            return E_CONFIG_INVALID, f"config file not found: {path}"
        suffix = path.suffix.lower()
        if suffix == ".json":
            try:
                raw = read_json(path)
            except Exception as exc:
                return E_CONFIG_INVALID, f"config JSON unreadable ({path}): {exc}"
            if not isinstance(raw, Mapping):
                return E_CONFIG_INVALID, f"config JSON must contain an object: {path}"
            try:
                effective_sha = _canonical_config_sha(raw)
            except Exception as exc:
                return E_CONFIG_INVALID, f"config JSON cannot be normalized: {exc}"
            if effective_sha != record["config_canonical_sha256"]:
                return (
                    E_CONFIG,
                    f"config file {path} canonical hash {effective_sha} differs from frozen "
                    f"config_canonical_sha256 {record['config_canonical_sha256']}",
                )
            return None
        if suffix == ".toml":
            try:
                file_sha = sha256_file(path)
            except OSError as exc:
                return E_CONFIG_INVALID, f"config TOML unreadable ({path}): {exc}"
            if file_sha != record["config_sha256"]:
                return (
                    E_CONFIG,
                    f"config file {path} sha256 {file_sha} differs from frozen config_sha256 "
                    f"{record['config_sha256']}",
                )
            try:
                from .config import load_config

                cfg = load_config(path)
            except Exception as exc:
                return E_CONFIG_INVALID, f"config TOML cannot be loaded ({path}): {exc}"
            try:
                effective_sha = _canonical_config_sha(cfg)
            except Exception as exc:
                return E_CONFIG_INVALID, f"loaded config cannot be normalized: {exc}"
            if effective_sha != record["config_canonical_sha256"]:
                return (
                    E_CONFIG,
                    f"config file {path} canonical hash {effective_sha} differs from frozen "
                    f"config_canonical_sha256 {record['config_canonical_sha256']}",
                )
            return None
        return E_CONFIG_INVALID, f"config path must end in .toml or .json: {path}"

    return E_CONFIG_INVALID, f"unsupported config type: {type(config).__name__}"


# ---------------------------------------------------------------------------
# Verification helpers
# ---------------------------------------------------------------------------


def _call_verify(run_id: str, runs_root: Path) -> Any:
    try:
        return verify_run(run_id, runs_root=runs_root)
    except Exception as exc:  # a crashing verifier cannot attest "passed"
        return {"passed": False, "errors": [f"verify_run raised {type(exc).__name__}: {exc}"]}


def _verification_passed(result: Any) -> bool:
    if isinstance(result, Mapping):
        return result.get("passed") is True
    return result is True


def _verification_summary(result: Any) -> str:
    if isinstance(result, Mapping):
        errors = list(result.get("errors") or [])
        if errors:
            shown = "; ".join(str(e) for e in errors[:5])
            more = f" (+{len(errors) - 5} more)" if len(errors) > 5 else ""
            return f"verify_run failed: {shown}{more}"
        return (
            f"verify_run passed={result.get('passed')!r}, "
            f"n_checks={result.get('n_checks')}, n_failed={result.get('n_failed')}"
        )
    return f"verify_run passed={result!r}"


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def build_freeze_record(
    run_id: str,
    freeze_id: str,
    *,
    runs_root: Optional[Union[str, os.PathLike[str]]] = None,
    freezes_root: Optional[Union[str, os.PathLike[str]]] = None,
) -> dict[str, Any]:
    """Create (or idempotently return) a freeze record for a dev run.

    The run must be ``stage == "dev"`` and must pass the independent
    :func:`verify_run`.  The record is written to
    ``<freezes_root>/<freeze_id>.json`` (default ``PROJECT_ROOT/freezes``).
    Rebuilding the same freeze id for identical content returns the existing
    record unchanged; any content difference (or an unreadable/tampered
    existing record) raises :class:`RunConflictError`.

    Returns the persisted record fields plus ``path`` and ``status``.
    """

    _check_id(run_id, "run id", exc_type=InputError)
    path = _freeze_path(freeze_id, freezes_root, exc_type=InputError)
    root = _root(runs_root, "runs")
    run_dir = root / run_id

    manifest, load_code, load_message = _load_manifest(run_dir)
    if manifest is None:
        raise _error(InputError, load_code or E_MANIFEST_INVALID, load_message)

    try:
        facts = _manifest_facts(manifest)
    except _ManifestProblem as exc:
        raise _error(InputError, E_MANIFEST_INVALID, str(exc)) from exc

    if facts["run_id"] != run_id:
        raise _error(
            InputError,
            E_RUN_ID_MISMATCH,
            f"manifest.run_id {facts['run_id']!r} differs from requested run id {run_id!r}",
        )
    if facts["stage"] != "dev":
        raise _error(
            InputError,
            E_STAGE_NOT_DEV,
            f"only stage=dev runs can be frozen; {run_id!r} has stage={facts['stage']!r}",
        )

    verification = _call_verify(run_id, root)
    if not _verification_passed(verification):
        raise _error(
            VerificationError,
            E_VERIFY_FAILED,
            f"dev run {run_id!r} must pass verify_run before freezing: {_verification_summary(verification)}",
            verification=verification,
        )

    record: dict[str, Any] = {
        "freeze_id": freeze_id,
        "run_id": run_id,
        "created_utc": utc_now_iso(),
        "config_sha256": facts["config_sha256"],
        "config_canonical_sha256": _canonical_config_sha(facts["config"]),
        "code_fingerprint": facts["code_fingerprint"],
        "snapshot": facts["snapshot"],
        "source_kind": facts["source_kind"],
        "input_snapshot": facts["input_snapshot"],
        "manifest_outputs": facts["outputs"],
        "outputs_digest": hash_object(facts["outputs"]),
        "schema_version": SCHEMA_VERSION,
    }
    record["record_digest"] = _compute_record_digest(record)

    if path.exists():
        existing, file_code, file_message = _load_freeze_file(path)
        if existing is None:
            raise _error(
                RunConflictError,
                E_CONFLICT,
                f"freeze id {freeze_id!r} already exists at {path} but is not usable "
                f"({file_code}: {file_message}); refusing to overwrite",
            )
        schema_problem = _schema_problem(existing, freeze_id)
        if schema_problem is not None:
            raise _error(
                RunConflictError,
                E_CONFLICT,
                f"freeze id {freeze_id!r} already exists with an invalid record "
                f"({schema_problem[0]}: {schema_problem[1]}); refusing to overwrite",
            )
        if existing.get("record_digest") != _compute_record_digest(existing):
            raise _error(
                RunConflictError,
                E_CONFLICT,
                f"freeze id {freeze_id!r} already exists and its record_digest does not match "
                "its content; refusing to overwrite a tampered record",
            )
        if _comparable_content(existing) == _comparable_content(record):
            return {**existing, "path": str(path), "status": "frozen"}
        differing = _differing_fields(existing, record)
        raise _error(
            RunConflictError,
            E_CONFLICT,
            f"freeze id {freeze_id!r} already exists with different content; "
            f"differing fields={differing}",
        )

    _write_record_file(path, record)
    return {**record, "path": str(path), "status": "frozen"}


def validate_freeze(
    freeze_id: str,
    *,
    run_id: Optional[str] = None,
    config: Any = None,
    source: Optional[str] = None,
    snapshot: Optional[str] = None,
    history: Optional[str] = None,
    require_history: bool = False,
    runs_root: Optional[Union[str, os.PathLike[str]]] = None,
    freezes_root: Optional[Union[str, os.PathLike[str]]] = None,
) -> dict[str, Any]:
    """Validate a freeze record against its run and the current environment.

    Checks, in order: freeze file exists/readable, schema, ``record_digest``,
    optional expected ``run_id``, frozen dev run exists with ``stage=dev``,
    manifest outputs/input snapshot/config/code fingerprint agree with the
    record, caller assertions (``config``, ``source``, ``snapshot``,
    ``history``) hold, ``verify_run`` passes, and the record's
    ``code_fingerprint`` equals the current package/config fingerprint.

    ``history`` is the development snapshot id a final run must carry and is
    matched against the frozen dev snapshot; ``require_history=True`` makes
    it mandatory.  ``snapshot`` is checked against the frozen dev snapshot;
    when a matching ``history`` is also supplied, a different ``snapshot``
    is accepted as the final run's new evaluation snapshot (the history
    binding, not the evaluation snapshot, anchors it to the freeze).

    Returns the record fields plus ``checks``, ``path`` and ``run_dir``.
    Raises :class:`VerificationError` (message prefixed with a stable error
    code) on any failure.
    """

    checks: list[dict[str, Any]] = []

    def fail(code: str, message: str, *, verification: Any = None) -> None:
        raise _error(
            VerificationError,
            code,
            message,
            checks=checks,
            verification=verification,
        )

    path = _freeze_path(freeze_id, freezes_root, exc_type=VerificationError)

    # 1. Freeze file exists and is readable JSON.
    record, file_code, file_message = _load_freeze_file(path)
    if record is None:
        fail(file_code or E_FREEZE_UNREADABLE, file_message)
    _ok(checks, "freeze.exists", str(path))

    # 2. Schema.
    schema_problem = _schema_problem(record, freeze_id)
    if schema_problem is not None:
        fail(schema_problem[0], schema_problem[1])
    _ok(checks, "freeze.schema", f"schema_version={record['schema_version']}; fields={len(record)}")

    # 3. Record digest (tamper detection) before trusting any field.
    expected_digest = _compute_record_digest(record)
    if record.get("record_digest") != expected_digest:
        fail(
            E_FREEZE_DIGEST,
            f"record_digest {record.get('record_digest')!r} does not match canonical content digest "
            f"{expected_digest}; the freeze record was modified",
        )
    _ok(checks, "freeze.record_digest", record["record_digest"])

    # 4. Optional caller assertion about which dev run was frozen.
    if run_id is not None:
        _check_id(run_id, "run id", exc_type=VerificationError)
        if record["run_id"] != run_id:
            fail(
                E_RUN_ID_MISMATCH,
                f"frozen run_id {record['run_id']!r} differs from expected run_id {run_id!r}",
            )
        _ok(checks, "freeze.run_id", run_id)

    # 5. Frozen run exists and is readable.
    root = _root(runs_root, "runs")
    run_dir = root / record["run_id"]
    manifest, load_code, load_message = _load_manifest(run_dir)
    if manifest is None:
        fail(load_code or E_MANIFEST_INVALID, load_message)
    _ok(checks, "freeze.run_exists", str(run_dir))

    try:
        facts = _manifest_facts(manifest)
    except _ManifestProblem as exc:
        fail(E_MANIFEST_INVALID, str(exc))

    if facts["run_id"] != record["run_id"]:
        fail(
            E_RUN_ID_MISMATCH,
            f"manifest.run_id {facts['run_id']!r} differs from frozen run_id {record['run_id']!r}",
        )
    _ok(checks, "freeze.manifest_run_id", facts["run_id"])

    # 6. The frozen run must still be a dev run.
    if facts["stage"] != "dev":
        fail(
            E_STAGE_NOT_DEV,
            f"frozen run {record['run_id']!r} has stage={facts['stage']!r}; only stage=dev can be frozen",
        )
    _ok(checks, "freeze.stage_is_dev", "stage=dev")

    # 7. Freeze record must agree with the run manifest.  These comparisons run
    # before the independent verifier so manifest tampering gets a precise
    # error code even when it would also make verify_run fail.
    if record["outputs_digest"] != hash_object(record["manifest_outputs"]):
        fail(
            E_OUTPUTS_DIGEST,
            "record outputs_digest does not equal the canonical hash of record manifest_outputs",
        )
    _ok(checks, "freeze.outputs_digest", record["outputs_digest"])

    if canonical_json(record["manifest_outputs"]) != canonical_json(facts["outputs"]):
        mismatched = _differing_keys(record["manifest_outputs"], facts["outputs"])
        fail(
            E_OUTPUTS_MISMATCH,
            f"manifest.outputs differs from the frozen manifest_outputs; keys={mismatched}",
        )
    _ok(checks, "freeze.manifest_outputs", f"{len(facts['outputs'])} outputs")

    if record["source_kind"] != facts["source_kind"]:
        fail(
            E_SOURCE,
            f"record source_kind {record['source_kind']!r} differs from manifest source_kind "
            f"{facts['source_kind']!r}",
        )
    _ok(checks, "freeze.source_manifest", record["source_kind"])

    if record["snapshot"] != facts["snapshot"]:
        fail(
            E_SNAPSHOT,
            f"record snapshot {record['snapshot']!r} differs from manifest snapshot {facts['snapshot']!r}",
        )
    _ok(checks, "freeze.snapshot_manifest", record["snapshot"])

    if canonical_json(record["input_snapshot"]) != canonical_json(facts["input_snapshot"]):
        fail(
            E_INPUT_SNAPSHOT,
            "manifest.input_snapshot differs from the frozen input_snapshot",
        )
    _ok(checks, "freeze.input_snapshot", f"files={len(facts['input_snapshot'].get('files', {}) or {})}")

    manifest_config_sha = _canonical_config_sha(facts["config"])
    if record["config_canonical_sha256"] != manifest_config_sha:
        fail(
            E_CONFIG,
            f"run manifest canonical config hash {manifest_config_sha} differs from frozen "
            f"config_canonical_sha256 {record['config_canonical_sha256']}",
        )
    if record["config_sha256"] != facts["config_sha256"]:
        fail(
            E_CONFIG,
            f"run manifest config_sha256 {facts['config_sha256']!r} differs from frozen "
            f"config_sha256 {record['config_sha256']!r}",
        )
    _ok(checks, "freeze.config_manifest", f"canonical={manifest_config_sha[:12]}…")

    if record["code_fingerprint"] != facts["code_fingerprint"]:
        fail(
            E_CODE,
            f"run manifest code fingerprint {facts['code_fingerprint']!r} differs from frozen "
            f"code_fingerprint {record['code_fingerprint']!r}",
        )
    _ok(checks, "freeze.code_fingerprint_manifest", record["code_fingerprint"][:16])

    # 8. Caller assertions.
    config_problem = _config_argument_problem(record, config)
    if config_problem is not None:
        fail(config_problem[0], config_problem[1])
    if config is not None:
        _ok(checks, "freeze.config_caller", "matches frozen config")

    if source is not None:
        if not isinstance(source, str) or source != record["source_kind"]:
            fail(
                E_SOURCE,
                f"expected source {source!r} differs from frozen source_kind {record['source_kind']!r}",
            )
        _ok(checks, "freeze.source_caller", source)

    history_matches_frozen = False
    if require_history and history is None:
        fail(
            E_HISTORY_REQUIRED,
            "history is required for this validation (pass the development snapshot id used by the frozen run)",
        )
    if history is not None:
        if not isinstance(history, str) or history != record["snapshot"]:
            fail(
                E_HISTORY,
                f"history {history!r} differs from frozen dev snapshot {record['snapshot']!r}",
            )
        history_matches_frozen = True
        _ok(checks, "freeze.history", history)
    else:
        _ok(checks, "freeze.history", "not required")

    if snapshot is not None:
        if not isinstance(snapshot, str) or not snapshot.strip():
            fail(E_SNAPSHOT, f"snapshot must be a non-empty string, got {snapshot!r}")
        if snapshot == record["snapshot"]:
            _ok(checks, "freeze.snapshot_caller", snapshot)
        elif history_matches_frozen:
            # A final run legitimately evaluates on a new snapshot while its
            # history binding (the frozen dev snapshot) anchors it to the freeze.
            _ok(
                checks,
                "freeze.snapshot_caller",
                f"{snapshot} (evaluation snapshot; frozen dev snapshot={record['snapshot']})",
            )
        else:
            fail(
                E_SNAPSHOT,
                f"expected snapshot {snapshot!r} differs from frozen snapshot {record['snapshot']!r}",
            )

    # 9. Independent verification; artifacts must still match the manifest.
    verification = _call_verify(record["run_id"], root)
    if not _verification_passed(verification):
        fail(
            E_VERIFY_FAILED,
            f"frozen run {record['run_id']!r} fails verify_run: {_verification_summary(verification)}",
            verification=verification,
        )
    _ok(checks, "freeze.verify_run_passed", _verification_summary(verification))

    # 10. Code currently on disk must be the code that was frozen.
    try:
        current_fingerprint = code_fingerprint()
    except Exception as exc:
        fail(E_CODE, f"cannot compute current code fingerprint: {type(exc).__name__}: {exc}")
    if record["code_fingerprint"] != current_fingerprint:
        fail(
            E_CODE,
            f"frozen code_fingerprint {record['code_fingerprint']!r} differs from current code "
            f"fingerprint {current_fingerprint!r}; quantlab source or configs/*.toml changed since the run",
        )
    _ok(checks, "freeze.code_fingerprint_current", current_fingerprint[:16])

    result = dict(record)
    result["path"] = str(path)
    result["run_dir"] = str(run_dir)
    result["checks"] = checks
    return result


# ---------------------------------------------------------------------------
# Idempotency helpers
# ---------------------------------------------------------------------------


def _comparable_content(record: Mapping[str, Any]) -> str:
    """Canonical content for idempotency: ignores timestamp and digest."""

    return canonical_json(
        {k: v for k, v in record.items() if k not in {"created_utc", "record_digest"}}
    )


def _differing_fields(existing: Mapping[str, Any], new: Mapping[str, Any]) -> list[str]:
    ephemeral = {"created_utc", "record_digest"}
    keys = sorted((set(existing) | set(new)) - ephemeral)
    return [k for k in keys if canonical_json(existing.get(k)) != canonical_json(new.get(k))]


def _differing_keys(a: Mapping[str, Any], b: Mapping[str, Any]) -> list[str]:
    keys = sorted(set(a) | set(b))
    return [k for k in keys if canonical_json(a.get(k)) != canonical_json(b.get(k))]
