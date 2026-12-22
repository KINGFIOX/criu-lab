#!/usr/bin/env python3
"""Use pycriu RPC to reconnect a restored writer to a new pipe.

The RPC names the old pipe and the replacement descriptor. The service
worker inherits the descriptor across exec, not through the RPC message.
"""
import os
import struct
import subprocess
import sys

CRIU_ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                         "..", "..", "criu", "lib")
sys.path.insert(0, CRIU_ROOT)

import pycriu

IMG = "/var/tmp/pipe-inherit-pycriu-img"
FLOW = 5


def read_seq(fd, expect):
    value = struct.unpack("Q", os.read(fd, 8))[0]
    if value != expect:
        print(f"sequence mismatch: got {value} want {expect}", file=sys.stderr)
        sys.exit(1)


def main():
    os.makedirs(IMG, exist_ok=True)

    read_end, write_end = os.pipe()
    writer = subprocess.Popen(
        ["./writer"],
        stdout=write_end,
        stdin=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        cwd=os.path.dirname(os.path.abspath(__file__)),
    )
    os.close(write_end)

    for i in range(FLOW):
        read_seq(read_end, i)
    print("PASS initial flow (pre-dump)", flush=True)

    c = pycriu.criu()
    c.use_binary("/usr/sbin/criu")
    c.opts.pid = writer.pid
    images_dir_fd = os.open(IMG, os.O_RDONLY | os.O_DIRECTORY)
    c.opts.images_dir_fd = images_dir_fd
    c.opts.log_file = "dump.log"
    c.opts.log_level = 4
    c.dump()
    writer.wait()
    os.close(images_dir_fd)

    old_inode = os.fstat(read_end).st_ino
    print(f"old pipe inode = {old_inode}", flush=True)

    new_read, new_write = os.pipe()
    os.dup2(new_write, 3)
    if new_write != 3:
        os.close(new_write)

    r = pycriu.criu()
    r.use_binary("/usr/sbin/criu")
    images_dir_fd = os.open(IMG, os.O_RDONLY | os.O_DIRECTORY)
    r.opts.images_dir_fd = images_dir_fd
    r.opts.log_file = "restore.log"
    r.opts.log_level = 4
    r.opts.inherit_fd.add(key=f"pipe:[{old_inode}]", fd=3)
    r.restore()
    os.close(images_dir_fd)
    os.close(3)

    for i in range(FLOW, FLOW * 2):
        read_seq(new_read, i)
    print("PASS inherited flow (post-restore)", flush=True)
    os.close(new_read)
    return 0


if __name__ == "__main__":
    sys.exit(main())
