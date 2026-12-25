#define _GNU_SOURCE

/* Session gate: the command of the station's own entry and of every Wayland
 * entry wrapped for it. The station UID gets the fixed request form, whichever
 * entry was selected. For other accounts, the limit check refuses a limited
 * child under a login manager that relies on this gate, such as GDM. If the
 * manager checked the selection itself, the running OS must still admit the
 * pairing.
 *
 * It runs as the signing-in account with that account's environment, which
 * the account can influence. The limit check therefore gets a fixed
 * environment. Desktop startup adjustments happen only after admission. */
#include <errno.h>
#include <fcntl.h>
#include <pwd.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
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
#ifndef GNOME_SESSION_PATH
#define GNOME_SESSION_PATH "/usr/bin/gnome-session"
#endif
#define KIOSK_ACCOUNT "oh-no-parent-control"
#define GATE_IDENTITY "oh-no-parent-control-session-gate"
/* SDDM and Plasma Login Manager read a session's exit status 1 as a failed
 * password. They then start no new sign-in screen and the display stays
 * black. A refusal must therefore never exit with 1. */
#define REFUSED 2

/* 0: start; 1: limited child refused here; anything else: the check failed. */
static int
limit_status(const char *account)
{
    char *user = NULL;
    char *environment[4] = {NULL, (char *) "PAM_SERVICE=" GATE_IDENTITY,
                            (char *) "PATH=/usr/sbin:/usr/bin:/sbin:/bin", NULL};
    /* Isolated mode: the account's own site-packages must not answer. */
    char *arguments[] = {(char *) PYTHON_PATH, (char *) "-I", (char *) SESSION_LIMIT_CHECK_PATH,
                         (char *) "--session-gate", NULL};
    pid_t child, waited;
    int status;
    if (asprintf(&user, "PAM_USER=%s", account) < 0)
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

static void
clear_sddm_greeter_display(bool is_station)
{
    /* SDDM can carry its X11 greeter DISPLAY into a Wayland retry after a
     * refusal. It interferes with KWin and the station's accessibility bus.
     * PAM replaces DESKTOP_SESSION for the station before it reaches the gate. */
    const char *desktop = getenv("DESKTOP_SESSION");
    const char *type = getenv("XDG_SESSION_TYPE");
    if (getenv("XDG_SEAT_PATH") != NULL && type != NULL && strcmp(type, "wayland") == 0 &&
            (is_station || (desktop != NULL && strcmp(desktop, "plasma") == 0)))
        unsetenv("DISPLAY");
}

int
main(int argc, char **argv)
{
    const uid_t uid = getuid();
    int status;
    openlog(GATE_IDENTITY, LOG_PID, LOG_AUTHPRIV);

    errno = 0;
    const struct passwd *station = getpwnam(KIOSK_ACCOUNT);
    if (station == NULL && errno != 0)
        goto unknown_identity;
    if (station != NULL && station->pw_uid == uid) {
        if (uid == 0)
            goto unknown_identity;
        char *const arguments[] = {GNOME_SESSION_PATH, "--session", "oh-no-parent-control", NULL};
        clear_sddm_greeter_display(true);
        execv(GNOME_SESSION_PATH, arguments);
        syslog(LOG_ERR, "onpc.session-gate outcome=failed reason=kiosk-exec errno=%d", errno);
        return 127;
    }

    /* An absent station does not stop an identified ordinary account. If NSS
     * still describes this UID as the station, the two lookups disagree. */
    const struct passwd *account = getpwuid(uid);
    if (account == NULL || account->pw_uid != uid || account->pw_name[0] == '\0' ||
            strcmp(account->pw_name, KIOSK_ACCOUNT) == 0)
        goto unknown_identity;
    if (argc < 2) {
        /* GDM offers the station's entry to all accounts. It carries no
         * desktop command for an ordinary user. */
        syslog(LOG_WARNING, "onpc.session-gate outcome=refused reason=station-entry");
        return REFUSED;
    }
    /* Like the PAM side, root is never a limited account. */
    status = uid == 0 ? 0 : limit_status(account->pw_name);
    if (status == 0) {
        clear_sddm_greeter_display(false);
        closelog();
        execvp(argv[1], argv + 1);
        openlog(GATE_IDENTITY, LOG_PID, LOG_AUTHPRIV);
        syslog(LOG_ERR, "onpc.session-gate outcome=failed reason=exec errno=%d", errno);
        return 127;
    }
    syslog(LOG_WARNING, "onpc.session-gate outcome=refused reason=%s target=[Child user]",
           status == 1 ? "limited" : "check-error");
    return REFUSED;

unknown_identity:
    syslog(LOG_WARNING, "onpc.session-gate outcome=refused reason=identity-lookup");
    return REFUSED;
}
