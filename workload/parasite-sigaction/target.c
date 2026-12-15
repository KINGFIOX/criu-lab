#include <signal.h>
#include <stdio.h>
#include <unistd.h>

static void on_usr1(int sig)
{
	_exit(sig == SIGUSR1 ? 0 : 1);
}

int main(void)
{
	struct sigaction sa = { .sa_handler = on_usr1 };
	sigemptyset(&sa.sa_mask);
	if (sigaction(SIGUSR1, &sa, NULL) < 0)
		return 1;
	printf("%p\n", (void *)on_usr1);
	fflush(stdout);
	for (;;)
		pause();
}
