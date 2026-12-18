#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <unistd.h>

/* 把 fd 经 UNIX socket 传出去（CRIU 的 send_fd 核心） */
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

/* 从 UNIX socket 接收一个 fd（CRIU 的 recv_fd 核心） */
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
		/* 子进程：收到父进程传来的 pipe 写端 */
		int got = recv_fd(sv[0]);
		close(sv[0]);
		close(sv[1]);
		close(pipefd[0]);
		if (got < 0)
			_exit(1);
		printf("[child] 收到 fd=%d，往里写 \"hello\"\n", got);
		fflush(stdout);
		write(got, "hello", 5);
		close(got);
		_exit(0);
	}

	/* 父进程：把 pipe 写端传过去，自己留着读端 */
	close(sv[0]);
	printf("[parent] 我的 pipe 写端 fd=%d，读端 fd=%d\n", pipefd[1], pipefd[0]);
	printf("[parent] 经 socket 发送 fd=%d\n", pipefd[1]);
	if (send_fd(sv[1], pipefd[1]))
		return 1;
	close(pipefd[1]);

	/* 等子进程写完，从自己的读端读到同一份数据 */
	waitpid(pid, NULL, 0);
	read(pipefd[0], buf, sizeof(buf));
	printf("[parent] 从 fd=%d 读到: \"%s\"\n", pipefd[0], buf);
	printf("[parent] 结论：两个进程的 fd 号不同，但指向同一个 pipe 内核对象\n");
	close(pipefd[0]);
	return 0;
}
