/* SPDX-License-Identifier: CC-BY-NC-SA-4.0
 *
 * P2873 AirPlay Stream-111 LD_PRELOAD hook for Audi A8 (D5) MH2p P2873.
 * Derived from fifthBro/mh2p-cluster (v1256, CC BY-NC-SA 4.0) /info schema,
 * SETUP stream-111 negotiation, UUIDs, listener ports, and /cluster_h264_shm IPC.
 *
 * Hooks AirPlayCopyServerInfo and AirPlayReceiverSessionSetup inside stock
 * dio_manager via host CoreFoundation/AirPlay symbols:
 *   - Passive logging when MH2P_OBSERVE_SETUP=1 (optional /tmp or /dev/shmem log)
 *   - Active dual-screen mode when MH2P_CAP_PROBE=1 and /tmp/p2873-cap-apply exists:
 *       * advertises Instrument Cluster altScreen (1920x720, type 111) in /info
 *       * negotiates extendedFeatures/enabledFeatures (altScreen, viewAreas)
 *       * accepts stream 111 on AF_INET6 TCP :6100, derives ChaCha20-Poly1305
 *         session key, decrypts AVCC/NALUs, sends showUI("maps:/car/instrumentcluster")
 *         and forceKeyFrame, and writes Annex-B H.264 into /cluster_h264_shm.
 *
 * OBSERVER_TEST injects mock CoreFoundation and log sinks for host unit tests.
 */
typedef __SIZE_TYPE__ size_t;
typedef __UINTPTR_TYPE__ uintptr;
typedef long long s64;
typedef unsigned long long u64;

typedef void *(*info_fn)(void *, void *, void *);
typedef int (*setup_fn)(void *, void *, void **);
typedef void *(*cf_create_fn)(void *, const char *, unsigned);
typedef const void *(*cf_get_fn)(const void *, const void *);
typedef long (*cf_count_fn)(const void *);
typedef const void *(*cf_at_fn)(const void *, long);
typedef int (*cf_num_fn)(const void *, int, void *);
typedef int (*cf_str_fn)(const void *, char *, long, unsigned);
typedef void (*cf_release_fn)(const void *);
typedef unsigned long (*cf_type_fn)(const void *);
typedef unsigned long (*cf_typeid_fn)(void);
typedef void *(*cf_dict_create_fn)(void *, unsigned long, const void *, const void *);
typedef void *(*cf_dict_create_copy_fn)(void *, unsigned long, const void *);
typedef void (*cf_dict_set_fn)(void *, const void *, const void *);
typedef void (*cf_dict_remove_fn)(void *, const void *);
typedef void *(*cf_array_create_fn)(void *, unsigned long, const void *);
typedef void *(*cf_array_create_copy_fn)(void *, unsigned long, const void *);
typedef void (*cf_array_append_fn)(void *, const void *);
typedef void *(*cf_number_create_fn)(void *, int, const void *);
typedef int (*socket_fn)(int, int, int);
typedef int (*setsockopt_fn)(int, int, int, const void *, unsigned);
typedef int (*bind_fn)(int, const void *, unsigned);
typedef int (*listen_fn)(int, int);
typedef int (*accept_fn)(int, void *, unsigned *);
typedef long (*read_fn)(int, void *, unsigned long);
typedef int (*close_fn)(int);
typedef int (*pthread_create_fn)(void *, const void *, void *(*)(void *), void *);
typedef int (*pthread_detach_fn)(unsigned long);
typedef int (*pairing_derive_fn)(void *, const void *, size_t, const void *, size_t, size_t, void *);
typedef void (*chacha_init_fn)(void *, const void *, const void *);
typedef void (*chacha_aad_fn)(void *, const void *, size_t);
typedef size_t (*chacha_decrypt_fn)(void *, const void *, size_t, void *);
typedef size_t (*chacha_verify_fn)(void *, void *, const void *, int *);
typedef int (*send_cmd_fn)(void *, const void *, void *, void *);
typedef int (*shm_open_fn)(const char *, int, unsigned);
typedef int (*ftruncate_fn)(int, long);
typedef void *(*mmap_fn)(void *, size_t, int, int, int, long);
typedef int (*fchmod_fn)(int, unsigned);

#ifdef OBSERVER_TEST
extern void *test_resolve(const char *name);
extern int *test_errno(void);
extern long test_write(int, const void *, unsigned long);
extern int test_enabled(void);
#define errno_ptr test_errno
#define sink_write test_write
#else
extern void *dlsym(void *, const char *);
extern void *dlopen(const char *, int);
extern char *getenv(const char *);
extern int *__get_errno_ptr(void);
extern long write(int, const void *, unsigned long);
extern int open(const char *, int, ...);
extern int close(int);
extern int access(const char *, int);
#define errno_ptr __get_errno_ptr
#define sink_write write
#endif

#define MAX_LOGS 64u
#define LINE_CAP 512u
#define STR_CAP 64u
#define MAX_STREAMS 4

#define CF_UTF8 0x08000100u
#define CF_NUM_SINT64 4       /* kCFNumberSInt64Type */
#define CF_NUM_INT 9          /* kCFNumberIntType */
#define CF_NUM_LONG_LONG 11   /* kCFNumberLongLongType */

static info_fn original_info;
static setup_fn original_setup;
static cf_create_fn cf_string_create;
static cf_get_fn cf_dict_get;
static cf_count_fn cf_array_count;
static cf_at_fn cf_array_at;
static cf_num_fn cf_number_get;
static cf_str_fn cf_string_get;
static cf_release_fn cf_release;
static cf_type_fn cf_get_type_id;
static cf_typeid_fn cf_dict_type;
static cf_typeid_fn cf_array_type;
static cf_typeid_fn cf_number_type;
static cf_typeid_fn cf_string_type;
#if !defined(OBSERVER_TEST) || defined(OBSERVER_CAP_TEST)
static cf_dict_create_fn cf_dict_create;
static cf_dict_create_copy_fn cf_dict_create_copy;
static cf_dict_set_fn cf_dict_set;
static cf_dict_remove_fn cf_dict_remove;
static cf_array_create_fn cf_array_create;
static cf_array_create_copy_fn cf_array_create_copy;
static cf_array_append_fn cf_array_append;
static cf_number_create_fn cf_number_create;
static const void *cf_array_callbacks;
static const void *cf_dict_key_callbacks;
static const void *cf_dict_val_callbacks;
#ifndef OBSERVER_TEST
static socket_fn fn_socket;
static setsockopt_fn fn_setsockopt;
static bind_fn fn_bind;
static listen_fn fn_listen;
static accept_fn fn_accept;
static read_fn fn_read;
static close_fn fn_close;
static pthread_create_fn fn_pthread_create;
static pthread_detach_fn fn_pthread_detach;
static pairing_derive_fn fn_pairing_derive;
static chacha_init_fn fn_chacha_init;
static chacha_aad_fn fn_chacha_aad;
static chacha_decrypt_fn fn_chacha_decrypt;
static chacha_verify_fn fn_chacha_verify;
static send_cmd_fn fn_send_cmd;
static shm_open_fn fn_shm_open;
static ftruncate_fn fn_ftruncate;
static mmap_fn fn_mmap;
static fchmod_fn fn_fchmod;
#endif
#endif

static int enabled;
static int cf_ready;
static int log_fd = 2;
static unsigned log_count;

static void emit(const char *text, size_t length)
{
    int *slot = errno_ptr();
    int saved = *slot;
    if (log_fd >= 0 && length != 0) (void)sink_write(log_fd, text, length);
    *slot = saved;
}

static void log_text(const char *text, size_t length)
{
    if (log_count >= MAX_LOGS) return;
    ++log_count;
    emit(text, length);
}

static unsigned put(char *buf, unsigned n, const char *text, unsigned length)
{
    unsigned i;
    if (length > LINE_CAP - n) length = LINE_CAP - n;
    for (i = 0; i < length; ++i) buf[n + i] = text[i];
    return n + length;
}

