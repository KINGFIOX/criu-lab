# Pass a pipe descriptor over a UNIX socket

Run from `workload/fd-passing/` on Linux. No CRIU installation or special privileges are required.

```sh
cc -O2 -Wall -Wextra fdpass.c -o fdpass
./fdpass
```

[fdpass.c](fdpass.c) creates a pipe and a UNIX `SOCK_SEQPACKET` socket pair before `fork()`. The parent sends the pipe's write end as `SCM_RIGHTS` ancillary data. The child writes through the **received** descriptor, not the one it already inherited from `fork()`.

One run produced these lines (order and numbers can vary):

```text
[parent] sending fd=4 over the socket
[child] received fd=7, writing "hello"
[parent] read from fd=3: "hello"
```

The message proves that the received descriptor reaches the original pipe. It does not mean that descriptor 7 has any particular meaning in the parent. Compare this with [replacing a pipe during restore](../pipe-inherit/), where the service worker inherits an open descriptor across `exec`.
