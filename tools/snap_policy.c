#define _GNU_SOURCE
#include <bpf/bpf.h>
#include <bpf/libbpf.h>
#include <dirent.h>
#include <endian.h>
#include <errno.h>
#include <fcntl.h>
#include <grp.h>
#include <linux/magic.h>
#include <linux/openat2.h>
#include <limits.h>
#include <pwd.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/prctl.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/statfs.h>
#include <sys/syscall.h>
#include <sys/sysmacros.h>
#include <sys/wait.h>
#include <unistd.h>

#include "snap_policy.h"

#define BPF_ROOT "/sys/fs/bpf"
#define PINS BPF_ROOT "/onpc_snap"
#define PREPARED_PINS BPF_ROOT "/onpc_snap_prepare"
#define RETIRED_PINS BPF_ROOT "/onpc_snap_retire"
#define LOCK "/run/oh-no-parent-control-snap.lock"
#define BPF_OBJECT "/usr/lib/oh-no-parent-control/snap_policy.bpf.o"

enum pin {
    USERS,
    PROBE,
    OPEN_LINK,
    EXEC_LINK,
    OPEN_PROG,
    EXEC_PROG,
    PIN_COUNT,
};

static const char *const pin_names[PIN_COUNT] = {
    [USERS] = "users",
    [PROBE] = "probe",
    [OPEN_LINK] = "file_open",
    [EXEC_LINK] = "bprm_check_security",
    [OPEN_PROG] = "open_prog",
    [EXEC_PROG] = "exec_prog",
};

static const char *const bpf_names[PIN_COUNT] = {
    [USERS] = "onpc_snap_users",
    [PROBE] = "onpc_snap_probe",
    [OPEN_LINK] = "onpc_snap_open",
    [EXEC_LINK] = "onpc_snap_exec",
    [OPEN_PROG] = "onpc_snap_open",
    [EXEC_PROG] = "onpc_snap_exec",
};

struct file_rule {
    struct onpc_snap_rule rule;
    struct onpc_snap_key object_key;
    struct onpc_snap_key path_key;
    int fd;
};

_Static_assert(sizeof(struct onpc_snap_request) == 8, "request header ABI");
_Static_assert(sizeof(struct onpc_snap_rule) == 264, "file rule ABI");

static int fail(const char *phase)
{
    fprintf(stderr, "snap policy: %s (%s)\n", phase, strerror(errno));
    return 1;
}

static int invalid(void)
{
    errno = EINVAL;
    return -1;
}

static int lock_exclusive(int fd)
{
    int result;
    do {
        result = flock(fd, LOCK_EX);
    } while (result < 0 && errno == EINTR);
    return result;
}

static int helper_lock(void)
{
    struct stat st;
    int fd = open(LOCK, O_CREAT | O_RDWR | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK, 0600);
    if (fd < 0)
        return -1;
    if (fstat(fd, &st) < 0)
        return -1;
    if (!S_ISREG(st.st_mode) || st.st_uid || (st.st_mode & 07777) != 0600 || st.st_nlink != 1)
        return invalid();
    return lock_exclusive(fd);
}

static int read_exact(int fd, void *buffer, size_t length)
{
    char *cursor = buffer;
    while (length) {
        ssize_t nread = read(fd, cursor, length);
        if (nread < 0 && errno == EINTR)
            continue;
        if (nread < 0)
            return -1;
        if (!nread)
            return invalid();
        cursor += nread;
        length -= nread;
    }
    return 0;
}

static int read_request(struct onpc_snap_request *request, bool *strict_only)
{
    struct stat st;
    if (fstat(STDIN_FILENO, &st) < 0)
        return -1;
    if (!S_ISREG(st.st_mode) || st.st_uid || (st.st_mode & 07777) != 0600 || st.st_nlink != 1)
        return invalid();
    if (read_exact(STDIN_FILENO, request, sizeof(*request)) < 0)
        return -1;
    request->uid = le32toh(request->uid);
    request->count = le32toh(request->count);
    *strict_only = request->count & ONPC_SNAP_STRICT_ONLY;
    request->count &= ~ONPC_SNAP_STRICT_ONLY;
    if (!request->uid || request->uid == UINT32_MAX || request->count > ONPC_SNAP_MAX_RULES ||
        st.st_size != (off_t)(sizeof(*request) + request->count * sizeof(struct onpc_snap_rule)))
        return invalid();
    return 0;
}

