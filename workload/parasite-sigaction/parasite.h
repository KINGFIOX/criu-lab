#pragma once
#include <stdint.h>

/* Kernel rt_sigset_t: 64 signals = one 8-byte word on x86_64. */
typedef unsigned long k_rtsigset_t;

/* Kernel's rt_sigaction layout on x86_64. Both fields matter: the handler
 * is read at offset 0, the mask starts at offset 24. */
typedef struct {
	unsigned long handler;
	unsigned long flags;
	unsigned long restorer;
	unsigned long mask[2];
} k_sigaction_t;

/* Result the parasite writes into shared memory. Defined here (not only in
 * mini_compel.h) so parasite.c, which is compiled -nostdlib, sees the full
 * layout. */
struct mc_result {
	unsigned long handler; /* rt_sigaction(...)->handler of SIGUSR1 */
	int pid;	       /* getpid() from inside the target */
};
