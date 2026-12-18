// SPDX-License-Identifier: GPL-2.0
/*
 * fp-bridge - connects Android's fingerprint service (AIDL
 * android.hardware.biometrics.fingerprint V3) with Linux (Pixel 6, local).
 *
 * Runs in the Android environment. Commands line by line on stdin, events
 * line by line on stdout:
 *
 *   session <user>            createSession (sensor from getSensorProps)
 *   challenge                 generateChallenge -> event challenge <value>
 *   revoke-challenge <value>  revokeChallenge
 *   enroll <hat-hex>          enroll with the gatekeeper's token (69 bytes)
 *   authenticate <value>      authenticate
 *   cancel                    end the running operation
 *   list | remove <id...> | auth-id | unlock <hat-hex>
 *   down <x> <y> <minor> <major> | up | bright
 *   end                       close the session
 *
 * It also provides the services that Goodix' service relies on:
 * Google's IDisplay (only the bright spot under the finger, file in $FP_LHBM)
 * as well as empty ISensorManager and IPower (without them it waits 5 s).
 *
 * Build: aarch64-linux-android30-clang -O2 -Wall -o fp-bridge fp-bridge.c -ldl
 */
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

typedef struct AIBinder AIBinder;
typedef struct AIBinder_Class AIBinder_Class;
typedef struct AParcel AParcel;
typedef struct AStatus AStatus;
typedef struct AIBinder_DeathRecipient AIBinder_DeathRecipient;
typedef int32_t binder_status_t;
typedef uint32_t transaction_code_t;

#define FUNCTIONS(F) \
    F(AIBinder_Class *, AIBinder_Class_define, (const char *, void *(*)(void *), void (*)(void *), \
        binder_status_t (*)(AIBinder *, transaction_code_t, const AParcel *, AParcel *))) \
    F(AIBinder *, AIBinder_new, (const AIBinder_Class *, void *)) \
    F(bool, AIBinder_associateClass, (AIBinder *, const AIBinder_Class *)) \
    F(void, AIBinder_markVintfStability, (AIBinder *)) \
    F(void, AIBinder_decStrong, (AIBinder *)) \
    F(binder_status_t, AIBinder_prepareTransaction, (AIBinder *, AParcel **)) \
    F(binder_status_t, AIBinder_transact, (AIBinder *, transaction_code_t, AParcel **, AParcel **, uint32_t)) \
    F(AIBinder_DeathRecipient *, AIBinder_DeathRecipient_new, (void (*)(void *))) \
    F(binder_status_t, AIBinder_linkToDeath, (AIBinder *, AIBinder_DeathRecipient *, void *)) \
    F(void, AParcel_delete, (AParcel *)) \
    F(int32_t, AParcel_getDataPosition, (const AParcel *)) \
    F(binder_status_t, AParcel_setDataPosition, (const AParcel *, int32_t)) \
    F(binder_status_t, AParcel_writeInt32, (AParcel *, int32_t)) \
    F(binder_status_t, AParcel_writeInt64, (AParcel *, int64_t)) \
    F(binder_status_t, AParcel_writeFloat, (AParcel *, float)) \
    F(binder_status_t, AParcel_writeBool, (AParcel *, bool)) \
    F(binder_status_t, AParcel_writeString, (AParcel *, const char *, int32_t)) \
    F(binder_status_t, AParcel_writeStrongBinder, (AParcel *, AIBinder *)) \
    F(binder_status_t, AParcel_writeInt32Array, (AParcel *, const int32_t *, int32_t)) \
    F(binder_status_t, AParcel_writeByteArray, (AParcel *, const int8_t *, int32_t)) \
    F(binder_status_t, AParcel_readInt32, (const AParcel *, int32_t *)) \
    F(binder_status_t, AParcel_readInt64, (const AParcel *, int64_t *)) \
    F(binder_status_t, AParcel_readByte, (const AParcel *, int8_t *)) \
    F(binder_status_t, AParcel_readBool, (const AParcel *, bool *)) \
    F(binder_status_t, AParcel_readStrongBinder, (const AParcel *, AIBinder **)) \
    F(binder_status_t, AParcel_readInt32Array, (const AParcel *, void *, \
        bool (*)(void *, int32_t, int32_t **))) \
    F(binder_status_t, AParcel_readStatusHeader, (const AParcel *, AStatus **)) \
    F(bool, AStatus_isOk, (const AStatus *)) \
    F(const char *, AStatus_getDescription, (const AStatus *)) \
    F(void, AStatus_delete, (AStatus *)) \
    F(AIBinder *, AServiceManager_waitForService, (const char *)) \
    F(int32_t, AServiceManager_addService, (AIBinder *, const char *)) \
    F(void, ABinderProcess_setThreadPoolMaxThreadCount, (uint32_t)) \
    F(void, ABinderProcess_startThreadPool, (void))