static unsigned put_cstr(char *buf, unsigned n, const char *text)
{
    unsigned length = 0;
    while (text[length] != 0) ++length;
    return put(buf, n, text, length);
}

static unsigned put_uint(char *buf, unsigned n, u64 value)
{
    char digits[24];
    unsigned d = 0;
    do { digits[d++] = (char)('0' + (unsigned)(value % 10u)); value /= 10u; } while (value);
    while (d) {
        if (n >= LINE_CAP) return n;
        buf[n++] = digits[--d];
    }
    return n;
}

#ifndef OBSERVER_TEST
static unsigned put_hex8(char *buf, unsigned n, unsigned char byte)
{
    static const char hex[] = "0123456789abcdef";
    if (n + 2 > LINE_CAP) return n;
    buf[n++] = hex[(byte >> 4) & 0xf];
    buf[n++] = hex[byte & 0xf];
    return n;
}
#endif

static unsigned put_int(char *buf, unsigned n, s64 value)
{
    if (value < 0) {
        if (n >= LINE_CAP) return n;
        buf[n++] = '-';
        return put_uint(buf, n, (u64)(0 - (u64)value));
    }
    return put_uint(buf, n, (u64)value);
}

static void log_line(char *buf, unsigned n)
{
    buf[n < LINE_CAP ? n : LINE_CAP - 1] = '\n';
    log_text(buf, (n < LINE_CAP ? n : LINE_CAP - 1) + 1);
}

static int is_kind(const void *object, unsigned long kind)
{
    if (object == 0 || cf_get_type_id == 0) return 0;
    return cf_get_type_id(object) == kind;
}

static int is_dict(const void *object)
{
    return cf_dict_type != 0 && is_kind(object, cf_dict_type());
}

static int is_array(const void *object)
{
    return cf_array_type != 0 && is_kind(object, cf_array_type());
}

static int is_number(const void *object)
{
    return cf_number_type != 0 && is_kind(object, cf_number_type());
}

static int is_string(const void *object)
{
    return cf_string_type != 0 && is_kind(object, cf_string_type());
}

static const void *dict_value(const void *dict, const char *key)
{
    const void *value;
    void *cfkey;
    if (!is_dict(dict) || cf_string_create == 0 || cf_dict_get == 0) return 0;
    cfkey = cf_string_create(0, key, CF_UTF8);
    if (cfkey == 0) return 0;
    value = cf_dict_get(dict, cfkey);
    if (cf_release != 0) cf_release(cfkey);
    return value;
}

static int dict_number(const void *dict, const char *key, s64 *out)
{
    const void *value = dict_value(dict, key);
    int number;
    s64 wide;
    if (!is_number(value) || cf_number_get == 0) return 0;
    if (cf_number_get(value, CF_NUM_LONG_LONG, &wide)) {
        *out = wide;
        return 1;
    }
    if (cf_number_get(value, CF_NUM_SINT64, &wide)) {
        *out = wide;
        return 1;
    }
    if (cf_number_get(value, CF_NUM_INT, &number)) {
        *out = number;
        return 1;
    }
    return 0;
}

static int dict_string(const void *dict, const char *key, char *out, unsigned cap)
{
    const void *value = dict_value(dict, key);
    if (!is_string(value) || cf_string_get == 0 || cap == 0) return 0;
    return cf_string_get(value, out, (long)cap, CF_UTF8) != 0;
}

static long array_count(const void *array)
{
    if (!is_array(array) || cf_array_count == 0) return -1;
    return cf_array_count(array);
}

static const void *array_at(const void *array, long index)
{
    if (!is_array(array) || cf_array_at == 0) return 0;
    return cf_array_at(array, index);
}

static void log_display(const void *display, unsigned index)
{
    char line[LINE_CAP];
    char name[STR_CAP];
    unsigned n = 0;
    s64 type, width, height, fps, width_mm, height_mm;
    name[0] = 0;
    (void)dict_string(display, "name", name, sizeof(name));
    n = put_cstr(line, n, "P2873-observer: INFO dpy");
    n = put_uint(line, n, index);
    n = put_cstr(line, n, " name=");
    n = put_cstr(line, n, name[0] != 0 ? name : "-");
    n = put_cstr(line, n, " type=");
    n = put_int(line, n, dict_number(display, "type", &type) ? type : -1);
    n = put_cstr(line, n, " w=");
    n = put_int(line, n, dict_number(display, "widthPixels", &width) ? width : -1);
    n = put_cstr(line, n, " h=");
    n = put_int(line, n, dict_number(display, "heightPixels", &height) ? height : -1);
    n = put_cstr(line, n, " fps=");
    n = put_int(line, n, dict_number(display, "maxFPS", &fps) ? fps : -1);
    n = put_cstr(line, n, " wmm=");
    n = put_int(line, n, dict_number(display, "widthPhysical", &width_mm) ? width_mm : -1);
    n = put_cstr(line, n, " hmm=");
    n = put_int(line, n, dict_number(display, "heightPhysical", &height_mm) ? height_mm : -1);
    log_line(line, n);
}

static void log_info(const void *info)
{
    char line[LINE_CAP];
    const void *displays;
    long count;
    long panels;
    long features;
    long ext_features;
    long i;
    unsigned n = 0;
    if (!is_dict(info)) return;
    displays = dict_value(info, "displays");
    count = array_count(displays);
    panels = array_count(dict_value(info, "displayPanels"));
    features = array_count(dict_value(info, "enabledFeatures"));
    ext_features = array_count(dict_value(info, "extendedFeatures"));
    n = put_cstr(line, n, "P2873-observer: INFO displays=");
    n = put_int(line, n, count);
    n = put_cstr(line, n, " altScreen=");
    n = put_int(line, n, dict_value(info, "altScreen") != 0 ? 1 : 0);
    n = put_cstr(line, n, " panels=");
    n = put_int(line, n, panels);
    n = put_cstr(line, n, " features=");
    n = put_int(line, n, features);
    n = put_cstr(line, n, " extFeatures=");
    n = put_int(line, n, ext_features);
    log_line(line, n);
    for (i = 0; i < count && i < MAX_STREAMS; ++i) {
        const void *display = array_at(displays, i);
        if (is_dict(display)) log_display(display, (unsigned)i);
    }
}

static void log_stream(const void *stream, unsigned index, int response)
{
    char line[LINE_CAP];
    unsigned n = 0;
    s64 type, port, connection;
    n = put_cstr(line, n, "P2873-observer: ");
    n = put_cstr(line, n, response ? "resp" : "req");
    n = put_uint(line, n, index);
    n = put_cstr(line, n, " type=");
    n = put_int(line, n, dict_number(stream, "type", &type) ? type : -1);
    n = put_cstr(line, n, " port=");
    n = put_int(line, n, dict_number(stream, "dataPort", &port) ? port : -1);
    if (!response) {
        n = put_cstr(line, n, " conn=");
        if (dict_number(stream, "streamConnectionID", &connection))
            n = put_uint(line, n, (u64)connection);
        else
            n = put_int(line, n, -1);
    }
    log_line(line, n);
}

static void log_streams(const void *dict, int response)
{
    const void *streams = dict_value(dict, "streams");
    long count = array_count(streams);
    long i;
    if (count < 0) return;
    for (i = 0; i < count && i < MAX_STREAMS; ++i) {
        const void *stream = array_at(streams, i);
        if (is_dict(stream)) log_stream(stream, (unsigned)i, response);
    }
}

