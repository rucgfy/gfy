"""Typed errors mapped to the CLI exit codes defined by the taskbook."""

from __future__ import annotations

from typing import Optional


class QuantLabError(Exception):
    """Base error with a stable process exit code."""

    exit_code = 4
    kind = "logic"

    def __init__(self, message: str, *, detail: Optional[str] = None):
        super().__init__(message)
        self.message = str(message)
        self.detail = detail

    def __str__(self) -> str:  # pragma: no cover - trivial formatting
        if self.detail:
            return f"{self.message}\n{self.detail}"
        return self.message


class InputError(QuantLabError):
    """Missing/invalid input or permission gap (exit code 2)."""

    exit_code = 2
    kind = "input"


class DataValidationError(QuantLabError):
    """Data fails a blocking contract check (exit code 3)."""

    exit_code = 3
    kind = "data"


class RunConflictError(InputError):
    """A run id already exists with a different manifest."""

    kind = "run_conflict"


class VerificationError(QuantLabError):
    """Artifacts or accounting fail the independent verifier."""

    exit_code = 4
    kind = "verification"
