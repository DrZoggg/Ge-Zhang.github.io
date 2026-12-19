"""In-process undo for the files actually written by Paper Control and its build."""

import stat
from contextlib import contextmanager
from contextvars import ContextVar


_active = ContextVar("build_changes", default=None)


class _Changes:
    def __init__(self, root):
        self.root = root.resolve()
        self.files = {}
        self.directories = []

    def check(self, path):
        if not path.is_relative_to(self.root) or path.resolve() != path:
            raise ValueError(f"Unsafe build output path: {path}")

    def snapshot(self, path):
        self.check(path)
        try:
            info = path.stat()
        except FileNotFoundError:
            return None
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError(f"Expected a regular build output with a single link: {path}")
        return path.read_bytes(), stat.S_IMODE(info.st_mode)

    def restore(self):
        errors = []
        for path, (original, written) in reversed(self.files.items()):
            try:
                current = self.snapshot(path)
                if current == original:
                    continue
                if current != written:
                    raise OSError("changed since the build wrote it")
                if original is None:
                    path.unlink()
                else:
                    path.write_bytes(original[0])
                    if current is None:
                        path.chmod(original[1])
            except (OSError, RuntimeError, ValueError) as exc:
                errors.append(f"{path}: {exc}")
        for directory in reversed(self.directories):
            try:
                self.check(directory)
                if directory.exists() and not any(directory.iterdir()):
                    directory.rmdir()
            except (OSError, RuntimeError, ValueError) as exc:
                errors.append(f"{directory}: {exc}")
        return errors


@contextmanager
def undo_on_error(root):
    changes = _Changes(root)
    token = _active.set(changes)
    try:
        yield
    except BaseException as exc:
        errors = changes.restore()
        if errors:
            raise RuntimeError(f"{exc}\nRollback incomplete: " + "\n".join(errors)) from exc
        raise
    finally:
        _active.reset(token)


@contextmanager
def modifying(path):
    """Bracket the actual write or unlink, including a partially failed write."""
    changes = _active.get()
    if changes is None:
        yield path
        return
    before = changes.snapshot(path)
    original, previous = changes.files.get(path, (before, before))
    if before != previous:
        raise OSError(f"Build output changed between writes: {path}")
    # A failed post-write read must still surface this path during recovery.
    changes.files[path] = original, object()
    try:
        yield path
    finally:
        changes.files[path] = original, changes.snapshot(path)


def ensure_directory(path):
    changes = _active.get()
    if changes is None:
        path.mkdir(parents=True, exist_ok=True)
        return
    changes.check(path)
    if not path.exists():
        ensure_directory(path.parent)
        path.mkdir()
        changes.directories.append(path)
    elif not path.is_dir():
        raise NotADirectoryError(path)