static void log_setup(const void *request, void **response, int result)
{
    char line[LINE_CAP];
    unsigned n = 0;
    long req_streams = is_dict(request) ? array_count(dict_value(request, "streams")) : -1;
    long resp_streams = (result == 0 && response != 0 && is_dict(*response))
                            ? array_count(dict_value(*response, "streams")) : -1;
    int req_feat = (is_dict(request) && dict_value(request, "features") != 0) ? 1 : 0;
    long resp_feat = (result == 0 && response != 0 && is_dict(*response))
                         ? array_count(dict_value(*response, "enabledFeatures")) : -1;
    n = put_cstr(line, n, "P2873-observer: SETUP result=");
    n = put_int(line, n, result);
    n = put_cstr(line, n, " reqStreams=");
    n = put_int(line, n, req_streams);
    n = put_cstr(line, n, " respStreams=");
    n = put_int(line, n, resp_streams);
    n = put_cstr(line, n, " reqFeat=");
    n = put_int(line, n, req_feat);
    n = put_cstr(line, n, " respFeat=");
    n = put_int(line, n, resp_feat);
    log_line(line, n);
    if (is_dict(request)) log_streams(request, 0);
    if (result == 0 && response != 0 && is_dict(*response)) log_streams(*response, 1);
}


#if !defined(OBSERVER_TEST) || defined(OBSERVER_CAP_TEST)
static int cap_probe;
static int cap_enabled;

static int streq(const char *a, const char *b)
{
    while (*a != 0 && *a == *b) { ++a; ++b; }
    return *a == *b;
}

static void *new_dict(void)
{
    if (cf_dict_create == 0 || cf_dict_key_callbacks == 0 || cf_dict_val_callbacks == 0) return 0;
    return cf_dict_create(0, 0, cf_dict_key_callbacks, cf_dict_val_callbacks);
}

static void *new_array(void)
{
    if (cf_array_create == 0 || cf_array_callbacks == 0) return 0;
    return cf_array_create(0, 0, cf_array_callbacks);
}

static void *make_key(const char *name)
{
    return cf_string_create != 0 ? cf_string_create(0, name, CF_UTF8) : 0;
}

static int set_i64(void *dict, const char *key, s64 value)
{
    void *k = make_key(key);
    int ok = 0;
    if (k != 0 && cf_number_create != 0 && cf_dict_set != 0) {
        s64 copy = value;
        void *number = cf_number_create(0, 4 /* kCFNumberSInt64Type */, &copy);
        if (number != 0) {
            cf_dict_set(dict, k, number);
            cf_release(number);
            ok = 1;
        }
    }
    if (k != 0) cf_release(k);
    return ok;
}

static int set_str(void *dict, const char *key, const char *value)
{
    void *k = make_key(key);
    void *v = make_key(value);
    int ok = 0;
    if (k != 0 && v != 0 && cf_dict_set != 0) {
        cf_dict_set(dict, k, v);
        ok = 1;
    }
    if (v != 0) cf_release(v);
    if (k != 0) cf_release(k);
    return ok;
}

static int array_has_string(const void *array, const char *text)
{
    long count = array_count(array);
    long i;
    char buffer[64];
    if (count < 0) return 0;
    for (i = 0; i < count; ++i) {
        const void *item = array_at(array, i);
        if (is_string(item) && cf_string_get != 0
            && cf_string_get(item, buffer, (long)sizeof(buffer), CF_UTF8)
            && streq(buffer, text)) {
            return 1;
        }
    }
    return 0;
}

static int set_val(void *dict, const char *key, const void *value, int replace)
{
    void *k = make_key(key);
    if (k == 0 || cf_dict_set == 0) return 0;
    if (replace && cf_dict_remove != 0) cf_dict_remove(dict, k);
    cf_dict_set(dict, k, value);
    cf_release(k);
    return 1;
}

static int set_empty_array(void *dict, const char *key)
{
    void *array = new_array();
    int ok;
    if (array == 0) return 0;
    ok = set_val(dict, key, array, 0);
    cf_release(array);
    return ok;
}

static int append_str(void *array, const char *text)
{
    void *value = make_key(text);
    if (value == 0 || cf_array_append == 0) return 0;
    cf_array_append(array, value);
    cf_release(value);
    return 1;
}

static int set_initial_video_streams(void *display, const void *stream_uuid)
{
    void *stream = new_dict();
    void *streams = new_array();
    int ok = 0;
    if (stream == 0 || streams == 0 || stream_uuid == 0) {
        if (stream != 0) cf_release(stream);
        if (streams != 0) cf_release(streams);
        return 0;
    }
    (void)set_val(stream, "uuid", stream_uuid, 0);
    (void)set_i64(stream, "originXPixels", 0);
    (void)set_i64(stream, "originYPixels", 0);
    (void)set_i64(stream, "zIndex", 0);
    cf_array_append(streams, stream);
    ok = set_val(display, "initialVideoStreams", streams, 0);
    cf_release(stream);
    cf_release(streams);
    return ok;
}

static int add_view_area(void *alt)
{
    void *areas = new_array();
    void *view = new_dict();
    void *safe = new_dict();
    int ok = 0;
    if (areas == 0 || view == 0 || safe == 0) {
        if (areas != 0) cf_release(areas);
        if (view != 0) cf_release(view);
        if (safe != 0) cf_release(safe);
        return 0;
    }
    (void)set_i64(view, "originXPixels", 0);
    (void)set_i64(view, "originYPixels", 0);
    (void)set_i64(view, "widthPixels", 1920);
    (void)set_i64(view, "heightPixels", 720);
    (void)set_i64(safe, "originXPixels", 500);
    (void)set_i64(safe, "originYPixels", 155);
    (void)set_i64(safe, "widthPixels", 940);
    (void)set_i64(safe, "heightPixels", 370);
    (void)set_val(view, "safeArea", safe, 0);
    cf_array_append(areas, view);
    ok = set_val(alt, "viewAreas", areas, 0);
    (void)set_i64(alt, "initialViewArea", 0);
    cf_release(safe);
    cf_release(view);
    cf_release(areas);
    return ok;
}

static int add_extended_features(void *info)
{
    void *array = new_array();
    int ok = 0;
    if (array == 0) return 0;
    (void)append_str(array, "altScreen");
    (void)append_str(array, "viewAreas");
    ok = set_val(info, "extendedFeatures", array, 1);
    cf_release(array);
    return ok;
}

static int cap_marker_present(void)
{
#ifndef OBSERVER_TEST
    static const char marker[] = "/tmp/p2873-cap-apply";
    return access(marker, 0) == 0;
#else
    return 1;
#endif
}

static int g_alt_port;
static void *g_alt_session;
static u64 g_alt_conn_id;

#ifndef OBSERVER_TEST
static int g_alt_listen_fd = -1;
#define ALT_RX_CAP (512u * 1024u)
#define ALT_DUMP_MAX (2u * 1024u * 1024u)
static unsigned char g_alt_rx_buf[ALT_RX_CAP];
static int g_alt_thread_started;

static int alt_send_command(void *session, const char *cmd_type, const char *url)
{
    static const char alt_uuid_str[] = "C1057E12-A0D1-4E20-B0C0-1057E12A0D10";
    void *cmd;
    void *params;
    int rc = -999;
    if (session == 0 || fn_send_cmd == 0) return -998;
    cmd = new_dict();
    params = new_dict();
    if (cmd == 0 || params == 0) {
        if (cmd != 0) cf_release(cmd);
        if (params != 0) cf_release(params);
        return -997;
    }
    (void)set_str(params, "uuid", alt_uuid_str);
    if (url != 0) (void)set_str(params, "url", url);
    (void)set_str(cmd, "type", cmd_type);
    (void)set_val(cmd, "params", params, 0);
    rc = fn_send_cmd(session, cmd, 0, 0);
    cf_release(params);
    cf_release(cmd);
    return rc;
}

#define ALT_SHM_MAGIC 0x48323634u
#define ALT_SHM_RING_SIZE (16u * 1024u * 1024u)

typedef struct {
    volatile unsigned magic;
    volatile unsigned write_pos;
    volatile unsigned total_bytes;
    volatile unsigned flags;
    unsigned char ring[ALT_SHM_RING_SIZE];
} alt_h264_shm_t;

static alt_h264_shm_t *g_alt_shm;
static unsigned g_alt_shm_wp;

