#pragma once
#include <stdbool.h>
#include <stdint.h>
#include <sys/types.h>

/* Result the parasite writes into shared memory. Layout is part of the ABI
 * between mini_compel (controller) and parasite.c (runs inside the target).
 * Full definition lives in parasite.h so both sides see it. */
struct mc_result;

struct mc_ctl;

/* Freeze the target: PTRACE_SEIZE + PTRACE_INTERRUPT. Returns the state,
 * < 0 on error. Mirrors compel_stop_task(). */
int mc_stop_task(pid_t pid);

/* Allocate a control block and save the target's original registers.
 * Mirrors compel_prepare(). */
struct mc_ctl *mc_prepare(pid_t pid);

/* Build the shared region and copy the parasite blob into the target's
 * address space. Mirrors compel_infect() (daemon omitted; this build runs
 * the parasite once in trap mode). */
int mc_infect(struct mc_ctl *ctl, const void *blob, size_t blob_size, size_t args_size);

/* Run the parasite in the target: set RIP to the blob, run to its int3.
 * Mirrors compel_rpc_call_sync() for the single trap-mode command. */
int mc_call(struct mc_ctl *ctl);

/* Read args bytes back from the shared region. */
void mc_read_args(struct mc_ctl *ctl, void *to, size_t size);

/* munmap the shared region in the target, restore the original registers,
 * detach. Mirrors compel_cure() + compel_resume_task(). */
int mc_cure(struct mc_ctl *ctl, int state);

/* Remote syscall primitive, exposed for teaching; used internally by
 * mc_infect. Returns the syscall return value (rax) or sets errno. */
long mc_syscall(struct mc_ctl *ctl, long nr, uint64_t a1, uint64_t a2, uint64_t a3, uint64_t a4,
		uint64_t a5, uint64_t a6);
