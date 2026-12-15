#define _GNU_SOURCE

#include <fcntl.h>
#include <security/pam_appl.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/prctl.h>
#include <sys/wait.h>
#include <syslog.h>

#include "plasma_locker_pam.h"

#ifndef LOCKER_POLICY_CHECK_PATH
#define LOCKER_POLICY_CHECK_PATH "/usr/libexec/oh-no-parent-control-plasma-locker-check"
#endif
/* The check's own calls end within about two minutes. Unlike the child's
 * answer, a check that takes longer refuses the attempt; the next one retries. */
#ifndef LOCKER_CHECK_TIMEOUT_MS
#define LOCKER_CHECK_TIMEOUT_MS 150000
#endif

struct attempt {
    int socket;
    struct ucred peer;
    int pidfd;
};

static int
attempt_live(const struct attempt *attempt)
{
    struct pollfd observed[] = {
        {attempt->socket, POLLIN | POLLRDHUP, 0}, {attempt->pidfd, POLLIN, 0},
    };
    return poll(observed, 2, 0) == 0;
}

static int
conversation(int count, const struct pam_message **messages, struct pam_response **responses, void *data)
{
    const struct attempt *attempt = data;
    if (count < 1 || count > PAM_MAX_NUM_MSG || responses == NULL)
        return PAM_CONV_ERR;
    *responses = NULL;
    struct pam_response *answers = calloc((size_t) count, sizeof(*answers));
    if (answers == NULL)
        return PAM_BUF_ERR;
    for (int i = 0; i < count; i++) {
        const struct pam_message *message = messages[i];
        if (message == NULL || message->msg == NULL || message->msg_style < PAM_PROMPT_ECHO_OFF ||
            message->msg_style > PAM_TEXT_INFO || !attempt_live(attempt) ||
            !locker_send(attempt->socket, message->msg_style, message->msg,
                         strnlen(message->msg, LOCKER_TEXT_MAX + 1)))
            goto cancelled;
        struct locker_packet response;
        int length = locker_receive(attempt->socket, attempt->pidfd, -1, &response);
        int prompt = message->msg_style == PAM_PROMPT_ECHO_OFF || message->msg_style == PAM_PROMPT_ECHO_ON;
        int received = length >= 0 && response.kind == LOCKER_RESPONSE &&
            (prompt ? memchr(response.data, '\0', length) == NULL : length == 0);
        if (received && prompt)
            answers[i].resp = strdup((const char *) response.data);
        explicit_bzero(response.data, sizeof(response.data));
        if (!received || (prompt && answers[i].resp == NULL))
            goto cancelled;
    }
    *responses = answers;
    return PAM_SUCCESS;

cancelled:
    for (int i = 0; i < count; i++) {
        if (answers[i].resp != NULL) {
            explicit_bzero(answers[i].resp, strlen(answers[i].resp));
            free(answers[i].resp);
        }
    }
    free(answers);
    return PAM_CONV_ERR;
}

static void
run_policy_check(const struct attempt *attempt, int fd, pid_t parent, const char *service)
{
    /* Spawn before loading PAM. Python sees only a separate control socket,
     * the kernel-supplied IDs and the trusted installed helper path. */
    char uid[32], pid[32];
    snprintf(uid, sizeof(uid), "%lu", (unsigned long) attempt->peer.uid);
    snprintf(pid, sizeof(pid), "%ld", (long) attempt->peer.pid);
    char *const arguments[] = {(char *) LOCKER_POLICY_CHECK_PATH, uid, pid, (char *) service, NULL};
    char *const environment[] = {(char *) "PATH=/usr/sbin:/usr/bin:/sbin:/bin", NULL};
    if (prctl(PR_SET_PDEATHSIG, SIGKILL, 0L, 0L, 0L) == 0 && getppid() == parent &&
        dup2(fd, STDIN_FILENO) >= 0 && dup2(fd, STDOUT_FILENO) >= 0)
        execve(LOCKER_POLICY_CHECK_PATH, arguments, environment);
    _exit(127);
}

static int
read_policy(const struct attempt *attempt, int fd)
{
    unsigned char decision;
    if (!locker_wait(fd, attempt->socket, attempt->pidfd, LOCKER_CHECK_TIMEOUT_MS) ||
        recv(fd, &decision, 1, MSG_TRUNC | MSG_DONTWAIT) != 1)
        return 0;
    return decision;
}

static int
pam_attempt_matches(pam_handle_t *pamh, const struct attempt *attempt, const char *service, const char *user)
{
    const char *authenticated = NULL, *factor = NULL;
    return pam_get_item(pamh, PAM_USER, (const void **) &authenticated) == PAM_SUCCESS &&
        authenticated != NULL && strcmp(user, authenticated) == 0 &&
        pam_get_item(pamh, PAM_SERVICE, (const void **) &factor) == PAM_SUCCESS &&
        factor != NULL && strcmp(service, factor) == 0 &&
        locker_account_matches(attempt->peer.uid, user) && attempt_live(attempt);
}

