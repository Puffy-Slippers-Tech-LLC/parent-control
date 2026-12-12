#define _GNU_SOURCE

/* The ordinary-user time/status contract comes from
 * release 188be907c46b1cd0dabae06ac898c43e75beb05e. A child with screen-time
 * limits signs in only through a paired login manager, which the session-limit
 * helper decides from the shared table, and only to a Wayland session.
 * Kiosk dispatch checks account identity, independently of saved routing.
 * The small shared lease preserves existing package-removal ownership only. */
#include <errno.h>
#include <fcntl.h>
#include <libintl.h>
#include <pwd.h>
#include <security/pam_appl.h>
#include <security/pam_modules.h>
#include <security/pam_modutil.h>
#include <security/pam_ext.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/fsuid.h>
#include <sys/prctl.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <syslog.h>
#include <time.h>
#include <unistd.h>

#ifndef SESSION_LIMIT_CHECK_PATH
#define SESSION_LIMIT_CHECK_PATH "/usr/libexec/oh-no-parent-control-session-limit-check"
#endif
#ifndef LOGIN_CHECK_PATH
#define LOGIN_CHECK_PATH "/usr/libexec/oh-no-parent-control-login-check"
#endif
#ifndef KIOSK_ACCOUNT_NAME
#define KIOSK_ACCOUNT_NAME "oh-no-parent-control"
#endif
#ifndef KIOSK_ADMISSION_LOCK
#define KIOSK_ADMISSION_LOCK "/run/oh-no-parent-control-kiosk-admission.lock"
#endif
#ifndef KIOSK_ADMISSION_DISABLED
#define KIOSK_ADMISSION_DISABLED "/var/lib/oh-no-parent-control/kiosk-confinement-removing"
#endif
#ifndef KIOSK_ADMISSION_LOCK_OWNER
#define KIOSK_ADMISSION_LOCK_OWNER 0
#endif
#ifndef KIOSK_LOGIN_TIMEOUT_SECONDS
#define KIOSK_LOGIN_TIMEOUT_SECONDS 25
#endif
#ifndef KIOSK_ADMISSION_TIMEOUT_SECONDS
#define KIOSK_ADMISSION_TIMEOUT_SECONDS 2
#endif
#define ADMISSION_DATA "oh-no-parent-control.kiosk-admission"
#define ACCOUNT_DATA "oh-no-parent-control.kiosk-account-checked"
#define DESKTOP_DATA "oh-no-parent-control.desktop-checked"
#define SDDM_FRESH_DATA "oh-no-parent-control.sddm-fresh-account"
/* The helper owns the pairing. This names the one service whose attempt the
 * module binds to its helper, its account check and the PAM conversation. */
#define SDDM_SERVICE "sddm"
#define RUNTIME_MAX_DATA "systemd.runtime_max_sec"

struct sddm_fresh_account {
    uid_t uid;
    char username[];
};

/* pam_malcontent sets this data only for an account with session limits,
 * never for root: it is the "limited child" predicate. */
static const char *
runtime_cap(pam_handle_t *pamh)
{
    const void *runtime_max = NULL;
    return pam_get_data(pamh, RUNTIME_MAX_DATA, &runtime_max) == PAM_SUCCESS ? runtime_max : NULL;
}

static int
admission_check_failed(pam_handle_t *pamh, const char *check, int error)
{
    /* Fixed check names and numeric errors only; never account/path metadata.
     * Keep the original denial marker separately for existing consumers. */
    pam_syslog(pamh, LOG_WARNING,
               "onpc.pam kiosk admission check=%s errno=%d", check, error);
    return 0;
}

