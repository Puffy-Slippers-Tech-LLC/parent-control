#define _GNU_SOURCE

/* The ordinary-user time/status contract comes from
 * release 188be907c46b1cd0dabae06ac898c43e75beb05e. A child with screen-time
 * limits signs in only through a paired login manager, which the session-limit
 * helper decides from the shared table, and only to a Wayland session.
 * Kiosk dispatch checks account identity, independently of saved routing.
 * The small shared lease preserves existing package-removal ownership only. */
#include <errno.h>
#include <fcntl.h>
#include <grp.h>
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
#include <sys/un.h>
#include <sys/wait.h>
#include <syslog.h>
#include <time.h>
#include <unistd.h>

#include "plasma_locker_pam.h"

#ifndef SESSION_LIMIT_CHECK_PATH
#define SESSION_LIMIT_CHECK_PATH "/usr/libexec/oh-no-parent-control-session-limit-check"
#endif
#ifndef LOGIN_CHECK_PATH
#define LOGIN_CHECK_PATH "/usr/libexec/oh-no-parent-control-login-check"
#endif
#ifndef KIOSK_ACCOUNT_NAME
#define KIOSK_ACCOUNT_NAME "oh-no-parent-control"
#endif
#ifndef LOCKER_ADMIN_GROUP
#define LOCKER_ADMIN_GROUP "sudo"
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
#ifndef KIOSK_UID_MARKER
#define KIOSK_UID_MARKER "/var/lib/oh-no-parent-control/package-created-kiosk-uid"
#endif
#ifndef KIOSK_LOGIN_TIMEOUT_SECONDS
#define KIOSK_LOGIN_TIMEOUT_SECONDS 25
#endif
#ifndef KIOSK_ADMISSION_TIMEOUT_SECONDS
#define KIOSK_ADMISSION_TIMEOUT_SECONDS 2
#endif
#define ADMISSION_DATA "oh-no-parent-control.kiosk-admission"
#define ACCOUNT_DATA "oh-no-parent-control.kiosk-account-checked"
#define PLASMA_FRESH_DATA "oh-no-parent-control.plasma-fresh-account"
#define PLASMA_STATION_DATA "oh-no-parent-control.plasma-station"
#define PLASMA_STATION_LOCK "oh-no-parent-control.plasma-station-lock"
#define LOCKER_LOCAL_USER_DATA "oh-no-parent-control.locker-local-user"
#define SDDM_SERVICE "sddm"
#define PLASMA_LOGIN_SERVICE "plasmalogin"
#define RUNTIME_MAX_DATA "systemd.runtime_max_sec"

/* Internal result from the helper, before PAM account reconciliation ends. */
enum { FRESH_ACCOUNT = _PAM_RETURN_VALUES };

struct plasma_fresh_account {
    uid_t uid;
    const char *service;
    char username[];
};

struct plasma_station {
    uid_t uid;
    const char *service;
};

/* The Python helper owns the pairing. These services also bind their native
 * account check and PAM conversation to the attempt on this handle. */
static const char *
plasma_service(const char *service)
{
    if (strcmp(service, SDDM_SERVICE) == 0)
        return SDDM_SERVICE;
    if (strcmp(service, PLASMA_LOGIN_SERVICE) == 0)
        return PLASMA_LOGIN_SERVICE;
    return NULL;
}

/* pam_malcontent sets this data only for an account with session limits,
 * never for root: it is the "limited child" predicate. */
static const char *
runtime_cap(pam_handle_t *pamh)
{
    const void *runtime_max = NULL;
    return pam_get_data(pamh, RUNTIME_MAX_DATA, &runtime_max) == PAM_SUCCESS ? runtime_max : NULL;
}

static int
pam_diagnostic(pam_handle_t *pamh, const char *stage, const char *reason, int code)
{
    pam_syslog(pamh, code == PAM_SUCCESS ? LOG_INFO : LOG_WARNING,
               "onpc.pam diagnostic stage=%s reason=%s code=%d", stage, reason, code);
    return code;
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
        return pam_diagnostic(pamh, "identity", "user-unavailable", PAM_USER_UNKNOWN);
    if (strcmp(*user, KIOSK_ACCOUNT_NAME) != 0)
        return PAM_IGNORE;
    if (pam_get_item(pamh, PAM_SERVICE, (const void **) service) != PAM_SUCCESS ||
        *service == NULL || **service == '\0')
        return pam_diagnostic(pamh, "identity", "service-unavailable", PAM_SERVICE_ERR);
    /* The child-invoked login-shell route is qualified as su-l on both
     * targets. Unfamiliar graphical names still undergo account/lease checks. */
    if (strcmp(*service, "su-l") == 0 || strcmp(*service, "sddm-autologin") == 0 ||
        strcmp(*service, "plasmalogin-autologin") == 0)
        return PAM_PERM_DENIED;
    return PAM_SUCCESS;
}