static int
authenticate(struct attempt *attempt, const char *service, const char *user, int policy, int *exhausted)
{
    pam_handle_t *pamh = NULL;
    struct pam_conv prompt = {conversation, attempt};
#ifdef LOCKER_PAM_CONF_DIR
    int result = pam_start_confdir(service, user, &prompt, LOCKER_PAM_CONF_DIR, &pamh);
#else
    int result = pam_start(service, user, &prompt, &pamh);
#endif
    if (result != PAM_SUCCESS)
        return result;
    result = pam_putenv(pamh, LOCKER_INNER_ENV "=" LOCKER_INNER_START);
    if (result == PAM_SUCCESS)
        result = pam_authenticate(pamh, 0);
    const char *marker = pam_getenv(pamh, LOCKER_INNER_ENV);
    /* Both hooks must have run. A missing service can select 'other', and
     * a malformed stack can skip the hook after native authentication. */
    if (result == PAM_SUCCESS && (marker == NULL || strcmp(marker, LOCKER_INNER_REACHED) != 0))
        result = PAM_SERVICE_ERR;
    if (result == PAM_SUCCESS && !pam_attempt_matches(pamh, attempt, service, user))
        result = PAM_USER_UNKNOWN;
    if (result == PAM_SUCCESS)
        result = pam_acct_mgmt(pamh, 0);
    if (result == PAM_SUCCESS && pam_attempt_matches(pamh, attempt, service, user)) {
        /* KScreenLocker refreshes existing credentials and tolerates failure. */
        (void) pam_setcred(pamh, PAM_REFRESH_CRED);
    }
    if (result == PAM_SUCCESS && !pam_attempt_matches(pamh, attempt, service, user))
        result = PAM_USER_UNKNOWN;
    int ended = pam_end(pamh, result);
    if (result != PAM_SUCCESS)
        return result == PAM_IGNORE ? PAM_AUTH_ERR : result;
    if (ended != PAM_SUCCESS || !attempt_live(attempt) ||
        !locker_send(policy, LOCKER_AUTHENTICATED, NULL, 0))
        return PAM_SYSTEM_ERR;
    int decision = read_policy(attempt, policy);
    if (!locker_account_matches(attempt->peer.uid, user) || !attempt_live(attempt))
        return PAM_SYSTEM_ERR;
    *exhausted = decision == LOCKER_DENIED;
    return decision == LOCKER_ALLOWED ? PAM_SUCCESS : PAM_PERM_DENIED;
}

static void
serve(struct attempt *attempt)
{
    struct locker_packet request;
    if (locker_receive(attempt->socket, attempt->pidfd, 3000, &request) != 0 ||
        request.kind >= LOCKER_SERVICE_COUNT)
        return;

    const struct passwd *identity = getpwuid(attempt->peer.uid);
    char *user = identity != NULL && identity->pw_uid == attempt->peer.uid ? strdup(identity->pw_name) : NULL;
    if (user == NULL || !locker_account_matches(attempt->peer.uid, user)) {
        free(user);
        return;
    }

    int control[2];
    if (socketpair(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC, 0, control) != 0) {
        free(user);
        return;
    }
    pid_t parent = getpid();
    pid_t child = fork();
    if (child == 0)
        run_policy_check(attempt, control[1], parent, locker_services[request.kind]);
    close(control[1]);

    unsigned char result = PAM_SYSTEM_ERR;
    int exhausted = 0;
    if (child > 0) {
        if (read_policy(attempt, control[0]) == LOCKER_READY)
            result = authenticate(attempt, locker_services[request.kind], user, control[0], &exhausted);
        /* The unreaped child belongs to this attempt. Closing its bus
         * connection also cancels any unfinished privileged broker call. */
        kill(child, SIGKILL);
        while (waitpid(child, NULL, 0) < 0 && errno == EINTR) { }
    }
    close(control[0]);
    free(user);
    if (attempt_live(attempt)) {
        /* Exported diagnostics accept exactly this text, with no identities.
         * A factor without hardware, such as a fingerprint reader, makes no
         * attempt. The password service (kde, the first) always records one. */
        if (result != PAM_AUTHINFO_UNAVAIL || request.kind == 0)
            syslog(result == PAM_SUCCESS ? LOG_INFO : LOG_WARNING, "onpc.plasma-locker service=%s outcome=%s status=%d",
                   locker_services[request.kind], exhausted ? "denied-no-time" : result == PAM_SUCCESS ? "accepted" :
                   result == PAM_AUTH_ERR ? "wrong-credential" : "refused", result);
        if (exhausted)
            (void) locker_send(attempt->socket, LOCKER_EXHAUSTED, NULL, 0);
        else
            (void) locker_send(attempt->socket, LOCKER_RESULT, &result, 1);
    }
}

int
main(void)
{
    if (getuid() != LOCKER_AUTHORITY_UID || geteuid() != LOCKER_AUTHORITY_UID ||
        prctl(PR_SET_DUMPABLE, 0, 0L, 0L, 0L) != 0)
        return 1;

    /* systemd provides the accepted connection on stdin. Keep it private to
     * the conversation; external PAM modules cannot accidentally read it. */
    struct attempt attempt = {.socket = fcntl(STDIN_FILENO, F_DUPFD_CLOEXEC, 3), .pidfd = -1};
    int null = open("/dev/null", O_RDONLY | O_CLOEXEC);
    if (attempt.socket < 0 || null < 0 || dup2(null, STDIN_FILENO) < 0)
        return 1;
    close(null);

    int type = 0;
    socklen_t size = sizeof(type);
    if (getsockopt(attempt.socket, SOL_SOCKET, SO_TYPE, &type, &size) != 0 || type != SOCK_SEQPACKET)
        return 1;
    size = sizeof(attempt.peer);
    if (getsockopt(attempt.socket, SOL_SOCKET, SO_PEERCRED, &attempt.peer, &size) != 0 ||
        size != sizeof(attempt.peer) || attempt.peer.uid == 0 || attempt.peer.pid <= 1)
        return 1;
    size = sizeof(attempt.pidfd);
    if (getsockopt(attempt.socket, SOL_SOCKET, SO_PEERPIDFD, &attempt.pidfd, &size) != 0 ||
        size != sizeof(attempt.pidfd) || attempt.pidfd < 0)
        return 1;
    if (fcntl(attempt.pidfd, F_SETFD, FD_CLOEXEC) != 0)
        return 1;

    serve(&attempt);
    close(attempt.pidfd);
    close(attempt.socket);
    return 0;
}