static int
lock_current(pam_handle_t *pamh, int fd)
{
    struct stat opened, named, barrier;
    if (fstat(fd, &opened) != 0)
        return admission_check_failed(pamh, "lock-fstat", errno);
    if (lstat(KIOSK_ADMISSION_LOCK, &named) != 0)
        return admission_check_failed(pamh, "lock-lstat", errno);
    if (!S_ISREG(opened.st_mode) || !S_ISREG(named.st_mode) ||
        opened.st_uid != KIOSK_ADMISSION_LOCK_OWNER ||
        (opened.st_mode & 07777) != 0600 || opened.st_nlink != 1 ||
        opened.st_dev != named.st_dev || opened.st_ino != named.st_ino)
        return admission_check_failed(pamh, "lock-identity", 0);
    if (lstat(KIOSK_ADMISSION_DISABLED, &barrier) == 0)
        return admission_check_failed(pamh, "removal-barrier-present", 0);
    if (errno != ENOENT)
        return admission_check_failed(pamh, "removal-barrier-lstat", errno);
    return 1;
}

static void
release_admission(pam_handle_t *pamh, void *data, int status)
{
    (void) pamh;
    (void) status;
    close(*(int *) data);
    free(data);
}

static int
acquire_admission(pam_handle_t *pamh, int fd)
{
    struct timespec start, now, pause = {0, 20000000};
    if (flock(fd, LOCK_SH | LOCK_NB) == 0)
        return 1;
    if (errno != EWOULDBLOCK && errno != EAGAIN)
        return admission_check_failed(pamh, "shared-lock", errno);
    if (clock_gettime(CLOCK_MONOTONIC, &start) != 0)
        return admission_check_failed(pamh, "shared-lock-clock", errno);
    for (;;) {
        /* Retry only contention, using the same open inode. Check the fixed
         * deadline after interrupted sleeps too; signals cannot extend it. */
        if (nanosleep(&pause, NULL) != 0 && errno != EINTR)
            return admission_check_failed(pamh, "shared-lock-wait", errno);
        if (clock_gettime(CLOCK_MONOTONIC, &now) != 0)
            return admission_check_failed(pamh, "shared-lock-clock", errno);
        if (now.tv_sec - start.tv_sec > KIOSK_ADMISSION_TIMEOUT_SECONDS ||
            (now.tv_sec - start.tv_sec == KIOSK_ADMISSION_TIMEOUT_SECONDS &&
             now.tv_nsec >= start.tv_nsec))
            return admission_check_failed(pamh, "shared-lock-timeout", ETIMEDOUT);
        if (flock(fd, LOCK_SH | LOCK_NB) == 0)
            return 1;
        if (errno != EWOULDBLOCK && errno != EAGAIN)
            return admission_check_failed(pamh, "shared-lock", errno);
    }
}

static int
admission(pam_handle_t *pamh)
{
    const void *existing = NULL;
    struct stat opened, named;
    int *fd, result, created = 0;
    result = pam_get_data(pamh, ADMISSION_DATA, &existing);
    if (result == PAM_SUCCESS && existing != NULL)
        return lock_current(pamh, *(const int *) existing) ? PAM_SUCCESS : PAM_PERM_DENIED;
    if (result != PAM_SUCCESS && result != PAM_NO_MODULE_DATA)
        return result;
    if (geteuid() != KIOSK_ADMISSION_LOCK_OWNER ||
        (uid_t) setfsuid((uid_t) -1) != KIOSK_ADMISSION_LOCK_OWNER)
        return PAM_PERM_DENIED;
    fd = malloc(sizeof(*fd));
    if (fd == NULL)
        return PAM_BUF_ERR;
    *fd = open(KIOSK_ADMISSION_LOCK, O_RDONLY | O_CREAT | O_EXCL | O_NOFOLLOW |
               O_CLOEXEC | O_NONBLOCK, 0600);
    if (*fd >= 0)
        created = 1;
    else if (errno == EEXIST) {
        *fd = open(KIOSK_ADMISSION_LOCK, O_RDONLY | O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK);
        if (*fd < 0)
            admission_check_failed(pamh, "existing-lock-open", errno);
    } else {
        admission_check_failed(pamh, "new-lock-open", errno);
    }
    /* Initialize only a proven new owned inode. Never change umask, repair an
     * existing lock or unlink it; the lifecycle uses the same named inode.
     * A shared flock needs no write access: GDM and the user-manager executor
     * can have different SELinux write authority over this shared inode. */
    if (*fd < 0)
        goto denied;
    if (created) {
        if (fstat(*fd, &opened) != 0) {
            admission_check_failed(pamh, "new-lock-fstat", errno);
            goto denied;
        }
        if (lstat(KIOSK_ADMISSION_LOCK, &named) != 0) {
            admission_check_failed(pamh, "new-lock-lstat", errno);
            goto denied;
        }
        if (!S_ISREG(opened.st_mode) || opened.st_uid != KIOSK_ADMISSION_LOCK_OWNER ||
            opened.st_nlink != 1 || opened.st_dev != named.st_dev ||
            opened.st_ino != named.st_ino) {
            admission_check_failed(pamh, "new-lock-identity", 0);
            goto denied;
        }
        if (fchmod(*fd, 0600) != 0) {
            admission_check_failed(pamh, "new-lock-chmod", errno);
            goto denied;
        }
    }
    if (!acquire_admission(pamh, *fd))
        goto denied;
    if (!lock_current(pamh, *fd))
        goto denied;
    result = pam_set_data(pamh, ADMISSION_DATA, fd, release_admission);
    if (result != PAM_SUCCESS)
        release_admission(pamh, fd, result);
    return result;

denied:
    if (*fd >= 0)
        close(*fd);
    free(fd);
    pam_syslog(pamh, LOG_WARNING, "onpc.pam kiosk admission outcome=denied stage=removal-barrier");
    return PAM_PERM_DENIED;
}