static int alt_shm_init(int reset)
{
    if (g_alt_shm == 0) {
        int fd;
        void *p;
        if (fn_shm_open == 0 || fn_ftruncate == 0 || fn_mmap == 0 || fn_close == 0) {
            return 0;
        }
        /* QNX fcntl.h: O_RDWR=0x2, O_CREAT=0x100 -> 0x102 */
        fd = fn_shm_open("/cluster_h264_shm", 0x102, 0666);
        if (fd < 0) return 0;
        if (fn_fchmod != 0) (void)fn_fchmod(fd, 0666);
        if (fn_ftruncate(fd, (long)sizeof(alt_h264_shm_t)) != 0) {
            (void)fn_close(fd);
            return 0;
        }
        /* QNX mman.h: PROT_READ|PROT_WRITE=0x300, MAP_SHARED=0x1 */
        p = fn_mmap(0, sizeof(alt_h264_shm_t), 0x300, 0x1, fd, 0);
        (void)fn_close(fd);
        if (p == (void *)-1 || p == 0) return 0;
        g_alt_shm = (alt_h264_shm_t *)p;
    }
    if (reset) {
        g_alt_shm_wp = 0;
        g_alt_shm->write_pos = 0;
        g_alt_shm->total_bytes = 0;
        g_alt_shm->flags = 1;
        __sync_synchronize();
        g_alt_shm->magic = ALT_SHM_MAGIC;
    }
    return 1;
}

static unsigned alt_shm_stage(const void *buf, unsigned len)
{
    const unsigned char *src = (const unsigned char *)buf;
    unsigned wp;
    unsigned i;
    if (g_alt_shm == 0 || len == 0 || len >= ALT_SHM_RING_SIZE) return 0;
    wp = g_alt_shm_wp;
    for (i = 0; i < len; ++i) {
        g_alt_shm->ring[wp] = src[i];
        ++wp;
        if (wp >= ALT_SHM_RING_SIZE) wp = 0;
    }
    g_alt_shm_wp = wp;
    return len;
}

static void alt_shm_commit(unsigned added)
{
    if (g_alt_shm == 0 || added == 0) return;
    __sync_synchronize();
    g_alt_shm->write_pos = g_alt_shm_wp;
    g_alt_shm->total_bytes += added;
}

static void dump_write_all(int *fdp, unsigned *written, const void *buf, unsigned len)
{
    const unsigned char *p = (const unsigned char *)buf;
    if (*fdp < 0 || len == 0) return;
    if (*written + len > ALT_DUMP_MAX) {
        if (fn_close != 0) (void)fn_close(*fdp);
        *fdp = -1;
        return;
    }
    while (len > 0) {
        long w = write(*fdp, p, len);
        if (w <= 0) {
            if (fn_close != 0) (void)fn_close(*fdp);
            *fdp = -1;
            return;
        }
        p += (unsigned)w;
        len -= (unsigned)w;
        *written += (unsigned)w;
    }
}

static void dump_avcc_sps_pps(int *fdp, unsigned *written, const unsigned char *avcc, unsigned len)
{
    static const unsigned char sc[4] = { 0, 0, 0, 1 };
    unsigned pos;
    unsigned num_sps;
    unsigned num_pps;
    unsigned i;
    unsigned shm_added = 0;
    if (len < 7 || avcc[0] != 1) return;
    num_sps = avcc[5] & 0x1fu;
    pos = 6;
    for (i = 0; i < num_sps && pos + 2 <= len; ++i) {
        unsigned nlen = ((unsigned)avcc[pos] << 8) | (unsigned)avcc[pos + 1];
        pos += 2;
        if (pos + nlen > len) break;
        shm_added += alt_shm_stage(sc, 4);
        shm_added += alt_shm_stage(avcc + pos, nlen);
        dump_write_all(fdp, written, sc, 4);
        dump_write_all(fdp, written, avcc + pos, nlen);
        pos += nlen;
    }
    if (pos < len) {
        num_pps = avcc[pos++];
        for (i = 0; i < num_pps && pos + 2 <= len; ++i) {
            unsigned nlen = ((unsigned)avcc[pos] << 8) | (unsigned)avcc[pos + 1];
            pos += 2;
            if (pos + nlen > len) break;
            shm_added += alt_shm_stage(sc, 4);
            shm_added += alt_shm_stage(avcc + pos, nlen);
            dump_write_all(fdp, written, sc, 4);
            dump_write_all(fdp, written, avcc + pos, nlen);
            pos += nlen;
        }
    }
    alt_shm_commit(shm_added);
}

static void dump_avcc_frame(int *fdp, unsigned *written, const unsigned char *buf, unsigned len)
{
    static const unsigned char sc[4] = { 0, 0, 0, 1 };
    unsigned pos = 0;
    unsigned shm_added = 0;
    while (pos + 4 <= len) {
        unsigned nlen = ((unsigned)buf[pos] << 24)
                      | ((unsigned)buf[pos + 1] << 16)
                      | ((unsigned)buf[pos + 2] << 8)
                      | (unsigned)buf[pos + 3];
        pos += 4;
        if (nlen == 0 || pos + nlen > len) break;
        shm_added += alt_shm_stage(sc, 4);
        shm_added += alt_shm_stage(buf + pos, nlen);
        dump_write_all(fdp, written, sc, 4);
        dump_write_all(fdp, written, buf + pos, nlen);
        pos += nlen;
    }
    alt_shm_commit(shm_added);
}

static int read_exact(int fd, unsigned char *dst, unsigned len)
{
    unsigned got = 0;
    while (got < len) {
        long r = fn_read(fd, dst + got, len - got);
        if (r <= 0) return 0;
        got += (unsigned)r;
    }
    return 1;
}

static int skip_exact(int fd, unsigned len)
{
    unsigned char sink[1024];
    unsigned left = len;
    while (left > 0) {
        unsigned chunk = left > sizeof(sink) ? (unsigned)sizeof(sink) : left;
        long r = fn_read(fd, sink, chunk);
        if (r <= 0) return 0;
        left -= (unsigned)r;
    }
    return 1;
}

