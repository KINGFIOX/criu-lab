#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <unistd.h>

/* Send one open descriptor over a UNIX socket. */
static int send_fd(int sock, int fd)
{
	char dummy = '!';
	int data = fd;
	struct iovec iov = { .iov_base = &dummy, .iov_len = 1 };
	struct msghdr msg = { 0 };
	char control[CMSG_SPACE(sizeof(int))];
	struct cmsghdr *cmsg;

	msg.msg_iov = &iov;
	msg.msg_iovlen = 1;
	msg.msg_control = control;
	msg.msg_controllen = sizeof(control);

	cmsg = CMSG_FIRSTHDR(&msg);
	cmsg->cmsg_level = SOL_SOCKET;
	cmsg->cmsg_type = SCM_RIGHTS;
	cmsg->cmsg_len = CMSG_LEN(sizeof(int));
	memcpy(CMSG_DATA(cmsg), &data, sizeof(int));

	return sendmsg(sock, &msg, 0) >= 0 ? 0 : -1;
}

/* Receive a descriptor in the caller's descriptor table. */
static int recv_fd(int sock)
{
	char dummy;
	int fd = -1;
	struct iovec iov = { .iov_base = &dummy, .iov_len = 1 };
	struct msghdr msg = { 0 };
	char control[CMSG_SPACE(sizeof(int))];
	struct cmsghdr *cmsg;

	msg.msg_iov = &iov;
	msg.msg_iovlen = 1;
	msg.msg_control = control;
	msg.msg_controllen = sizeof(control);

	if (recvmsg(sock, &msg, 0) < 0)
		return -1;
	cmsg = CMSG_FIRSTHDR(&msg);
	if (!cmsg || cmsg->cmsg_type != SCM_RIGHTS)
		return -1;
	memcpy(&fd, CMSG_DATA(cmsg), sizeof(int));
	return fd;
}

int main(void)
{
	int pipefd[2], sv[2];
	char buf[64] = { 0 };
	pid_t pid;

	if (pipe(pipefd) || socketpair(AF_UNIX, SOCK_SEQPACKET, 0, sv))
		return 1;

	pid = fork();
	if (pid < 0)
		return 1;

	if (pid == 0) {
		/* Write through the descriptor received from the parent. */
		int got = recv_fd(sv[0]);
		close(sv[0]);
		close(sv[1]);
		close(pipefd[0]);
		if (got < 0)
			_exit(1);
		printf("[child] received fd=%d, writing \"hello\"\n", got);
		fflush(stdout);
		write(got, "hello", 5);
		close(got);
		_exit(0);
	}

	/* Send the write end and keep the read end. */
	close(sv[0]);
	printf("[parent] pipe write fd=%d, read fd=%d\n", pipefd[1], pipefd[0]);
	printf("[parent] sending fd=%d over the socket\n", pipefd[1]);
	if (send_fd(sv[1], pipefd[1]))
		return 1;
	close(pipefd[1]);

	/* Read the child's message after it exits. */
	waitpid(pid, NULL, 0);
	read(pipefd[0], buf, sizeof(buf));
	printf("[parent] read from fd=%d: \"%s\"\n", pipefd[0], buf);
	printf("[parent] different descriptor numbers refer to the same pipe\n");
	close(pipefd[0]);
	return 0;
}