static int
kiosk_identity(pam_handle_t *pamh, const char **user, const char **service)
{
    if (pam_get_user(pamh, user, NULL) != PAM_SUCCESS || *user == NULL || **user == '\0')
        return PAM_USER_UNKNOWN;
    if (strcmp(*user, KIOSK_ACCOUNT_NAME) != 0)
        return PAM_IGNORE;
    if (pam_get_item(pamh, PAM_SERVICE, (const void **) service) != PAM_SUCCESS ||
        *service == NULL || **service == '\0')
        return PAM_SERVICE_ERR;
    /* The child-invoked login-shell route is qualified as su-l on both
     * targets. Unfamiliar graphical names still undergo account/lease checks. */
    if (strcmp(*service, "su-l") == 0)
        return PAM_PERM_DENIED;
    return admission(pamh);
}

static int
run_kiosk_check(pam_handle_t *pamh, const char *user, const char *service,
                const char *operation)
{
    char *user_env = NULL, *service_env = NULL;
    char *environment[4] = {NULL, NULL, NULL, NULL};
    char *arguments[] = {(char *) LOGIN_CHECK_PATH, (char *) operation, NULL};
    const void *lease = NULL;
    struct timespec start, now, pause = {0, 10000000};
    pid_t child, waited;
    int status;
    if (pam_get_data(pamh, ADMISSION_DATA, &lease) != PAM_SUCCESS || lease == NULL)
        return PAM_SYSTEM_ERR;
    if (asprintf(&user_env, "PAM_USER=%s", user) < 0 ||
        asprintf(&service_env, "PAM_SERVICE=%s", service) < 0) {
        free(user_env); free(service_env);
        return PAM_BUF_ERR;
    }
    environment[0] = user_env;
    environment[1] = service_env;
    environment[2] = (char *) "PATH=/usr/sbin:/usr/bin:/sbin:/bin";
    if (clock_gettime(CLOCK_MONOTONIC, &start) != 0) {
        free(user_env); free(service_env);
        return PAM_SYSTEM_ERR;
    }
    child = fork();
    if (child == 0) {
        int null_fd = open("/dev/null", O_RDWR | O_CLOEXEC);
        /* Keep the same removal lease if the caller aborts while our bounded
         * identity helper is still working. */
        if (null_fd < 0 || fcntl(*(const int *) lease, F_DUPFD, STDERR_FILENO + 1) < 0 ||
            dup2(null_fd, STDIN_FILENO) < 0 || dup2(null_fd, STDOUT_FILENO) < 0 ||
            dup2(null_fd, STDERR_FILENO) < 0)
            _exit(127);
        if (null_fd > STDERR_FILENO)
            close(null_fd);
        execve(LOGIN_CHECK_PATH, arguments, environment);
        _exit(127);
    }
    free(user_env); free(service_env);
    if (child < 0)
        return PAM_SYSTEM_ERR;
    for (;;) {
        waited = waitpid(child, &status, WNOHANG);
        if (waited == child) {
            if (!WIFEXITED(status))
                return PAM_SYSTEM_ERR;
            return WEXITSTATUS(status) == 0 ? PAM_SUCCESS :
                WEXITSTATUS(status) == 1 ? PAM_PERM_DENIED : PAM_SYSTEM_ERR;
        }
        if (waited < 0 && errno != EINTR)
            return PAM_SYSTEM_ERR;
        if (clock_gettime(CLOCK_MONOTONIC, &now) != 0 ||
            now.tv_sec - start.tv_sec > KIOSK_LOGIN_TIMEOUT_SECONDS ||
            (now.tv_sec - start.tv_sec == KIOSK_LOGIN_TIMEOUT_SECONDS && now.tv_nsec >= start.tv_nsec)) {
            /* Our unreaped fork child cannot have had its PID reused. */
            kill(child, SIGKILL);
            do { waited = waitpid(child, &status, 0); } while (waited < 0 && errno == EINTR);
            pam_syslog(pamh, LOG_ERR, "onpc.pam kiosk identity outcome=unavailable reason=timeout");
            return PAM_SYSTEM_ERR;
        }
        nanosleep(&pause, NULL);
    }
}

