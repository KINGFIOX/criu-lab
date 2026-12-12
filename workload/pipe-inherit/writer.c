#define _GNU_SOURCE
#include <stdint.h>
#include <unistd.h>

int main(void)
{
	uint64_t counter = 0;

	for (;;) {
		if (write(1, &counter, sizeof(counter)) != (ssize_t)sizeof(counter))
			_exit(1);
		counter++;
		usleep(100000);
	}
}
