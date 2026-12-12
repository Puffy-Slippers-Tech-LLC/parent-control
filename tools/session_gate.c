#define _GNU_SOURCE

/* Session gate: the sync prefixes every Wayland session's Exec outside GDM's
 * paired desktops with this program. The limit check refuses a limited child
 * under a login manager that relies on this gate, such as GDM. If the manager
 * checked the selection itself, the running OS must still admit the pairing.
 *
 * It runs as the signing-in account with that account's environment, which
 * the account can influence. The limit check therefore gets a fixed
 * environment, and the desktop gets the original one only after the check. */
#include <errno.h>
#include <fcntl.h>
#include <pwd.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <syslog.h>
#include <unistd.h>

#ifndef PYTHON_PATH
#define PYTHON_PATH "/usr/bin/python3"
#endif
#ifndef SESSION_LIMIT_CHECK_PATH
#define SESSION_LIMIT_CHECK_PATH "/usr/libexec/oh-no-parent-control-session-limit-check"
#endif
#define GATE_IDENTITY "oh-no-parent-control-session-gate"

/* 0: start; 1: limited child refused here; anything else: the check failed. */
static int
limit_status(void)
{
    struct passwd *account = getpwuid(getuid());
    char *user = NULL;
    char *environment[4] = {NULL, (char *) "PAM_SERVICE=" GATE_IDENTITY,
                            (char *) "PATH=/usr/sbin:/usr/bin:/sbin:/bin", NULL};
    /* Isolated mode: the account's own site-packages must not answer. */
    char *arguments[] = {(char *) PYTHON_PATH, (char *) "-I", (char *) SESSION_LIMIT_CHECK_PATH,
                         (char *) "--session-gate", NULL};
    pid_t child, waited;
    int status;
    if (account == NULL || asprintf(&user, "PAM_USER=%s", account->pw_name) < 0)
        return 2;
    environment[0] = user;
    child = fork();
    if (child == 0) {
        int null_fd = open("/dev/null", O_RDWR | O_CLOEXEC);
        if (null_fd >= 0) {
            (void) dup2(null_fd, STDIN_FILENO);
            (void) dup2(null_fd, STDOUT_FILENO);
            if (null_fd > STDERR_FILENO) close(null_fd);
        }
        execve(PYTHON_PATH, arguments, environment);
        _exit(127);
    }
    free(user);
    if (child < 0)
        return 2;
    do { waited = waitpid(child, &status, 0); } while (waited < 0 && errno == EINTR);
    if (waited < 0 || !WIFEXITED(status))
        return 2;
    return WEXITSTATUS(status) <= 1 ? WEXITSTATUS(status) : 2;
}

int
main(int argc, char **argv)
{
    int status;
    openlog(GATE_IDENTITY, LOG_PID, LOG_AUTHPRIV);
    if (argc < 2) {
        syslog(LOG_ERR, "onpc.session-gate outcome=refused reason=no-command");
        return 2;
    }
    /* Like the PAM side, root is never a limited account. */
    status = getuid() == 0 ? 0 : limit_status();
    if (status == 0) {
        closelog();
        execvp(argv[1], argv + 1);
        openlog(GATE_IDENTITY, LOG_PID, LOG_AUTHPRIV);
        syslog(LOG_ERR, "onpc.session-gate outcome=failed reason=exec errno=%d", errno);
        return 127;
    }
    syslog(LOG_WARNING, "onpc.session-gate outcome=refused reason=%s target=[Child user]",
           status == 1 ? "limited" : "check-error");
    return 1;
}
