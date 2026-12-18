#!/usr/bin/python3 -I
"""unlock.py - Trusty's gatekeeper: confirms a secret and issues an authorization token for it.

The fingerprint service only enrolls fingers with such a token (hw_auth_token_t, signed by Trusty). On Android the
secret is the user's PIN. Here it is a random value that only root owns: who may enroll fingers is decided by
Linux (polkit/fprintd), not by the gatekeeper.

  unlock.py start                       negotiate the shared key (once per boot, on Android keystore2 does this)
  unlock.py setup FILE                  create a new secret and register it with the gatekeeper
  unlock.py token FILE CHALLENGE        token for the value from generateChallenge (printed as hex)

Protocol: AOSP system/core/trusty/{gatekeeper,keymaster}, system/gatekeeper, system/keymaster.
"""
import ctypes, json, os, struct, sys

TIPC = "/dev/trusty-ipc-dev0"
GATEKEEPER, KEYMASTER = b"com.android.trusty.gatekeeper", b"com.android.trusty.keymaster"
TIPC_IOC_CONNECT = 0x40087280
ENROLL, VERIFY = 0, 1
ERRORS = {1: "invalid", 2: "retry later", 3: "unknown", 4: "storage", 5: "not implemented"}


class Error(Exception):
    pass


class Unknown(Error):
    """the gatekeeper does not know the user (any more), its record in the RPMB is missing"""


def buffer(b):
    return struct.pack("<I", len(b)) + b


def send(port, message):
    fd = os.open(TIPC, os.O_RDWR)
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        if libc.ioctl(fd, ctypes.c_ulong(TIPC_IOC_CONNECT), ctypes.create_string_buffer(port)) < 0:
            raise Error(f"{port.decode()} not reachable: {os.strerror(ctypes.get_errno())}")
        os.write(fd, message)
        return os.read(fd, 8192)
    finally:
        os.close(fd)


def request(command, user, content):
    a = send(GATEKEEPER, struct.pack("<III", command << 1, 0, user) + content)
    cmd, error, _n = struct.unpack("<III", a[:12])
    if cmd != command << 1 | 1:
        raise Error(f"unexpected response {cmd:#x}")
    if error:
        wait = struct.unpack("<I", a[12:16])[0] if error == 2 and len(a) >= 16 else 0
        raise (Unknown if error == 3 else Error)(f"Gatekeeper: {ERRORS.get(error, error)}" + (f", {wait} ms" if wait else ""))
    n = struct.unpack("<I", a[12:16])[0]
    return a[16:16 + n]


def keymaster(command, content=b""):
    a = send(KEYMASTER, struct.pack("<I", command << 2) + content)
    cmd, error = struct.unpack("<Ii", a[:8])
    if cmd != command << 2 | 3:             # response, last part
        raise Error(f"Keymaster: unexpected response {cmd:#x}")
    if error:
        raise Error(f"Keymaster: command {command} reports {error}")
    return a[8:]


def start():
    """ISharedSecret like keystore2, with Trusty as the only participant (without Titan M2)"""
    keymaster(18, struct.pack("<II", 170000, 202610))       # CONFIGURE: state of the stock firmware, valid until reboot
    part = keymaster(19)                    # GET_HMAC_SHARING_PARAMETERS: seed, random number
    return keymaster(20, struct.pack("<I", 1) + part)       # COMPUTE_SHARED_HMAC


# own user number: Android uses 0
def setup(file, user=20306):
    secret = os.urandom(32)
    handle = request(ENROLL, user, buffer(secret) + buffer(b"") + buffer(b""))
    if not handle:
        raise Error("no handle received")
    new = file + ".new"
    with open(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        json.dump({"nutzer": user, "geheim": secret.hex(), "griff": handle.hex()}, f)
        f.flush()
        os.fsync(f.fileno())
    os.rename(new, file)
    return handle


def token(file, challenge):
    with open(file) as f:
        d = json.load(f)
    t = request(VERIFY, d["nutzer"], struct.pack("<Q", challenge & (1 << 64) - 1) +
                buffer(bytes.fromhex(d["griff"])) + buffer(bytes.fromhex(d["geheim"])))
    if len(t) != 69:
        raise Error(f"token has {len(t)} instead of 69 bytes")
    if not any(t[37:]):
        raise Error("token is not signed (Keymaster does not answer)")
    return t.hex()


if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["start"]:
            start()
            print("shared key established")
        elif sys.argv[1:2] == ["setup"] and len(sys.argv) == 3:
            g = setup(sys.argv[2])
            print(f"registered, handle {len(g)} bytes, flags {struct.unpack('<Q', g[9:17])[0]}")
        elif sys.argv[1:2] == ["token"] and len(sys.argv) == 4:
            print(token(sys.argv[2], int(sys.argv[3], 0)))
        else:
            sys.exit(__doc__)
    except Error as e:
        sys.exit(str(e))