static bool safe_relative(const char *path)
{
    for (const char *component = path;;) {
        size_t length = strcspn(component, "/");
        if (!length || (length == 1 && component[0] == '.') ||
            (length == 2 && component[0] == '.' && component[1] == '.'))
            return false;
        if (!component[length])
            return true;
        component += length + 1;
    }
}

static int split_path(struct file_rule *file, char *mount, char *archive)
{
    const char *path = file->rule.path;
    size_t path_len = strnlen(path, sizeof(file->rule.path));
    if (path_len == sizeof(file->rule.path))
        return invalid();
    for (size_t i = path_len + 1; i < sizeof(file->rule.path); i++)
        if (path[i])
            return invalid();

    const char *instance;
    if (!strncmp(path, ONPC_SNAP_ROOT, sizeof(ONPC_SNAP_ROOT) - 1))
        instance = path + sizeof(ONPC_SNAP_ROOT) - 1;
    else if (!strncmp(path, ONPC_SNAP_DISTRO_ROOT, sizeof(ONPC_SNAP_DISTRO_ROOT) - 1))
        instance = path + sizeof(ONPC_SNAP_DISTRO_ROOT) - 1;
    else
        return invalid();

    size_t instance_len = strspn(instance, "abcdefghijklmnopqrstuvwxyz0123456789-_");
    if (!instance_len || instance_len >= ONPC_SNAP_INSTANCE_SIZE ||
        instance[instance_len] != '/')
        return invalid();
    const char *revision = instance + instance_len + 1;
    const char *digits = revision + (*revision == 'x');
    size_t digits_len = strspn(digits, "0123456789");
    const char *separator = digits + digits_len;
    if (!digits_len || digits_len > ONPC_SNAP_REVISION_SIZE || *separator != '/' ||
        !safe_relative(separator + 1))
        return invalid();

    file->path_key.type = ONPC_SNAP_APP_PATH;
    memcpy(file->path_key.path, instance, instance_len + 1);
    strcpy(file->path_key.path + instance_len + 1, separator + 1);
    memcpy(mount, path, separator - path);
    mount[separator - path] = '\0';
    snprintf(archive, ONPC_SNAP_PATH_SIZE, "/var/lib/snapd/snaps/%.*s_%.*s.snap\n",
             (int)instance_len, instance, (int)(separator - revision), revision);
    return 0;
}

static int open_path(int dir, const char *path, __u64 flags, __u64 resolve)
{
    const struct open_how how = {
        .flags = O_PATH | O_CLOEXEC | flags,
        .resolve = RESOLVE_NO_SYMLINKS | resolve,
    };
    return syscall(SYS_openat2, dir, path, &how, sizeof(how));
}

static int sysfs_read(const char *name, unsigned int major, unsigned int minor,
                      char *buffer, size_t size)
{
    char path[128];
    snprintf(path, sizeof(path), "/sys/dev/block/%u:%u/%s", major, minor, name);
    int fd = open(path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0)
        return -1;
    ssize_t length = read(fd, buffer, size - 1);
    int saved = errno;
    close(fd);
    errno = saved;
    if (length < 0)
        return -1;
    if (!length || (size_t)length == size - 1)
        return invalid();
    buffer[length] = '\0';
    return 0;
}

