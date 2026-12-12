#define _GNU_SOURCE
#include <fcntl.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/mman.h>
#include <sys/prctl.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#define PAGE_BYTES 4096
#define MAX_WORKERS 64

struct workload_config {
	int workers;
	size_t pages_per_worker;
	unsigned touches_per_tick;
	const char *status_path;
};

struct worker_link {
	pid_t pid;
	int command_fd;
	int report_fd;
};

struct worker_report {
	uint64_t generation;
	uint64_t mismatched_pages;
};

static struct supervisor_state {
	struct workload_config config;
	uint64_t *shared_generations;
	struct worker_link links[MAX_WORKERS];
} supervisor;

static volatile sig_atomic_t verify_requested;
static volatile sig_atomic_t stop_requested;

static void nap_ms(long ms)
{
	struct timespec duration = { .tv_sec = ms / 1000, .tv_nsec = (ms % 1000) * 1000000L };

	nanosleep(&duration, NULL);
}

static uint64_t count_mismatched_pages(const uint8_t *memory, const uint64_t *expected, size_t pages)
{
	uint64_t mismatched = 0;

	for (size_t page = 0; page < pages; page++)
		if (*(const uint64_t *)(memory + page * PAGE_BYTES) != expected[page])
			mismatched++;
	return mismatched;
}

static void run_worker(int index, int command_fd, int report_fd)
{
	const struct workload_config *config = &supervisor.config;
	uint8_t *memory = mmap(NULL, config->pages_per_worker * PAGE_BYTES, PROT_READ | PROT_WRITE,
			       MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
	uint64_t *expected = calloc(config->pages_per_worker, sizeof(*expected));
	uint64_t generation = 0;
	unsigned seed = index + 1;

	if (memory == MAP_FAILED || !expected || prctl(PR_SET_PDEATHSIG, SIGKILL) ||
	    fcntl(command_fd, F_SETFL, O_NONBLOCK))
		_exit(2);

	for (;;) {
		char command;

		for (unsigned touch = 0; touch < config->touches_per_tick; touch++) {
			size_t page = rand_r(&seed) % config->pages_per_worker;

			generation++;
			*(uint64_t *)(memory + page * PAGE_BYTES) = generation;
			expected[page] = generation;
		}
		supervisor.shared_generations[index] = generation;

		if (read(command_fd, &command, 1) == 1) {
			struct worker_report report = {
				.generation = generation,
				.mismatched_pages = count_mismatched_pages(memory, expected, config->pages_per_worker),
			};

			if (write(report_fd, &report, sizeof(report)) != (ssize_t)sizeof(report))
				_exit(3);
			if (command == 'q')
				_exit(0);
		}
		nap_ms(10);
	}
}

static int parse_config(int argc, char **argv, struct workload_config *config)
{
	if (argc != 5) {
		fprintf(stderr, "usage: %s WORKERS MIB_PER_WORKER TOUCHES_PER_TICK STATUS_PATH\n", argv[0]);
		return -1;
	}
	config->workers = atoi(argv[1]);
	config->pages_per_worker = (size_t)atoi(argv[2]) * (1024 * 1024 / PAGE_BYTES);
	config->touches_per_tick = (unsigned)atoi(argv[3]);
	config->status_path = argv[4];
	if (config->workers < 1 || config->workers > MAX_WORKERS || !config->pages_per_worker ||
	    !config->touches_per_tick)
		return -1;
	return 0;
}

static int map_shared_generations(void)
{
	supervisor.shared_generations =
		mmap(NULL, PAGE_BYTES, PROT_READ | PROT_WRITE, MAP_SHARED | MAP_ANONYMOUS, -1, 0);
	return supervisor.shared_generations == MAP_FAILED ? -1 : 0;
}

static int spawn_workers(void)
{
	for (int index = 0; index < supervisor.config.workers; index++) {
		int command_pipe[2], report_pipe[2];
		pid_t pid;

		if (pipe(command_pipe) || pipe(report_pipe))
			return -1;
		pid = fork();
		if (pid < 0)
			return -1;
		if (pid == 0) {
			close(command_pipe[1]);
			close(report_pipe[0]);
			run_worker(index, command_pipe[0], report_pipe[1]);
		}
		close(command_pipe[0]);
		close(report_pipe[1]);
		supervisor.links[index] = (struct worker_link){
			.pid = pid,
			.command_fd = command_pipe[1],
			.report_fd = report_pipe[0],
		};
	}
	return 0;
}

static void request_verify(int signo)
{
	(void)signo;
	verify_requested = 1;
}

static void request_stop(int signo)
{
	(void)signo;
	stop_requested = 1;
}

static int install_signal_handlers(void)
{
	struct sigaction verify = { .sa_handler = request_verify };
	struct sigaction stop = { .sa_handler = request_stop };

	return sigaction(SIGUSR1, &verify, NULL) || sigaction(SIGTERM, &stop, NULL) ? -1 : 0;
}

static int shared_lag_is_consistent(uint64_t generation, uint64_t shared_before)
{
	uint64_t lag = generation - shared_before;
	uint64_t step = supervisor.config.touches_per_tick;

	return generation >= shared_before && lag <= 2 * step && lag % step == 0;
}

static int publish_status(char command)
{
	char staging_path[4096];
	uint64_t inconsistent_workers = 0;
	FILE *status;

	snprintf(staging_path, sizeof(staging_path), "%s.tmp", supervisor.config.status_path);
	status = fopen(staging_path, "w");
	if (!status)
		return -1;
	fprintf(status, "supervisor %d workers %d\n", getpid(), supervisor.config.workers);
	for (int index = 0; index < supervisor.config.workers; index++) {
		struct worker_link *link = &supervisor.links[index];
		uint64_t shared_before = supervisor.shared_generations[index];
		struct worker_report report;

		if (write(link->command_fd, &command, 1) != 1 ||
		    read(link->report_fd, &report, sizeof(report)) != (ssize_t)sizeof(report)) {
			fclose(status);
			return -1;
		}
		if (report.mismatched_pages || !shared_lag_is_consistent(report.generation, shared_before))
			inconsistent_workers++;
		fprintf(status, "worker %d pid %d generation %llu shared %llu mismatched %llu\n", index, link->pid,
			(unsigned long long)report.generation, (unsigned long long)shared_before,
			(unsigned long long)report.mismatched_pages);
	}
	fprintf(status, "verdict %s\n", inconsistent_workers ? "FAIL" : "PASS");
	if (fclose(status))
		return -1;
	return rename(staging_path, supervisor.config.status_path);
}

static int run_supervisor_loop(void)
{
	while (!stop_requested) {
		if (verify_requested) {
			verify_requested = 0;
			if (publish_status('v'))
				return -1;
		}
		nap_ms(100);
	}
	return publish_status('q');
}

static void reap_workers(void)
{
	while (wait(NULL) > 0)
		;
}

int main(int argc, char **argv)
{
	int loop_status;

	if (parse_config(argc, argv, &supervisor.config) || map_shared_generations() || spawn_workers() ||
	    install_signal_handlers())
		return 1;
	loop_status = run_supervisor_loop();
	reap_workers();
	return loop_status ? 1 : 0;
}
