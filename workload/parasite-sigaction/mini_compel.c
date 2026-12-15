#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/ptrace.h>
#include <sys/syscall.h>
#include <sys/user.h>
#include <sys/wait.h>
#include <unistd.h>

#include "mini_compel.h"
#include "parasite.h"

#define REG_IP	  rip
#define REG_SP	  rsp
#define REG_AX	  rax
#define REG_ORIG  orig_rax

/* The stub the target runs to execute one syscall and trap:
 *   syscall; int3×7  (8 bytes, one full PTRACE_POKETEXT word). */
static const uint8_t code_syscall[8] = { 0x0f, 0x05, 0xcc, 0xcc, 0xcc, 0xcc, 0xcc, 0xcc };

enum {
	OFF_BLOB = 0x10,
	OFF_ARGS = 0x400,
};

struct mc_ctl {
	pid_t pid;
	struct user_regs_struct orig;	 /* registers at freeze */
	unsigned long syscall_ip;	 /* spare executable byte to park the stub */
	uint8_t stub_saved[sizeof(code_syscall)]; /* bytes that were at syscall_ip */
	unsigned long target_base;	 /* target's mapping of the shared memfd */
	unsigned long local_base;	 /* controller's mapping of the same memfd */
	size_t map_len;
	int memfd;
	size_t args_size;
	bool infected;
};

int mc_stop_task(pid_t pid)
{
	int status;

	if (ptrace(PTRACE_SEIZE, pid, 0, 0))
		return -1;
	if (ptrace(PTRACE_INTERRUPT, pid, 0, 0)) {
		ptrace(PTRACE_DETACH, pid, 0, 0);
		return -1;
	}
	if (waitpid(pid, &status, __WALL) != pid || !WIFSTOPPED(status))
		return -1;
	return 0;
}

/* First executable byte of the target, used to park the stub for the very
 * first remote syscall (before any shared mapping exists). Same idea as
 * compel's find_executable_area(). */
static unsigned long find_executable_area(pid_t pid)
{
	char path[64], line[256], perms[8];
	unsigned long start, end;
	FILE *f;

	snprintf(path, sizeof(path), "/proc/%d/maps", pid);
	f = fopen(path, "r");
	if (!f)
		return 0;
	while (fgets(line, sizeof(line), f)) {
		if (sscanf(line, "%lx-%lx %7s", &start, &end, perms) != 3)
			continue;
		/* perms is e.g. "r-xp": bit 2 is the executable bit. */
		if (perms[2] == 'x' && end - start >= 0x1000) {
			fclose(f);
			return start;
		}
	}
	fclose(f);
	return 0;
}

struct mc_ctl *mc_prepare(pid_t pid)
{
	struct mc_ctl *ctl = calloc(1, sizeof(*ctl));

	if (!ctl)
		return NULL;
	ctl->pid = pid;
	ctl->memfd = -1;
	ctl->syscall_ip = find_executable_area(pid);
	if (!ctl->syscall_ip || ptrace(PTRACE_GETREGS, pid, 0, &ctl->orig))
		goto err;
	return ctl;
err:
	free(ctl);
	return NULL;
}