static int inspect_rule(struct file_rule *file)
{
    char mount[ONPC_SNAP_PATH_SIZE], archive[ONPC_SNAP_PATH_SIZE];
    if (split_path(file, mount, archive) < 0)
        return -1;
    int dir = open_path(AT_FDCWD, mount, O_DIRECTORY, 0);
    if (dir < 0)
        return -1;
    const char *relative = strchr(file->path_key.path, '/') + 1;
    file->fd = open_path(dir, relative, 0,
                         RESOLVE_BENEATH | RESOLVE_NO_XDEV);
    int saved = errno;
    close(dir);
    errno = saved;
    if (file->fd < 0)
        return -1;

    struct stat st;
    struct statfs fs;
    if (fstat(file->fd, &st) < 0 || fstatfs(file->fd, &fs) < 0)
        return -1;
    if (!S_ISREG(st.st_mode) || st.st_uid || fs.f_type != SQUASHFS_MAGIC)
        return invalid();

    unsigned int dev_major = major(st.st_dev), dev_minor = minor(st.st_dev);
    char backing[ONPC_SNAP_PATH_SIZE], sequence[32];
    if (sysfs_read("loop/backing_file", dev_major, dev_minor, backing, sizeof(backing)) < 0 ||
        sysfs_read("diskseq", dev_major, dev_minor, sequence, sizeof(sequence)) < 0)
        return -1;
    if (strcmp(archive, backing))
        return invalid();

    char *end;
    errno = 0;
    unsigned long long diskseq = strtoull(sequence, &end, 10);
    if (errno || !diskseq || strcmp(end, "\n"))
        return invalid();
    file->object_key.type = ONPC_SNAP_OBJECT;
    file->object_key.object = (struct onpc_snap_object){
        .dev = (dev_major << ONPC_SNAP_MINOR_BITS) | dev_minor,
        .inode = st.st_ino,
        .diskseq = diskseq,
    };
    return 0;
}

/* Return absent, present and owned, or invalid. This also refuses symlinks. */
static int pin_state(const char *path, bool directory)
{
    struct stat st;
    if (lstat(path, &st) < 0)
        return errno == ENOENT ? 0 : -1;
    if (st.st_uid || (directory ?
         (!S_ISDIR(st.st_mode) || (st.st_mode & 07777) != 0700) :
         (!S_ISREG(st.st_mode) || (st.st_mode & 07777) != 0600 || st.st_nlink != 1)))
        return invalid();
    return 1;
}

static void pin_path(char *buffer, const char *directory, enum pin pin)
{
    snprintf(buffer, PATH_MAX, "%s/%s", directory, pin_names[pin]);
}

static void rule_path(char *buffer, const char *directory, __u32 uid, unsigned int slot)
{
    snprintf(buffer, PATH_MAX, "%s/rules/uid_%u_%u", directory, uid, slot);
}

static int rule_info(int fd, __u32 *id)
{
    struct bpf_map_info info = {0};
    __u32 size = sizeof(info);
    if (bpf_obj_get_info_by_fd(fd, &info, &size) < 0)
        return -1;
    if (info.type != BPF_MAP_TYPE_HASH || info.key_size != sizeof(struct onpc_snap_key) ||
        info.value_size != sizeof(__u64) || info.max_entries != ONPC_SNAP_MAX_KEYS ||
        info.map_flags != BPF_F_NO_PREALLOC || strcmp(info.name, "onpc_snap_rules"))
        return invalid();
    *id = info.id;
    return 0;
}

static int inspect_rule_pins(const char *directory, bool remove)
{
    char path[PATH_MAX];
    snprintf(path, sizeof(path), "%s/rules", directory);
    int present = pin_state(path, true);
    if (present <= 0)
        return present;
    DIR *rules = opendir(path);
    if (!rules)
        return -1;

    int result = 0;
    struct dirent *entry;
    for (;;) {
        errno = 0;
        entry = readdir(rules);
        if (!entry) {
            result = errno ? -1 : 0;
            break;
        }
        if (!strcmp(entry->d_name, ".") || !strcmp(entry->d_name, ".."))
            continue;
        char *end;
        if (strncmp(entry->d_name, "uid_", 4) || entry->d_name[4] < '1' ||
            entry->d_name[4] > '9') {
            result = invalid();
            break;
        }
        unsigned long uid = strtoul(entry->d_name + 4, &end, 10);
        if (errno || !uid || uid >= UINT32_MAX || (strcmp(end, "_0") && strcmp(end, "_1"))) {
            result = invalid();
            break;
        }
        char pin[PATH_MAX];
        rule_path(pin, directory, uid, end[1] - '0');
        if (pin_state(pin, false) != 1) {
            result = invalid();
            break;
        }
        int fd = bpf_obj_get(pin);
        __u32 id;
        if (fd < 0) {
            result = -1;
            break;
        }
        result = rule_info(fd, &id);
        int saved = errno;
        close(fd);
        errno = saved;
        if (result < 0 || (remove && (result = unlink(pin)) < 0))
            break;
    }
    int saved = errno;
    closedir(rules);
    errno = saved;
    return result < 0 || !remove ? result : rmdir(path);
}

