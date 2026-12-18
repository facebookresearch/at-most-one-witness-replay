# Copyright (c) Meta Platforms, Inc. and affiliates.
#
# This source code is licensed under the MIT license found in the
# LICENSE file in the root directory of this source tree.

"""Verify a frozen two-auxiliary at-most-one witness."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import sys
from collections.abc import Generator
from contextlib import contextmanager, ExitStack
from itertools import combinations, product
from math import comb
from pathlib import Path
from typing import Any, NoReturn

MANIFEST = "TREE.json"
INPUT = "observations.json"
REFERENCE = "reference.json"
WORKFLOW = ".github/workflows/reader.yml"
FILES = (
    WORKFLOW,
    "CODE_OF_CONDUCT.md",
    "CONTRIBUTING.md",
    "LICENSE",
    "README.md",
    INPUT,
    REFERENCE,
    "replay.py",
    "test_replay.py",
)
MAX_BYTES = 32 * 1024


def unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("duplicate JSON key")
        obj[key] = value
    return obj


def reject_constant(_: str) -> NoReturn:
    raise ValueError("invalid JSON constant")


def decode(blob: bytes) -> Any:
    return json.loads(blob, object_pairs_hook=unique, parse_constant=reject_constant)


def digest(blob: bytes) -> str:
    return hashlib.sha256(blob).hexdigest()


@contextmanager
def directory(
    name: str, parent: int | None = None, *, require_mode: bool = False
) -> Generator[int, None, None]:
    fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    try:
        if require_mode and stat.S_IMODE(os.fstat(fd).st_mode) != 0o755:
            raise ValueError(f"invalid workflow directory mode: {name}")
        yield fd
    finally:
        os.close(fd)


def read_file(fd: int, name: str) -> bytes:
    opened = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    with os.fdopen(opened, "rb") as stream:
        before = os.fstat(opened)
        if (
            not stat.S_ISREG(before.st_mode)
            or stat.S_IMODE(before.st_mode) != 0o644
            or before.st_nlink != 1
            or not 0 < before.st_size <= MAX_BYTES
        ):
            raise ValueError(f"invalid file type, mode, link count, or size: {name}")
        blob = stream.read(MAX_BYTES + 1)
        if (
            len(blob) != before.st_size
            or os.fstat(opened).st_ctime_ns != before.st_ctime_ns
        ):
            raise ValueError(f"file changed while reading: {name}")
    return blob


def manifest_rows(blob: bytes) -> dict[str, tuple[int, str]]:
    obj = decode(blob)
    if (
        not isinstance(obj, dict)
        or set(obj) != {"schema", "files"}
        or type(obj["schema"]) is not int
        or obj["schema"] != 1
        or not isinstance(obj["files"], list)
        or len(obj["files"]) != len(FILES)
    ):
        raise ValueError("invalid manifest schema or file count")
    rows = {}
    for row in obj["files"]:
        if not isinstance(row, dict) or set(row) != {"path", "bytes", "sha256"}:
            raise ValueError("invalid manifest row")
        name, length, sha = row["path"], row["bytes"], row["sha256"]
        if (
            not isinstance(name, str)
            or name not in FILES
            or name in rows
            or type(length) is not int
            or not 0 < length <= MAX_BYTES
            or not isinstance(sha, str)
            or re.fullmatch(r"[0-9a-f]{64}", sha) is None
        ):
            raise ValueError("invalid or duplicate manifest member")
        rows[name] = (length, sha)
    if list(rows) != sorted(FILES):
        raise ValueError("manifest members are not in canonical order")
    return rows


def checked(fd: int, name: str, expected: tuple[int, str]) -> bytes:
    blob = read_file(fd, name)
    if (len(blob), digest(blob)) != expected:
        raise ValueError(f"manifest mismatch: {name}")
    return blob


def snapshot(root: Path, pin: str) -> tuple[bytes, dict[str, bytes]]:
    if ".." in root.parts:
        raise ValueError("parent traversal in reader path")
    absolute = root.absolute()
    with ExitStack() as stack:
        fd = stack.enter_context(directory(absolute.anchor))
        for part in absolute.parts[1:]:
            fd = stack.enter_context(directory(part, fd))
        manifest = read_file(fd, MANIFEST)
        if digest(manifest) != pin:
            raise ValueError("manifest does not match trusted pin")
        inventory = manifest_rows(manifest)
        flat = set(FILES) - {WORKFLOW}
        if set(os.listdir(fd)) != flat | {MANIFEST, ".github"}:
            raise ValueError("missing or undeclared top-level member")
        files = {name: checked(fd, name, inventory[name]) for name in sorted(flat)}
        with directory(".github", fd, require_mode=True) as gh:
            if set(os.listdir(gh)) != {"workflows"}:
                raise ValueError("unexpected workflow directory entry")
            with directory("workflows", gh, require_mode=True) as workflows:
                if set(os.listdir(workflows)) != {"reader.yml"}:
                    raise ValueError("unexpected workflow member")
                files[WORKFLOW] = checked(workflows, "reader.yml", inventory[WORKFLOW])
    return manifest, files


def clauses_for(words: list[str]) -> list[tuple[int, int]]:
    """The frozen witness uses complete two-bit words, not wildcards."""
    n = len(words)
    return [
        (-i, (n + bit + 1) * (1 if mark == "1" else -1))
        for i, word in enumerate(words, 1)
        for bit, mark in enumerate(word)
    ] + [(-i, -j) for i, j in combinations(range(1, n + 1), 2) if words[i-1] == words[j-1]]


def conflict(clauses: list[tuple[int, int]], seeds: set[int]) -> str:
    units: set[int] = set()
    for clause in clauses:
        if any(lit in seeds for lit in clause):
            continue
        unassigned = [lit for lit in clause if -lit not in seeds]
        if not unassigned:
            return "direct_conflicts"
        if len(unassigned) == 1:
            units.add(unassigned[0])
    if any(-lit in units for lit in units):
        return "opposite_units"
    raise ValueError("pair has no first-round conflict")


def extends(clauses: list[tuple[int, int]], n: int, selected: int) -> bool:
    primary = {i if i == selected else -i for i in range(1, n + 1)}
    for signs in product((-1, 1), repeat=2):
        assigned = primary | {sign * (n + bit) for bit, sign in enumerate(signs, 1)}
        if all(a in assigned or b in assigned for a, b in clauses):
            return True
    return False


def summarize(blob: bytes) -> dict[str, int]:
    data = decode(blob)
    if not isinstance(data, dict) or set(data) != {"words", "lower_bound_twice_sum"}:
        raise ValueError("unexpected witness schema")
    words, twice_bound = data["words"], data["lower_bound_twice_sum"]
    if not isinstance(words, list) or len(words) != 18 or any(
        not isinstance(word, str) or not re.fullmatch(r"[01]{2}", word) for word in words
    ):
        raise ValueError("expected 18 complete two-bit witness words")
    if type(twice_bound) is not int or not 0 < twice_bound <= 1024 or twice_bound % 2:
        raise ValueError("invalid lower-bound record")
    clauses = clauses_for(words)
    result = {"clauses": len(clauses), "auxiliaries": 2, "direct_conflicts": 0, "opposite_units": 0}
    for i, j in combinations(range(1, len(words) + 1), 2):
        result[conflict(clauses, {i, j})] += 1
    result["pairs"] = result["direct_conflicts"] + result["opposite_units"]
    result["legal_assignments"] = sum(extends(clauses, len(words), i) for i in range(len(words) + 1))
    if result["legal_assignments"] != len(words) + 1:
        raise ValueError("a legal assignment has no extension")
    result["recorded_lower_bound"] = twice_bound // 2
    result["possible_type_multisets"] = comb(len(words) + 8, 8)
    return result


def run(root: Path, pin: str, action: str) -> dict[str, object]:
    _, files = snapshot(root, pin)
    result: dict[str, object] = {"files": len(files) + 1, "manifest_sha256": pin}
    if action == "replay":
        observed = summarize(files[INPUT])
        if json.dumps(observed, sort_keys=True) != json.dumps(
            decode(files[REFERENCE]), sort_keys=True
        ):
            raise ValueError("summary differs from frozen reference")
        result["witness"] = observed
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("verify", "replay"))
    parser.add_argument("--manifest-sha256", required=True)
    args = parser.parse_args()
    try:
        report = run(
            Path(__file__).absolute().parent, args.manifest_sha256, args.action
        )
    except (OSError, ValueError) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
