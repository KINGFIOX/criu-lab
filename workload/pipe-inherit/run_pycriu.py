#!/usr/bin/env python3
"""pipe-inherit: pycriu (RPC) 版 —— 用 CRIU Python 绑定替代 CLI 子进程。

与 run.py 的唯一区别：dump/restore 不再 subprocess 调 criu 二进制，
而是 import pycriu，走 swrk RPC。inherit fd 通过 opts.inherit_fd 指定，
fd 本体由 fork+exec 时继承（非 cloexec）传给 criu swrk 进程。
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

    # dump 侧：swrk 模式，pid 指向 writer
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
    # swrk 模式下 images 目录必须用 images_dir_fd（真实 fd），不能用字符串路径
    # —— 字符串路径会被 swrk 子进程按自己的 cwd 解析，且 resolve_images_dir_path
    # 优先走 images_dir_fd 分支。构造函数已给 images_dir_fd=-1（required 默认），
    # 这里覆盖成真实的目录 fd。
    images_dir_fd = os.open(IMG, os.O_RDONLY | os.O_DIRECTORY)
    c.opts.images_dir_fd = images_dir_fd
    c.opts.log_file = "dump.log"   # RPC 模式 log_file 只能是纯文件名，不许带路径
    c.opts.log_level = 4
    c.dump()
    writer.wait()
    os.close(images_dir_fd)

    old_inode = os.fstat(read_end).st_ino
    print(f"old pipe inode = {old_inode}", flush=True)

    # restore 侧：swrk 模式，inherit_fd 指定 fd 3
    new_read, new_write = os.pipe()
    os.dup2(new_write, 3)  # 固定 fd 3，非 cloexec，exec 时传给 criu swrk
    if new_write != 3:
        os.close(new_write)

    r = pycriu.criu()
    r.use_binary("/usr/sbin/criu")
    images_dir_fd = os.open(IMG, os.O_RDONLY | os.O_DIRECTORY)
    r.opts.images_dir_fd = images_dir_fd
    r.opts.log_file = "restore.log"  # 纯文件名，不带路径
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