static int control_info(int fd, enum pin pin, struct bpf_map_info *info)
{
    __u32 size = sizeof(*info);
    if (bpf_obj_get_info_by_fd(fd, info, &size) < 0)
        return -1;
    if (strcmp(info->name, bpf_names[pin]) || info->map_flags || info->key_size != sizeof(__u32))
        return invalid();
    if (pin == USERS && (info->type != BPF_MAP_TYPE_HASH_OF_MAPS ||
            info->value_size != sizeof(__u32) || info->max_entries != ONPC_SNAP_MAX_USERS))
        return invalid();
    if (pin == PROBE && (info->type != BPF_MAP_TYPE_ARRAY ||
            info->value_size != sizeof(struct onpc_snap_probe) || info->max_entries != 1))
        return invalid();
    return 0;
}

static int link_info(int fd, struct bpf_link_info *info)
{
    __u32 size = sizeof(*info);
    if (bpf_obj_get_info_by_fd(fd, info, &size) < 0)
        return -1;
    if (info->type != BPF_LINK_TYPE_TRACING || info->tracing.attach_type != BPF_LSM_MAC)
        return invalid();
    return 0;
}

static int program_info(int fd, enum pin pin, struct bpf_prog_info *info)
{
    __u32 size = sizeof(*info);
    if (bpf_obj_get_info_by_fd(fd, info, &size) < 0)
        return -1;
    if (info->type != BPF_PROG_TYPE_LSM || info->created_by_uid ||
        strcmp(info->name, bpf_names[pin]))
        return invalid();
    return 0;
}

static int get_link(int fd, int program, enum pin pin, __u32 users_id, __u32 probe_id)
{
    __u32 map_ids[16] = {0};
    struct bpf_link_info link = {0};
    struct bpf_prog_info info = {
        .nr_map_ids = sizeof(map_ids) / sizeof(map_ids[0]),
        .map_ids = (uintptr_t)map_ids,
    };
    if (link_info(fd, &link) < 0 || program_info(program, pin, &info) < 0)
        return -1;

    bool users = false, probe = false;
    for (size_t i = 0; i < sizeof(map_ids) / sizeof(map_ids[0]); i++) {
        users |= map_ids[i] == users_id;
        probe |= map_ids[i] == probe_id;
    }
    if (info.id != link.prog_id || !info.attach_btf_id ||
        info.attach_btf_id != link.tracing.target_btf_id || !users || !probe)
        return invalid();
    return 0;
}

static int inspect_pin(const char *directory, enum pin pin)
{
    char path[PATH_MAX];
    pin_path(path, directory, pin);
    if (pin_state(path, false) != 1)
        return invalid();
    int fd = bpf_obj_get(path);
    if (fd < 0)
        return -1;
    int result;
    if (pin <= PROBE) {
        struct bpf_map_info info = {0};
        result = control_info(fd, pin, &info);
    } else if (pin <= EXEC_LINK) {
        struct bpf_link_info info = {0};
        result = link_info(fd, &info);
        if (!result) {
            int target = libbpf_find_vmlinux_btf_id(pin_names[pin], BPF_LSM_MAC);
            if (target <= 0 || info.tracing.target_btf_id != (__u32)target)
                result = invalid();
        }
    } else {
        struct bpf_prog_info info = {0};
        result = program_info(fd, pin, &info);
    }
    int saved = errno;
    close(fd);
    errno = saved;
    return result;
}