#define DECLARE(r, n, a) static r (*p_##n) a;
FUNCTIONS(DECLARE)

#define CODE_VERSION    16777215
#define CODE_HASH       16777214

static pthread_mutex_t output_lock = PTHREAD_MUTEX_INITIALIZER;
static const char *lhbm_file;
static bool lhbm;
static AIBinder *service, *session, *cancel_signal;
static const AIBinder_Class *k_cancel;
static int32_t sensor;

static void report(const char *f, ...)
{
    va_list a;

    pthread_mutex_lock(&output_lock);
    va_start(a, f);
    vprintf(f, a);
    va_end(a);
    putchar('\n');
    fflush(stdout);
    pthread_mutex_unlock(&output_lock);
}

static void *create(void *a) { return a; }
static void destroy(void *d) { (void)d; }

/* reply without error; the return values follow */
static void good(AParcel *out) { p_AParcel_writeInt32(out, 0); }

static void unsupported(AParcel *out)
{
    p_AParcel_writeInt32(out, -7);  /* EX_UNSUPPORTED_OPERATION */
    p_AParcel_writeString(out, NULL, -1);
    p_AParcel_writeInt32(out, 0);
}

static bool array_alloc(void *d, int32_t n, int32_t **p)
{
    int32_t **z = d;

    if (n < 0)
        return true;
    *z = calloc(n + 1, 4);  /* [0] = count */
    if (!*z)
        return false;
    **z = n;
    *p = *z + 1;
    return true;
}

/* ISessionCallback V3 */
static binder_status_t callback(AIBinder *b, transaction_code_t c, const AParcel *in, AParcel *out)
{
    static const char *names[] = { [10] = "lockout-cleared", [11] = "interaction",
                                   [12] = "enumerated", [13] = "removed" };
    int32_t i = 0, k = 0, *f = NULL;
    int64_t l = 0;
    int8_t y = 0;
    char z[1024];
    size_t n;

    (void)b;
    switch (c) {
    case 1:
        p_AParcel_readInt64(in, &l);
        report("event challenge %lld", (long long)l);
        break;
    case 2:
        report("event challenge-revoked");
        break;
    case 3:
    case 4:
        p_AParcel_readByte(in, &y);
        p_AParcel_readInt32(in, &i);
        report("event %s %d %d", c == 3 ? "acquired" : "error", y, i);
        break;
    case 5:
        p_AParcel_readInt32(in, &i);
        p_AParcel_readInt32(in, &k);
        report("event enrolled %d %d", i, k);
        break;
    case 6:
        p_AParcel_readInt32(in, &i);
        report("event authenticated %d", i);
        break;
    case 7:
        report("event rejected");
        break;
    case 8:
        p_AParcel_readInt64(in, &l);
        report("event lockout %lld", (long long)l);
        break;
    case 9:
        report("event lockout-permanent");
        break;
    case 10:
    case 11:
        report("event %s", names[c]);
        break;
    case 12:
    case 13:
        p_AParcel_readInt32Array(in, &f, array_alloc);
        n = snprintf(z, sizeof(z), "event %s", names[c]);
        for (i = 0; f && i < f[0] && n < sizeof(z) - 16; i++)
            n += snprintf(z + n, sizeof(z) - n, " %d", f[i + 1]);
        report("%s", z);
        free(f);
        break;
    case 14:
        p_AParcel_readInt64(in, &l);
        report("event auth-id %lld", (long long)l);
        break;
    case 15:
        report("event auth-id-invalid");
        break;
    case 16:
        report("event closed");
        break;
    case CODE_VERSION:
        good(out);
        p_AParcel_writeInt32(out, 3);
        return 0;
    case CODE_HASH:
        good(out);
        p_AParcel_writeString(out, "", 0);
        return 0;
    default:
        report("event unknown %u", c);
        unsupported(out);
        return 0;
    }
    good(out);
    return 0;
}