static void
release_fresh_account(pam_handle_t *pamh, void *data, int status)
{
    (void) pamh;
    (void) status;
    free(data);
}

static int
run_session_limit_check(pam_handle_t *pamh, const char *username, const char *service,
                        const char *operation, const uid_t *expected_uid)
{
    char *user_environment = NULL, *service_environment = NULL;
    char *desktop_environment = NULL, *type_environment = NULL;
    char uid_environment[sizeof("ONPC_PAM_UID=18446744073709551615")];
    char *environment[7] = {NULL};
    char *arguments[] = {(char *) SESSION_LIMIT_CHECK_PATH, (char *) operation, NULL};
    const char *desktop = NULL, *type = NULL;
    pid_t child, waited, parent = getpid();
    int status, count = 0;
    if (operation != NULL && strcmp(operation, "--enter") == 0) {
        /* Copy only the selected entry and its type. The native session
         * hook runs before modules that read user environment files. */
        desktop = pam_getenv(pamh, "DESKTOP_SESSION");
        type = pam_getenv(pamh, "XDG_SESSION_TYPE");
    }
    if (asprintf(&user_environment, "PAM_USER=%s", username) < 0 ||
        asprintf(&service_environment, "PAM_SERVICE=%s", service) < 0 ||
        (desktop != NULL && asprintf(&desktop_environment, "DESKTOP_SESSION=%s", desktop) < 0) ||
        (type != NULL && asprintf(&type_environment, "XDG_SESSION_TYPE=%s", type) < 0)) {
        free(user_environment);
        free(service_environment);
        free(desktop_environment);
        free(type_environment);
        return PAM_BUF_ERR;
    }
    environment[count++] = user_environment;
    environment[count++] = service_environment;
    environment[count++] = (char *) "PATH=/usr/sbin:/usr/bin:/sbin:/bin";
    if (expected_uid != NULL) {
        snprintf(uid_environment, sizeof(uid_environment), "ONPC_PAM_UID=%lu", (unsigned long) *expected_uid);
        environment[count++] = uid_environment;
    }
    if (desktop_environment != NULL)
        environment[count++] = desktop_environment;
    if (type_environment != NULL)
        environment[count] = type_environment;
    child = fork();
    if (child == 0) {
        /* Keep the entry worker's bus connection tied to the SDDM helper
         * that is holding this PAM attempt. */
        if (strcmp(service, SDDM_SERVICE) == 0 &&
            (prctl(PR_SET_PDEATHSIG, SIGKILL, 0L, 0L, 0L) != 0 || getppid() != parent))
            _exit(127);
        int null_fd = open("/dev/null", O_RDWR | O_CLOEXEC);
        if (null_fd >= 0) {
            (void) dup2(null_fd, STDIN_FILENO);
            (void) dup2(null_fd, STDOUT_FILENO);
            (void) dup2(null_fd, STDERR_FILENO);
            if (null_fd > STDERR_FILENO) close(null_fd);
        }
        execve(SESSION_LIMIT_CHECK_PATH, arguments, environment);
        _exit(127);
    }
    free(user_environment);
    free(service_environment);
    free(desktop_environment);
    free(type_environment);
    if (child < 0) return PAM_SYSTEM_ERR;
    do { waited = waitpid(child, &status, 0); } while (waited < 0 && errno == EINTR);
    if (waited < 0 || !WIFEXITED(status)) return PAM_SYSTEM_ERR;
    if (WEXITSTATUS(status) == 0) return PAM_SUCCESS;
    if (WEXITSTATUS(status) == 1) {
        /* SDDM's generic failure string omits the reason. Use the existing
         * Malcontent translation in the PAM information conversation. */
        if (operation != NULL && strcmp(service, SDDM_SERVICE) == 0)
            pam_info(pamh, dgettext("malcontent", "User ‘%s’ has no time remaining"), "[Child user]");
        return PAM_ACCT_EXPIRED;
    }
    /* The service signs in through no paired login manager. */
    if (WEXITSTATUS(status) == 3) return PAM_IGNORE;
    if (WEXITSTATUS(status) == 4 && expected_uid != NULL && strcmp(operation, "--account") == 0) {
        struct sddm_fresh_account *account = malloc(sizeof(*account) + strlen(username) + 1);
        if (account == NULL)
            return PAM_BUF_ERR;
        account->uid = *expected_uid;
        strcpy(account->username, username);
        int result = pam_set_data(pamh, SDDM_FRESH_DATA, account, release_fresh_account);
        if (result != PAM_SUCCESS)
            free(account);
        return result;
    }
    return PAM_SYSTEM_ERR;
}