static int inspect_pins(const char *directory)
{
    int present = pin_state(directory, true);
    if (present <= 0)
        return present;
    DIR *pins = opendir(directory);
    if (!pins)
        return -1;

    int result;
    for (;;) {
        errno = 0;
        struct dirent *entry = readdir(pins);
        if (!entry) {
            result = errno ? -1 : 1;
            break;
        }
        if (!strcmp(entry->d_name, ".") || !strcmp(entry->d_name, ".."))
            continue;
        if (!strcmp(entry->d_name, "rules")) {
            if ((result = inspect_rule_pins(directory, false)) < 0)
                break;
            continue;
        }
        enum pin pin = USERS;
        while (pin < PIN_COUNT && strcmp(entry->d_name, pin_names[pin]))
            pin++;
        result = pin == PIN_COUNT ? invalid() : inspect_pin(directory, pin);
        if (result < 0)
            break;
    }
    int saved = errno;
    closedir(pins);
    errno = saved;
    return result;
}

static int clear_pins(const char *directory)
{
    int present = inspect_pins(directory);
    if (present <= 0)
        return present;
    if (inspect_rule_pins(directory, true) < 0)
        return -1;
    for (enum pin pin = PIN_COUNT; pin-- > 0;) {
        char path[PATH_MAX];
        pin_path(path, directory, pin);
        if (unlink(path) < 0 && errno != ENOENT)
            return -1;
    }
    return rmdir(directory);
}

static int get_pins(int fds[PIN_COUNT])
{
    int presence = pin_state(PINS, true);
    if (presence <= 0)
        return presence;

    for (enum pin pin = USERS; pin < PIN_COUNT; pin++) {
        char path[PATH_MAX];
        pin_path(path, PINS, pin);
        if (pin_state(path, false) != 1)
            return invalid();
        fds[pin] = bpf_obj_get(path);
        if (fds[pin] < 0)
            return -1;
    }

    struct bpf_map_info users = {0}, probe = {0};
    if (control_info(fds[USERS], USERS, &users) < 0 || control_info(fds[PROBE], PROBE, &probe) < 0)
        return -1;
    if (pin_state(PINS "/rules", true) != 1)
        return invalid();
    if (get_link(fds[OPEN_LINK], fds[OPEN_PROG], OPEN_LINK, users.id, probe.id) < 0 ||
        get_link(fds[EXEC_LINK], fds[EXEC_PROG], EXEC_LINK, users.id, probe.id) < 0)
        return -1;
    return 1;
}

static int prepare_pins(void)
{
    struct bpf_object *object = bpf_object__open_file(BPF_OBJECT, NULL);
    if (!object)
        return -1;
    struct bpf_link *links[PIN_COUNT] = {0};
    int result = -1, saved;

    if (bpf_object__load(object) < 0 || mkdir(PREPARED_PINS, 0700) < 0 ||
        mkdir(PREPARED_PINS "/rules", 0700) < 0)
        goto done;
    for (enum pin pin = USERS; pin < PIN_COUNT; pin++) {
        char path[PATH_MAX];
        pin_path(path, PREPARED_PINS, pin);
        if (pin <= PROBE) {
            struct bpf_map *map = bpf_object__find_map_by_name(object, bpf_names[pin]);
            if (!map || bpf_map__pin(map, path) < 0)
                goto done;
        } else {
            struct bpf_program *program = bpf_object__find_program_by_name(object, bpf_names[pin]);
            if (!program)
                goto done;
            if (pin <= EXEC_LINK) {
                links[pin] = bpf_program__attach_lsm(program);
                if (!links[pin] || bpf_link__pin(links[pin], path) < 0)
                    goto done;
            } else if (bpf_program__pin(program, path) < 0) {
                goto done;
            }
        }
    }
    result = rename(PREPARED_PINS, PINS);

done:
    saved = errno;
    if (result < 0)
        clear_pins(PREPARED_PINS);
    bpf_link__destroy(links[EXEC_LINK]);
    bpf_link__destroy(links[OPEN_LINK]);
    bpf_object__close(object);
    errno = saved;
    return result;
}

static int active_id(int users, __u32 uid, __u32 *id)
{
    if (!bpf_map_lookup_elem(users, &uid, id))
        return 0;
    if (errno != ENOENT)
        return -1;
    *id = 0;
    return 0;
}

static int remove_rule_slot(__u32 uid, unsigned int slot)
{
    char path[PATH_MAX];
    rule_path(path, PINS, uid, slot);
    return unlink(path);
}