static void *alt_recv_thread(void *arg)
{
    static const char info_str[] = "DataStream-Output-Encryption-Key";
    unsigned char hdr[128];
    unsigned char chacha_key[32];
    unsigned char nonce[8];
    unsigned long long chacha_ctx[64];
    (void)arg;
    for (;;) {
        int cfd;
        int dump_fd = -1;
        unsigned dump_bytes = 0;
        int chacha_ready = 0;
        int ui_sent = 0;
        unsigned frames = 0;
        unsigned big_frames = 0;
        unsigned avcc_count = 0;
        unsigned ka_count = 0;
        unsigned verify_ok = 0;
        unsigned verify_fail = 0;
        void *sess;
        u64 conn_id;
        unsigned i;
        if (g_alt_listen_fd < 0 || fn_accept == 0 || fn_read == 0) break;
        cfd = fn_accept(g_alt_listen_fd, 0, 0);
        if (cfd < 0) continue;
        {
            int shm_ok = alt_shm_init(1);
            if (access("/tmp/p2873-dump-h264", 0) == 0) {
                dump_fd = open("/tmp/alt111.h264", 0x301, 0644);
            }
            char line[LINE_CAP];
            unsigned n = 0;
            n = put_cstr(line, n, "P2873-observer: ALT111 client accepted fd=");
            n = put_int(line, n, cfd);
            n = put_cstr(line, n, " shm=");
            n = put_int(line, n, shm_ok);
            log_line(line, n);
        }
        sess = g_alt_session;
        conn_id = g_alt_conn_id;
        for (i = 0; i < 8; ++i) nonce[i] = 0;
        for (i = 0; i < 32; ++i) chacha_key[i] = 0;
        if (sess != 0 && fn_pairing_derive != 0 && fn_chacha_init != 0
            && fn_chacha_aad != 0 && fn_chacha_decrypt != 0 && fn_chacha_verify != 0) {
            void *pairing = *(void **)((char *)sess + 0x3e4);
            int derr = -999;
            if ((uintptr)pairing >= 0x10000u) {
                char salt[64];
                unsigned sn = 0;
                sn = put_cstr(salt, sn, "DataStream-Salt");
                sn = put_uint(salt, sn, conn_id);
                derr = fn_pairing_derive(pairing, salt, sn, info_str, 32, 32, chacha_key);
                if (derr == 0) chacha_ready = 1;
            }
            {
                char line[LINE_CAP];
                unsigned n = 0;
                n = put_cstr(line, n, "P2873-observer: ALT111 derive pairing=");
                n = put_int(line, n, (uintptr)pairing >= 0x10000u ? 1 : 0);
                n = put_cstr(line, n, " err=");
                n = put_int(line, n, derr);
                n = put_cstr(line, n, " conn=");
                n = put_uint(line, n, conn_id);
                log_line(line, n);
            }
        }
        for (;;) {
            unsigned body_size;
            unsigned char opcode;
            if (!read_exact(cfd, hdr, 128)) break;
            body_size = (unsigned)hdr[0]
                      | ((unsigned)hdr[1] << 8)
                      | ((unsigned)hdr[2] << 16)
                      | ((unsigned)hdr[3] << 24);
            opcode = hdr[4];
            if (body_size > ALT_RX_CAP) {
                if (!skip_exact(cfd, body_size)) break;
                continue;
            }
            if (body_size > 0 && !read_exact(cfd, g_alt_rx_buf, body_size)) break;
            if (opcode == 1) {
                ++avcc_count;
                dump_avcc_sps_pps(&dump_fd, &dump_bytes, g_alt_rx_buf, body_size);
                if (avcc_count <= 3) {
                    char line[LINE_CAP];
                    unsigned n = 0;
                    unsigned show = body_size < 8 ? body_size : 8;
                    n = put_cstr(line, n, "P2873-observer: ALT111 AVCC len=");
                    n = put_uint(line, n, body_size);
                    n = put_cstr(line, n, " hex=");
                    for (i = 0; i < show; ++i) n = put_hex8(line, n, g_alt_rx_buf[i]);
                    log_line(line, n);
                }
                if (!ui_sent && sess != 0) {
                    int r_ui = alt_send_command(sess, "showUI", "maps:/car/instrumentcluster");
                    int r_kf = alt_send_command(sess, "forceKeyFrame", 0);
                    char line[LINE_CAP];
                    unsigned n = 0;
                    ui_sent = 1;
                    n = put_cstr(line, n, "P2873-observer: ALT111 showUI=");
                    n = put_int(line, n, r_ui);
                    n = put_cstr(line, n, " fkf=");
                    n = put_int(line, n, r_kf);
                    log_line(line, n);
                }
            } else if (opcode == 0) {
                int verr = -1;
                unsigned plain_len = body_size;
                ++frames;
                if (chacha_ready && body_size >= 16) {
                    unsigned ct_len = body_size - 16;
                    size_t out_len;
                    verr = 0;
                    fn_chacha_init(chacha_ctx, chacha_key, nonce);
                    fn_chacha_aad(chacha_ctx, hdr, 128);
                    out_len = fn_chacha_decrypt(chacha_ctx, g_alt_rx_buf, ct_len, g_alt_rx_buf);
                    (void)fn_chacha_verify(chacha_ctx, g_alt_rx_buf + out_len,
                                           g_alt_rx_buf + ct_len, &verr);
                    plain_len = ct_len;
                    if (verr == 0) {
                        ++verify_ok;
                        for (i = 0; i < 8; ++i) {
                            nonce[i] = (unsigned char)(nonce[i] + 1u);
                            if (nonce[i] != 0) break;
                        }
                        dump_avcc_frame(&dump_fd, &dump_bytes, g_alt_rx_buf, plain_len);
                    } else {
                        ++verify_fail;
                    }
                }
                if (verr == 0 && plain_len > 2000u) ++big_frames;
                if (frames <= 5 || (verr == 0 && plain_len > 2000u && big_frames <= 5)
                    || (frames % 60u) == 0) {
                    char line[LINE_CAP];
                    unsigned n = 0;
                    unsigned nal_len = 0;
                    unsigned nal_type = 0;
                    if (plain_len >= 5) {
                        nal_len = ((unsigned)g_alt_rx_buf[0] << 24)
                                | ((unsigned)g_alt_rx_buf[1] << 16)
                                | ((unsigned)g_alt_rx_buf[2] << 8)
                                | (unsigned)g_alt_rx_buf[3];
                        nal_type = g_alt_rx_buf[4] & 0x1fu;
                    }
                    n = put_cstr(line, n, "P2873-observer: ALT111 frame=");
                    n = put_uint(line, n, frames);
                    n = put_cstr(line, n, " len=");
                    n = put_uint(line, n, plain_len);
                    n = put_cstr(line, n, " verr=");
                    n = put_int(line, n, verr);
                    n = put_cstr(line, n, " nalLen=");
                    n = put_uint(line, n, nal_len);
                    n = put_cstr(line, n, " nalType=");
                    n = put_uint(line, n, nal_type);
                    n = put_cstr(line, n, " shm=");
                    n = put_uint(line, n, g_alt_shm != 0 ? g_alt_shm->total_bytes : 0u);
                    log_line(line, n);
                }
            } else if (opcode == 2 || opcode == 5) {
                ++ka_count;
                if (ka_count == 1) {
                    char line[LINE_CAP];
                    unsigned n = 0;
                    n = put_cstr(line, n, "P2873-observer: ALT111 keepalive op=");
                    n = put_uint(line, n, opcode);
                    n = put_cstr(line, n, " len=");
                    n = put_uint(line, n, body_size);
                    log_line(line, n);
                }
            }
        }
        if (g_alt_shm != 0) {
            __sync_synchronize();
            g_alt_shm->flags = 0;
            __sync_synchronize();
        }
        {
            char line[LINE_CAP];
            unsigned n = 0;
            n = put_cstr(line, n, "P2873-observer: ALT111 closed frames=");
            n = put_uint(line, n, frames);
            n = put_cstr(line, n, " ok=");
            n = put_uint(line, n, verify_ok);
            n = put_cstr(line, n, " fail=");
            n = put_uint(line, n, verify_fail);
            n = put_cstr(line, n, " avcc=");
            n = put_uint(line, n, avcc_count);
            n = put_cstr(line, n, " dump=");
            n = put_uint(line, n, dump_bytes);
            log_line(line, n);
        }
        if (dump_fd >= 0 && fn_close != 0) (void)fn_close(dump_fd);
        if (fn_close != 0) (void)fn_close(cfd);
    }
    return 0;
}

static int alt_start_listener(void)
{
    static const unsigned short ports[3] = { 6100, 6200, 7100 };
    unsigned i;
    if (g_alt_listen_fd >= 0 && g_alt_port > 0) return g_alt_port;
    if (fn_socket == 0 || fn_setsockopt == 0 || fn_bind == 0
        || fn_listen == 0 || fn_close == 0 || fn_pthread_create == 0) {
        return 0;
    }
    for (i = 0; i < 3; ++i) {
        unsigned char sin6[28];
        int fd;
        int opt = 1;
        unsigned j;
        fd = fn_socket(0x18 /* AF_INET6 */, 1 /* SOCK_STREAM */, 0);
        if (fd < 0) continue;
        (void)fn_setsockopt(fd, 0xffff /* SOL_SOCKET */, 4 /* SO_REUSEADDR */,
                            &opt, (unsigned)sizeof(opt));
        for (j = 0; j < sizeof(sin6); ++j) sin6[j] = 0;
        sin6[1] = 0x18; /* sin6_family = AF_INET6 */
        sin6[2] = (unsigned char)(ports[i] >> 8);
        sin6[3] = (unsigned char)(ports[i] & 0xff);
        if (fn_bind(fd, sin6, (unsigned)sizeof(sin6)) == 0 && fn_listen(fd, 4) == 0) {
            g_alt_listen_fd = fd;
            g_alt_port = ports[i];
            if (!g_alt_thread_started) {
                unsigned long tid = 0;
                if (fn_pthread_create(&tid, 0, alt_recv_thread, 0) == 0) {
                    if (fn_pthread_detach != 0) (void)fn_pthread_detach(tid);
                    g_alt_thread_started = 1;
                }
            }
            {
                char line[LINE_CAP];
                unsigned n = 0;
                n = put_cstr(line, n, "P2873-observer: ALT111 listening port=");
                n = put_int(line, n, g_alt_port);
                n = put_cstr(line, n, " fd=");
                n = put_int(line, n, g_alt_listen_fd);
                log_line(line, n);
            }
            return g_alt_port;
        }
        (void)fn_close(fd);
    }
    return 0;
}
#else
static int alt_start_listener(void)
{
    if (g_alt_port <= 0) g_alt_port = 6100;
    return g_alt_port;
}
#endif

