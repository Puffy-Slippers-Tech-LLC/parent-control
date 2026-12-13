#ifndef ONPC_SNAP_POLICY_H
#define ONPC_SNAP_POLICY_H

#include <linux/types.h>

#define ONPC_SNAP_ROOT "/snap/"
#define ONPC_SNAP_DISTRO_ROOT "/var/lib/snapd/snap/"
#define ONPC_SNAP_PATH_SIZE 256
#define ONPC_SNAP_INSTANCE_SIZE 64
#define ONPC_SNAP_REVISION_SIZE 16
#define ONPC_SNAP_MAX_RULES 1024
#define ONPC_SNAP_MAX_USERS 256
#define ONPC_SNAP_STRICT_ONLY (1U << 31)
/* Two keys per file, including the predecessor during a restrictive update. */
#define ONPC_SNAP_MAX_KEYS (4 * ONPC_SNAP_MAX_RULES)
#define ONPC_SNAP_OBJECT 1
#define ONPC_SNAP_APP_PATH 2
#define ONPC_SNAP_MINOR_BITS 20

/* Stdin consists of the header and count rules, in little endian.
 * The high count bit requests publication of the verified union only. */
struct onpc_snap_request {
    __u32 uid;
    __u32 count;
};

struct onpc_snap_rule {
    __u64 unlock_until_ns;
    char path[ONPC_SNAP_PATH_SIZE];
};

struct onpc_snap_object {
    __u64 inode;
    __u64 diskseq;
    __u32 dev;
    __u32 reserved;
};

struct onpc_snap_key {
    union {
        struct onpc_snap_object object;
        /* Instance, then a slash and the path relative to the image root. */
        char path[ONPC_SNAP_PATH_SIZE];
    };
    __u32 type;
    __u32 reserved;
};

struct onpc_snap_probe {
    struct onpc_snap_object object;
    __u64 checked_at_ns;
    __u32 uid;
    __u32 pid;
    __u32 hits;
    __u32 reserved;
};

#endif
