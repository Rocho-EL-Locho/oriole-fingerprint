#!/usr/bin/python3 -I
"""storage.py - serve Trusty's secure storage (own replacement for Android's storageproxyd).

  storage.py rpmb                        read the RPMB write counter and size (changes nothing)
  storage.py rpmb-dump FILE              read the RPMB and save it to a file (changes nothing)
  storage.py service --data DIR [--real] answer requests from Trusty

Without --real the service is a dry run: RPMB write commands and setting the RPMB key are refused, and files are
only modified in memory. Trusty protects its files with a counter in the RPMB that can never be rolled back;
therefore never use --real with a copy of persist/ss.

Protocol: AOSP trusty/lib/interface/storage, system/core/trusty/storage/proxy.
"""
import argparse, ctypes, fcntl, os, struct, sys, time

BSG = "/dev/bsg/0:0:0:49476"            # W-LUN 0xc144 = RPMB (Android: /dev/sg1)
TIPC = "/dev/trusty-ipc-dev0"
PORT = b"com.android.trusty.storage.proxy"
TIPC_IOC_CONNECT = 0x40087280           # _IOW('r', 0x80, char *)
SG_IO = 0x2285
HEAD = struct.Struct("<IIIIiI")         # cmd, op_id, flags, size, result, reserved
DELETE, OPEN, CLOSE, READ, WRITE, GET_SIZE, SET_SIZE, RPMB, _, _, _, MAX_SIZE = (n << 1 for n in range(1, 13))
OK, GENERIC, NOT_VALID, UNIMPL, ACCESS, NOT_FOUND, EXIST = range(7)
NAMES = {DELETE: "delete", OPEN: "open", CLOSE: "close", READ: "read", WRITE: "write",
         GET_SIZE: "size", SET_SIZE: "set size", RPMB: "rpmb", MAX_SIZE: "max size"}
R_KEY, R_COUNTER, R_WRITE, R_READ, R_RESULT = range(1, 6)
R_READONLY = (R_COUNTER, R_READ, R_RESULT)      # only these requests leave the RPMB unchanged


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def notify_ready():
    """systemd (Type=notify)"""
    target = os.environ.get("NOTIFY_SOCKET")
    if target:
        import socket
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as k:
            k.sendto(b"READY=1", "\0" + target[1:] if target[0] == "@" else target)


def wakelock(file):
    try:
        with open("/sys/power/" + file, "w") as f:
            f.write("fp_rpmb")
    except OSError:
        pass


class SgIoV4(ctypes.Structure):
    _fields_ = [(n, ctypes.c_int32 if n == "guard" else ctypes.c_uint32) for n in ("guard", "protocol", "subprotocol", "request_len")] + [
        ("request", ctypes.c_uint64), ("request_tag", ctypes.c_uint64),
        ("request_attr", ctypes.c_uint32), ("request_priority", ctypes.c_uint32),
        ("request_extra", ctypes.c_uint32), ("max_response_len", ctypes.c_uint32),
        ("response", ctypes.c_uint64),
        ("dout_iovec_count", ctypes.c_uint32), ("dout_xfer_len", ctypes.c_uint32),
        ("din_iovec_count", ctypes.c_uint32), ("din_xfer_len", ctypes.c_uint32),
        ("dout_xferp", ctypes.c_uint64), ("din_xferp", ctypes.c_uint64),
        ("timeout", ctypes.c_uint32), ("flags", ctypes.c_uint32), ("usr_ptr", ctypes.c_uint64),
        ("spare_in", ctypes.c_uint32), ("driver_status", ctypes.c_uint32),
        ("transport_status", ctypes.c_uint32), ("device_status", ctypes.c_uint32),
        ("retry_delay", ctypes.c_uint32), ("info", ctypes.c_uint32), ("duration", ctypes.c_uint32),
        ("response_len", ctypes.c_uint32), ("din_resid", ctypes.c_int32), ("dout_resid", ctypes.c_int32),
        ("generated_tag", ctypes.c_uint64), ("spare_out", ctypes.c_uint32), ("padding", ctypes.c_uint32)]