static int request_find_stream111(const void *request, u64 *out_conn_id)
{
    const void *streams;
    long count;
    long i;
    if (!is_dict(request)) return 0;
    streams = dict_value(request, "streams");
    count = array_count(streams);
    if (count < 1) return 0;
    for (i = 0; i < count; ++i) {
        const void *stream = array_at(streams, i);
        s64 stype = -1;
        if (is_dict(stream) && dict_number(stream, "type", &stype) && stype == 111) {
            s64 cid = 0;
            if (out_conn_id != 0) {
                *out_conn_id = dict_number(stream, "streamConnectionID", &cid) ? (u64)cid : 0;
            }
            return 1;
        }
    }
    return 0;
}

static int response_append_stream111(void *resp, int port)
{
    const void *existing;
    void *streams;
    void *entry;
    int ok = 0;
    if (!is_dict(resp) || port <= 0) return 0;
    existing = dict_value(resp, "streams");
    if (is_array(existing)) streams = cf_array_create_copy(0, 0, existing);
    else streams = new_array();
    entry = new_dict();
    if (streams == 0 || entry == 0) {
        if (streams != 0) cf_release(streams);
        if (entry != 0) cf_release(entry);
        return 0;
    }
    (void)set_i64(entry, "type", 111);
    (void)set_i64(entry, "dataPort", port);
    cf_array_append(streams, entry);
    ok = set_val(resp, "streams", streams, 1);
    cf_release(entry);
    cf_release(streams);
    return ok;
}

/* Match MH2p/v1256 AirPlayReceiverSessionSetup:
 * 1) When a session SETUP request carries "features", advertise altScreen +
 *    viewAreas in response "enabledFeatures" while preserving stock entries.
 * 2) When a stream SETUP request carries type 111, ensure the AF_INET6 listener
 *    is running on a PF-allowed port (6100/6200/7100) and append
 *    {type: 111, dataPort: <port>} to response "streams". */
static int cap_modify_setup(void *session, const void *request, void **response, int result)
{
    static const char applied[] = "P2873-observer: CAP setup enabledFeatures applied\n";
    int did = 0;
    u64 conn_id = 0;
    if (result != 0 || !is_dict(request) || response == 0 || !is_dict(*response)) return 0;
    if (!cap_marker_present()) return 0;
    if (dict_value(request, "features") != 0) {
        const void *existing = dict_value(*response, "enabledFeatures");
        void *array = is_array(existing) ? cf_array_create_copy(0, 0, existing) : new_array();
        if (array != 0) {
            if (!array_has_string(array, "altScreen")) (void)append_str(array, "altScreen");
            if (!array_has_string(array, "viewAreas")) (void)append_str(array, "viewAreas");
            if (set_val(*response, "enabledFeatures", array, 0)) {
                log_text(applied, sizeof(applied) - 1);
                did = 1;
            }
            cf_release(array);
        }
    }
    if (request_find_stream111(request, &conn_id)) {
        int port;
        g_alt_session = session;
        g_alt_conn_id = conn_id;
        port = alt_start_listener();
        if (port > 0 && response_append_stream111(*response, port)) {
            char line[LINE_CAP];
            unsigned n = 0;
            n = put_cstr(line, n, "P2873-observer: CAP setup 111 resp dataPort=");
            n = put_int(line, n, port);
            n = put_cstr(line, n, " conn=");
            n = put_uint(line, n, conn_id);
            log_line(line, n);
            did = 1;
        }
    }
    return did;
}

/* Apply the verified MH2p/v1256 /info capability schema:
 * - root extendedFeatures = ["altScreen", "viewAreas"]
 * - augment stock displays[0] with uid, properties flags, limitedUIElements=[],
 *   initialVideoStreams=[{uuid, originXPixels, originYPixels, zIndex}]
 * - append displays[1] ("Instrument Cluster", type=111, uid=uuid string,
 *   properties=["Instrument Cluster"], flat cornerMasks/nightMode/limitedUI/
 *   limitedUIElements=[]/initialVideoStreams=[{uuid=D1057E12-...,0,0,0}],
 *   viewAreas without zIndex, initialViewArea=0, adjacentViewAreas=[])
 * - root displays & displayPanels both reference the 2-display array
 * - link hidDevices lacking displayUUID to displays[0].uuid */
static int cap_modify(void *info)
{
#ifndef OBSERVER_TEST
    static const char cap_skip[] = "P2873-observer: CAP marker absent\n";
#endif
    static const char cap_line[] = "P2873-observer: CAP second display applied\n";
    static const char alt_uuid_str[] = "C1057E12-A0D1-4E20-B0C0-1057E12A0D10";
    static const char stream_uuid_str[] = "D1057E12-A0D1-4E20-B0C0-1057E12A0D11";
    const void *displays;
    const void *uuid0 = 0;
    const void *hids;
    void *dpy0;
    void *alt;
    void *new_displays;
    void *props;
    void *stream_uuid;
    s64 night_mode = 0;
    long count;
    long hid_linked = 0;
    char line[LINE_CAP];
    unsigned n = 0;
    if (!is_dict(info)) return 0;
#ifndef OBSERVER_TEST
    if (!cap_marker_present()) {
        log_text(cap_skip, sizeof(cap_skip) - 1);
        return 0;
    }
#endif
    if (dict_number(info, "nightMode", &night_mode)) night_mode = night_mode != 0 ? 1 : 0;
    displays = dict_value(info, "displays");
    count = array_count(displays);
    if (count < 1) return 0;
    new_displays = cf_array_create_copy(0, 0, displays);
    alt = new_dict();
    if (alt == 0 || new_displays == 0) {
        if (alt != 0) cf_release(alt);
        if (new_displays != 0) cf_release(new_displays);
        return 0;
    }

    (void)add_extended_features(info);

    dpy0 = (void *)array_at(new_displays, 0);
    if (is_dict(dpy0)) {
        uuid0 = dict_value(dpy0, "uuid");
        if (uuid0 != 0) {
            (void)set_val(dpy0, "uid", uuid0, 0);
            (void)set_i64(dpy0, "cornerMasks", 0);
            (void)set_i64(dpy0, "nightMode", night_mode);
            (void)set_i64(dpy0, "limitedUI", 0);
            (void)set_empty_array(dpy0, "limitedUIElements");
            (void)set_initial_video_streams(dpy0, uuid0);
        }
    }

    (void)set_str(alt, "name", "Instrument Cluster");
    (void)set_i64(alt, "type", 111);
    (void)set_i64(alt, "maxFPS", 30);
    (void)set_i64(alt, "widthPixels", 1920);
    (void)set_i64(alt, "heightPixels", 720);
    (void)set_i64(alt, "widthPhysical", 292);
    (void)set_i64(alt, "heightPhysical", 110);
    (void)set_str(alt, "uid", alt_uuid_str);
    (void)set_str(alt, "uuid", alt_uuid_str);
    props = new_array();
    if (props != 0) {
        (void)append_str(props, "Instrument Cluster");
        (void)set_val(alt, "properties", props, 0);
        cf_release(props);
    }
    (void)set_i64(alt, "cornerMasks", 0);
    (void)set_i64(alt, "nightMode", night_mode);
    (void)set_i64(alt, "limitedUI", 0);
    (void)set_empty_array(alt, "limitedUIElements");
    (void)add_view_area(alt);
    (void)set_empty_array(alt, "adjacentViewAreas");
    stream_uuid = make_key(stream_uuid_str);
    if (stream_uuid != 0) {
        (void)set_initial_video_streams(alt, stream_uuid);
        cf_release(stream_uuid);
    }

    cf_array_append(new_displays, alt);
    (void)set_val(info, "displays", new_displays, 1);
    (void)set_val(info, "displayPanels", new_displays, 1);

    hids = dict_value(info, "hidDevices");
    if (uuid0 != 0 && is_array(hids)) {
        long hid_count = array_count(hids);
        long i;
        for (i = 0; i < hid_count; ++i) {
            void *dev = (void *)array_at(hids, i);
            if (is_dict(dev) && dict_value(dev, "displayUUID") == 0) {
                if (set_val(dev, "displayUUID", uuid0, 0)) ++hid_linked;
            }
        }
    }

    cf_release(alt);
    cf_release(new_displays);
    log_text(cap_line, sizeof(cap_line) - 1);
    n = put_cstr(line, n, "P2873-observer: CAP v1256 schema dpy0uuid=");
    n = put_int(line, n, uuid0 != 0 ? 1 : 0);
    n = put_cstr(line, n, " hidLinked=");
    n = put_int(line, n, hid_linked);
    n = put_cstr(line, n, " night=");
    n = put_int(line, n, night_mode);
    log_line(line, n);
    return 1;
}
#endif

