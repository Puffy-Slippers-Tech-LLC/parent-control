/* Private protocol between the PAM module and the socket-activated PAM worker. */
#ifndef ONPC_PLASMA_LOCKER_PAM_H
#define ONPC_PLASMA_LOCKER_PAM_H

#include <errno.h>
#include <poll.h>
#include <pwd.h>
#include <stdint.h>
#include <string.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>

#ifndef LOCKER_SOCKET_PATH
#define LOCKER_SOCKET_PATH "/run/oh-no-parent-control-plasma-locker.sock"
#endif
#ifndef LOCKER_AUTHORITY_UID
#define LOCKER_AUTHORITY_UID 0
#endif
#define LOCKER_INNER_ENV "ONPC_PLASMA_LOCKER_INNER"
#define LOCKER_INNER_START "authenticate"
#define LOCKER_INNER_NATIVE "native"
#define LOCKER_INNER_REACHED "account"
#ifndef LOCKER_ATTEMPT_MS
#define LOCKER_ATTEMPT_MS 300000
#endif

static const char *const locker_services[] = {"kde", "kde-fingerprint", "kde-smartcard"};
#define LOCKER_SERVICE_COUNT (sizeof(locker_services) / sizeof(locker_services[0]))

/* The service is selected by one enum byte. PAM message types 1–4 keep their
 * native meanings. Each message receives a response (empty for notices). */
enum { LOCKER_RESPONSE = 5, LOCKER_RESULT, LOCKER_EXHAUSTED };
enum { LOCKER_READY = 'R', LOCKER_AUTHENTICATED = 'P', LOCKER_ALLOWED = 'A', LOCKER_DENIED = 'D' };
#define LOCKER_TEXT_MAX 4096

struct locker_packet {
    unsigned char kind;
    unsigned char data[LOCKER_TEXT_MAX + 1];
};

static inline int locker_factor(const char *service)
{
    for (size_t i = 0; service != NULL && i < LOCKER_SERVICE_COUNT; i++) {
        if (strcmp(service, locker_services[i]) == 0)
            return i;
    }
    return -1;
}

static inline int locker_identity(uid_t uid, const char *name, gid_t *group)
{
    struct passwd account, *found = NULL;
    char buffer[16384];
    if (name == NULL || getpwuid_r(uid, &account, buffer, sizeof(buffer), &found) != 0 ||
        found == NULL || found->pw_uid != uid || strcmp(found->pw_name, name) != 0)
        return 0;
    /* Native PAM resolves the account by name. Require that lookup to agree
     * with the canonical account selected from the socket's peer UID. */
    if (getpwnam_r(name, &account, buffer, sizeof(buffer), &found) != 0 ||
        found == NULL || found->pw_uid != uid || strcmp(found->pw_name, name) != 0)
        return 0;
    if (group != NULL)
        *group = found->pw_gid;
    return 1;
}

static inline int locker_account_matches(uid_t uid, const char *name)
{
    return locker_identity(uid, name, NULL);
}

static inline int64_t locker_boottime_ms(void)
{
    struct timespec now;
    if (clock_gettime(CLOCK_BOOTTIME, &now) != 0)
        return -1;
    return (int64_t) now.tv_sec * 1000 + now.tv_nsec / 1000000;
}

/* Optional watched descriptors must stay quiet. A disconnected client (or
 * unsolicited client data while waiting for policy) cancels the attempt. */
static inline int locker_wait(int fd, int peer, int pidfd, int64_t deadline)
{
    struct pollfd watched[] = {{fd, POLLIN, 0}, {peer, POLLIN | POLLRDHUP, 0}, {pidfd, POLLIN, 0}};
    int result;
    do {
        int64_t now = locker_boottime_ms();
        if (now < 0 || now >= deadline)
            return 0;
        result = poll(watched, 3, (int) (deadline - now));
    } while (result < 0 && errno == EINTR);
    int64_t now = locker_boottime_ms();
    return result > 0 && (watched[0].revents & POLLIN) &&
        watched[1].revents == 0 && watched[2].revents == 0 && now >= 0 && now < deadline;
}

static inline int locker_send(int fd, unsigned char kind, const void *data, size_t len)
{
    struct iovec vectors[] = {{&kind, 1}, {(void *) data, len}};
    struct msghdr message = {.msg_iov = vectors, .msg_iovlen = len ? 2 : 1};
    return len <= LOCKER_TEXT_MAX &&
        sendmsg(fd, &message, MSG_NOSIGNAL | MSG_DONTWAIT) == (ssize_t) len + 1;
}

/* Return the payload size, excluding the fixed type byte. */
static inline int locker_receive(int fd, int pidfd, int64_t deadline, struct locker_packet *packet)
{
    if (!locker_wait(fd, -1, pidfd, deadline))
        return -1;
    ssize_t size = recv(fd, packet, 1 + LOCKER_TEXT_MAX, MSG_TRUNC | MSG_DONTWAIT);
    if (size < 1 || size > 1 + LOCKER_TEXT_MAX)
        return -1;
    packet->data[size - 1] = '\0';
    return size - 1;
}

#endif
