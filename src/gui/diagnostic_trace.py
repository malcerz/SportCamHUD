"""Best-effort bounded append shared by opt-in diagnostic writers."""
import os


def append_trace(path, record, limit, *, header=b""):
    with path.open("ab", buffering=0) as stream:
        stream.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            # Diagnostics must not delay the queue or prefetch on contention.
            return

        size = stream.seek(0, os.SEEK_END)
        data = (header if size == 0 else b"") + record
        if data and size + len(data) <= limit:
            stream.write(data)
        # Closing the handle releases the lock, including on an I/O error.
