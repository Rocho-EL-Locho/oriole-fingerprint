// SPDX-License-Identifier: GPL-2.0
/*
 * libfpprop.so - Android's settings (properties) for the fingerprint
 * environment, via LD_PRELOAD: one file per setting under /data/props.
 * Adds the calls that libprop.so (modem) does not know: libbase reads through
 * __system_property_find and __system_property_read_callback.
 */
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

struct prop_info {
    char name[128];
};

static int read_prop(const char *name, char *value, size_t n)
{
    char p[192];
    ssize_t l;
    int fd;

    if (strchr(name, '/') || *name == '.')
        return -1;
    snprintf(p, sizeof(p), "/data/props/%s", name);
    fd = open(p, O_RDONLY | O_CLOEXEC);
    if (fd < 0)
        return -1;
    l = read(fd, value, n - 1);
    close(fd);
    if (l < 0)
        return -1;
    value[l] = 0;
    return l;
}

const struct prop_info *__system_property_find(const char *name)
{
    struct prop_info *p;
    char w[92];

    if (read_prop(name, w, sizeof(w)) < 0)
        return NULL;
    /* stays valid until the process ends, like on Android; lookups only happen at startup */
    p = calloc(1, sizeof(*p));
    if (p)
        strncpy(p->name, name, sizeof(p->name) - 1);
    return p;
}

void __system_property_read_callback(const struct prop_info *p,
                                     void (*f)(void *, const char *, const char *, uint32_t), void *d)
{
    char w[92] = "";

    read_prop(p->name, w, sizeof(w));
    f(d, p->name, w, 1);
}

int __system_property_get(const char *name, char *value)
{
    int l = read_prop(name, value, 92);

    if (l < 0)
        *value = 0;
    return l < 0 ? 0 : l;
}

int __system_property_set(const char *name, const char *value)
{
    char p[192], t[200];
    int fd;

    if (strchr(name, '/') || *name == '.' || strlen(value) >= 92)
        return -1;
    snprintf(p, sizeof(p), "/data/props/%s", name);
    snprintf(t, sizeof(t), "/data/props/.new%d", gettid());
    fd = open(t, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0644);
    if (fd < 0 || write(fd, value, strlen(value)) < 0)
        return -1;
    close(fd);
    return rename(t, p);
}
