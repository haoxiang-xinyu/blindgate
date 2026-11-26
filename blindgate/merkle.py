"""Workspace snapshots and deterministic Merkle receipts."""

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess


VERDICTS = frozenset({"PASS", "FAIL", "NOT_RUN", "STALE"})


def canonical_json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True, allow_nan=False).encode("ascii")


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def _git(root, *args):
    try:
        result = subprocess.run(["git", "-C", str(root), *args],
                                capture_output=True, timeout=5)
    except FileNotFoundError:
        return None
    return result.stdout if result.returncode == 0 else None


def _excluded(parts):
    return (any(part in {".git", "__pycache__"} for part in parts)
            or parts[:2] == (".blindgate", "runs"))


def _files(root):
    def raise_walk_error(error):
        raise error

    for directory, subdirs, files in os.walk(root, onerror=raise_walk_error):
        folder = Path(directory)
        relative = folder.relative_to(root)
        subdirs[:] = [name for name in subdirs if not _excluded(relative.parts + (name,))]
        for name in subdirs:
            path = folder / name
            if path.is_symlink() or _is_junction(path):
                raise ValueError(f"unsupported workspace link: {relative / name}")
        yield from ((relative / name).as_posix() for name in files)


def _is_junction(path):
    if os.name != "nt":
        return False
    try:
        return path.lstat().st_reparse_tag == stat.IO_REPARSE_TAG_MOUNT_POINT
    except FileNotFoundError:
        return False


def _merkle_root(manifest):
    level = [sha256(b"leaf\0" + canonical_json([name, digest]))
             for name, digest in sorted(manifest.items())]
    if not level:
        return sha256(b"empty\0")
    while len(level) > 1:
        if len(level) % 2:
            level.append(level[-1])
        level = [sha256(b"node\0" + bytes.fromhex(left + right))
                 for left, right in zip(level[::2], level[1::2])]
    return level[0]


@dataclass(frozen=True)
class Snapshot:
    files: dict[str, bytes]
    git_head: str | None

    def provenance(self):
        manifest = {path: sha256(data) for path, data in sorted(self.files.items())}
        tree = {"git_head": self.git_head, "merkle_root": _merkle_root(manifest),
                "file_count": len(manifest)}
        return {**tree, "manifest": manifest, "workspace_digest": sha256(canonical_json(tree))}

    def materialize(self, destination):
        for name, data in self.files.items():
            path = destination / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)


def capture_workspace(workspace):
    root = Path(workspace).resolve(strict=True)
    if not root.is_dir():
        raise ValueError("workspace must be a directory")
    status = _git(root, "rev-parse", "--is-inside-work-tree")
    inside_git = status is not None and status.strip() == b"true"
    head = _git(root, "rev-parse", "HEAD") if inside_git else None
    if inside_git:
        listing = _git(root, "ls-files", "-z", "--cached", "--others", "--", ".")
        if listing is None:
            raise ValueError("could not enumerate Git workspace")
        names = (os.fsdecode(name) for name in listing.split(b"\0") if name)
    else:
        names = _files(root)
    contents = {}
    for name in sorted(set(names)):
        path = root / name
        if _excluded(Path(name).parts):
            continue
        if path.is_symlink() or _is_junction(path):
            raise ValueError(f"unsupported workspace link: {name}")
        if not path.is_file():
            continue
        if any(parent.is_symlink() or _is_junction(parent)
               for parent in path.parents if parent != root and root in parent.parents):
            raise ValueError(f"unsupported workspace link: {name}")
        contents[name] = path.read_bytes()
    return Snapshot(contents, head.decode("ascii").strip() if head else None)


def make_receipt(snapshot, verdict, capsule_digest, findings):
    if verdict not in VERDICTS:
        raise ValueError("invalid verdict")
    receipt = {"schema_version": 1, "verdict": verdict, "capsule_digest": capsule_digest,
               "reason_codes": sorted({finding["code"] for finding in findings}),
               **snapshot.provenance()}
    return {**receipt, "receipt_digest": sha256(canonical_json(receipt))}


def check_receipt(receipt, workspace):
    body = {key: value for key, value in receipt.items() if key != "receipt_digest"}
    if (body.get("schema_version") != 1 or body.get("verdict") not in VERDICTS
            or sha256(canonical_json(body)) != receipt.get("receipt_digest")):
        raise ValueError("invalid receipt")
    provenance = capture_workspace(workspace).provenance()
    if any(body.get(key) != value for key, value in provenance.items()):
        return "STALE"
    return body["verdict"]