PAM_EXTERN int
pam_sm_acct_mgmt(pam_handle_t *pamh, int flags, int argc, const char **argv)
{
    const char *service = NULL, *user = NULL, *runtime_max;
    const uid_t *expected_uid = NULL;
    uid_t uid;
    int result;
    (void) flags;
    if (argc == 1 && strcmp(argv[0], "kiosk") == 0) {
        result = kiosk_identity(pamh, &user, &service);
        if (result != PAM_SUCCESS)
            return result == PAM_IGNORE ? PAM_SUCCESS : result;
        if (strcmp(service, "systemd-user") == 0)
            return PAM_SUCCESS;
        result = run_kiosk_check(pamh, user, service, "--kiosk-account");
        /* Remember failure too: a previously successful account check cannot
         * authorize session opening after a later failed account check. */
        if (pam_set_data(pamh, ACCOUNT_DATA, (void *) (result == PAM_SUCCESS ? "allowed" : "denied"), NULL) != PAM_SUCCESS)
            return PAM_SYSTEM_ERR;
        return result;
    }
    if (argc != 0)
        return PAM_SERVICE_ERR;
    result = pam_get_item(pamh, PAM_SERVICE, (const void **) &service);
    if (result != PAM_SUCCESS || service == NULL || service[0] == '\0')
        return PAM_SERVICE_ERR;
    /* Only a limited child has a time policy here. polkit-1 authenticates
     * within a session (the station's Pause timer confirms as the child). */
    runtime_max = runtime_cap(pamh);
    if (strcmp(service, "polkit-1") == 0 || runtime_max == NULL)
        return PAM_SUCCESS;
    if (pam_get_user(pamh, &user, NULL) != PAM_SUCCESS || user == NULL || *user == '\0')
        return PAM_USER_UNKNOWN;
    if (strcmp(service, SDDM_SERVICE) == 0) {
        result = pam_set_data(pamh, SDDM_FRESH_DATA, NULL, NULL);
        if (result != PAM_SUCCESS)
            return result;
        const struct passwd *identity = pam_modutil_getpwnam(pamh, user);
        if (identity == NULL || strcmp(identity->pw_name, user) != 0)
            return PAM_USER_UNKNOWN;
        uid = identity->pw_uid;
        expected_uid = &uid;
    }
    /* The helper decides the route from the shared pairing table. It enters a
     * retained desktop here; a fresh session enters in the session step. */
    result = run_session_limit_check(pamh, user, service, "--account", expected_uid);
    if (result == PAM_IGNORE) {
        pam_syslog(pamh, LOG_WARNING,
                   "onpc.pam limited sign-in outcome=denied route=non-gdm service=%s", service);
        return PAM_PERM_DENIED;
    }
    if (result != PAM_SUCCESS || strcmp(runtime_max, "infinity") == 0)
        return result;
    /* Preserve Malcontent's time policy, but lock the desktop at expiry
     * rather than keep a login-time kill timer. */
    result = pam_set_data(pamh, RUNTIME_MAX_DATA, (void *) "infinity", NULL);
    pam_syslog(pamh, result == PAM_SUCCESS ? LOG_INFO : LOG_ERR,
               "onpc.pam session runtime cap outcome=%s stage=before-session status=%d",
               result == PAM_SUCCESS ? "cleared" : "failed", result);
    return result;
}