static bool lhbm_set(bool on)
{
    int fd = lhbm_file ? open(lhbm_file, O_WRONLY | O_CLOEXEC) : -1;
    bool ok = fd >= 0 && write(fd, on ? "1" : "0", 1) == 1;

    if (!ok)
        report("note bright spot %d: %s", on, lhbm_file ? strerror(errno) : "no file");
    if (fd >= 0)
        close(fd);
    lhbm = ok && on;
    return ok;
}

/* Google's IDisplay V4: only the commands for the bright spot */
static binder_status_t display(AIBinder *b, transaction_code_t c, const AParcel *in, AParcel *out)
{
    bool on = false;

    (void)b;
    switch (c) {
    case 8:                 /* isLhbmSupported */
        good(out);
        p_AParcel_writeBool(out, lhbm_file);
        break;
    case 9:                 /* setLhbmState */
        p_AParcel_readBool(in, &on);
        if (!lhbm_set(on)) {
            unsupported(out);
            break;
        }
        good(out);
        report("event bright %d", on);
        break;
    case 10:                /* getLhbmState */
        good(out);
        p_AParcel_writeBool(out, lhbm);
        break;
    case CODE_VERSION:
        good(out);
        p_AParcel_writeInt32(out, 4);
        break;
    case CODE_HASH:
        good(out);
        p_AParcel_writeString(out, "", 0);
        break;
    default:
        report("note IDisplay call %u", c);
        unsupported(out);
    }
    return 0;
}

static binder_status_t empty(AIBinder *b, transaction_code_t c, const AParcel *in, AParcel *out)
{
    (void)b; (void)in;
    if (c == CODE_VERSION) {
        good(out);
        p_AParcel_writeInt32(out, 1);
    } else {
        unsupported(out);
    }
    return 0;
}

static void died(void *c)
{
    (void)c;
    report("event service-died");
    if (lhbm)
        lhbm_set(false);
    _exit(3);
}

static void offer(const char *name, const char *class_name,
                  binder_status_t (*f)(AIBinder *, transaction_code_t, const AParcel *, AParcel *))
{
    AIBinder *b = p_AIBinder_new(p_AIBinder_Class_define(class_name, create, destroy, f), NULL);
    int32_t r;

    p_AIBinder_markVintfStability(b);
    r = p_AServiceManager_addService(b, name);
    if (r)
        report("note addService %s: %d", name, r);
}

/* finish the call; *out stays open on success so the return value can be read */
static bool transact(AIBinder *target, const char *what, transaction_code_t c, AParcel **in, AParcel **out)
{
    AParcel *r = NULL;
    AStatus *s = NULL;
    binder_status_t e = p_AIBinder_transact(target, c, in, &r, 0);
    bool ok = !e && !p_AParcel_readStatusHeader(r, &s) && p_AStatus_isOk(s);

    if (!ok)
        report("failed %s %d %s", what, e, s ? p_AStatus_getDescription(s) : "-");
    if (s)
        p_AStatus_delete(s);
    if (ok && out)
        *out = r;
    else if (r)
        p_AParcel_delete(r);
    if (ok && !out)
        report("ok %s", what);
    return ok;
}

static bool prepare(AIBinder *target, const char *what, AParcel **p)
{
    if (!target) {
        report("failed %s: no session", what);
        return false;
    }
    return !p_AIBinder_prepareTransaction(target, p);
}

/* the operation returns an ICancellationSignal */
static void operation(const char *what, transaction_code_t c, AParcel **in)
{
    AParcel *out;

    if (!transact(session, what, c, in, &out))
        return;
    if (cancel_signal)
        p_AIBinder_decStrong(cancel_signal);
    cancel_signal = NULL;
    p_AParcel_readStrongBinder(out, &cancel_signal);
    if (cancel_signal)
        p_AIBinder_associateClass(cancel_signal, k_cancel);
    p_AParcel_delete(out);
    report("ok %s", what);
}

