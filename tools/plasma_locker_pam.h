/* Private protocol between the PAM module and the socket-activated PAM worker. */
#ifndef ONPC_PLASMA_LOCKER_PAM_H
#define ONPC_PLASMA_LOCKER_PAM_H

#include <errno.h>
#include <poll.h>
#include <pwd.h>
#include <string.h>
#include <sys/socket.h>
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

/* Every PAM service KScreenLocker uses. Plasma 6.8 added face and U2F. */
static const char *const locker_services[] = {"kde", "kde-fingerprint", "kde-smartcard", "kde-face", "kde-u2f"};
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

/* The native prompt stays open until the child answers it, which can be hours
 * later or after a suspend. Waits for that answer therefore have no time
 * limit (-1): they last until either process ends or closes the connection.
 *
 * Optional watched descriptors must stay quiet. A disconnected client (or
 * unsolicited client data while waiting for policy) cancels the attempt. */
static inline int locker_wait(int fd, int peer, int pidfd, int timeout_ms)
{
    struct pollfd watched[] = {{fd, POLLIN, 0}, {peer, POLLIN | POLLRDHUP, 0}, {pidfd, POLLIN, 0}};
    int result;
    do
        result = poll(watched, 3, timeout_ms);
    while (result < 0 && errno == EINTR);
    return result > 0 && (watched[0].revents & POLLIN) && watched[1].revents == 0 && watched[2].revents == 0;
}

static inline int locker_send(int fd, unsigned char kind, const void *data, size_t len)
{
    struct iovec vectors[] = {{&kind, 1}, {(void *) data, len}};
    struct msghdr message = {.msg_iov = vectors, .msg_iovlen = len ? 2 : 1};
    return len <= LOCKER_TEXT_MAX &&
        sendmsg(fd, &message, MSG_NOSIGNAL | MSG_DONTWAIT) == (ssize_t) len + 1;
}

/* Return the payload size, excluding the fixed type byte. */
static inline int locker_receive(int fd, int pidfd, int timeout_ms, struct locker_packet *packet)
{
    if (!locker_wait(fd, -1, pidfd, timeout_ms))
        return -1;
    ssize_t size = recv(fd, packet, 1 + LOCKER_TEXT_MAX, MSG_TRUNC | MSG_DONTWAIT);
    if (size < 1 || size > 1 + LOCKER_TEXT_MAX)
        return -1;
    packet->data[size - 1] = '\0';
    return size - 1;
}

#endif
