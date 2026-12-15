/* Freestanding parasite payload. This is compiled into raw position-
 * independent machine code and copied into the target by mini_compel.
 * It runs inside the target with the target's own identity. */
#include "parasite.h"

#define SYS_rt_sigaction 13
#define SYS_getpid 39

static inline long sys2(long nr, long a1, long a2, long a3, long a4)
{
	register long rax asm("rax") = nr;
	register long rdi asm("rdi") = a1;
	register long rsi asm("rsi") = a2;
	register long rdx asm("rdx") = a3;
	register long r10 asm("r10") = a4;

	asm volatile("syscall"
		     : "+r"(rax)
		     : "r"(rdi), "r"(rsi), "r"(rdx), "r"(r10)
		     : "rcx", "r11", "memory");
	return rax;
}

/* Never returns; the tail int3 is what lets the controller (mini_compel)
 * regain control. The args pointer comes in rdi and points into the shared
 * region. Placed in .text.entry so the linker script can put it at blob
 * offset 0. */
__attribute__((noreturn, noinline, section(".text.entry"))) void parasite_main(void *args)
{
	struct mc_result *out = args;
	k_sigaction_t old = { 0 };

	out->pid = (int)sys2(SYS_getpid, 0, 0, 0, 0);
	/* 4th arg of rt_sigaction is sigsetsize = size of a signal set (8 bytes
	 * on x86_64), NOT sizeof(struct sigaction). Passing 32 makes the kernel
	 * return -EINVAL and leaves oldact untouched. */
	sys2(SYS_rt_sigaction, 10 /* SIGUSR1 */, 0, (long)&old, sizeof(k_rtsigset_t));
	out->handler = old.handler;

	__asm__ volatile("int3");
	__builtin_unreachable();
}
