"""Hands the Apple password from the service that ends to the one that starts, when the plugin is updated, restarted or stopped for a moment. Only through memory.

A small process of its own holds one page of a file in /dev/shm and locks it, so that it never gets into the swap file on the disk.
The new service reads it once and wipes it. If nobody comes, it is wiped after 15 minutes. Whatever does not work out ends without a
handover: then the user has to sign in again. No other module of the plugin is needed here, during an update they are gone.
"""
import json
import mmap
import os
import stat
import subprocess
import sys
import time

SIZE, MOST_S = 4096, 900


def in_memory(path, mounts="/proc/mounts"):
    try:
        with open(mounts, encoding="utf-8") as f:
            return path.startswith("/dev/shm/") and any(x.split()[1:3] == ["/dev/shm", "tmpfs"] for x in f)
    except (OSError, IndexError):
        return False


def give(path, user, password):
    """-> True when the other process holds it"""
    data = json.dumps({"user": user, "password": password}).encode()
    if not in_memory(path) or len(data) >= SIZE:
        return False
    try:
        p = subprocess.Popen([sys.executable, os.path.abspath(__file__), path], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True, cwd="/")
        p.stdin.write(data)
        p.stdin.close()
        return p.stdout.readline() == b"ok\n"
    except OSError:
        return False


def take(path, user):
    """-> password or None. Afterwards it is gone in any case"""
    try:
        fd = os.open(path, os.O_RDWR | getattr(os, "O_NOFOLLOW", 0))
    except OSError:
        return None
    try:
        s = os.fstat(fd)
        mine = stat.S_ISREG(s.st_mode) and not s.st_mode & 0o077 and s.st_uid == os.getuid()
        raw = os.read(fd, SIZE) if mine else b""
        os.lseek(fd, 0, os.SEEK_SET)
        os.write(fd, bytes(SIZE))
    except OSError:
        return None
    finally:
        os.close(fd)
        try:
            os.remove(path)
        except OSError:
            pass
    try:
        d = json.loads(raw.rstrip(b"\0"))
        return d["password"] if d["user"] == user and isinstance(d["password"], str) and 0 <= time.time() - s.st_mtime <= MOST_S else None
    except (ValueError, KeyError, TypeError):
        return None


def hold(path):
    import ctypes
    libc = ctypes.CDLL(None, use_errno=True)
    libc.mlock.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
    try:
        os.remove(path)
    except OSError:
        pass
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    me = os.fstat(fd).st_ino
    try:
        os.ftruncate(fd, SIZE)
        page = mmap.mmap(fd, SIZE)
        if libc.mlock(ctypes.addressof(ctypes.c_char.from_buffer(page)), SIZE):      # first lock, then write
            return 1
        view, n = memoryview(page), 0
        while n < SIZE:                                        # from the pipe straight into the locked page, without a copy
            k = os.readv(0, [view[n:]])
            if not k:
                break
            n += k
        os.utime(fd)
        os.write(1, b"ok\n")
        os.close(1)
        end = time.monotonic() + MOST_S
        while time.monotonic() < end:
            time.sleep(1)
            try:
                if os.stat(path).st_ino != me:
                    break
            except OSError:
                break
        view[:] = bytes(SIZE)
        return 0
    finally:
        try:
            if os.stat(path).st_ino == me:
                os.remove(path)
        except OSError:
            pass


if __name__ == "__main__":
    sys.exit(hold(sys.argv[1]))