/* token: hw_auth_token_t (69 bytes, packed) -> HardwareAuthToken (AIDL) */
static bool hat_write(AParcel *p, const char *hex)
{
    struct __attribute__((packed)) {
        uint8_t version;
        uint64_t challenge, user, authenticator;
        uint32_t type;
        uint64_t time;
        int8_t mac[32];
    } t;
    int32_t a, e, az;
    size_t i;

    _Static_assert(sizeof(t) == 69, "hw_auth_token_t");
    for (i = 0; i < sizeof(t); i++)
        if (sscanf(hex + 2 * i, "%2hhx", (uint8_t *)&t + i) != 1)
            return false;
    p_AParcel_writeInt32(p, 1);
    a = p_AParcel_getDataPosition(p);
    p_AParcel_writeInt32(p, 0);
    p_AParcel_writeInt64(p, t.challenge);
    p_AParcel_writeInt64(p, t.user);
    p_AParcel_writeInt64(p, t.authenticator);
    p_AParcel_writeInt32(p, __builtin_bswap32(t.type));
    p_AParcel_writeInt32(p, 1);     /* Timestamp */
    az = p_AParcel_getDataPosition(p);
    p_AParcel_writeInt32(p, 0);
    p_AParcel_writeInt64(p, __builtin_bswap64(t.time));
    e = p_AParcel_getDataPosition(p);
    p_AParcel_setDataPosition(p, az);
    p_AParcel_writeInt32(p, e - az);
    p_AParcel_setDataPosition(p, e);
    p_AParcel_writeByteArray(p, t.mac, sizeof(t.mac));
    e = p_AParcel_getDataPosition(p);
    p_AParcel_setDataPosition(p, a);
    p_AParcel_writeInt32(p, e - a);
    p_AParcel_setDataPosition(p, e);
    return true;
}

/* only the sensor number is needed: SensorProps[] -> CommonProps.sensorId */
static void sensor_read(void)
{
    AParcel *in, *out;
    int32_t n = 0, v[8] = { 0 };
    int i;

    if (!prepare(service, "sensor", &in) || !transact(service, "sensor", 1, &in, &out))
        return;
    p_AParcel_readInt32(out, &n);
    for (i = 0; n > 0 && i < 8; i++)
        p_AParcel_readInt32(out, &v[i]);
    /* [0] present, [1] size, [2] CommonProps present, [3] size, [4] sensorId, [5] strength, [6] maximum count */
    sensor = v[4];
    report("sensor count=%d id=%d strength=%d at-most=%d", n, v[4], v[5], v[6]);
    p_AParcel_delete(out);
}

