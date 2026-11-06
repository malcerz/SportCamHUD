"""Export-local Esri broker: only demanded grids, in-memory, one request batch.

Network runs on a daemon service thread, never in the native encoder callback.
HUD jobs wait for missing imagery; failures abort rather than publish grey maps.
"""
import os
import threading
from multiprocessing.connection import Listener, Client


class ExportMapBroker:
    def __init__(self, client):
        self.client = client
        self.authkey = os.urandom(32)
        self.listener = Listener(family="AF_PIPE" if os.name == "nt" else "AF_UNIX", authkey=self.authkey)
        self.address = self.listener.address
        self.lock = threading.Lock()
        self.closed = False
        self.pending = set()
        self.known = set()
        self.pending_lock = threading.Lock()
        threading.Thread(target=self._accept, daemon=True, name="IntelMapBroker").start()

    def _accept(self):
        while not self.closed:
            try:
                connection = self.listener.accept()
            except (OSError, EOFError):
                return
            threading.Thread(target=self._serve, args=(connection,), daemon=True).start()

    def _serve(self, connection):
        with connection:
            try:
                keys = connection.recv()
                # Serialise batches across HUD workers. fetch_tiles overlaps HTTP
                # within the batch; later workers reuse the completed session tiles.
                with self.lock:
                    self.client.fetch_tiles(keys)
                    seed = self.client.session_seed(keys)
                connection.send(seed)
            except (OSError, EOFError):
                return

    def warm(self, keys):
        """Queue only grids demanded by already-submitted HUD frame jobs."""
        with self.pending_lock:
            missing = [k for k in keys if k not in self.known and k not in self.pending]
            self.pending.update(missing)
        if not missing:
            return
        def fetch():
            try:
                with self.lock:
                    self.client.fetch_tiles(missing)
                    seed = self.client.session_seed(missing) or {}
                with self.pending_lock:
                    self.known.update(seed.get("tiles", {}))
            finally:
                with self.pending_lock:
                    self.pending.difference_update(missing)
        threading.Thread(target=fetch, daemon=True, name="IntelMapDemand").start()

    def close(self):
        self.closed = True
        self.listener.close()


def request_tiles(endpoint, keys):
    address, authkey = endpoint
    with Client(address, authkey=authkey) as connection:
        connection.send(keys)
        if not connection.poll(30):
            raise RuntimeError("Intel map: timed out waiting for required Esri tiles")
        seed = connection.recv()
    if not seed or any(tuple(key) not in seed.get("tiles", {}) for key in keys):
        raise RuntimeError("Intel map: required Esri imagery unavailable; export stopped")
    return seed
