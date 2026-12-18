"""Short-lived NTFS read/handle oplocks for restricted SC2Graph rechecks."""
import atexit
import ctypes as ct
import threading
from time import monotonic


_LIMIT = 6144
_IDLE = 10
_PENDING = 0x103
# REQUEST_OPLOCK_INPUT_BUFFER is input-only: version 1, size 12,
# READ | HANDLE, REQUEST. The output and OVERLAPPED stay private per file.
_REQUEST = (ct.c_uint32 * 3)(0x000c0001, 3, 1)


class _Lease(ct.Structure):
    # OVERLAPPED must start at offset zero: the completion port gives back
    # its address. Keep the 24-byte output immediately after it, so a single
    # allocation owns both buffers until the completion packet is drained.
    _fields_ = [('status', ct.c_size_t), ('count', ct.c_size_t),
                ('offset', ct.c_uint64), ('event', ct.c_void_p),
                ('response', ct.c_uint32 * 6)]
    __slots__ = ('key', 'handle', 'used')

    def __init__(self, key, handle):
        self.key = key
        self.handle = handle
        self.used = monotonic()


class _Pool:
    def __init__(self, api):
        import _overlapped as win
        self.win = win
        self.api = api
        self.lock = threading.Lock()
        self.live = {}
        self.pending = {}
        self.stopping = False
        self.port = win.CreateIoCompletionPort(win.INVALID_HANDLE_VALUE, 0, 0, 1)
        self.worker = threading.Thread(target=self._drain, name='SC2Graph oplocks', daemon=True)
        try:
            self.worker.start()
        except RuntimeError as exc:
            api.CloseHandle(ct.c_void_p(self.port))
            raise OSError('Cannot start oplock completion thread') from exc
        atexit.register(self.stop)

    def _close(self, lease):
        if lease.handle is not None:
            self.live.pop(lease.key, None)
            self.api.CloseHandle(lease.handle)
            lease.handle = None

    def _drain(self):
        # Acknowledge a break by closing the handle. Never wait for another
        # scan to do this: rename/delete may be waiting for the acknowledgement.
        sweep = monotonic() + 1
        while True:
            packet = self.win.GetQueuedCompletionStatus(self.port, 1000)
            with self.lock:
                if packet:
                    lease = self.pending.pop(packet[3], None)
                    if lease is not None:
                        self._close(lease)
                now = monotonic()
                if now >= sweep:
                    sweep = now + 1
                    cutoff = now - _IDLE
                    for lease in list(self.live.values()):
                        if lease.used < cutoff:
                            self._close(lease)
                if self.stopping and not self.pending:
                    break
        self.api.CloseHandle(ct.c_void_p(self.port))

    def stop(self):
        atexit.unregister(self.stop)
        with self.lock:
            if self.stopping:
                return
            self.stopping = True
            for lease in list(self.live.values()):
                self._close(lease)
            self.win.PostQueuedCompletionStatus(self.port, 1, 1, 1)
        self.worker.join()

    def reuse(self, key, previous, stamp):
        # A speculative miss only costs another guarded open. Hits must be
        # looked up again under the lock before touching the handle.
        if key not in self.live:
            return False
        with self.lock:
            lease = self.live.get(key)
            if lease is None:
                return False
            try:
                # A notification can be queued before the worker acquires the
                # lock. Check the kernel's completion status on both sides.
                if (lease.status == _PENDING and stamp(self.api, lease.handle) == previous
                        and lease.status == _PENDING):
                    lease.used = monotonic()
                    return True
            except OSError:
                pass
            self._close(lease)
            return False

    def retain(self, key, handle):
        with self.lock:
            if self.stopping or not self.worker.is_alive() or key in self.live or len(self.pending) >= _LIMIT:
                return False
            lease = _Lease(key, handle)
            self.win.CreateIoCompletionPort(handle.value, self.port, 0, 0)
            # FSCTL_REQUEST_OPLOCK. Only ERROR_IO_PENDING means granted.
            if self.api.DeviceIoControl(handle, 0x90240, _REQUEST, 12,
                                        ct.byref(lease, _Lease.response.offset), 24,
                                        None, ct.byref(lease)) or ct.get_last_error() != 997:
                return False
            self.pending[ct.addressof(lease)] = lease
            self.live[key] = lease
            return True


_instance = None
_init = threading.Lock()


def pool(api):
    global _instance
    with _init:
        if _instance is None:
            try:
                _instance = _Pool(api)
            except ImportError as exc:
                raise OSError('Windows completion ports unavailable') from exc
        return _instance