assert ctypes.sizeof(SgIoV4) == 160


class Rpmb:
    def __init__(self):
        self.fd = os.open(BSG, os.O_RDWR)

    def _command(self, out=None, inp=0):
        n = len(out) if out else inp
        cdb = ctypes.create_string_buffer(struct.pack(">BBHHIBB", 0xB5 if out else 0xA2, 0xEC, 1, 0, n, 0, 0), 12)
        buf = ctypes.create_string_buffer(out, n) if out else ctypes.create_string_buffer(n)
        sense = ctypes.create_string_buffer(64)
        h = SgIoV4(guard=ord("Q"), request_len=12, request=ctypes.addressof(cdb), max_response_len=64,
                   response=ctypes.addressof(sense), timeout=20000)
        if out:
            h.dout_xfer_len, h.dout_xferp = n, ctypes.addressof(buf)
        else:
            h.din_xfer_len, h.din_xferp = n, ctypes.addressof(buf)
        fcntl.ioctl(self.fd, SG_IO, h)
        return h, buf.raw, sense.raw

    def send(self, secure, normal, read):
        """Like send_ufs_rpmb_req: secured write part, request, response. Returns the response frames or None."""
        for part, tries in ((secure, 2), (normal, 1 if secure else 4)):
            if not part:
                continue
            for _ in range(tries):
                h, _p, sense = self._command(out=part)
                if not (h.driver_status | h.transport_status | h.device_status):
                    break
                log(f"rpmb: command ended with {h.device_status:#x}/{h.transport_status:#x}/{h.driver_status:#x} {sense[:18].hex()}")
                if (sense[0] & 0x7f) >= 0x72:
                    s = sense[1] & 15, sense[2]
                else:
                    s = sense[2] & 15, sense[12]
                if s != (6, 0x29):      # retry only after "UNIT ATTENTION, reset"
                    return None
            else:
                return None
        if not read:
            return b""
        h, data, sense = self._command(inp=read)
        if h.driver_status | h.transport_status | h.device_status:
            log(f"rpmb: read ended with {h.device_status:#x} {sense[:18].hex()}")
            return None
        return data

    @staticmethod
    def frame(kind, address=0, count=0):
        return bytes(484) + os.urandom(16) + struct.pack(">IHHHH", 0, address, count, 0, kind)

    def counter(self):
        r = self.send(b"", self.frame(R_COUNTER), 512)
        z, _a, _n, res, kind = struct.unpack(">IHHHH", r[500:512])
        return z, res, kind

    def read(self, address, count=1):
        r = self.send(b"", self.frame(R_READ, address, count), 512 * count)
        if r is None:
            return None, None
        res = [struct.unpack(">H", r[i * 512 + 508:i * 512 + 510])[0] for i in range(count)]
        return b"".join(r[i * 512 + 228:i * 512 + 484] for i in range(count)), res[0]


def rpmb_size(r):
    low, high = 0, 65536
    while low < high:
        m = (low + high) // 2
        _d, res = r.read(m)
        if res == 0:
            low = m + 1
        else:
            high = m
    return low


class File:
    """File whose changes only live in memory in the dry run."""

    def __init__(self, path, real, create):
        self.path, self.real, self.new = path, real, {}
        self.fd = None
        if real:
            fresh = create and not os.path.exists(path)
            self.fd = os.open(path, os.O_RDWR | (os.O_CREAT if create else 0), 0o600)
            if fresh:
                v = os.open(os.path.dirname(path), os.O_RDONLY)
                os.fsync(v)
                os.close(v)
        elif os.path.exists(path):
            self.fd = os.open(path, os.O_RDONLY)
        elif not create:
            raise FileNotFoundError(2, "missing", path)
        self.length = os.fstat(self.fd).st_size if self.fd is not None else 0
        self.buf = None if real else bytearray(os.pread(self.fd, self.length, 0) if self.fd is not None else b"")

    def read(self, pos, n):
        if not self.real:
            return bytes(self.buf[pos:pos + n])
        return os.pread(self.fd, n, pos)

    def write(self, pos, data):
        if not self.real:
            if len(self.buf) < pos + len(data):
                self.buf.extend(bytes(pos + len(data) - len(self.buf)))
            self.buf[pos:pos + len(data)] = data
            return
        while data:
            n = os.pwrite(self.fd, data, pos)
            pos, data = pos + n, data[n:]

    def size(self, n=None):
        if n is None:
            return len(self.buf) if not self.real else os.fstat(self.fd).st_size
        if self.real:
            os.ftruncate(self.fd, n)
        elif n <= len(self.buf):
            del self.buf[n:]
        else:
            self.buf.extend(bytes(n - len(self.buf)))

    def sync(self):
        if self.real:
            os.fsync(self.fd)


