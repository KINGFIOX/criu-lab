# Inspect a signal handler in a controlled child process

This self-contained x86-64 Linux example asks a child process to report its PID and `SIGUSR1` handler. It does not link against CRIU or libcompel. Run from `workload/parasite-sigaction/` with GNU Make, a C compiler, and GNU binutils in a test environment that permits tracing a child process.

```sh
make run
```

If the test VM requires elevated tracing permissions, review the code first and use `make run RUNNER=sudo`. The demo starts its own target. It takes no external PID.

## What the comparison establishes

1. [target.c](target.c) registers a handler, prints its address, and waits.
2. [demo.c](demo.c) records that address independently. [mini_compel.c](mini_compel.c) coordinates the temporary inspection and restores the child's execution state.
3. [parasite.c](parasite.c) queries the disposition from inside the child. The controller compares both the PID and the reported address against the original values.
4. The controller sends a real `SIGUSR1` after inspection. The original handler must still run. Matching addresses alone would not establish that the child can resume.

The [Makefile](Makefile) and [linker script](parasite.lds) produce a freestanding binary and embed it in the demo executable. This example covers one query, not a general checkpoint or an implementation of the full CRIU protocol. Run `make clean` to remove `.build/`.
