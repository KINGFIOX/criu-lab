#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <signal.h>
#include <arpa/inet.h>
#include <netinet/in.h>
#include <sys/socket.h>

static int serve_new_conn(int sk)
{
	int rd, wr;
	char buf[1024];

	printf("New connection\n");
	fflush(stdout);
	while (1) {
		rd = read(sk, buf, sizeof(buf));
		if (!rd)
			break;
		if (rd < 0) {
			perror("read socket");
			return 1;
		}
		wr = 0;
		while (wr < rd) {
			int w = write(sk, buf + wr, rd - wr);
			if (w <= 0) {
				perror("write socket");
				return 1;
			}
			wr += w;
		}
	}
	printf("Connection closed\n");
	fflush(stdout);
	return 0;
}

static int main_srv(int argc, char **argv)
{
	int sk, port, ret;
	struct sockaddr_in addr;

	(void)argc;
	signal(SIGCHLD, SIG_IGN);
	sk = socket(PF_INET, SOCK_STREAM, IPPROTO_TCP);
	if (sk < 0) {
		perror("socket");
		return -1;
	}
	port = atoi(argv[1]);
	memset(&addr, 0, sizeof(addr));
	addr.sin_family = AF_INET;
	addr.sin_addr.s_addr = htonl(INADDR_ANY);
	addr.sin_port = htons(port);
	printf("Binding to port %d\n", port);
	fflush(stdout);
	ret = bind(sk, (struct sockaddr *)&addr, sizeof(addr));
	if (ret < 0) {
		perror("bind");
		return -1;
	}
	ret = listen(sk, 16);
	if (ret < 0) {
		perror("listen");
		return -1;
	}
	printf("Waiting for connections\n");
	fflush(stdout);
	while (1) {
		int ask, pid;

		ask = accept(sk, NULL, NULL);
		if (ask < 0) {
			perror("accept");
			return -1;
		}
		pid = fork();
		if (pid < 0) {
			perror("fork");
			return -1;
		}
		if (pid > 0)
			close(ask);
		else {
			close(sk);
			ret = serve_new_conn(ask);
			exit(ret);
		}
	}
}

static int main_cl(int argc, char **argv)
{
	int sk, port, ret, val = 1, rval;
	struct sockaddr_in addr;

	(void)argc;
	sk = socket(PF_INET, SOCK_STREAM, IPPROTO_TCP);
	if (sk < 0) {
		perror("socket");
		return -1;
	}
	port = atoi(argv[2]);
	printf("Connecting to %s:%d\n", argv[1], port);
	fflush(stdout);
	memset(&addr, 0, sizeof(addr));
	addr.sin_family = AF_INET;
	ret = inet_aton(argv[1], &addr.sin_addr);
	if (ret == 0) {
		perror("inet_aton");
		return -1;
	}
	addr.sin_port = htons(port);
	ret = connect(sk, (struct sockaddr *)&addr, sizeof(addr));
	if (ret < 0) {
		perror("connect");
		return -1;
	}
	while (1) {
		if (write(sk, &val, sizeof(val)) < 0) {
			perror("write");
			return -1;
		}
		rval = -1;
		if (read(sk, &rval, sizeof(rval)) < 0) {
			perror("read");
			return -1;
		}
		printf("PP %d -> %d\n", val, rval);
		fflush(stdout);
		sleep(1);
		val++;
	}
}

int main(int argc, char **argv)
{
	if (argc == 2)
		return main_srv(argc, argv);
	if (argc == 3)
		return main_cl(argc, argv);
	printf("usage: %s <port> | <host> <port>\n", argv[0]);
	return 1;
}
