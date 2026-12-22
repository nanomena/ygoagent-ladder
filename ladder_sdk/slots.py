"""A slot is one place in the queue. Its number is kept on disk, so that a restarted program gets its running match back."""

import os
import uuid


def _lock(handle):
    if os.name == "nt":
        import msvcrt
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)


def claim(directory, entry):
    """(slot id, open file): the first slot of this entry that no other running program holds. Keep the file open."""
    directory.mkdir(parents=True, exist_ok=True)
    number = 0
    while True:
        lock = open(directory / f"{entry}-{number}.lock", "a+")
        try:
            _lock(lock)
        except OSError:
            lock.close()
            number += 1
            continue
        path = directory / f"{entry}-{number}.id"
        if not path.exists():
            path.write_text(uuid.uuid4().hex)
        return path.read_text().strip(), lock