static void command(char *z)
{
    const AIBinder_Class *k;
    char *what = strtok(z, " \n"), *a = strtok(NULL, "\n");
    AParcel *p, *out = NULL;
    int32_t ids[32], n = 0;
    static const AIBinder_Class *k_callback;
    static AIBinder *cb;

    if (!what)
        return;
    if (!strcmp(what, "session")) {
        if (!k_callback)
            k_callback = p_AIBinder_Class_define(
                "android.hardware.biometrics.fingerprint.ISessionCallback",
                create, destroy, callback);
        if (!cb) {
            cb = p_AIBinder_new(k_callback, NULL);
            p_AIBinder_markVintfStability(cb);
        }
        if (!prepare(service, what, &p))
            return;
        p_AParcel_writeInt32(p, sensor);
        p_AParcel_writeInt32(p, a ? atoi(a) : 0);
        p_AParcel_writeStrongBinder(p, cb);
        if (!transact(service, what, 2, &p, &out))
            return;
        p_AParcel_readStrongBinder(out, &session);
        p_AParcel_delete(out);
        k = p_AIBinder_Class_define("android.hardware.biometrics.fingerprint.ISession",
                                    create, destroy, empty);
        if (session && p_AIBinder_associateClass(session, k))
            report("ok session");
        else
            report("failed session");
        return;
    }
    if (!strcmp(what, "cancel")) {
        /* ICancellationSignal.cancel is oneway: no reply, the end is reported by onError(CANCELED) */
        if (prepare(cancel_signal, what, &p)) {
            p_AIBinder_transact(cancel_signal, 1, &p, &out, 1);
            if (out)
                p_AParcel_delete(out);
            report("ok %s", what);
        }
        return;
    }
    if (!prepare(session, what, &p))
        return;
    if (!strcmp(what, "challenge")) {
        transact(session, what, 1, &p, NULL);
    } else if (!strcmp(what, "revoke-challenge") && a) {
        p_AParcel_writeInt64(p, strtoll(a, NULL, 0));
        transact(session, what, 2, &p, NULL);
    } else if ((!strcmp(what, "enroll") || !strcmp(what, "unlock")) && a) {
        if (!hat_write(p, a)) {
            p_AParcel_delete(p);
            report("failed %s: token", what);
        } else if (*what == 'e') {
            operation(what, 3, &p);
        } else {
            transact(session, what, 10, &p, NULL);
        }
    } else if (!strcmp(what, "authenticate")) {
        p_AParcel_writeInt64(p, a ? strtoll(a, NULL, 0) : 0);
        operation(what, 4, &p);
    } else if (!strcmp(what, "list")) {
        transact(session, what, 6, &p, NULL);
    } else if (!strcmp(what, "remove") && a) {
        for (a = strtok(a, " "); a && n < 32; a = strtok(NULL, " "))
            ids[n++] = atoi(a);
        p_AParcel_writeInt32Array(p, ids, n);
        transact(session, what, 7, &p, NULL);
    } else if (!strcmp(what, "auth-id")) {
        transact(session, what, 8, &p, NULL);
    } else if ((!strcmp(what, "down") && a) || !strcmp(what, "up")) {
        /*
         * The variant with PointerContext like Android's SystemUI: only it sets the "finger is on" flag
         * that the service queries during authentication. With onPointerDown every authentication ends
         * after a few ms as "lifted too quickly" (enrolling works with it too).
         */
        bool down = *what == 'd';
        struct timespec t;
        int x = 0, y = 0, start, end;
        float k1 = 0, g = 0;

        if (down)
            sscanf(a, "%d %d %f %f", &x, &y, &k1, &g);
        clock_gettime(CLOCK_MONOTONIC, &t);
        p_AParcel_writeInt32(p, 1);
        start = p_AParcel_getDataPosition(p);
        p_AParcel_writeInt32(p, 0);
        p_AParcel_writeInt32(p, 0);             /* pointerId */
        p_AParcel_writeFloat(p, x);
        p_AParcel_writeFloat(p, y);
        p_AParcel_writeFloat(p, k1);            /* minor */
        p_AParcel_writeFloat(p, g);             /* major */
        p_AParcel_writeFloat(p, 0);             /* orientation */
        p_AParcel_writeBool(p, false);          /* isAod */
        p_AParcel_writeInt64(p, t.tv_sec * 1000LL + t.tv_nsec / 1000000);       /* time */
        p_AParcel_writeInt64(p, t.tv_sec * 1000LL + t.tv_nsec / 1000000);       /* gestureStart */
        end = p_AParcel_getDataPosition(p);
        p_AParcel_setDataPosition(p, start);
        p_AParcel_writeInt32(p, end - start);
        p_AParcel_setDataPosition(p, end);
        transact(session, what, down ? 18 : 19, &p, NULL);
    } else if (!strcmp(what, "bright")) {
        transact(session, what, 14, &p, NULL);
    } else if (!strcmp(what, "end")) {
        if (transact(session, what, 11, &p, NULL))
            session = NULL;
    } else {
        p_AParcel_delete(p);
        report("failed %s: unknown command", what);
    }
}

int main(void)
{
    void *h = dlopen("libbinder_ndk.so", RTLD_NOW);
    const AIBinder_Class *k;
    char z[4096];

    if (!h) {
        fprintf(stderr, "fp-bridge: %s\n", dlerror());
        return 1;
    }
#define LOOKUP(r, n, a) \
    if (!(*(void **)&p_##n = dlsym(h, #n))) { fprintf(stderr, "fp-bridge: %s missing\n", #n); return 1; }
    FUNCTIONS(LOOKUP)

    lhbm_file = getenv("FP_LHBM");
    p_ABinderProcess_setThreadPoolMaxThreadCount(2);
    p_ABinderProcess_startThreadPool();
    offer("com.google.hardware.pixel.display.IDisplay/default",
          "com.google.hardware.pixel.display.IDisplay", display);
    offer("android.frameworks.sensorservice.ISensorManager/default",
          "android.frameworks.sensorservice.ISensorManager", empty);

    offer("android.hardware.power.IPower/default", "android.hardware.power.IPower", empty);

    report("waiting");
    service = p_AServiceManager_waitForService("android.hardware.biometrics.fingerprint.IFingerprint/default");
    if (!service)
        return 2;
    k = p_AIBinder_Class_define("android.hardware.biometrics.fingerprint.IFingerprint",
                                create, destroy, empty);
    if (!p_AIBinder_associateClass(service, k))
        return 2;
    k_cancel = p_AIBinder_Class_define("android.hardware.biometrics.common.ICancellationSignal",
                                       create, destroy, empty);
    p_AIBinder_linkToDeath(service, p_AIBinder_DeathRecipient_new(died), NULL);
    sensor_read();
    report("ready");

    while (fgets(z, sizeof(z), stdin))
        command(z);
    if (lhbm)
        lhbm_set(false);
    _exit(0);
}
