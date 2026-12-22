# Redirect a restored writer to a new file

Run from `workload/inherit-fd/` in a disposable Linux VM with Bash, `sudo`, `setsid`, `pgrep`, and CRIU. The script uses the system CRIU by default. To select a built checkout:

```sh
CRIU="$(realpath ../../criu/criu/criu)" bash run.sh
```

[run.sh](run.sh) starts a detached shell that writes a numbered line every second. A normal dump removes the writer. The script samples the old log twice to show that it has stopped growing, then restores with `--inherit-fd 'fd[7]:tmp/inherit-old'`.

The two parts of that option refer to different things:

- `tmp/inherit-old` identifies the original file relative to the process root. Keep the default `OLD` value: the key in the script is fixed.
- `7` is open in the **restoring CRIU process**. The elevated shell opens it on the new log after `sudo` has closed extra descriptors. The application still writes to stdout.

Look for `PASS` and compare the last old line with the first new line. The script tests file growth, not sequence continuity. For an exact sequence check, use [pipe-inherit](../pipe-inherit/).

The script resets `/var/tmp/inherit-demo`, replaces `/tmp/inherit-old` and `/tmp/inherit-new`, and removes the two logs after displaying them. Use the defaults in an isolated VM, not a shared host. Do not run concurrent copies.