/* The active map ID identifies the live slot after any interrupted update. */
static int recover_rule_slots(__u32 uid, __u32 active, unsigned int *slot, int *old)
{
    int fds[2] = {-1, -1};
    *old = -1;
    *slot = 1;
    for (unsigned int i = 0; i < 2; i++) {
        char path[PATH_MAX];
        rule_path(path, PINS, uid, i);
        int present = pin_state(path, false);
        if (present < 0)
            return -1;
        if (!present)
            continue;
        fds[i] = bpf_obj_get(path);
        __u32 id;
        if (fds[i] < 0 || rule_info(fds[i], &id) < 0)
            return -1;
        if (id == active) {
            if (*old >= 0)
                return invalid();
            *old = fds[i];
            *slot = i;
        }
    }
    if (active && *old < 0)
        return invalid();
    for (unsigned int i = 0; i < 2; i++) {
        if (fds[i] >= 0 && fds[i] != *old) {
            if (remove_rule_slot(uid, i) < 0)
                return -1;
            close(fds[i]);
        }
    }
    return 0;
}

static int pin_rules(int rules, __u32 uid, unsigned int slot)
{
    char path[PATH_MAX];
    rule_path(path, PINS, uid, slot);
    return bpf_obj_pin(rules, path);
}

static int publish(int users, __u32 uid, __u32 expected, int rules, __u32 *published)
{
    __u32 current, target = 0;
    if (active_id(users, uid, &current) < 0)
        return -1;
    if (current != expected) {
        errno = ESTALE;
        return -1;
    }
    if (rules >= 0) {
        struct bpf_map_info info = {0};
        __u32 size = sizeof(info);
        if (bpf_obj_get_info_by_fd(rules, &info, &size) < 0 ||
            bpf_map_update_elem(users, &uid, &rules, current ? BPF_EXIST : BPF_NOEXIST) < 0)
            return -1;
        target = info.id;
    } else if (current && bpf_map_delete_elem(users, &uid) < 0) {
        return -1;
    }
    *published = target;
    if (active_id(users, uid, &current) < 0)
        return -1;
    if (current != target) {
        errno = ESTALE;
        return -1;
    }
    return 0;
}

static int new_rules(void)
{
    const struct bpf_map_create_opts opts = {
        .sz = sizeof(opts),
        .map_flags = BPF_F_NO_PREALLOC,
    };
    return bpf_map_create(BPF_MAP_TYPE_HASH, "onpc_snap_rules", sizeof(struct onpc_snap_key),
                          sizeof(__u64), ONPC_SNAP_MAX_KEYS, &opts);
}

/* Zero is an indefinite denial. Otherwise the earlier deadline is stricter. */
static int add_rule(int rules, const struct onpc_snap_key *key, __u64 deadline)
{
    __u64 existing;
    if (!bpf_map_lookup_elem(rules, key, &existing))
        deadline = !existing || !deadline ? 0 : (existing < deadline ? existing : deadline);
    else if (errno != ENOENT)
        return -1;
    return bpf_map_update_elem(rules, key, &deadline, BPF_ANY);
}

static int copy_rules(int destination, int source, bool deny)
{
    struct onpc_snap_key previous, next;
    const struct onpc_snap_key *key = NULL;
    while (!bpf_map_get_next_key(source, key, &next)) {
        __u64 deadline;
        if (bpf_map_lookup_elem(source, &next, &deadline) < 0 ||
            add_rule(destination, &next, deny ? 0 : deadline) < 0)
            return -1;
        previous = next;
        key = &previous;
    }
    return errno == ENOENT ? 0 : -1;
}

