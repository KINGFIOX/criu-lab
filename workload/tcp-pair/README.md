# Restore an established TCP connection

Run from `workload/tcp-pair/` in a disposable Linux VM with GCC, Bash, `sudo`, `setsid`, procps, `ss` or `netstat`, and CRIU with TCP repair support.

**Use an isolated network.** The client connects over loopback, but the server binds all IPv4 interfaces. The script clears its log directory and stops processes matching `tcp-howto` at exit. Do not run it alongside other instances.

```sh
bash run.sh
```

To use the repository build and a different port instead:

```sh
PORT=5556 CRIU="$(realpath ../../criu/criu/criu)" bash run.sh
```

[run.sh](run.sh) starts an echo server and client, then checkpoints only the client. Both dump and restore specify `--tcp-established`. The server remains alive throughout the pause.

## Distinguish recovery from reconnection

1. Confirm that the client log stops growing while the client is absent.
2. After restore, check that the client exchanges more data and the sequence continues.
3. Check `srv.log` for **exactly one** `New connection`. A second accept means a new connection. One accept without resumed traffic is not enough.

The script reports observations rather than asserting all three conditions. Inspect `cli.log`, `srv.log`, `dump.log`, and `restore.log` under `/var/tmp/tcp-pair` unless `LOG` was overridden. Choose a dedicated directory: the script deletes it on startup.
