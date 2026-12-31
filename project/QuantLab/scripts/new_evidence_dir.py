"""Create a brand-new evidence directory; refuse to reuse or overwrite an existing path.

v2.1.1 evidence isolation: every clean-environment reproduction run must write all
its logs, pip output and JUnit into a directory created for that run.  This helper
never deletes, renames, truncates or overwrites anything.  If the requested target
already exists -- as a directory, a file or a symlink -- creation is refused.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Iterable, Sequence

__all__ = [
    "EvidenceDirExistsError",
    "create_new_evidence_dir",
    "main",
]


class EvidenceDirExistsError(FileExistsError):
    """Raised when the requested evidence directory already exists."""


def _check_new_target(target: Path) -> None:
    if target.exists() or target.is_symlink():
        raise EvidenceDirExistsError(
            "evidence directory already exists; refusing to reuse, overwrite or delete it: "
            f"{target}"
        )


def _validate_subdir(rel: str) -> Path:
    if not isinstance(rel, str) or not rel.strip():
        raise ValueError("subdirectory must be a non-empty relative path")
    p = Path(rel)
    if p.is_absolute() or not p.parts:
        raise ValueError(f"subdirectory must be relative to the evidence directory: {rel!r}")
    if any(part in {"", ".", ".."} for part in p.parts):
        raise ValueError(f"subdirectory must not contain '..' or empty parts: {rel!r}")
    return p


def _normalize_subdirs(subdirs: Iterable[str]) -> list[Path]:
    planned: list[Path] = []
    seen: set[str] = set()
    for rel in subdirs:
        p = _validate_subdir(rel)
        key = p.as_posix()
        if key not in seen:
            seen.add(key)
            planned.append(p)
    # Parents before children so each mkdir is a new final path.
    planned.sort(key=lambda p: (len(p.parts), p.as_posix()))
    return planned


def create_new_evidence_dir(
    path: str | os.PathLike[str],
    *,
    subdirs: Iterable[str] = (),
) -> Path:
    """Create *path* as a brand-new directory and return it.

    The target must not exist.  Missing parent directories are created as needed;
    existing parents are never modified.  The final directory is created atomically
    with ``exist_ok=False``.  Optional *subdirs* are relative directories created
    inside the brand-new directory (validated before anything is created).

    Raises :class:`EvidenceDirExistsError` when the target already exists (directory,
    file or symlink, including a broken symlink).  Nothing is ever deleted.
    """

    if not str(path).strip():
        raise ValueError("evidence path must not be empty")
    target = Path(path)
    planned_subdirs = _normalize_subdirs(subdirs)
    _check_new_target(target)
    try:
        target.mkdir(parents=True, exist_ok=False)
    except FileExistsError as exc:
        raise EvidenceDirExistsError(
            "evidence directory already exists; refusing to reuse, overwrite or delete it: "
            f"{target}"
        ) from exc
    for rel in planned_subdirs:
        (target / rel).mkdir(parents=True, exist_ok=False)
    return target


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python scripts/new_evidence_dir.py",
        description="Create a brand-new evidence directory; refuse if the target already exists.",
    )
    p.add_argument("--path", required=True, help="new evidence directory to create (must not exist)")
    p.add_argument(
        "--subdir",
        action="append",
        default=[],
        metavar="REL",
        help="relative subdirectory to create inside the new evidence directory (repeatable)",
    )
    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        created = create_new_evidence_dir(args.path, subdirs=args.subdir)
    except Exception as exc:  # refusal or invalid path: nonzero exit, no cleanup
        print(f"ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print(created)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
