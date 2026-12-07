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


_GIT_SELECTORS = {
    "GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE",
    "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_CEILING_DIRECTORIES", "GIT_DISCOVERY_ACROSS_FILESYSTEM",
    "GIT_NAMESPACE", "GIT_SHALLOW_FILE", "GIT_PREFIX", "GIT_IMPLICIT_WORK_TREE",
}


def _git(root, *args):
    env = {key: value for key, value in os.environ.items() if key.upper() not in _GIT_SELECTORS}
    env["LC_ALL"] = "C"
    try:
        return subprocess.run(["git", *args], cwd=root, env=env, capture_output=True, timeout=5)
    except FileNotFoundError:
        return None
    except subprocess.TimeoutExpired as error:
        raise OSError("Git workspace capture timed out") from error


def _has_git_marker(root):
    for directory in (root, *root.parents):
        try:
            (directory / ".git").lstat()
        except FileNotFoundError:
            continue
        return True
    return False


def _capture_git_head(root):
    head = _git(root, "rev-parse", "--verify", "-q", "HEAD")
    if head is None:
        return None
    if head.returncode == 0:
        digest = head.stdout.strip()
        if len(digest) not in {40, 64} or any(byte not in b"0123456789abcdef" for byte in digest):
            raise ValueError("invalid Git HEAD object ID")
        return digest.decode("ascii")
    if b"not a git repository" in head.stderr and not _has_git_marker(root):
        return None
    if head.returncode == 1 and not head.stderr:
        symbolic = _git(root, "symbolic-ref", "-q", "HEAD")
        if symbolic is not None and symbolic.returncode == 0:
            ref = symbolic.stdout.strip()
            # show-ref --verify --quiet returns 1 for an absent ref, and 128
            # for repository errors. A broken ref diagnosed on stderr is an error.
            status = _git(root, "show-ref", "--verify", "--quiet", os.fsdecode(ref))
            if status is not None and status.returncode == 1 and not status.stderr:
                return None
    raise OSError("could not capture Git HEAD")


def _excluded(parts):
    return (any(part in {".git", "__pycache__"} for part in parts)
            or parts[:2] == (".blindgate", "runs"))


def _is_link(info):
    return (stat.S_ISLNK(info.st_mode)
            or bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT))


def _read_identity(info):
    return info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns


def _files(root):
    folders = [(root, root.lstat())]
    while folders:
        folder, original = folders.pop()
        live = folder.lstat()
        if (_is_link(live) or not stat.S_ISDIR(live.st_mode)
                or (live.st_dev, live.st_ino) != (original.st_dev, original.st_ino)):
            raise OSError(f"workspace directory changed during capture: {folder}")
        with os.scandir(folder) as entries:
            for entry in entries:
                path = Path(entry.path)
                relative = path.relative_to(root)
                if _excluded(relative.parts):
                    continue
                info = path.lstat()
                if _is_link(info):
                    raise ValueError(f"unsupported workspace link: {relative}")
                if stat.S_ISDIR(info.st_mode):
                    folders.append((path, info))
                elif stat.S_ISREG(info.st_mode):
                    yield relative.as_posix(), path, info
                else:
                    raise ValueError(f"unsupported workspace entry: {relative}")


def _read_file(path, original):
    fingerprint = _read_identity(original)
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    flags |= getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        opened = os.fstat(stream.fileno())
        if _read_identity(opened) != fingerprint:
            raise OSError(f"workspace file changed during capture: {path}")
        data = stream.read()
        closed_state = os.fstat(stream.fileno())
    live = path.lstat()
    if (_read_identity(closed_state) != fingerprint or _is_link(live)
            or _read_identity(live) != fingerprint or len(data) != original.st_size
            or opened.st_ctime_ns != closed_state.st_ctime_ns
            or original.st_ctime_ns != live.st_ctime_ns):
        raise OSError(f"workspace file changed during capture: {path}")
    return data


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

    def materialize(self, destination, *, check_deadline):
        chunk_size = 1024 * 1024
        for name, data in self.files.items():
            check_deadline()
            path = destination / name
            path.parent.mkdir(parents=True, exist_ok=True)
            check_deadline()
            with path.open("wb") as stream:
                view = memoryview(data)
                for offset in range(0, len(view), chunk_size):
                    check_deadline()
                    stream.write(view[offset:offset + chunk_size])
        check_deadline()


def capture_workspace(workspace):
    root = Path(workspace).resolve(strict=True)
    if not root.is_dir():
        raise ValueError("workspace must be a directory")
    head = _capture_git_head(root)
    return Snapshot({name: _read_file(path, info) for name, path, info in _files(root)}, head)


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