/* Set registers for one syscall and let the target run into int3. */
static long run_stub(struct mc_ctl *ctl, unsigned long stub_at, long nr, uint64_t a1, uint64_t a2,
		     uint64_t a3, uint64_t a4, uint64_t a5, uint64_t a6)
{
	struct user_regs_struct regs = ctl->orig;
	k_rtsigset_t block, origmask;
	int status;

	/* Block every signal except SIGTRAP while the stub runs, exactly as
	 * compel's parasite_run() does. The int3 that ends the stub must be
	 * deliverable; anything else must not fire inside the hijacked
	 * context. The kernel sigset for x86_64 is a single 8-byte word
	 * (64 signals); build it directly instead of using glibc sigfillset,
	 * whose 128-byte sigset_t would overflow this 8-byte variable. */
	block = ~0UL;
	block &= ~(1UL << (SIGTRAP - 1));
	if (ptrace(PTRACE_GETSIGMASK, ctl->pid, sizeof(origmask), &origmask) ||
	    ptrace(PTRACE_SETSIGMASK, ctl->pid, sizeof(block), &block))
		return -1;

	regs.REG_IP = stub_at;
	regs.REG_AX = nr;
	regs.REG_ORIG = -1;
	regs.rdi = a1;
	regs.rsi = a2;
	regs.rdx = a3;
	regs.r10 = a4;
	regs.r8 = a5;
	regs.r9 = a6;
	if (ptrace(PTRACE_SETREGS, ctl->pid, 0, &regs) || ptrace(PTRACE_CONT, ctl->pid, 0, 0))
		return -1;
	if (waitpid(ctl->pid, &status, __WALL) != ctl->pid || !WIFSTOPPED(status))
		return -1;
	if (WSTOPSIG(status) != SIGTRAP)
		return -1;
	if (ptrace(PTRACE_GETREGS, ctl->pid, 0, &regs) ||
	    ptrace(PTRACE_SETSIGMASK, ctl->pid, sizeof(origmask), &origmask))
		return -1;
	return regs.REG_AX;
}

/* One syscall in the target's context. The stub is always parked over the
 * target's own code at syscall_ip (never over the shared page): the shared
 * page gets unmapped by mc_cure, and if the stub lived there, RIP would
 * advance into unmapped memory after the syscall returns. Same rule as
 * compel. */
long mc_syscall(struct mc_ctl *ctl, long nr, uint64_t a1, uint64_t a2, uint64_t a3, uint64_t a4,
		uint64_t a5, uint64_t a6)
{
	unsigned long at = ctl->syscall_ip;
	long ret;
	uint64_t saved, saved2, stub;

	errno = 0;
	saved = ptrace(PTRACE_PEEKTEXT, ctl->pid, ctl->syscall_ip, 0);
	if (errno)
		return -1;
	memcpy(ctl->stub_saved, &saved, sizeof(saved));
	stub = 0;
	memcpy(&stub, code_syscall, sizeof(code_syscall));
	if (ptrace(PTRACE_POKETEXT, ctl->pid, ctl->syscall_ip, stub))
		return -1;

	ret = run_stub(ctl, at, nr, a1, a2, a3, a4, a5, a6);

	saved2 = 0;
	memcpy(&saved2, ctl->stub_saved, sizeof(saved2));
	ptrace(PTRACE_POKETEXT, ctl->pid, ctl->syscall_ip, saved2);
	return ret;
}

/* memfd_create in the *target*, then map that same file into the target and
 * into the controller (via /proc/<pid>/fd/<n>). Both sides share pages. This
 * is the same trick as compel's parasite_memfd_exchange: a controller-side fd
 * number would be meaningless in the target's fd table. */