#ifndef OBSERVER_TEST
static void *airplay_handle;

static void *airplay_open(void)
{
    void *handle;
    if (airplay_handle != 0) return airplay_handle;
    /* RTLD_LAZY=0x1, RTLD_NOLOAD=0x4 (QNX dlfcn.h).  In dio_manager libairplay
     * is already a DT_NEEDED, so NOLOAD returns its handle without running
     * constructors again.  The path fallbacks cover the shell preflight. */
    handle = dlopen("libairplay.so", 0x1 | 0x4);
    if (handle == 0) handle = dlopen("/eso/lib/libairplay.so", 0x1);
    if (handle == 0) handle = dlopen("/mnt/app/eso/lib/libairplay.so", 0x1);
    if (handle == 0) handle = dlopen("libairplay.so", 0x1);
    airplay_handle = handle;
    return handle;
}

static void *airplay_symbol(const char *name)
{
    void *handle = airplay_open();
    void *symbol = handle != 0 ? dlsym(handle, name) : 0;
    if (symbol == 0) symbol = dlsym((void *)-3L, name);
    return symbol;
}

static void *cf_symbol(const char *name)
{
    void *handle = airplay_open();
    void *symbol = handle != 0 ? dlsym(handle, name) : 0;
    if (symbol == 0) symbol = dlsym((void *)-2L, name);
    if (symbol == 0) symbol = dlsym((void *)-3L, name);
    return symbol;
}

static int prefix_matches(const void *function, const unsigned char *want)
{
    const unsigned char *code = (const unsigned char *)((uintptr)function & ~(uintptr)1);
    unsigned i;
    for (i = 0; i < 16; ++i)
        if (code[i] != want[i]) return 0;
    return 1;
}

static const unsigned char info_prefix[16] = {
    0x2d,0xe9,0xf0,0x4f,0xad,0xf2,0x44,0x4d,
    0xdf,0xf8,0x48,0x78,0x08,0xac,0xdf,0xf8
};
static const unsigned char setup_prefix[16] = {
    0x2d,0xe9,0xf0,0x4f,0xf3,0xb0,0xdf,0xf8,
    0x3c,0x4b,0x0d,0xf1,0xa0,0x09,0xdf,0xf8
};

static void *socket_handle;

static void *sys_symbol(const char *name)
{
    void *symbol = dlsym((void *)-2L, name);
    if (symbol == 0) {
        if (socket_handle == 0) socket_handle = dlopen("libsocket.so.3", 0x1 | 0x4);
        if (socket_handle != 0) symbol = dlsym(socket_handle, name);
    }
    if (symbol == 0) symbol = dlsym((void *)-3L, name);
    return symbol;
}

static void resolve_all(void)
{
    original_info = (info_fn)airplay_symbol("AirPlayCopyServerInfo");
    original_setup = (setup_fn)airplay_symbol("AirPlayReceiverSessionSetup");
    cf_string_create = (cf_create_fn)cf_symbol("CFStringCreateWithCString");
    cf_dict_get = (cf_get_fn)cf_symbol("CFDictionaryGetValue");
    cf_array_count = (cf_count_fn)cf_symbol("CFArrayGetCount");
    cf_array_at = (cf_at_fn)cf_symbol("CFArrayGetValueAtIndex");
    cf_number_get = (cf_num_fn)cf_symbol("CFNumberGetValue");
    cf_string_get = (cf_str_fn)cf_symbol("CFStringGetCString");
    cf_release = (cf_release_fn)cf_symbol("CFRelease");
    cf_get_type_id = (cf_type_fn)cf_symbol("CFGetTypeID");
    cf_dict_type = (cf_typeid_fn)cf_symbol("CFDictionaryGetTypeID");
    cf_array_type = (cf_typeid_fn)cf_symbol("CFArrayGetTypeID");
    cf_number_type = (cf_typeid_fn)cf_symbol("CFNumberGetTypeID");
    cf_string_type = (cf_typeid_fn)cf_symbol("CFStringGetTypeID");
    cf_dict_create = (cf_dict_create_fn)cf_symbol("CFDictionaryCreateMutable");
    cf_dict_create_copy = (cf_dict_create_copy_fn)cf_symbol("CFDictionaryCreateMutableCopy");
    cf_dict_set = (cf_dict_set_fn)cf_symbol("CFDictionarySetValue");
    cf_dict_remove = (cf_dict_remove_fn)cf_symbol("CFDictionaryRemoveValue");
    cf_array_create = (cf_array_create_fn)cf_symbol("CFArrayCreateMutable");
    cf_array_create_copy = (cf_array_create_copy_fn)cf_symbol("CFArrayCreateMutableCopy");
    cf_array_append = (cf_array_append_fn)cf_symbol("CFArrayAppendValue");
    cf_number_create = (cf_number_create_fn)cf_symbol("CFNumberCreate");
    cf_array_callbacks = cf_symbol("kCFLArrayCallBacksCFLTypes");
    cf_dict_key_callbacks = cf_symbol("kCFLDictionaryKeyCallBacksCFLTypes");
    cf_dict_val_callbacks = cf_symbol("kCFLDictionaryValueCallBacksCFLTypes");
    fn_socket = (socket_fn)sys_symbol("socket");
    fn_setsockopt = (setsockopt_fn)sys_symbol("setsockopt");
    fn_bind = (bind_fn)sys_symbol("bind");
    fn_listen = (listen_fn)sys_symbol("listen");
    fn_accept = (accept_fn)sys_symbol("accept");
    fn_read = (read_fn)sys_symbol("read");
    fn_close = (close_fn)sys_symbol("close");
    fn_pthread_create = (pthread_create_fn)sys_symbol("pthread_create");
    fn_pthread_detach = (pthread_detach_fn)sys_symbol("pthread_detach");
    fn_pairing_derive = (pairing_derive_fn)airplay_symbol("PairingSessionDeriveKey");
    fn_chacha_init = (chacha_init_fn)airplay_symbol("chacha20_poly1305_init_64x64");
    fn_chacha_aad = (chacha_aad_fn)airplay_symbol("chacha20_poly1305_add_aad");
    fn_chacha_decrypt = (chacha_decrypt_fn)airplay_symbol("chacha20_poly1305_decrypt");
    fn_chacha_verify = (chacha_verify_fn)airplay_symbol("chacha20_poly1305_verify");
    fn_send_cmd = (send_cmd_fn)airplay_symbol("AirPlayReceiverSessionSendCommand");
    fn_shm_open = (shm_open_fn)sys_symbol("shm_open");
    fn_ftruncate = (ftruncate_fn)sys_symbol("ftruncate");
    fn_mmap = (mmap_fn)sys_symbol("mmap");
    fn_fchmod = (fchmod_fn)sys_symbol("fchmod");
}