static int
run_kiosk_check(pam_handle_t *pamh, const char *user, const char *service,
                const char *operation, const uid_t *expected_uid)
{
    char *user_env = NULL, *service_env = NULL, *desktop_env = NULL;
    char uid_env[sizeof("ONPC_PAM_UID=18446744073709551615")];
    char *environment[7] = {NULL};
    char *arguments[] = {(char *) LOGIN_CHECK_PATH, (char *) operation, NULL};
    const void *lease = NULL;
    struct timespec start, now, pause = {0, 10000000};
    pid_t child, waited;
    int status;
    if (pam_get_data(pamh, ADMISSION_DATA, &lease) != PAM_SUCCESS || lease == NULL)
        return PAM_SYSTEM_ERR;
    const char *desktop = expected_uid != NULL && strcmp(operation, "--kiosk-session") == 0 ?
        pam_getenv(pamh, "DESKTOP_SESSION") : NULL;
    if (asprintf(&user_env, "PAM_USER=%s", user) < 0 ||
        asprintf(&service_env, "PAM_SERVICE=%s", service) < 0 ||
        (desktop != NULL && asprintf(&desktop_env, "DESKTOP_SESSION=%s", desktop) < 0)) {
        free(user_env); free(service_env); free(desktop_env);
        return PAM_BUF_ERR;
    }
    environment[0] = user_env;
    environment[1] = service_env;
    environment[2] = (char *) "PATH=/usr/sbin:/usr/bin:/sbin:/bin";
    if (expected_uid != NULL) {
        snprintf(uid_env, sizeof(uid_env), "ONPC_PAM_UID=%lu", (unsigned long) *expected_uid);
        environment[3] = uid_env;
        if (desktop_env != NULL) {
            environment[4] = (char *) "XDG_SESSION_TYPE=wayland";
            environment[5] = desktop_env;
        }
    }
    if (clock_gettime(CLOCK_MONOTONIC, &start) != 0) {
        free(user_env); free(service_env); free(desktop_env);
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
    free(user_env); free(service_env); free(desktop_env);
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
release_account(pam_handle_t *pamh, void *data, int status)
{
    (void) pamh;
    (void) status;
    free(data);
}

static int
clear_fresh_account(pam_handle_t *pamh)
{
    const void *account = NULL;
    int result = pam_get_data(pamh, PLASMA_FRESH_DATA, &account);
    if (result == PAM_NO_MODULE_DATA)
        return PAM_SUCCESS;
    if (result != PAM_SUCCESS)
        return pam_diagnostic(pamh, "fresh-account", "read-failed", result);
    if (account == NULL)
        return result;
    result = pam_set_data(pamh, PLASMA_FRESH_DATA, NULL, NULL);
    return pam_diagnostic(pamh, "fresh-account",
                          result == PAM_SUCCESS ? "proof-cleared" : "clear-failed", result);
}

static int
remember_fresh_account(pam_handle_t *pamh, const char *user, const char *service, uid_t uid)
{
    struct plasma_fresh_account *account = malloc(sizeof(*account) + strlen(user) + 1);
    if (account == NULL)
        return pam_diagnostic(pamh, "fresh-account", "allocation-failed", PAM_BUF_ERR);
    account->uid = uid;
    account->service = service;
    strcpy(account->username, user);
    int result = pam_set_data(pamh, PLASMA_FRESH_DATA, account, release_account);
    if (result != PAM_SUCCESS) {
        free(account);
        return pam_diagnostic(pamh, "fresh-account", "store-failed", result);
    }
    return result;
}

static int
station_uid(uid_t *uid)
{
    struct passwd account, *found;
    char buffer[16384];
    if (getpwnam_r(KIOSK_ACCOUNT_NAME, &account, buffer, sizeof(buffer), &found) != 0 ||
        found == NULL || strcmp(account.pw_name, KIOSK_ACCOUNT_NAME) != 0 || account.pw_uid == 0)
        return 0;
    *uid = account.pw_uid;
    return 1;
}

static int
clear_station_account(pam_handle_t *pamh, struct plasma_station *previous)
{
    const void *data = NULL;
    int result = pam_get_data(pamh, PLASMA_STATION_DATA, &data);
    if (result == PAM_NO_MODULE_DATA || (result == PAM_SUCCESS && data == NULL))
        return PAM_SUCCESS;
    if (result == PAM_SUCCESS) {
        if (previous != NULL)
            *previous = *(const struct plasma_station *) data;
        result = pam_set_data(pamh, PLASMA_STATION_DATA, NULL, NULL);
    }
    return pam_diagnostic(pamh, "station-account",
                          result == PAM_SUCCESS ? "proof-cleared" : "clear-failed", result);
}

static int
station_lock_current(int fd)
{
    struct stat opened, named;
    return fstat(fd, &opened) == 0 && lstat(KIOSK_UID_MARKER, &named) == 0 &&
        S_ISREG(opened.st_mode) && opened.st_uid == KIOSK_ADMISSION_LOCK_OWNER &&
        (opened.st_mode & 07777) == 0600 && opened.st_nlink == 1 &&
        opened.st_dev == named.st_dev && opened.st_ino == named.st_ino;
}

static int
station_lock(pam_handle_t *pamh)
{
    const void *stored = NULL;
    int result = pam_get_data(pamh, PLASMA_STATION_LOCK, &stored);
    if (result == PAM_SUCCESS && stored != NULL)
        return station_lock_current(*(const int *) stored) ? PAM_SUCCESS : PAM_PERM_DENIED;
    if (result != PAM_NO_MODULE_DATA && result != PAM_SUCCESS)
        return result;
    /* Lifecycle cannot update the UID marker while this handle holds the
     * shared admission lease. Lock the private marker to serialize Plasma
     * station attempts until logind has registered the winning session. */
    int *fd = malloc(sizeof(*fd));
    if (fd == NULL)
        return PAM_BUF_ERR;
    *fd = open(KIOSK_UID_MARKER, O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC);
    if (*fd < 0 || flock(*fd, LOCK_EX | LOCK_NB) != 0 || !station_lock_current(*fd)) {
        if (*fd >= 0)
            close(*fd);
        free(fd);
        return pam_diagnostic(pamh, "station-account", "exclusive-admission-unavailable", PAM_PERM_DENIED);
    }
    result = pam_set_data(pamh, PLASMA_STATION_LOCK, fd, release_admission);
    if (result != PAM_SUCCESS)
        release_admission(pamh, fd, result);
    return result;
}

static int
check_plasma_station_account(pam_handle_t *pamh, const char *user, const char *service)
{
    uid_t uid;
    if (!station_uid(&uid))
        return PAM_PERM_DENIED;
    int result = station_lock(pamh);
    if (result != PAM_SUCCESS)
        return result;
    const char *paired_service = plasma_service(service);
    result = run_kiosk_check(pamh, user, paired_service, "--kiosk-account", &uid);
    if (result != PAM_SUCCESS)
        return pam_diagnostic(pamh, "station-account", "verification-failed", result);
    struct plasma_station *station = malloc(sizeof(*station));
    if (station == NULL)
        return PAM_BUF_ERR;
    *station = (struct plasma_station) {.uid = uid, .service = paired_service};
    result = pam_set_data(pamh, PLASMA_STATION_DATA, station, release_account);
    if (result != PAM_SUCCESS)
        free(station);
    return result;
}

static int
open_plasma_station(pam_handle_t *pamh, const struct plasma_station *station,
                    const char *user, const char *service)
{
    const void *lease = NULL, *lock = NULL;
    uid_t uid;
    const char *type = pam_getenv(pamh, "XDG_SESSION_TYPE");
    const char *class = pam_getenv(pamh, "XDG_SESSION_CLASS");
    if (station->service == NULL)
        return pam_diagnostic(pamh, "station-session", "proof-missing", PAM_SESSION_ERR);
    if (!station_uid(&uid) || uid != station->uid ||
        pam_get_data(pamh, ADMISSION_DATA, &lease) != PAM_SUCCESS || lease == NULL ||
        !lock_current(pamh, *(const int *) lease) ||
        pam_get_data(pamh, PLASMA_STATION_LOCK, &lock) != PAM_SUCCESS || lock == NULL ||
        !station_lock_current(*(const int *) lock))
        return pam_diagnostic(pamh, "station-session", "verification-failed", PAM_SESSION_ERR);
    if (type == NULL || strcmp(type, "wayland") != 0 || class == NULL || strcmp(class, "user") != 0)
        return pam_diagnostic(pamh, "station-session", "invalid-session-metadata", PAM_SESSION_ERR);
    if (run_kiosk_check(pamh, user, service, "--kiosk-session", &uid) != PAM_SUCCESS)
        return pam_diagnostic(pamh, "station-session", "verification-failed", PAM_SESSION_ERR);

    /* The greeter passed the selected entry's metadata. Register and start the
     * actual station instead. This hook precedes pam_systemd. */
    if (pam_putenv(pamh, "DESKTOP_SESSION=oh-no-parent-control") != PAM_SUCCESS ||
        pam_putenv(pamh, "XDG_SESSION_DESKTOP=oh-no-parent-control") != PAM_SUCCESS ||
        pam_putenv(pamh, "XDG_CURRENT_DESKTOP=GNOME-Kiosk:GNOME") != PAM_SUCCESS)
        return pam_diagnostic(pamh, "station-session", "environment-failed", PAM_SESSION_ERR);
    return PAM_SUCCESS;
}

/* Show Malcontent's translated reason in the PAM information conversation.
 * Like Malcontent, name the child by the account's full name (the first GECOS
 * field), or by the username without one. SDDM also logs this message, so
 * diagnostics never copy its journal. They project exact reviewed lines only. */
static void
explain_no_time(pam_handle_t *pamh, const char *username)
{
    const struct passwd *account = pam_modutil_getpwnam(pamh, username);
    const char *gecos = account != NULL && account->pw_gecos != NULL ? account->pw_gecos : "";
    char *full_name = strndup(gecos, strcspn(gecos, ","));
    pam_info(pamh, dgettext("malcontent", "User ‘%s’ has no time remaining"),
             full_name != NULL && *full_name != '\0' ? full_name : username);
    free(full_name);
}

static int
session_helper_failed(pam_handle_t *pamh, const char *operation, const char *reason,
                      int code, int result)
{
    pam_diagnostic(pamh, "session-helper", reason, code);
    if (operation != NULL)
        pam_syslog(pamh, LOG_WARNING, "onpc.pam limited sign-in outcome=denied route=helper-failed");
    return result;
}

static int
run_session_limit_check(pam_handle_t *pamh, const char *username, const char *service,
                        const char *operation, const uid_t *expected_uid)
{
    char *user_environment = NULL, *service_environment = NULL;
    char *desktop_environment = NULL, *type_environment = NULL;
    char uid_environment[sizeof("ONPC_PAM_UID=18446744073709551615")];
    char pid_environment[sizeof("ONPC_PAM_PID=-2147483648")];
    char *environment[8] = {NULL};
    char *arguments[] = {(char *) SESSION_LIMIT_CHECK_PATH, (char *) operation, NULL};
    const char *desktop = NULL, *type = NULL;
    const char *plasma = plasma_service(service);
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
        int error = errno;
        free(user_environment);
        free(service_environment);
        free(desktop_environment);
        free(type_environment);
        return session_helper_failed(pamh, operation, "environment-failed", error, PAM_BUF_ERR);
    }
    environment[count++] = user_environment;
    environment[count++] = service_environment;
    environment[count++] = (char *) "PATH=/usr/sbin:/usr/bin:/sbin:/bin";
    if (expected_uid != NULL) {
        snprintf(uid_environment, sizeof(uid_environment), "ONPC_PAM_UID=%lu", (unsigned long) *expected_uid);
        environment[count++] = uid_environment;
    }
    if (plasma != NULL) {
        snprintf(pid_environment, sizeof(pid_environment), "ONPC_PAM_PID=%ld", (long) parent);
        environment[count++] = pid_environment;
    }
    if (desktop_environment != NULL)
        environment[count++] = desktop_environment;
    if (type_environment != NULL)
        environment[count++] = type_environment;
    child = fork();
    if (child == 0) {
        /* Keep the entry worker's bus connection tied to the Plasma helper
         * that is holding this PAM attempt. */
        if (plasma != NULL &&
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
    int fork_error = errno;
    free(user_environment);
    free(service_environment);
    free(desktop_environment);
    free(type_environment);
    if (child < 0)
        return session_helper_failed(pamh, operation, "fork-failed", fork_error, PAM_SYSTEM_ERR);
    do { waited = waitpid(child, &status, 0); } while (waited < 0 && errno == EINTR);
    if (waited < 0)
        return session_helper_failed(pamh, operation, "wait-failed", errno, PAM_SYSTEM_ERR);
    if (WIFSIGNALED(status))
        return session_helper_failed(pamh, operation, "signalled", WTERMSIG(status), PAM_SYSTEM_ERR);
    const int code = WIFEXITED(status) ? WEXITSTATUS(status) : 127;
    if (code == 0) return PAM_SUCCESS;
    if (code == 1 && operation == NULL)
        return PAM_ACCT_EXPIRED;  /* The no-argument check could not confirm an exemption. */
    if (code == 6 && operation != NULL) {
        /* Exit 1 from an admission step can be a Python startup failure. */
        if (plasma != NULL)
            explain_no_time(pamh, username);
        return PAM_ACCT_EXPIRED;
    }
    /* The service signs in through no paired login manager. */
    if (code == 3) return PAM_IGNORE;
    if (code == 4 && plasma != NULL && expected_uid != NULL &&
        operation != NULL && strcmp(operation, "--account") == 0)
        return FRESH_ACCOUNT;
    /* This route is unsupported for a limited child. */
    if (code == 5) return PAM_PERM_DENIED;
    /* Named steps using exit 2 already logged the reason they could not check. */
    if (code == 2 && operation != NULL)
        return PAM_SYSTEM_ERR;
    return session_helper_failed(pamh, operation, code == 127 ? "launch-failed" : "unexpected-exit",
                                 code, PAM_SYSTEM_ERR);
}

/* The marker is set on a new PAM handle by the socket-activated root worker.
 * The unprivileged locker cannot use it to skip the authentication hook or
 * the account policy, even if it sets its own PAM environment. */
static int
locker_inner(pam_handle_t *pamh, const char *service, const char *expected)
{
    const char *marker = pam_getenv(pamh, LOCKER_INNER_ENV);
    return getuid() == LOCKER_AUTHORITY_UID && geteuid() == LOCKER_AUTHORITY_UID &&
        locker_factor(service) >= 0 && marker != NULL && strcmp(marker, expected) == 0;
}

static int
locker_administrator(const char *user, gid_t primary_group)
{
    /* PAM's group wrappers cache results on the handle. This lookup must see
     * a role change since the start of the same authentication conversation. */
    struct group group, *found = NULL;
    char buffer[16384];
    if (getgrnam_r(LOCKER_ADMIN_GROUP, &group, buffer, sizeof(buffer), &found) != 0 || found == NULL)
        return 0;
    if (primary_group == group.gr_gid)
        return 1;
    for (char **member = group.gr_mem; member != NULL && *member != NULL; member++) {
        if (strcmp(*member, user) == 0)
            return 1;
    }
    return 0;
}

static int
locker_unrestricted(pam_handle_t *pamh, const char *user, const char *service,
                    uid_t uid, gid_t primary_group)
{
    return uid == 0 || strcmp(user, KIOSK_ACCOUNT_NAME) == 0 ||
        locker_administrator(user, primary_group) ||
        run_session_limit_check(pamh, user, service, NULL, NULL) == PAM_SUCCESS;
}

static int
locker_local_user(pam_handle_t *pamh, const char *user)
{
    const void *original = NULL;
    return pam_get_data(pamh, LOCKER_LOCAL_USER_DATA, &original) == PAM_SUCCESS &&
        original != NULL && strcmp(original, user) == 0;
}

static int
locker_verify_exemption(pam_handle_t *pamh, const char *user, const char *service, const char *stage)
{
    uid_t uid = getuid();
    gid_t primary_group;
    if (geteuid() != uid || !locker_identity(uid, user, &primary_group))
        return pam_diagnostic(pamh, stage, "identity-unverified", PAM_USER_UNKNOWN);
    if (!locker_unrestricted(pamh, user, service, uid, primary_group))
        return pam_diagnostic(pamh, stage, "exemption-unconfirmed", PAM_PERM_DENIED);
    if (!locker_account_matches(uid, user))
        return pam_diagnostic(pamh, stage, "identity-changed", PAM_USER_UNKNOWN);
    return PAM_IGNORE;
}

static int
locker_common_authenticate(pam_handle_t *pamh, const char *user, const char *service)
{
    /* The root worker checks policy after native PAM. For a wrapped local
     * exemption, locker-finish rechecks it after native authentication. */
    if (locker_inner(pamh, service, LOCKER_INNER_NATIVE) || locker_local_user(pamh, user))
        return PAM_IGNORE;

    /* KScreenLocker has no account step. The prepared Fedora profile calls
     * this again after native prompts to recheck an unwrapped exemption. */
    return locker_verify_exemption(pamh, user, service, "locker-common");
}

static int
locker_finish(pam_handle_t *pamh, const char *user, const char *service)
{
    if (locker_factor(service) < 0)
        return pam_diagnostic(pamh, "locker-finish", "unsupported-service", PAM_SERVICE_ERR);
    if (locker_inner(pamh, service, LOCKER_INNER_NATIVE)) {
        int result = pam_putenv(pamh, LOCKER_INNER_ENV "=" LOCKER_INNER_REACHED);
        return result == PAM_SUCCESS ? PAM_IGNORE :
            pam_diagnostic(pamh, "locker-finish", "inner-state-failed", result);
    }

    if (!locker_local_user(pamh, user))
        return pam_diagnostic(pamh, "locker-finish", "attempt-mismatch", PAM_USER_UNKNOWN);
    return locker_verify_exemption(pamh, user, service, "locker-finish");
}

static int
locker_converse(pam_handle_t *pamh, int fd, const struct locker_packet *packet)
{
    const struct pam_conv *conversation = NULL;
    if (pam_get_item(pamh, PAM_CONV, (const void **) &conversation) != PAM_SUCCESS ||
        conversation == NULL || conversation->conv == NULL)
        return PAM_CONV_ERR;
    struct pam_message message = {packet->kind, (const char *) packet->data};
    const struct pam_message *messages[] = {&message};
    struct pam_response *response = NULL;
    int result = conversation->conv(1, messages, &response, conversation->appdata_ptr);
    const int prompt = packet->kind == PAM_PROMPT_ECHO_OFF || packet->kind == PAM_PROMPT_ECHO_ON;
    char *text = response != NULL ? response->resp : NULL;
    if (result == PAM_SUCCESS && (prompt ? text != NULL && response->resp_retcode == 0 : text == NULL)) {
        size_t size = text != NULL ? strnlen(text, LOCKER_TEXT_MAX + 1) : 0;
        /* Refuse an oversized answer. A native prompt can also outlive a worker
         * that was stopped: never reuse its answer for a fresh attempt. */
        if (size > LOCKER_TEXT_MAX)
            result = PAM_CONV_ERR;
        else if (!locker_send(fd, LOCKER_RESPONSE, text, size))
            result = PAM_SYSTEM_ERR;
    } else {
        result = PAM_CONV_ERR;
    }
    if (text != NULL) {
        explicit_bzero(text, strlen(text));
        free(text);
    }
    free(response);
    return result;
}

static int
locker_authenticate(pam_handle_t *pamh, const char *user, const char *service)
{
    int factor = locker_factor(service);
    if (factor < 0)
        return PAM_SERVICE_ERR;
    if (locker_inner(pamh, service, LOCKER_INNER_START)) {
        int result = pam_putenv(pamh, LOCKER_INNER_ENV "=" LOCKER_INNER_NATIVE);
        return result == PAM_SUCCESS ? PAM_IGNORE : result;
    }

    int result = pam_set_data(pamh, LOCKER_LOCAL_USER_DATA, NULL, NULL);
    if (result != PAM_SUCCESS)
        return result;
    uid_t uid = getuid();
    gid_t primary_group;
    if (geteuid() != uid || !locker_identity(uid, user, &primary_group))
        return PAM_USER_UNKNOWN;
    if (locker_unrestricted(pamh, user, service, uid, primary_group)) {
        char *original = strdup(user);
        if (original == NULL)
            return PAM_BUF_ERR;
        result = pam_set_data(pamh, LOCKER_LOCAL_USER_DATA, original, release_account);
        if (result != PAM_SUCCESS)
            free(original);
        return result == PAM_SUCCESS ? PAM_IGNORE : result;
    }

    char *expected_user = strdup(user);
    if (expected_user == NULL)
        return PAM_BUF_ERR;

    /* The worker derives the canonical name from its kernel-authenticated
     * peer UID. The client sends only the native factor and PAM responses. */
    struct sockaddr_un address = {.sun_family = AF_UNIX, .sun_path = LOCKER_SOCKET_PATH};
    int fd = socket(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
    if (fd < 0) {
        free(expected_user);
        return PAM_SYSTEM_ERR;
    }
    struct ucred peer;
    socklen_t size = sizeof(peer);
    int answered = 0;
    result = PAM_SYSTEM_ERR;
    if (connect(fd, (const struct sockaddr *) &address, sizeof(address)) != 0 ||
        getsockopt(fd, SOL_SOCKET, SO_PEERCRED, &peer, &size) != 0 || size != sizeof(peer) ||
        peer.uid != LOCKER_AUTHORITY_UID || !locker_send(fd, (unsigned char) factor, NULL, 0))
        goto done;

    for (;;) {
        struct locker_packet packet;
        int length = locker_receive(fd, -1, -1, &packet);
        if (length == 1 && packet.kind == LOCKER_RESULT && packet.data[0] < _PAM_RETURN_VALUES &&
            packet.data[0] != PAM_IGNORE) {
            result = packet.data[0];
            answered = 1;
            break;
        }
        if (length == 0 && packet.kind == LOCKER_EXHAUSTED) {
            explain_no_time(pamh, expected_user);
            result = PAM_ACCT_EXPIRED;
            answered = 1;
            break;
        }
        if (length < 0 || packet.kind < PAM_PROMPT_ECHO_OFF || packet.kind > PAM_TEXT_INFO ||
            memchr(packet.data, '\0', length) != NULL)
            break;
        result = locker_converse(pamh, fd, &packet);
        if (result != PAM_SUCCESS)
            break;
        result = PAM_SYSTEM_ERR;
    }

done:
    if (result == PAM_SYSTEM_ERR && !answered)  /* The worker never started or ended early. */
        pam_syslog(pamh, LOG_WARNING, "onpc.plasma-locker outcome=interrupted");
    close(fd);
    const char *authenticated = NULL;
    if (result == PAM_SUCCESS &&
        (pam_get_item(pamh, PAM_USER, (const void **) &authenticated) != PAM_SUCCESS ||
         authenticated == NULL || strcmp(expected_user, authenticated) != 0 ||
         !locker_account_matches(uid, expected_user)))
        result = PAM_USER_UNKNOWN;
    free(expected_user);
    return result;
}

PAM_EXTERN int
pam_sm_acct_mgmt(pam_handle_t *pamh, int flags, int argc, const char **argv)
{
    const char *service = NULL, *user = NULL, *runtime_max;
    const uid_t *expected_uid = NULL;
    uid_t uid;
    int result;
    (void) flags;
    if (argc == 1 && strcmp(argv[0], "locker-inner") == 0) {
        result = pam_get_item(pamh, PAM_SERVICE, (const void **) &service);
        return result == PAM_SUCCESS && locker_inner(pamh, service, LOCKER_INNER_REACHED) ? PAM_SUCCESS : PAM_IGNORE;
    }
    if (argc == 1 && strcmp(argv[0], "kiosk") == 0) {
        struct plasma_station previous = {0};
        result = clear_station_account(pamh, &previous);
        if (result != PAM_SUCCESS)
            return result;
        result = kiosk_identity(pamh, &user, &service);
        if (previous.service != NULL && (result != PAM_SUCCESS || strcmp(service, previous.service) != 0))
            return pam_diagnostic(pamh, "station-account", "proof-mismatch", PAM_PERM_DENIED);
        if (result != PAM_SUCCESS)
            return result == PAM_IGNORE ? PAM_SUCCESS : result;
        result = admission(pamh);
        if (result != PAM_SUCCESS)
            return result;
        if (plasma_service(service) != NULL)
            return check_plasma_station_account(pamh, user, service);
        if (strcmp(service, "systemd-user") == 0)
            return PAM_SUCCESS;
        result = run_kiosk_check(pamh, user, service, "--kiosk-account", NULL);
        /* Remember failure too: a previously successful account check cannot
         * authorize session opening after a later failed account check. */
        if (pam_set_data(pamh, ACCOUNT_DATA, (void *) (result == PAM_SUCCESS ? "allowed" : "denied"), NULL) != PAM_SUCCESS)
            return PAM_SYSTEM_ERR;
        return result;
    }
    result = pam_get_item(pamh, PAM_SERVICE, (const void **) &service);
    if (result != PAM_SUCCESS || service == NULL || service[0] == '\0')
        return pam_diagnostic(pamh, "account", "service-unavailable", PAM_SERVICE_ERR);
    const char *plasma = plasma_service(service);
    if (argc == 1 && strcmp(argv[0], "reset") == 0) {
        if (plasma == NULL)
            return PAM_IGNORE;
        /* Native policy can stop before the ordinary account hook. Clear
         * both proofs before that happens on a reused PAM handle. */
        result = clear_station_account(pamh, NULL);
        if (result != PAM_SUCCESS)
            return result;
        result = clear_fresh_account(pamh);
        return result == PAM_SUCCESS ? PAM_IGNORE : result;
    }
    if (argc != 0)
        return PAM_SERVICE_ERR;
    result = clear_fresh_account(pamh);
    if (result != PAM_SUCCESS)
        return result;
    /* Only a limited child has a time policy here. polkit-1 authenticates
     * within a session (the station's Pause timer confirms as the child). */
    runtime_max = runtime_cap(pamh);
    if (strcmp(service, "polkit-1") == 0 || runtime_max == NULL)
        return PAM_SUCCESS;
    if (pam_get_user(pamh, &user, NULL) != PAM_SUCCESS || user == NULL || *user == '\0')
        return pam_diagnostic(pamh, "account", "user-unavailable", PAM_USER_UNKNOWN);
    if (plasma != NULL) {
        const struct passwd *identity = pam_modutil_getpwnam(pamh, user);
        if (identity == NULL || strcmp(identity->pw_name, user) != 0)
            return pam_diagnostic(pamh, "account", "identity-unverified", PAM_USER_UNKNOWN);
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
    if (result != PAM_SUCCESS && result != FRESH_ACCOUNT)
        return result;
    /* Preserve Malcontent's time policy, but lock the desktop at expiry
     * rather than keep a login-time kill timer. */
    if (strcmp(runtime_max, "infinity") != 0) {
        int cap_result = pam_set_data(pamh, RUNTIME_MAX_DATA, (void *) "infinity", NULL);
        pam_syslog(pamh, cap_result == PAM_SUCCESS ? LOG_INFO : LOG_ERR,
                   "onpc.pam session runtime cap outcome=%s stage=before-session status=%d",
                   cap_result == PAM_SUCCESS ? "cleared" : "failed", cap_result);
        if (cap_result != PAM_SUCCESS)
            return cap_result;
    }
    if (result == FRESH_ACCOUNT)
        return expected_uid != NULL ? remember_fresh_account(pamh, user, plasma, uid) :
            pam_diagnostic(pamh, "fresh-account", "identity-unverified", PAM_SYSTEM_ERR);
    return PAM_SUCCESS;
}

PAM_EXTERN int
pam_sm_authenticate(pam_handle_t *pamh, int flags, int argc, const char **argv)
{
    const char *username = NULL, *service = NULL;
    int result;
    (void) flags;
    int locker_post = argc == 1 && strcmp(argv[0], "locker-finish") == 0;
    if (argc != 0 && !locker_post && (argc != 1 || strcmp(argv[0], "locker") != 0)) return PAM_SERVICE_ERR;
    result = locker_post ? pam_get_item(pamh, PAM_USER, (const void **) &username) :
        pam_get_user(pamh, &username, NULL);
    if (result != PAM_SUCCESS || username == NULL || *username == '\0')
        return PAM_USER_UNKNOWN;
    if (pam_get_item(pamh, PAM_SERVICE, (const void **) &service) != PAM_SUCCESS || service == NULL || *service == '\0')
        return PAM_SERVICE_ERR;
    if (locker_post)
        return locker_finish(pamh, username, service);
    if (argc == 1)
        return locker_authenticate(pamh, username, service);
    if (locker_factor(service) >= 0)
        return locker_common_authenticate(pamh, username, service);
    result = run_session_limit_check(pamh, username, service, "--authenticate", NULL);
    return result == PAM_IGNORE ? PAM_SUCCESS : result;
}

PAM_EXTERN int
pam_sm_setcred(pam_handle_t *pamh, int flags, int argc, const char **argv)
{
    (void) pamh;
    (void) flags;
    if (argc == 1 && (strcmp(argv[0], "locker") == 0 || strcmp(argv[0], "locker-finish") == 0))
        return PAM_IGNORE;  /* Native PAM owns credential refresh on both paths. */
    return argc == 0 ? PAM_SUCCESS : PAM_SERVICE_ERR;
}

PAM_EXTERN int
pam_sm_chauthtok(pam_handle_t *pamh, int flags, int argc, const char **argv)
{
    const char *user = NULL, *service = NULL;
    if (argc != 1 || strcmp(argv[0], "renew") != 0)
        return PAM_SERVICE_ERR;
    int result = clear_fresh_account(pamh);
    if (result != PAM_SUCCESS)
        return result;
    result = clear_station_account(pamh, NULL);
    if (result != PAM_SUCCESS)
        return result;
    if (!(flags & PAM_UPDATE_AUTHTOK) || !(flags & PAM_CHANGE_EXPIRED_AUTHTOK))
        return PAM_SUCCESS;
    if (pam_get_user(pamh, &user, NULL) != PAM_SUCCESS || user == NULL || *user == '\0' ||
        pam_get_item(pamh, PAM_SERVICE, (const void **) &service) != PAM_SUCCESS ||
        service == NULL || *service == '\0')
        return PAM_SERVICE_ERR;
    /* UID 0 remains a recovery account even without the distro's admin group. */
    struct passwd account, *identity = NULL;
    char buffer[16384];
    if (getpwnam_r(user, &account, buffer, sizeof(buffer), &identity) == 0 &&
        identity != NULL && identity->pw_uid == 0 && strcmp(identity->pw_name, user) == 0)
        return PAM_SUCCESS;
    /* Both Plasma managers accept a successful password change without
     * rerunning account. Require a limited child to sign in again with the
     * new password before desktop entry or return. */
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
    const void *fresh_account = NULL;
    uid_t uid;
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
        return pam_diagnostic(pamh, "entry", "identity-unavailable", PAM_SESSION_ERR);
    result = pam_get_data(pamh, PLASMA_FRESH_DATA, &fresh_account);
    if (result == PAM_SUCCESS && fresh_account != NULL) {
        const struct plasma_fresh_account *account = fresh_account;
        if (strcmp(account->service, service) != 0 || strcmp(account->username, user) != 0)
            return pam_diagnostic(pamh, "fresh-account", "mismatch", PAM_SESSION_ERR);
        uid = account->uid;
        expected_uid = &uid;
        /* Consume this account proof before doing work that can spend time. */
        result = pam_set_data(pamh, PLASMA_FRESH_DATA, NULL, NULL);
        if (result != PAM_SUCCESS) {
            pam_diagnostic(pamh, "fresh-account", "consume-failed", result);
            return PAM_SESSION_ERR;
        }
    } else if (plasma_service(service) != NULL) {
        if (result == PAM_SUCCESS || result == PAM_NO_MODULE_DATA)
            pam_diagnostic(pamh, "fresh-account", "missing", PAM_SESSION_ERR);
        else
            pam_diagnostic(pamh, "fresh-account", "read-failed", result);
        return PAM_SESSION_ERR;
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
    struct plasma_station previous = {0};
    int result;
    (void) flags;
    if (argc != 1 || strcmp(argv[0], "kiosk") != 0)
        return PAM_SERVICE_ERR;
    result = clear_station_account(pamh, &previous);
    if (result != PAM_SUCCESS)
        return PAM_SESSION_ERR;
    result = kiosk_identity(pamh, &user, &service);
    if (previous.service != NULL && (result != PAM_SUCCESS || strcmp(service, previous.service) != 0))
        return pam_diagnostic(pamh, "station-session", "proof-mismatch", PAM_SESSION_ERR);
    if (result == PAM_IGNORE)
        return runtime_cap(pamh) != NULL ? enter_desktop(pamh) : PAM_SUCCESS;
    if (result != PAM_SUCCESS)
        return PAM_SESSION_ERR;
    if (plasma_service(service) != NULL)
        return open_plasma_station(pamh, &previous, user, service);
    if (admission(pamh) != PAM_SUCCESS)
        return PAM_SESSION_ERR;
    if (strcmp(service, "systemd-user") == 0) return PAM_SUCCESS;
    if (pam_get_data(pamh, ACCOUNT_DATA, &checked) != PAM_SUCCESS || checked == NULL ||
        strcmp(checked, "allowed") != 0) return PAM_SESSION_ERR;
    result = run_kiosk_check(pamh, user, service, "--kiosk-session", NULL);
    return result == PAM_SUCCESS ? PAM_SUCCESS : PAM_SESSION_ERR;
}

PAM_EXTERN int
pam_sm_close_session(pam_handle_t *pamh, int flags, int argc, const char **argv)
{
    (void) pamh; (void) flags;
    /* Retain the removal lease until pam_end, including the root executor. */
    return argc == 1 && strcmp(argv[0], "kiosk") == 0 ? PAM_SUCCESS : PAM_SERVICE_ERR;
}