PAM_EXTERN int
pam_sm_authenticate(pam_handle_t *pamh, int flags, int argc, const char **argv)
{
    const char *username = NULL, *service = NULL;
    int result;
    (void) flags; (void) argv;
    if (argc != 0) return PAM_SERVICE_ERR;
    if (pam_get_user(pamh, &username, NULL) != PAM_SUCCESS || username == NULL || *username == '\0')
        return PAM_USER_UNKNOWN;
    if (pam_get_item(pamh, PAM_SERVICE, (const void **) &service) != PAM_SUCCESS || service == NULL || *service == '\0')
        return PAM_SERVICE_ERR;
    result = run_session_limit_check(pamh, username, service, "--authenticate", NULL);
    return result == PAM_IGNORE ? PAM_SUCCESS : result;
}

PAM_EXTERN int
pam_sm_setcred(pam_handle_t *pamh, int flags, int argc, const char **argv)
{
    (void) pamh; (void) flags; (void) argv;
    return argc == 0 ? PAM_SUCCESS : PAM_SERVICE_ERR;
}

PAM_EXTERN int
pam_sm_chauthtok(pam_handle_t *pamh, int flags, int argc, const char **argv)
{
    const char *user = NULL, *service = NULL;
    if (argc != 1 || strcmp(argv[0], "renew") != 0)
        return PAM_SERVICE_ERR;
    if (!(flags & PAM_UPDATE_AUTHTOK) || !(flags & PAM_CHANGE_EXPIRED_AUTHTOK))
        return PAM_SUCCESS;
    if (pam_get_user(pamh, &user, NULL) != PAM_SUCCESS || user == NULL || *user == '\0' ||
        pam_get_item(pamh, PAM_SERVICE, (const void **) &service) != PAM_SUCCESS ||
        service == NULL || *service == '\0')
        return PAM_SERVICE_ERR;
    /* SDDM accepts a successful password change without rerunning account.
     * The password has now changed. Requiring sign-in with it ensures a
     * limited child reaches account validation before entry or return. */
    if (run_session_limit_check(pamh, user, service, NULL, NULL) != PAM_SUCCESS) {
        pam_syslog(pamh, LOG_INFO, "onpc.pam password renewed outcome=reauthentication-required");
        return PAM_PERM_DENIED;
    }
    return PAM_SUCCESS;
}