static int memfd_exchange(struct mc_ctl *ctl, size_t size)
{
	int fd, lfd;
	unsigned long remote, scratch;
	char procpath[64];
	static const char name[16] = "mcparasite"; /* padded so two 8-byte words are in-bounds */

	/* Name string lives on the target's own stack (rsp is the target's,
	 * from the saved registers; we only borrow the bytes below it). */
	scratch = (ctl->orig.rsp - 0x200) & ~0xfULL;
	if (ptrace(PTRACE_POKETEXT, ctl->pid, scratch, *(const uint64_t *)name) ||
	    ptrace(PTRACE_POKETEXT, ctl->pid, scratch + 8, *(const uint64_t *)(name + 8)))
		return -1;

	/* 1. memfd_create in the target: returns a target-valid fd. */
	fd = mc_syscall(ctl, SYS_memfd_create, scratch, 0, 0, 0, 0, 0);
	if (fd < 0)
		return -1;

	/* 2. mmap the memfd into the target's address space. */
	remote = mc_syscall(ctl, SYS_mmap, 0, size, PROT_READ | PROT_WRITE | PROT_EXEC,
			    MAP_SHARED, fd, 0);
	if ((long)remote < 0 && (long)remote > -4096) {
		mc_syscall(ctl, SYS_close, fd, 0, 0, 0, 0, 0);
		return -1;
	}
	ctl->target_base = remote;

	/* 3. Open the same file from the controller via /proc/<pid>/fd/<n>. */
	snprintf(procpath, sizeof(procpath), "/proc/%d/fd/%d", ctl->pid, fd);
	lfd = open(procpath, O_RDWR);
	if (lfd < 0)
		goto err_close_remote;

	/* memfd_create makes an empty file; size it before mapping, exactly as
	 * compel does (ftruncate via the /proc fd). */
	if (ftruncate(lfd, size) < 0) {
		close(lfd);
		goto err_close_remote;
	}

	ctl->local_base = (unsigned long)mmap(NULL, size, PROT_READ | PROT_WRITE | PROT_EXEC,
					      MAP_SHARED, lfd, 0);
	close(lfd);
	if (ctl->local_base == (unsigned long)MAP_FAILED)
		goto err_close_remote;
	ctl->map_len = size;
	ctl->memfd = fd;

	/* 4. Drop the target's fd; the mapping keeps the file alive. */
	mc_syscall(ctl, SYS_close, fd, 0, 0, 0, 0, 0);

	ctl->infected = true;
	return 0;
err_close_remote:
	mc_syscall(ctl, SYS_munmap, remote, size, 0, 0, 0, 0);
	mc_syscall(ctl, SYS_close, fd, 0, 0, 0, 0, 0);
	return -1;
}

int mc_infect(struct mc_ctl *ctl, const void *blob, size_t blob_size, size_t args_size)
{
	size_t size = 0x1000;

	if (blob_size + OFF_BLOB + args_size > size)
		return -1;
	if (memfd_exchange(ctl, size))
		return -1;
	memcpy((void *)(ctl->local_base + OFF_BLOB), blob, blob_size);
	ctl->args_size = args_size;
	return 0;
}

int mc_call(struct mc_ctl *ctl)
{
	struct user_regs_struct regs = ctl->orig;
	int status;

	regs.REG_IP = ctl->target_base + OFF_BLOB;
	regs.rdi = ctl->target_base + OFF_ARGS; /* args area */
	/* Mirror compel's parasite_setup_regs(): orig_rax = -1 stops the kernel
	 * from treating the resume as "finish + restart the interrupted syscall"
	 * (which would rewind RIP by 2 and execute padding). */
	regs.REG_ORIG = -1;

	/* The parasite emits AVX vmovdqu/vpxor, which require a 16-byte-aligned
	 * stack. The target's rsp at freeze is 8-byte-aligned; push 8 to make it
	 * 16-aligned. The blob's first instruction is `push rbp`, which keeps it
	 * aligned for the rest of the prologue. */
	regs.REG_SP = (regs.REG_SP - 8) & ~0xfULL;

	if (ptrace(PTRACE_SETREGS, ctl->pid, 0, &regs) || ptrace(PTRACE_CONT, ctl->pid, 0, 0))
		return -1;
	if (waitpid(ctl->pid, &status, __WALL) != ctl->pid)
		return -1;
	if (!WIFSTOPPED(status) || WSTOPSIG(status) != SIGTRAP)
		return -1;
	return 0;
}

void mc_read_args(struct mc_ctl *ctl, void *to, size_t size)
{
	if (size > ctl->args_size)
		size = ctl->args_size;
	memcpy(to, (void *)(ctl->local_base + OFF_ARGS), size);
}

int mc_cure(struct mc_ctl *ctl, int state)
{
	(void)state;
	if (ctl->infected) {
		mc_syscall(ctl, SYS_munmap, ctl->target_base, ctl->map_len, 0, 0, 0, 0);
		munmap((void *)ctl->local_base, ctl->map_len);
	}
	if (ptrace(PTRACE_SETREGS, ctl->pid, 0, &ctl->orig))
		return -1;
	if (ptrace(PTRACE_DETACH, ctl->pid, 0, 0))
		return -1;
	free(ctl);
	return 0;
}