static int proof_child(int socket, __u32 uid, gid_t gid,
                       const struct file_rule *files, __u32 count)
{
    /* No inherited BPF, root file, or lock descriptors survive the UID switch. */
    if ((socket != 3 && dup3(socket, 3, O_CLOEXEC) < 0) || close_range(4, UINT_MAX, 0) < 0)
        return 1;
    close(0);
    close(1);
    close(2);
    if (setgroups(0, NULL) || setresgid(gid, gid, gid) || setresuid(uid, uid, uid) ||
        prctl(PR_SET_DUMPABLE, 0) < 0)
        return 1;
    int control = open("/usr/bin/python3", O_RDONLY | O_CLOEXEC);
    if (control < 0)
        return 1;
    close(control);
    char confirmed = 'y';
    if (send(3, &confirmed, 1, MSG_NOSIGNAL) != 1)
        return 1;

    __u32 index;
    ssize_t received;
    while ((received = recv(3, &index, sizeof(index), 0)) == sizeof(index)) {
        if (index >= count)
            return 1;
        int fd = open(files[index].rule.path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
        if (fd >= 0) {
            close(fd);
            confirmed = 'a';
        } else if (errno == EPERM) {
            confirmed = 'd';
        } else {
            return 1;
        }
        if (send(3, &confirmed, 1, MSG_NOSIGNAL) != 1)
            return 1;
    }
    return received != 0;
}

static int verify_snapshot(int rules, int probe, __u32 uid, gid_t gid,
                           const struct file_rule *files, __u32 count)
{
    if (!count)
        return 0;
    int sockets[2];
    if (socketpair(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC, 0, sockets) < 0)
        return -1;
    pid_t child = fork();
    if (child < 0) {
        close(sockets[0]);
        close(sockets[1]);
        return -1;
    }
    if (!child) {
        close(sockets[0]);
        _exit(proof_child(sockets[1], uid, gid, files, count));
    }

    close(sockets[1]);
    __u32 zero = 0;
    char confirmed;
    bool verified = recv(sockets[0], &confirmed, 1, 0) == 1 && confirmed == 'y';
    for (__u32 i = 0; verified && i < count; i++) {
        __u64 object_deadline, path_deadline;
        if (bpf_map_lookup_elem(rules, &files[i].object_key, &object_deadline) < 0 ||
            bpf_map_lookup_elem(rules, &files[i].path_key, &path_deadline) < 0) {
            verified = false;
            break;
        }
        struct onpc_snap_probe watch = {
            .object = files[i].object_key.object,
            .uid = uid,
            .pid = child,
        };
        verified = bpf_map_update_elem(probe, &zero, &watch, BPF_ANY) == 0 &&
            send(sockets[0], &i, sizeof(i), MSG_NOSIGNAL) == sizeof(i) &&
            recv(sockets[0], &confirmed, 1, 0) == 1 &&
            bpf_map_lookup_elem(probe, &zero, &watch) == 0 &&
            watch.hits == 1 && watch.checked_at_ns;
        bool denied = watch.checked_at_ns >= object_deadline ||
            watch.checked_at_ns >= path_deadline;
        verified = verified && confirmed == (denied ? 'd' : 'a');
    }
    close(sockets[0]);
    int status;
    pid_t waited;
    do {
        waited = waitpid(child, &status, 0);
    } while (waited < 0 && errno == EINTR);
    struct onpc_snap_probe cleared = {0};
    if (bpf_map_update_elem(probe, &zero, &cleared, BPF_ANY) < 0)
        return -1;
    if (!verified || waited != child || !WIFEXITED(status) || WEXITSTATUS(status)) {
        errno = EACCES;
        return -1;
    }
    return 0;
}

static int apply_snapshot(const int fds[PIN_COUNT], __u32 uid, gid_t gid,
                          const struct file_rule *files, __u32 count, bool strict_only)
{
    __u32 previous, strict_id, target_id;
    unsigned int old_slot;
    int old;
    if (active_id(fds[USERS], uid, &previous) < 0 ||
        recover_rule_slots(uid, previous, &old_slot, &old) < 0)
        return -1;
    if (!count && !strict_only) {
        if (publish(fds[USERS], uid, previous, -1, &target_id) < 0)
            return -1;
        return previous ? remove_rule_slot(uid, old_slot) : 0;
    }
    if (!count && !previous)
        return 0;

    int target = new_rules();
    if (target < 0)
        return -1;
    if (strict_only && previous && copy_rules(target, old, true) < 0)
        return -1;
    for (__u32 i = 0; i < count; i++) {
        __u64 deadline = strict_only ? 0 : files[i].rule.unlock_until_ns;
        if (add_rule(target, &files[i].object_key, deadline) < 0 ||
            add_rule(target, &files[i].path_key, deadline) < 0)
            return -1;
    }
    if (bpf_map_freeze(target) < 0)
        return -1;

    int strict = target;
    if (previous && !strict_only) {
        strict = new_rules();
        if (strict < 0 || copy_rules(strict, old, false) < 0 ||
            copy_rules(strict, target, false) < 0 ||
            bpf_map_freeze(strict) < 0)
            return -1;
    }
    unsigned int strict_slot = 1 - old_slot;
    if (pin_rules(strict, uid, strict_slot) < 0 ||
        publish(fds[USERS], uid, previous, strict, &strict_id) < 0 ||
        verify_snapshot(strict, fds[PROBE], uid, gid, files, count) < 0)
        return -1;
    if (strict_only || strict == target)
        return previous ? remove_rule_slot(uid, old_slot) : 0;
    /* The verified union now owns all the predecessor's denials. Reuse the
     * other slot while keeping the union pinned until the target verifies. */
    if (remove_rule_slot(uid, old_slot) < 0 || pin_rules(target, uid, old_slot) < 0)
        return -1;
    target_id = 0;
    if (publish(fds[USERS], uid, strict_id, target, &target_id) == 0 &&
        verify_snapshot(target, fds[PROBE], uid, gid, files, count) == 0)
        return remove_rule_slot(uid, strict_slot);

    int saved = errno;
    if ((target_id && publish(fds[USERS], uid, target_id, strict, &strict_id) < 0) ||
        remove_rule_slot(uid, old_slot) < 0)
        return -1;
    errno = saved;
    return -1;
}

int main(int argc, char **argv)
{
    bool remove = argc == 2 && !strcmp(argv[1], "--remove");
    if ((argc != 1 && !remove) || geteuid())
        return fail("invalid helper invocation");
    umask(0077);
    if (!remove && lock_exclusive(STDIN_FILENO) < 0)
        return fail("request lock");
    if (helper_lock() < 0)
        return fail("helper lock");
    libbpf_set_print(NULL);

    struct onpc_snap_request request = {0};
    bool strict_only = false;
    if (!remove && read_request(&request, &strict_only) < 0)
        return fail("invalid or expired request");
    struct statfs fs;
    if (statfs(BPF_ROOT, &fs) < 0 || fs.f_type != BPF_FS_MAGIC) {
        if ((remove || !request.count) && !pin_state(PINS, true))
            return remove || !fchmod(STDIN_FILENO, 0400) ? 0 : fail("request acknowledgement");
        errno = ENODEV;
        return fail("bpffs unavailable");
    }
    if (clear_pins(PREPARED_PINS) < 0 || clear_pins(RETIRED_PINS) < 0)
        return fail("pin recovery");
    int fds[PIN_COUNT];
    int present = get_pins(fds);
    if (present < 0)
        return fail("pinned object validation");
    if (remove) {
        if (present && (inspect_pins(PINS) != 1 || rename(PINS, RETIRED_PINS) < 0 ||
                        clear_pins(RETIRED_PINS) < 0))
            return fail("remove pins");
        return 0;
    }

    struct file_rule *files = NULL;
    gid_t gid = 0;
    if (request.count) {
        struct passwd *account = getpwuid(request.uid);
        if (!account) {
            errno = ENOENT;
            return fail("child account lookup");
        }
        gid = account->pw_gid;
        files = calloc(request.count, sizeof(*files));
        if (!files)
            return fail("snapshot allocation");
        for (__u32 i = 0; i < request.count; i++) {
            if (read_exact(STDIN_FILENO, &files[i].rule, sizeof(files[i].rule)) < 0 ||
                inspect_rule(&files[i]) < 0)
                return fail("Snap file validation");
            files[i].rule.unlock_until_ns = le64toh(files[i].rule.unlock_until_ns);
        }
        if (!present) {
            if (prepare_pins() < 0)
                return fail("BPF LSM attachment");
            present = get_pins(fds);
            if (present != 1)
                return fail("pinned object validation");
        }
    }
    if (present && apply_snapshot(fds, request.uid, gid, files, request.count, strict_only) < 0)
        return fail("snapshot publication or child refusal verification");
    if (fchmod(STDIN_FILENO, 0400) < 0)
        return fail("request acknowledgement");
    return 0;
}
