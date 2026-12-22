# Restore a writer with a new pipe

Run from `workload/pipe-inherit/` in a disposable Linux VM. Build the [pinned tree](../../README.md#build-and-test) for its Python bindings. The script imports `pycriu` from that checkout and explicitly starts `/usr/sbin/criu`; install a compatible binary there and make sure Python can import protobuf.

```sh
make
sudo python3 run_pycriu.py
```

[writer.c](writer.c) sends consecutive 64-bit integers on stdout. The controller stays outside the checkpoint. It reads 0 through 4, dumps the writer, and obtains the original pipe inode from the still-open read end. It then creates a replacement pipe and requests a restore.

```python
os.dup2(new_write, 3)
r.opts.inherit_fd.add(key=f"pipe:[{old_inode}]", fd=3)
```

The first line makes an open write end available to `criu swrk` across `exec`. The second tells CRIU which recorded resource it replaces. The number in the RPC is not a transfer of the descriptor itself.

Success requires both `PASS initial flow (pre-dump)` and `PASS inherited flow (post-restore)`. The second check reads 5 through 9 from the new pipe. In this output, “pre-dump” means *before the dump*; the script calls `dump()`, not iterative `pre_dump()`.

The controller passes an open image-directory descriptor and uses bare log filenames. Inspect `dump.log` and `restore.log` in `/var/tmp/pipe-inherit-pycriu-img`. Do not share that directory between concurrent runs.
