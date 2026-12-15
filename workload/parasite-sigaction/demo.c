#include <inttypes.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/wait.h>
#include <unistd.h>

#include "mini_compel.h"
#include "parasite.h"

extern const unsigned char parasite_blob[];
extern const unsigned char parasite_blob_end[];

int main(void)
{
	int ready[2], status;
	uintptr_t expected;
	struct mc_result result;

	if (pipe(ready) < 0)
		return 1;
	pid_t child = fork();
	if (child < 0)
		return 1;
	if (child == 0) {
		close(ready[0]);
		if (dup2(ready[1], STDOUT_FILENO) < 0)
			_exit(1);
		close(ready[1]);
		execl(".build/target", "target", (char *)NULL);
		_exit(1);
	}
	close(ready[1]);
	FILE *input = fdopen(ready[0], "r");
	if (!input || fscanf(input, "%" SCNxPTR, &expected) != 1) {
		kill(child, SIGKILL);
		waitpid(child, NULL, 0);
		return 1;
	}
	fclose(input);
	printf("target:   pid=%d handler=%#" PRIxPTR "\n", child, expected);

	int state = mc_stop_task(child);
	if (state < 0) {
		fputs("FAIL: mc_stop_task\n", stderr);
		goto fail;
	}
	struct mc_ctl *ctl = mc_prepare(child);
	if (!ctl) {
		fputs("FAIL: mc_prepare\n", stderr);
		goto fail;
	}
	if (mc_infect(ctl, parasite_blob, parasite_blob_end - parasite_blob, sizeof(struct mc_result))) {
		fputs("FAIL: mc_infect\n", stderr);
		goto fail;
	}
	if (mc_call(ctl)) {
		fputs("FAIL: mc_call\n", stderr);
		goto fail;
	}
	mc_read_args(ctl, &result, sizeof(result));

	printf("parasite: pid=%d handler=%#" PRIxPTR "\n", result.pid, result.handler);
	int ok = (result.pid == child && result.handler == expected);
	if (mc_cure(ctl, state)) {
		fputs("FAIL: mc_cure\n", stderr);
		goto fail;
	}
	if (!ok)
		return 1;
	if (kill(child, SIGUSR1) < 0)
		return 1;
	if (waitpid(child, &status, 0) != child || !WIFEXITED(status) || WEXITSTATUS(status) != 0)
		return 1;
	puts("PASS: original handler ran after resume");
	return 0;
fail:
	fputs("FAIL: setup, query or verification failed\n", stderr);
	kill(child, SIGKILL);
	waitpid(child, NULL, 0);
	return 1;
}