class Service:
    def __init__(self, data, real, rpmb=None):
        self.data, self.real, self.files, self.next_handle, self.open_files = data, real, {}, 1, {}
        self.rpmb = rpmb or Rpmb()
        self.totals, self.read_lines = {}, bool(os.environ.get("LOG_READS"))

    def count(self, what):
        self.totals[what] = self.totals.get(what, 0) + 1
        return self.totals[what]

    def clean_name(self, raw):
        n = raw.rstrip(b"\0").decode("ascii")
        if n.startswith("/") or ".." in n.split("/") or not n:
            raise PermissionError(13, "invalid name", n)
        return n

    def handle(self, cmd, flags, p):
        if cmd == 0x1E:         # Google extension: Trusty is ready; storageproxyd answers "ok" without content
            notify_ready()
            return OK, b""
        if cmd not in NAMES:    # also 0x1a (checkpointing_get_state), which storageproxyd without vold rejects as well
            log(f"unknown command {cmd:#x}, flags {flags:#x}, {p[:32].hex()}")
            return UNIMPL, b""
        if flags & 2:           # PRE_COMMIT: everything so far must be on disk, in particular before the RPMB
            for d in self.files.values():
                d.sync()
        if cmd == RPMB:
            return self.rpmb_request(p)
        if cmd == OPEN:
            kind, n = struct.unpack("<I", p[:4])[0], self.clean_name(p[4:])
            path = os.path.join(self.data, n)
            if kind & 2 and os.path.exists(path):
                raise FileExistsError(17, "exists already", n)
            d = self.files.get(n)
            if d is None:
                d = self.files[n] = File(path, self.real, kind & 1)
            if kind & 4:
                d.size(0)
            h = self.next_handle
            self.next_handle += 1
            self.open_files[h] = d
            log(f"open {n!r} kind {kind} -> {h}, {d.size()} bytes")
            return OK, struct.pack("<I", h)
        if cmd == DELETE:
            n = self.clean_name(p[4:])
            log(f"delete {n!r}" + ("" if self.real else " (only noted)"))
            self.files.pop(n, None)
            if self.real:
                os.unlink(os.path.join(self.data, n))
            return OK, b""
        if cmd == READ:
            h, n, pos = struct.unpack("<IIQ", p)
            if n > 4096:
                return NOT_VALID, b""
            self.count(f"read {self.open_files[h].path}")
            if self.read_lines:
                log(f"read {self.open_files[h].path} from {pos}, {n} bytes")
            return OK, self.open_files[h].read(pos, n)
        if cmd == WRITE:
            pos, h, _r = struct.unpack("<QII", p[:16])
            d = self.open_files[h]
            if self.count(f"write {d.path}") <= 5 or not self.real:
                log(f"write {d.path} from {pos}, {len(p) - 16} bytes" + ("" if self.real else " (memory only)"))
            d.write(pos, p[16:])
            if flags & 4:
                for x in self.files.values():
                    x.sync()
            return OK, b""
        h = struct.unpack("<I", p[8:12] if cmd == SET_SIZE else p[:4])[0]
        d = self.open_files[h]
        if cmd == CLOSE:
            d.sync()
            del self.open_files[h]
            return OK, b""
        if cmd == GET_SIZE:
            return OK, struct.pack("<Q", d.size())
        if cmd == SET_SIZE:
            d.size(struct.unpack("<Q", p[:8])[0])
            return OK, b""
        if cmd == MAX_SIZE:             # default of storageproxyd without -m
            return OK, struct.pack("<Q", 0x10000000000)
        return UNIMPL, b""

    def rpmb_request(self, p):
        secure, normal, read, _r = struct.unpack("<IIII", p[:16])
        p = p[16:]
        if len(p) != secure + normal or (secure | normal | read) % 512 or read > 4096:
            return NOT_VALID, b""
        kinds = [struct.unpack(">HH", p[i + 504:i + 506] + p[i + 510:i + 512]) for i in range(0, len(p), 512)]
        writing = secure or any(a not in R_READONLY for _adr, a in kinds)
        if writing:
            what = "SET KEY" if any(a == R_KEY for _x, a in kinds) else "write"
            log(f"rpmb {what}: block {kinds[0][0]}, {secure // 512} frames" + ("" if self.real else " -> refused"))
            if not self.real or what != "write":        # this service never sets the key
                return GENERIC, b""
        elif self.count("rpmb read") <= 40:
            log("rpmb read:", kinds)
        # like Android, do not suspend between command and response
        wakelock("wake_lock")
        try:
            r = self.rpmb.send(p[:secure], p[secure:], read)
        finally:
            wakelock("wake_unlock")
        return (GENERIC, b"") if r is None else (OK, r)

    def run(self):
        fd = os.open(TIPC, os.O_RDWR)
        name = ctypes.create_string_buffer(PORT)
        # the pointer is needed as the argument, not a buffer
        libc = ctypes.CDLL(None, use_errno=True)
        if libc.ioctl(fd, ctypes.c_ulong(TIPC_IOC_CONNECT), name) < 0:
            e = ctypes.get_errno()
            raise OSError(e, os.strerror(e))
        log("connected to", PORT.decode(), "REAL" if self.real else "dry run")
        while True:
            m = os.read(fd, 8192)
            if len(m) < HEAD.size:
                log("connection closed")
                return
            cmd, op, flags, size, _e, _r = HEAD.unpack(m[:HEAD.size])
            if size != len(m):
                log(f"length mismatch: {size} instead of {len(m)}")
                return
            try:
                res, answer = self.handle(cmd, flags, m[HEAD.size:])
            except FileNotFoundError:
                res, answer = NOT_FOUND, b""
            except FileExistsError:
                res, answer = EXIST, b""
            except PermissionError as e:
                res, answer = ACCESS, b""
                log(f"{NAMES.get(cmd, cmd)}: {e}")
            except (OSError, KeyError, struct.error, UnicodeDecodeError) as e:
                res, answer = GENERIC, b""
                log(f"{NAMES.get(cmd, cmd)}: {e!r}")
            if res:
                log(f"{NAMES.get(cmd, hex(cmd))} -> error {res}")
            os.write(fd, HEAD.pack(cmd | 1, op, flags, HEAD.size + len(answer), res, 0) + answer)


def main():
    a = argparse.ArgumentParser()
    s = a.add_subparsers(dest="what", required=True)
    s.add_parser("rpmb")
    s.add_parser("rpmb-dump").add_argument("file")
    d = s.add_parser("service")
    d.add_argument("--data", required=True)
    d.add_argument("--real", action="store_true")
    o = a.parse_args()
    if o.what == "rpmb":
        r = Rpmb()
        z, res, kind = r.counter()
        print(f"counter {z}, result {res:#x}, response {kind:#x}, {rpmb_size(r)} blocks of 256 bytes")
    elif o.what == "rpmb-dump":
        r = Rpmb()
        n, z = rpmb_size(r), r.counter()[0]
        with open(os.open(o.file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
            for i in range(0, n, 8):
                k = min(8, n - i)
                data, res = r.read(i, k)
                if res != 0:
                    sys.exit(f"block {i}: result {res}")
                f.write(data)
        print(f"{n} blocks, counter {z}")
    else:
        x = Service(o.data, o.real)
        try:
            x.run()
        finally:
            log("totals:", x.totals)


if __name__ == "__main__":
    main()
