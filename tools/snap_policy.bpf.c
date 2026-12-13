// SPDX-License-Identifier: GPL-2.0
#include <linux/bpf.h>
#include <linux/errno.h>
#include <linux/magic.h>
#include <bpf/bpf_helpers.h>
#include <bpf/bpf_tracing.h>

#include "snap_policy.h"

/* Only fields used by these hooks. CO-RE relocates them against kernel BTF. */
#define CORE __attribute__((preserve_access_index))

struct gendisk {
    __u64 diskseq;
} CORE;

struct block_device {
    struct gendisk *bd_disk;
} CORE;

struct super_block {
    __u32 s_dev;
    unsigned long s_magic;
    struct block_device *s_bdev;
} CORE;

struct inode {
    unsigned long i_ino;
    struct super_block *i_sb;
} CORE;

struct path {
    struct vfsmount *mnt;
    struct dentry *dentry;
} CORE;

struct file {
    struct path f_path;
    struct inode *f_inode;
} CORE;

struct linux_binprm {
    struct file *file;
} CORE;

struct rules_map {
    __uint(type, BPF_MAP_TYPE_HASH);
    __uint(max_entries, ONPC_SNAP_MAX_KEYS);
    __uint(map_flags, BPF_F_NO_PREALLOC);
    /* The inner map is created by the loader. Clang may emit only a BTF
     * forward declaration for a type used solely through this template. */
    __uint(key_size, sizeof(struct onpc_snap_key));
    __type(value, __u64);
};

struct {
    __uint(type, BPF_MAP_TYPE_HASH_OF_MAPS);
    __uint(max_entries, ONPC_SNAP_MAX_USERS);
    __type(key, __u32);
    __array(values, struct rules_map);
} onpc_snap_users SEC(".maps");

struct {
    __uint(type, BPF_MAP_TYPE_ARRAY);
    __uint(max_entries, 1);
    __type(key, __u32);
    __type(value, struct onpc_snap_probe);
} onpc_snap_probe SEC(".maps");

static __always_inline int denied(void *rules, const struct onpc_snap_key *key, __u64 now)
{
    const __u64 *deadline = bpf_map_lookup_elem(rules, key);
    return deadline && now >= *deadline;
}

static __always_inline void record_probe(__u32 uid, const struct onpc_snap_object *object,
                                          __u64 now)
{
    __u32 zero = 0;
    struct onpc_snap_probe *probe = bpf_map_lookup_elem(&onpc_snap_probe, &zero);
    if (probe && probe->pid == bpf_get_current_pid_tgid() >> 32 &&
        probe->uid == uid && probe->object.dev == object->dev &&
        probe->object.inode == object->inode && probe->object.diskseq == object->diskseq) {
        probe->checked_at_ns = now;
        __sync_fetch_and_add(&probe->hits, 1);
    }
}

struct path_context {
    struct onpc_snap_key key;
    __u32 prefix, instance_len, skip, length;
};

/* Compact forward on this invocation's stack. A bounded callback keeps
 * verifier work independent of the number of possible revision lengths. */
static long compact_path(__u32 i, void *data)
{
    struct path_context *ctx = data;
    if (i >= ONPC_SNAP_PATH_SIZE)
        return 1;
    __u32 source = i + (i < ctx->instance_len ? ctx->prefix : ctx->skip);
    ctx->key.path[i] = source < ctx->length && source < ONPC_SNAP_PATH_SIZE
        ? ctx->key.path[source] : 0;
    return 0;
}

static __always_inline int path_key(struct file *file, struct path_context *ctx)
{
    struct onpc_snap_key *key = &ctx->key;
    long length = bpf_d_path(&file->f_path, key->path, sizeof(key->path));
    int prefix, instance_len, revision_len;
    if (length <= 0 || length > sizeof(key->path))
        return 0;
    if (bpf_strncmp(key->path, sizeof(ONPC_SNAP_ROOT) - 1, ONPC_SNAP_ROOT) == 0)
        prefix = sizeof(ONPC_SNAP_ROOT) - 1;
    else if (bpf_strncmp(key->path, sizeof(ONPC_SNAP_DISTRO_ROOT) - 1,
                        ONPC_SNAP_DISTRO_ROOT) == 0)
        prefix = sizeof(ONPC_SNAP_DISTRO_ROOT) - 1;
    else
        return 0;

#pragma clang loop unroll(disable)
    for (instance_len = 0; instance_len < ONPC_SNAP_INSTANCE_SIZE - 1; instance_len++) {
        char character = key->path[prefix + instance_len];
        if (character == '/')
            break;
        if (!character)
            return 0;
    }
    if (!instance_len || key->path[prefix + instance_len] != '/')
        return 0;
    int offset = prefix + instance_len + 1;
    if (key->path[offset] == 'x')
        offset++;
#pragma clang loop unroll(disable)
    for (revision_len = 0; revision_len < ONPC_SNAP_REVISION_SIZE; revision_len++) {
        char character = key->path[offset + revision_len];
        if (character == '/')
            break;
        if (character < '0' || character > '9')
            return 0;
    }
    offset += revision_len;
    if (!revision_len || key->path[offset] != '/' || offset + 1 >= length)
        return 0;

    ctx->prefix = prefix;
    ctx->instance_len = instance_len;
    ctx->skip = offset - instance_len;
    ctx->length = length;
    key->type = ONPC_SNAP_APP_PATH;
    return bpf_loop(ONPC_SNAP_PATH_SIZE, compact_path, ctx, 0) == ONPC_SNAP_PATH_SIZE;
}

static __always_inline int check_file(struct file *file)
{
    /* The helper converts kuid in init_user_ns. A child user namespace
     * cannot change the UID used to select its rules. */
    __u32 uid = bpf_get_current_uid_gid();
    void *rules = bpf_map_lookup_elem(&onpc_snap_users, &uid);
    if (!rules || !file)
        return 0;

    /* The LSM provides typed, live kernel objects. Direct CO-RE reads
     * also keep the open path independent of probe_read_kernel. */
    struct inode *inode = file->f_inode;
    struct super_block *sb = inode->i_sb;
    if (sb->s_magic != SQUASHFS_MAGIC)
        return 0;

    __u64 now = bpf_ktime_get_boot_ns();
    struct path_context ctx = {
        .key.type = ONPC_SNAP_OBJECT,
        .key.object = {
            .inode = inode->i_ino,
            .diskseq = sb->s_bdev->bd_disk->diskseq,
            .dev = sb->s_dev,
        },
    };
    if (ctx.key.object.diskseq) {
        const __u64 *deadline = bpf_map_lookup_elem(rules, &ctx.key);
        if (deadline) {
            record_probe(uid, &ctx.key.object, now);
            if (now >= *deadline)
                return -EPERM;
        }
    }

    /* The canonical path also covers a refreshed image at its new revision
     * before the broker can register its new device and inode numbers. */
    return path_key(file, &ctx) && denied(rules, &ctx.key, now) ? -EPERM : 0;
}

SEC("lsm/file_open")
int BPF_PROG(onpc_snap_open, struct file *file, int ret)
{
    return ret ? ret : check_file(file);
}

SEC("lsm/bprm_check_security")
int BPF_PROG(onpc_snap_exec, struct linux_binprm *bprm, int ret)
{
    return ret ? ret : check_file(bprm->file);
}

char LICENSE[] SEC("license") = "GPL";