static int reported;
static int was_enabled;
static int log_opened;

static void configure(void)
{
    static const char loaded[] = "P2873-observer: loaded v2 (passive)\n";
    static const char missing[] = "P2873-observer: required AirPlay symbol missing; observation off\n";
    static const char changed[] = "P2873-observer: AirPlay function prefix mismatch; observation off\n";
    static const char nocf[] = "P2873-observer: required CoreFoundation symbol missing; observation off\n";
    const char *setting = getenv("MH2P_OBSERVE_SETUP");
    int requested = setting != 0 && setting[0] == '1' && setting[1] == 0;
    int resolved;
    int prefixes_ok;
    if (requested && !log_opened) {
        const char *path = getenv("MH2P_OBSERVE_LOG");
        int fd;
        if (path == 0 || path[0] == 0) path = "/tmp/p2873-observer.log";
        /* QNX fcntl.h: O_WRONLY=000001, O_CREAT=000400, O_TRUNC=001000. */
        fd = open(path, 0x301, 0644);
        if (fd >= 0) log_fd = fd;
        log_opened = 1;
    }
    resolve_all();
    resolved = original_info != 0 && original_setup != 0;
    prefixes_ok = resolved && prefix_matches(original_info, info_prefix)
                            && prefix_matches(original_setup, setup_prefix);
    cf_ready = cf_string_create != 0 && cf_dict_get != 0 && cf_array_count != 0
            && cf_array_at != 0 && cf_number_get != 0 && cf_string_get != 0
            && cf_release != 0 && cf_get_type_id != 0 && cf_dict_type != 0
            && cf_array_type != 0 && cf_number_type != 0 && cf_string_type != 0;
    enabled = requested && prefixes_ok && cf_ready;
    {
        const char *cap = getenv("MH2P_CAP_PROBE");
        cap_probe = cap != 0 && cap[0] == '1' && cap[1] == 0;
        cap_enabled = enabled && cap_probe
                    && cf_dict_create != 0 && cf_dict_create_copy != 0
                    && cf_dict_set != 0 && cf_dict_remove != 0
                    && cf_array_create != 0 && cf_array_create_copy != 0
                    && cf_array_append != 0 && cf_number_create != 0
                    && cf_array_callbacks != 0 && cf_dict_key_callbacks != 0
                    && cf_dict_val_callbacks != 0;
    }
    if (!requested) return;
    if (enabled && !was_enabled) {
        log_text(loaded, sizeof(loaded) - 1);
        was_enabled = 1;
    } else if (!reported) {
        if (!resolved) log_text(missing, sizeof(missing) - 1);
        else if (!prefixes_ok) log_text(changed, sizeof(changed) - 1);
        else log_text(nocf, sizeof(nocf) - 1);
    }
    reported = 1;
}

__attribute__((constructor)) static void initialize_ctor(void)
{
    configure();
}
#else
void observer_test_initialize(void)
{
    original_info = (info_fn)test_resolve("AirPlayCopyServerInfo");
    original_setup = (setup_fn)test_resolve("AirPlayReceiverSessionSetup");
    cf_string_create = (cf_create_fn)test_resolve("CFStringCreateWithCString");
    cf_dict_get = (cf_get_fn)test_resolve("CFDictionaryGetValue");
    cf_array_count = (cf_count_fn)test_resolve("CFArrayGetCount");
    cf_array_at = (cf_at_fn)test_resolve("CFArrayGetValueAtIndex");
    cf_number_get = (cf_num_fn)test_resolve("CFNumberGetValue");
    cf_string_get = (cf_str_fn)test_resolve("CFStringGetCString");
    cf_release = (cf_release_fn)test_resolve("CFRelease");
    cf_get_type_id = (cf_type_fn)test_resolve("CFGetTypeID");
    cf_dict_type = (cf_typeid_fn)test_resolve("CFDictionaryGetTypeID");
    cf_array_type = (cf_typeid_fn)test_resolve("CFArrayGetTypeID");
    cf_number_type = (cf_typeid_fn)test_resolve("CFNumberGetTypeID");
    cf_string_type = (cf_typeid_fn)test_resolve("CFStringGetTypeID");
    cf_dict_create = (cf_dict_create_fn)test_resolve("CFDictionaryCreateMutable");
    cf_dict_create_copy = (cf_dict_create_copy_fn)test_resolve("CFDictionaryCreateMutableCopy");
    cf_dict_set = (cf_dict_set_fn)test_resolve("CFDictionarySetValue");
    cf_dict_remove = (cf_dict_remove_fn)test_resolve("CFDictionaryRemoveValue");
    cf_array_create = (cf_array_create_fn)test_resolve("CFArrayCreateMutable");
    cf_array_create_copy = (cf_array_create_copy_fn)test_resolve("CFArrayCreateMutableCopy");
    cf_array_append = (cf_array_append_fn)test_resolve("CFArrayAppendValue");
    cf_number_create = (cf_number_create_fn)test_resolve("CFNumberCreate");
    cf_array_callbacks = test_resolve("kCFLArrayCallBacksCFLTypes");
    cf_dict_key_callbacks = test_resolve("kCFLDictionaryKeyCallBacksCFLTypes");
    cf_dict_val_callbacks = test_resolve("kCFLDictionaryValueCallBacksCFLTypes");
    cap_probe = 0;
    cap_enabled = 0;
    cf_ready = cf_string_create != 0 && cf_dict_get != 0 && cf_array_count != 0
            && cf_array_at != 0 && cf_number_get != 0 && cf_string_get != 0
            && cf_release != 0 && cf_get_type_id != 0 && cf_dict_type != 0
            && cf_array_type != 0 && cf_number_type != 0 && cf_string_type != 0;
    enabled = test_enabled();
    log_count = 0;
    log_fd = 2;
}

int observer_test_cap_modify(void *info)
{
    return cap_modify(info);
}

int observer_test_cap_setup(const void *request, void **response, int result)
{
    return cap_modify_setup((void *)0x11, request, response, result);
}
#endif

__attribute__((visibility("default")))
void *AirPlayCopyServerInfo(void *first, void *second, void *third)
{
    void *info;
#ifndef OBSERVER_TEST
    if (!enabled) configure();
    if (original_info == 0) return 0;
#endif
    info = original_info(first, second, third);
#if !defined(OBSERVER_TEST) || defined(OBSERVER_CAP_TEST)
    if (cap_enabled && info != 0) (void)cap_modify(info);
#endif
    if (enabled) {
        if (info != 0 && is_dict(info)) {
            log_info(info);
        } else if (third != 0 && *(void **)third != 0 && is_dict(*(void **)third)) {
            /* A8 writes a second dictionary through r2; log it only when the
             * return value is not the dictionary itself. */
            log_info(*(void **)third);
        }
    }
    return info;
}

__attribute__((visibility("default")))
int AirPlayReceiverSessionSetup(void *session, void *request, void **response)
{
    int result;
#ifndef OBSERVER_TEST
    if (!enabled) configure();
    if (original_setup == 0) return -1;
#endif
    result = original_setup(session, request, response);
#if !defined(OBSERVER_TEST) || defined(OBSERVER_CAP_TEST)
    if (cap_enabled) (void)cap_modify_setup(session, request, response, result);
#endif
    if (enabled) log_setup(request, response, result);
    return result;
}