static int
enter_desktop(pam_handle_t *pamh)
{
    const char *user = NULL, *service = NULL, *type;
    const uid_t *expected_uid = NULL;
    int result;
    /* X11 runs the child's startup files before the session command can
     * gate it. Wayland does not by itself identify that command. */
    type = pam_getenv(pamh, "XDG_SESSION_TYPE");
    if (type == NULL || strcmp(type, "wayland") != 0) {
        pam_syslog(pamh, LOG_WARNING, "onpc.pam limited sign-in outcome=denied route=%s",
                   type != NULL && strcmp(type, "x11") == 0 ? "x11" : "unverified-type");
        return PAM_SESSION_ERR;
    }
    if (pam_get_user(pamh, &user, NULL) != PAM_SUCCESS || user == NULL || *user == '\0' ||
        pam_get_item(pamh, PAM_SERVICE, (const void **) &service) != PAM_SUCCESS ||
        service == NULL || *service == '\0')
        return PAM_SESSION_ERR;
    if (strcmp(service, SDDM_SERVICE) == 0) {
        const void *fresh_account = NULL;
        if (pam_get_data(pamh, SDDM_FRESH_DATA, &fresh_account) != PAM_SUCCESS || fresh_account == NULL)
            return PAM_SESSION_ERR;
        const struct sddm_fresh_account *account = fresh_account;
        if (strcmp(account->username, user) != 0)
            return PAM_SESSION_ERR;
        expected_uid = &account->uid;
    }
    result = run_session_limit_check(pamh, user, service, "--enter", expected_uid);
    if (result != PAM_SUCCESS) {
        pam_syslog(pamh, LOG_WARNING, "onpc.pam limited sign-in outcome=denied route=entry status=%d",
                   result);
        return PAM_SESSION_ERR;
    }
    return PAM_SUCCESS;
}

PAM_EXTERN int
pam_sm_open_session(pam_handle_t *pamh, int flags, int argc, const char **argv)
{
    const char *user = NULL, *service = NULL;
    const void *checked = NULL;
    int result;
    (void) flags;
    if (argc != 1)
        return PAM_SERVICE_ERR;
    if (strcmp(argv[0], "desktop") == 0) {
        if (runtime_cap(pamh) == NULL)
            return PAM_SUCCESS;
        result = enter_desktop(pamh);
        if (result != PAM_SUCCESS)
            return result;
        return pam_set_data(pamh, DESKTOP_DATA, (void *) "allowed", NULL);
    }
    if (strcmp(argv[0], "kiosk") != 0)
        return PAM_SERVICE_ERR;
    if (runtime_cap(pamh) != NULL &&
        pam_get_data(pamh, DESKTOP_DATA, &checked) != PAM_SUCCESS) {
        result = enter_desktop(pamh);
        if (result != PAM_SUCCESS)
            return result;
    }
    result = kiosk_identity(pamh, &user, &service);
    if (result != PAM_SUCCESS) return result == PAM_IGNORE ? PAM_SUCCESS : PAM_SESSION_ERR;
    if (strcmp(service, "systemd-user") == 0) return PAM_SUCCESS;
    if (pam_get_data(pamh, ACCOUNT_DATA, &checked) != PAM_SUCCESS || checked == NULL ||
        strcmp(checked, "allowed") != 0) return PAM_SESSION_ERR;
    result = run_kiosk_check(pamh, user, service, "--kiosk-session");
    return result == PAM_SUCCESS ? PAM_SUCCESS : PAM_SESSION_ERR;
}

PAM_EXTERN int
pam_sm_close_session(pam_handle_t *pamh, int flags, int argc, const char **argv)
{
    (void) pamh; (void) flags;
    /* Retain the removal lease until pam_end, including the root executor. */
    return argc == 1 && (strcmp(argv[0], "kiosk") == 0 || strcmp(argv[0], "desktop") == 0)
        ? PAM_SUCCESS : PAM_SERVICE_ERR;
}
