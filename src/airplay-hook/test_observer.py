#!/usr/bin/env python3
"""Host service-injection tests for the passive observer; not QNX execution."""
import ctypes as c
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

FAKE = r'''
typedef unsigned long usize;
typedef long long s64;

enum { KIND_DICT = 1, KIND_ARRAY = 2, KIND_NUMBER = 3, KIND_STRING = 4 };

typedef struct { int kind; } Obj;
typedef struct { Obj o; const char *s; } FStr;
typedef struct { Obj o; s64 v; } FNum;
typedef struct { Obj o; int count; void *items[8]; } FArr;
typedef struct { Obj o; int count; const char *keys[32]; void *vals[32]; } FDict;

static FStr str_pool[256];
static unsigned str_next;
static FNum num_pool[512];
static unsigned num_next;
static FArr arr_pool[64];
static unsigned arr_next;
static FDict dict_pool[128];
static unsigned dict_next;

static FDict *g_info;
static FDict *g_request;
static FDict *g_response;
static int g_enabled;
static int g_setup_result;
static int g_resp_wanted;
static int g_calls;
static int g_info_calls;
static int g_writes;
static int g_bad;
static int g_err;
static char g_log[8192];
static usize g_log_len;

static int streq(const char *a, const char *b) {
    while (*a && *a == *b) { ++a; ++b; }
    return *a == *b;
}

static FStr *new_string(const char *s) {
    FStr *p = &str_pool[str_next++ % 256];
    p->o.kind = KIND_STRING;
    p->s = s;
    return p;
}

static FNum *new_number(s64 v) {
    FNum *p = &num_pool[num_next++ % 512];
    p->o.kind = KIND_NUMBER;
    p->v = v;
    return p;
}

static FArr *new_array(void) {
    FArr *p = &arr_pool[arr_next++ % 64];
    p->o.kind = KIND_ARRAY;
    p->count = 0;
    return p;
}

static FDict *new_dict(void) {
    FDict *p = &dict_pool[dict_next++ % 128];
    p->o.kind = KIND_DICT;
    p->count = 0;
    return p;
}

static void dict_add(FDict *d, const char *key, void *value) {
    d->keys[d->count] = key;
    d->vals[d->count] = value;
    ++d->count;
}

static void array_add(FArr *a, void *value) {
    a->items[a->count++] = value;
}

static void add_display(FDict *info, const char *name, int type, int w, int h,
                        int fps, int wmm, int hmm) {
    FArr *displays = (FArr *)0;
    FDict *d = new_dict();
    const void *existing;
    int i;
    for (i = 0; i < info->count; ++i)
        if (streq(info->keys[i], "displays")) displays = (FArr *)info->vals[i];
    if (displays == 0) {
        displays = new_array();
        dict_add(info, "displays", displays);
    }
    dict_add(d, "name", new_string(name));
    dict_add(d, "type", new_number(type));
    dict_add(d, "widthPixels", new_number(w));
    dict_add(d, "heightPixels", new_number(h));
    dict_add(d, "maxFPS", new_number(fps));
    dict_add(d, "widthPhysical", new_number(wmm));
    dict_add(d, "heightPhysical", new_number(hmm));
    array_add(displays, d);
    (void)existing;
}

static void build_info_one(void) {
    FArr *hids = new_array();
    FDict *h0 = new_dict();
    FDict *h1 = new_dict();
    FArr *displays;
    FDict *d0;
    g_info = new_dict();
    add_display(g_info, "Main", 110, 1540, 720, 60, 0, 0);
    displays = (FArr *)g_info->vals[0];
    d0 = (FDict *)displays->items[0];
    dict_add(d0, "uuid", new_string("MAIN-UUID-0000"));
    dict_add(h0, "name", new_string("Touch"));
    dict_add(h1, "name", new_string("Other"));
    dict_add(h1, "displayUUID", new_string("KEEP-EXISTING"));
    array_add(hids, h0);
    array_add(hids, h1);
    dict_add(g_info, "hidDevices", hids);
}

static void build_info_two(void) {
    FArr *panels = new_array();
    FArr *features = new_array();
    g_info = new_dict();
    add_display(g_info, "Main", 110, 1540, 720, 60, 0, 0);
    add_display(g_info, "Instrument Cluster", 111, 1920, 720, 30, 292, 110);
    dict_add(g_info, "altScreen", new_dict());
    array_add(panels, new_dict());
    dict_add(g_info, "displayPanels", panels);
    array_add(features, new_string("altScreen"));
    dict_add(g_info, "enabledFeatures", features);
}

static void build_setup_basic(void) {
    FArr *req_streams = new_array();
    FArr *resp_streams = new_array();
    FDict *s;
    g_request = new_dict();
    g_response = new_dict();
    s = new_dict();
    dict_add(s, "type", new_number(110));
    dict_add(s, "dataPort", new_number(7000));
    array_add(req_streams, s);
    s = new_dict();
    dict_add(s, "type", new_number(111));
    dict_add(s, "dataPort", new_number(6100));
    dict_add(s, "streamConnectionID", new_number(123456789LL));
    array_add(req_streams, s);
    dict_add(g_request, "streams", req_streams);
    s = new_dict();
    dict_add(s, "type", new_number(110));
    dict_add(s, "dataPort", new_number(7000));
    array_add(resp_streams, s);
    s = new_dict();
    dict_add(s, "type", new_number(111));
    dict_add(s, "dataPort", new_number(6100));
    array_add(resp_streams, s);
    dict_add(g_response, "streams", resp_streams);
}

static void reset_all(void) {
    str_next = num_next = arr_next = dict_next = 0;
    g_info = g_request = g_response = 0;
    g_enabled = 0;
    g_setup_result = 0;
    g_resp_wanted = 1;
    g_calls = g_info_calls = g_writes = g_bad = 0;
    g_err = 19;
    g_log_len = 0;
    g_log[0] = 0;
}

/* ---- injected services ---- */
int *test_errno(void) { return &g_err; }
int test_enabled(void) { return g_enabled; }

long test_write(int fd, const void *p, usize n) {
    const char *s = p;
    usize i;
    ++g_writes;
    if (fd != 2) ++g_bad;
    if (g_log_len + n >= sizeof(g_log)) { ++g_bad; return -1; }
    for (i = 0; i < n; ++i) g_log[g_log_len++] = s[i];
    g_log[g_log_len] = 0;
    g_err = 999;
    return -1;
}

/* ---- fake CoreFoundation ---- */
void *fake_cf_string_create(void *alloc, const char *s, unsigned enc) {
    (void)alloc; (void)enc;
    return new_string(s);
}
const void *fake_cf_dict_get(const void *dict, const void *key) {
    const FDict *d = dict;
    const FStr *k = key;
    int i;
    for (i = 0; i < d->count; ++i)
        if (streq(d->keys[i], k->s)) return d->vals[i];
    return 0;
}
long fake_cf_array_count(const void *array) { return ((const FArr *)array)->count; }
const void *fake_cf_array_at(const void *array, long index) {
    const FArr *a = array;
    if (index < 0 || index >= a->count) return 0;
    return a->items[index];
}
int fake_cf_number_get(const void *number, int type, void *out) {
    const FNum *n = number;
    if (type == 9) { *(int *)out = (int)n->v; return 1; }
    if (type == 11 || type == 4) { *(s64 *)out = n->v; return 1; }
    return 0;
}
int fake_cf_string_get(const void *string, char *buf, long size, unsigned enc) {
    const FStr *s = string;
    long i = 0;
    (void)enc;
    if (size <= 0) return 0;
    while (s->s[i] && i + 1 < size) { buf[i] = s->s[i]; ++i; }
    buf[i] = 0;
    return 1;
}
void fake_cf_release(const void *p) { (void)p; }
unsigned long fake_cf_get_type_id(const void *p) { return ((const Obj *)p)->kind; }
unsigned long fake_cf_dict_type(void) { return KIND_DICT; }
unsigned long fake_cf_array_type(void) { return KIND_ARRAY; }
unsigned long fake_cf_number_type(void) { return KIND_NUMBER; }
unsigned long fake_cf_string_type(void) { return KIND_STRING; }

static int g_cb_array = 1, g_cb_key = 2, g_cb_val = 3;
void *fake_cf_dict_create(void *alloc, unsigned long cap, const void *keycb, const void *valcb) {
    (void)alloc; (void)cap; (void)keycb; (void)valcb; return new_dict();
}
void *fake_cf_dict_create_copy(void *alloc, unsigned long cap, const void *src) {
    const FDict *d = src;
    FDict *out = new_dict();
    int i;
    (void)alloc; (void)cap;
    for (i = 0; i < d->count; ++i) dict_add(out, d->keys[i], d->vals[i]);
    return out;
}
void fake_cf_dict_set(void *dict, const void *key, const void *val) {
    FDict *d = dict;
    const FStr *k = key;
    int i;
    for (i = 0; i < d->count; ++i) {
        if (streq(d->keys[i], k->s)) { d->vals[i] = (void *)val; return; }
    }
    dict_add(d, k->s, (void *)val);
}
void fake_cf_dict_remove(void *dict, const void *key) {
    FDict *d = dict;
    const FStr *k = key;
    int i, j;
    for (i = 0; i < d->count; ++i) {
        if (streq(d->keys[i], k->s)) {
            for (j = i; j < d->count - 1; ++j) { d->keys[j] = d->keys[j + 1]; d->vals[j] = d->vals[j + 1]; }
            --d->count;
            return;
        }
    }
}
void *fake_cf_array_create(void *alloc, unsigned long cap, const void *cb) {
    (void)alloc; (void)cap; (void)cb; return new_array();
}
void *fake_cf_array_create_copy(void *alloc, unsigned long cap, const void *src) {
    const FArr *a = src;
    FArr *out = new_array();
    int i;
    (void)alloc; (void)cap;
    for (i = 0; i < a->count; ++i) array_add(out, a->items[i]);
    return out;
}
void fake_cf_array_append(void *array, const void *val) {
    FArr *a = array;
    if (a->count < 8) a->items[a->count++] = (void *)val;
}
void *fake_cf_number_create(void *alloc, int type, const void *ptr) {
    (void)alloc; (void)type;
    return new_number(*(const s64 *)ptr);
}

/* ---- fake original AirPlay functions ---- */
static void *fake_info(void *a, void *b, void *c) {
    (void)a; (void)b; (void)c;
    ++g_info_calls;
    g_err = 73;
    return g_info;
}
static int fake_setup(void *s, void *r, void **out) {
    (void)s; (void)r;
    ++g_calls;
    if (s != 0 && s != (void *)0x11) ++g_bad;
    if (r != 0 && r != g_request) ++g_bad;
    if (out && g_setup_result != -9 && g_resp_wanted) *out = g_response;
    g_err = 73;
    return g_setup_result;
}

void *test_resolve(const char *name) {
    if (streq(name, "AirPlayCopyServerInfo")) return (void *)fake_info;
    if (streq(name, "AirPlayReceiverSessionSetup")) return (void *)fake_setup;
    if (streq(name, "CFStringCreateWithCString")) return (void *)fake_cf_string_create;
    if (streq(name, "CFDictionaryGetValue")) return (void *)fake_cf_dict_get;
    if (streq(name, "CFArrayGetCount")) return (void *)fake_cf_array_count;
    if (streq(name, "CFArrayGetValueAtIndex")) return (void *)fake_cf_array_at;
    if (streq(name, "CFNumberGetValue")) return (void *)fake_cf_number_get;
    if (streq(name, "CFStringGetCString")) return (void *)fake_cf_string_get;
    if (streq(name, "CFRelease")) return (void *)fake_cf_release;
    if (streq(name, "CFGetTypeID")) return (void *)fake_cf_get_type_id;
    if (streq(name, "CFDictionaryGetTypeID")) return (void *)fake_cf_dict_type;
    if (streq(name, "CFArrayGetTypeID")) return (void *)fake_cf_array_type;
    if (streq(name, "CFNumberGetTypeID")) return (void *)fake_cf_number_type;
    if (streq(name, "CFStringGetTypeID")) return (void *)fake_cf_string_type;
    if (streq(name, "CFDictionaryCreateMutable")) return (void *)fake_cf_dict_create;
    if (streq(name, "CFDictionaryCreateMutableCopy")) return (void *)fake_cf_dict_create_copy;
    if (streq(name, "CFDictionarySetValue")) return (void *)fake_cf_dict_set;
    if (streq(name, "CFDictionaryRemoveValue")) return (void *)fake_cf_dict_remove;
    if (streq(name, "CFArrayCreateMutable")) return (void *)fake_cf_array_create;
    if (streq(name, "CFArrayCreateMutableCopy")) return (void *)fake_cf_array_create_copy;
    if (streq(name, "CFArrayAppendValue")) return (void *)fake_cf_array_append;
    if (streq(name, "CFNumberCreate")) return (void *)fake_cf_number_create;
    if (streq(name, "kCFLArrayCallBacksCFLTypes")) return (void *)&g_cb_array;
    if (streq(name, "kCFLDictionaryKeyCallBacksCFLTypes")) return (void *)&g_cb_key;
    if (streq(name, "kCFLDictionaryValueCallBacksCFLTypes")) return (void *)&g_cb_val;
    return 0;
}

/* ---- Python-facing controls ---- */
void reset(void) { reset_all(); }
void configure(int enabled, int result) {
    reset_all();
    build_info_one();
    build_setup_basic();
    g_enabled = enabled;
    g_setup_result = result;
}
void configure_two_displays(int enabled) {
    reset_all();
    build_info_two();
    build_setup_basic();
    g_enabled = enabled;
    g_setup_result = 0;
}
void configure_empty_setup(int enabled, int result) {
    reset_all();
    build_info_one();
    g_request = new_dict();
    g_response = new_dict();
    g_enabled = enabled;
    g_setup_result = result;
}
void configure_session_setup(int enabled) {
    FArr *resp_en = new_array();
    reset_all();
    build_info_one();
    g_request = new_dict();
    g_response = new_dict();
    dict_add(g_request, "features", new_number(1));
    array_add(resp_en, new_string("stockFeat"));
    dict_add(g_response, "enabledFeatures", resp_en);
    g_enabled = enabled;
    g_setup_result = 0;
}
void configure_stream111_setup(int enabled) {
    FArr *req_streams = new_array();
    FDict *s = new_dict();
    reset_all();
    build_info_one();
    g_request = new_dict();
    g_response = new_dict();
    dict_add(s, "type", new_number(111));
    dict_add(s, "streamConnectionID", new_number(123456789012345LL));
    array_add(req_streams, s);
    dict_add(g_request, "streams", req_streams);
    g_enabled = enabled;
    g_setup_result = 0;
}
void set_resp_wanted(int wanted) { g_resp_wanted = wanted; }
int get_resp_streams_count(void) {
    FStr k;
    const void *v;
    if (!g_response) return -1;
    k.o.kind = KIND_STRING; k.s = "streams";
    v = fake_cf_dict_get(g_response, &k);
    return (v && ((const Obj *)v)->kind == KIND_ARRAY) ? ((const FArr *)v)->count : -1;
}
int get_resp_stream_field(int index, const char *field) {
    FStr k, f;
    const FArr *a;
    const void *v;
    if (!g_response) return -1;
    k.o.kind = KIND_STRING; k.s = "streams";
    a = fake_cf_dict_get(g_response, &k);
    if (!a || index < 0 || index >= a->count) return -1;
    f.o.kind = KIND_STRING; f.s = field;
    v = fake_cf_dict_get(a->items[index], &f);
    return (v && ((const Obj *)v)->kind == KIND_NUMBER) ? (int)((const FNum *)v)->v : -1;
}
void *get_request(void) { return g_request; }
void *get_response(void) { return g_response; }
void *get_info(void) { return g_info; }
static const void *info_list(const char *key) {
    FStr k;
    k.o.kind = KIND_STRING;
    k.s = key;
    return fake_cf_dict_get(g_info, &k);
}
int get_info_displays(void) {
    const void *v = info_list("displays");
    return v ? ((const FArr *)v)->count : -1;
}
const char *get_display_name(int index) {
    const FArr *displays = info_list("displays");
    const FDict *d;
    FStr k;
    const void *v;
    if (!displays || index < 0 || index >= displays->count) return "";
    d = displays->items[index];
    k.o.kind = KIND_STRING; k.s = "name";
    v = fake_cf_dict_get(d, &k);
    return v ? ((const FStr *)v)->s : "";
}
int get_display_type(int index) {
    const FArr *displays = info_list("displays");
    const FDict *d;
    FStr k;
    const void *v;
    if (!displays || index < 0 || index >= displays->count) return -1;
    d = displays->items[index];
    k.o.kind = KIND_STRING; k.s = "type";
    v = fake_cf_dict_get(d, &k);
    return v ? (int)((const FNum *)v)->v : -1;
}
int get_info_alt(void) {
    return info_list("altScreen") != 0;
}
int get_info_viewareas(void) {
    const void *v = info_list("viewAreas");
    return v ? ((const FArr *)v)->count : -1;
}
static const FDict *display_at(int index) {
    const FArr *a = info_list("displays");
    if (!a || index < 0 || index >= a->count) return 0;
    return a->items[index];
}
static const void *display_key(int index, const char *key) {
    FStr k;
    const FDict *d = display_at(index);
    if (!d) return 0;
    k.o.kind = KIND_STRING; k.s = key;
    return fake_cf_dict_get(d, &k);
}
int get_panel_count(void) {
    const void *v = info_list("displayPanels");
    return v ? ((const FArr *)v)->count : -1;
}
const char *get_panel_name(int index) {
    const FArr *a = info_list("displayPanels");
    FStr k;
    const void *v;
    if (!a || index < 0 || index >= a->count) return "";
    k.o.kind = KIND_STRING; k.s = "name";
    v = fake_cf_dict_get(a->items[index], &k);
    return v ? ((const FStr *)v)->s : "";
}
int get_hid_count(void) {
    const void *v = info_list("hidDevices");
    return v ? ((const FArr *)v)->count : -1;
}
const char *get_hid_display_uuid(int index) {
    const FArr *a = info_list("hidDevices");
    FStr k;
    const void *v;
    if (!a || index < 0 || index >= a->count) return "";
    k.o.kind = KIND_STRING; k.s = "displayUUID";
    v = fake_cf_dict_get(a->items[index], &k);
    return v ? ((const FStr *)v)->s : "";
}
int get_display_initial_streams_count(int index) {
    const void *v = display_key(index, "initialVideoStreams");
    if (!v || ((const Obj *)v)->kind != KIND_ARRAY) return -1;
    return ((const FArr *)v)->count;
}
const char *get_display_initial_stream_uuid(int index) {
    const void *v = display_key(index, "initialVideoStreams");
    const FArr *a;
    FStr k;
    const void *u;
    if (!v || ((const Obj *)v)->kind != KIND_ARRAY) return "";
    a = (const FArr *)v;
    if (a->count < 1) return "";
    k.o.kind = KIND_STRING; k.s = "uuid";
    u = fake_cf_dict_get(a->items[0], &k);
    return (u && ((const Obj *)u)->kind == KIND_STRING) ? ((const FStr *)u)->s : "";
}
int get_display_initial_stream_zindex(int index) {
    const void *v = display_key(index, "initialVideoStreams");
    const FArr *a;
    FStr k;
    const void *z;
    if (!v || ((const Obj *)v)->kind != KIND_ARRAY) return -1;
    a = (const FArr *)v;
    if (a->count < 1) return -1;
    k.o.kind = KIND_STRING; k.s = "zIndex";
    z = fake_cf_dict_get(a->items[0], &k);
    return (z && ((const Obj *)z)->kind == KIND_NUMBER) ? (int)((const FNum *)z)->v : -1;
}
int get_display_properties_count(void) {
    const void *v = display_key(1, "properties");
    if (!v || ((const Obj *)v)->kind != KIND_ARRAY) return -1;
    return ((const FArr *)v)->count;
}
const char *get_display_property_at(int index) {
    const void *v = display_key(1, "properties");
    const FArr *a;
    if (!v || ((const Obj *)v)->kind != KIND_ARRAY) return "";
    a = (const FArr *)v;
    if (index < 0 || index >= a->count) return "";
    return ((const FStr *)a->items[index])->s;
}
int get_display_limited_ui_elements_count(int index) {
    const void *v = display_key(index, "limitedUIElements");
    if (!v || ((const Obj *)v)->kind != KIND_ARRAY) return -1;
    return ((const FArr *)v)->count;
}
const char *get_display_uid_str(int index) {
    const void *v = display_key(index, "uid");
    return (v && ((const Obj *)v)->kind == KIND_STRING) ? ((const FStr *)v)->s : "";
}
int get_display_adjacent_count(void) {
    const void *v = display_key(1, "adjacentViewAreas");
    return (v && ((const Obj *)v)->kind == KIND_ARRAY) ? ((const FArr *)v)->count : -1;
}
int get_view_safe_size(int which) {
    const FArr *a = display_key(1, "viewAreas");
    FStr k, s;
    const void *v, *d;
    if (!a || a->count < 1) return -1;
    k.o.kind = KIND_STRING; k.s = "safeArea";
    d = fake_cf_dict_get(a->items[0], &k);
    if (!d) return -1;
    s.o.kind = KIND_STRING;
    s.s = which == 0 ? "widthPixels" : which == 1 ? "heightPixels" : which == 2 ? "originXPixels" : "originYPixels";
    v = fake_cf_dict_get(d, &s);
    return v ? (int)((const FNum *)v)->v : -1;
}
const char *get_display_initial_url(void) {
    const void *v = display_key(1, "initialURL");
    return v ? ((const FStr *)v)->s : "";
}
int get_view_zindex(void) {
    const FArr *a = display_key(1, "viewAreas");
    FStr k;
    const void *v;
    if (!a || a->count < 1) return -1;
    k.o.kind = KIND_STRING; k.s = "zIndex";
    v = fake_cf_dict_get(a->items[0], &k);
    return v ? (int)((const FNum *)v)->v : -1;
}
int get_enabled_count(void) {
    const void *v = info_list("enabledFeatures");
    return v ? ((const FArr *)v)->count : -1;
}
int get_extended_count(void) {
    const void *v = info_list("extendedFeatures");
    return (v && ((const Obj *)v)->kind == KIND_ARRAY) ? ((const FArr *)v)->count : -1;
}
const char *get_extended_name(int index) {
    const FArr *a = info_list("extendedFeatures");
    if (!a || index < 0 || index >= a->count) return "";
    return ((const FStr *)a->items[index])->s;
}
int get_resp_enabled_count(void) {
    FStr k;
    const void *v;
    if (!g_response) return -1;
    k.o.kind = KIND_STRING; k.s = "enabledFeatures";
    v = fake_cf_dict_get(g_response, &k);
    return (v && ((const Obj *)v)->kind == KIND_ARRAY) ? ((const FArr *)v)->count : -1;
}
const char *get_resp_enabled_name(int index) {
    FStr k;
    const FArr *a;
    if (!g_response) return "";
    k.o.kind = KIND_STRING; k.s = "enabledFeatures";
    a = fake_cf_dict_get(g_response, &k);
    if (!a || index < 0 || index >= a->count) return "";
    return ((const FStr *)a->items[index])->s;
}
const char *get_log(void) { return g_log; }
int get_calls(void) { return g_calls; }
int get_info_calls(void) { return g_info_calls; }
int get_writes(void) { return g_writes; }
int get_bad(void) { return g_bad; }
int get_error(void) { return g_err; }
'''

SOURCE = Path(__file__).with_name('observer.c')


class ObserverTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        out = Path(cls.temp.name)
        fake = out / 'fake.c'
        fake.write_text(FAKE)
        root = Path('data/tools/llvm').resolve()
        env = dict(os.environ, LD_LIBRARY_PATH=str(root / 'usr/lib/x86_64-linux-gnu'))
        artifact = out / 'host.so'
        subprocess.run([str(root / 'usr/bin/clang-18'),
                        '--ld-path=' + str(root / 'usr/bin/ld.lld-18'),
                        '-shared', '-nostdlib', '-fPIC', '-O2', '-nostdinc',
                        '-ffreestanding', '-fno-builtin', '-Wall', '-Wextra', '-Werror',
                        '-DOBSERVER_TEST', '-DOBSERVER_CAP_TEST', str(SOURCE), str(fake), '-o', str(artifact)],
                       env=env, check=True)
        cls.lib = c.CDLL(str(artifact))
        cls.lib.get_request.restype = c.c_void_p
        cls.lib.get_response.restype = c.c_void_p
        cls.lib.get_info.restype = c.c_void_p
        cls.lib.observer_test_cap_modify.argtypes = [c.c_void_p]
        cls.lib.observer_test_cap_modify.restype = c.c_int
        cls.lib.observer_test_cap_setup.argtypes = [c.c_void_p, c.POINTER(c.c_void_p), c.c_int]
        cls.lib.observer_test_cap_setup.restype = c.c_int
        cls.lib.get_display_name.restype = c.c_char_p
        cls.lib.get_extended_name.restype = c.c_char_p
        cls.lib.get_resp_enabled_name.restype = c.c_char_p
        cls.lib.get_info_displays.restype = c.c_int
        cls.lib.get_display_type.restype = c.c_int
        cls.lib.get_enabled_count.restype = c.c_int
        cls.lib.get_extended_count.restype = c.c_int
        cls.lib.get_resp_enabled_count.restype = c.c_int
        cls.lib.get_info_alt.restype = c.c_int
        cls.lib.get_info_viewareas.restype = c.c_int
        cls.lib.get_panel_count.restype = c.c_int
        cls.lib.get_panel_name.argtypes = [c.c_int]
        cls.lib.get_panel_name.restype = c.c_char_p
        cls.lib.get_hid_count.restype = c.c_int
        cls.lib.get_hid_display_uuid.argtypes = [c.c_int]
        cls.lib.get_hid_display_uuid.restype = c.c_char_p
        cls.lib.get_display_initial_streams_count.argtypes = [c.c_int]
        cls.lib.get_display_initial_streams_count.restype = c.c_int
        cls.lib.get_display_initial_stream_uuid.argtypes = [c.c_int]
        cls.lib.get_display_initial_stream_uuid.restype = c.c_char_p
        cls.lib.get_display_initial_stream_zindex.argtypes = [c.c_int]
        cls.lib.get_display_initial_stream_zindex.restype = c.c_int
        cls.lib.get_display_properties_count.restype = c.c_int
        cls.lib.get_display_property_at.argtypes = [c.c_int]
        cls.lib.get_display_property_at.restype = c.c_char_p
        cls.lib.get_display_limited_ui_elements_count.argtypes = [c.c_int]
        cls.lib.get_display_limited_ui_elements_count.restype = c.c_int
        cls.lib.get_display_uid_str.argtypes = [c.c_int]
        cls.lib.get_display_uid_str.restype = c.c_char_p
        cls.lib.get_display_adjacent_count.restype = c.c_int
        cls.lib.get_view_zindex.restype = c.c_int
        cls.lib.get_view_safe_size.argtypes = [c.c_int]
        cls.lib.get_view_safe_size.restype = c.c_int
        cls.lib.get_display_initial_url.restype = c.c_char_p
        cls.lib.configure.argtypes = [c.c_int, c.c_int]
        cls.lib.configure_two_displays.argtypes = [c.c_int]
        cls.lib.configure_empty_setup.argtypes = [c.c_int, c.c_int]
        cls.lib.configure_session_setup.argtypes = [c.c_int]
        cls.lib.configure_stream111_setup.argtypes = [c.c_int]
        cls.lib.get_resp_streams_count.restype = c.c_int
        cls.lib.get_resp_stream_field.argtypes = [c.c_int, c.c_char_p]
        cls.lib.get_resp_stream_field.restype = c.c_int
        cls.lib.set_resp_wanted.argtypes = [c.c_int]
        cls.lib.observer_test_initialize.argtypes = []
        cls.lib.AirPlayCopyServerInfo.argtypes = [c.c_void_p, c.c_void_p, c.c_void_p]
        cls.lib.AirPlayCopyServerInfo.restype = c.c_void_p
        cls.lib.AirPlayReceiverSessionSetup.argtypes = [c.c_void_p, c.c_void_p,
                                                        c.POINTER(c.c_void_p)]
        cls.lib.AirPlayReceiverSessionSetup.restype = c.c_int
        cls.lib.get_log.restype = c.c_char_p

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def init(self, enabled=1, result=0):
        self.lib.configure(enabled, result)
        self.lib.observer_test_initialize()

    def log(self):
        return self.lib.get_log().decode()

    def test_capability_adds_second_display(self):
        self.init()
        info = self.lib.get_info()
        self.assertEqual(self.lib.observer_test_cap_modify(info), 1)
        self.assertEqual(self.lib.get_info_displays(), 2)
        self.assertEqual(self.lib.get_display_name(0), b'Main')
        self.assertEqual(self.lib.get_display_name(1), b'Instrument Cluster')
        self.assertEqual(self.lib.get_display_type(1), 111)
        # v1256 sets extendedFeatures=["altScreen","viewAreas"], not enabledFeatures in /info
        self.assertEqual(self.lib.get_enabled_count(), -1)
        self.assertEqual(self.lib.get_extended_count(), 2)
        self.assertEqual({self.lib.get_extended_name(0), self.lib.get_extended_name(1)},
                         {b'altScreen', b'viewAreas'})
        self.assertEqual(self.lib.get_info_alt(), 0)
        self.assertEqual(self.lib.get_info_viewareas(), -1)
        # displayPanels reuses the 2-display array
        self.assertEqual(self.lib.get_panel_count(), 2)
        self.assertEqual(self.lib.get_panel_name(0), b'Main')
        self.assertEqual(self.lib.get_panel_name(1), b'Instrument Cluster')
        # displays[0] augmentation
        self.assertEqual(self.lib.get_display_uid_str(0), b'MAIN-UUID-0000')
        self.assertEqual(self.lib.get_display_limited_ui_elements_count(0), 0)
        self.assertEqual(self.lib.get_display_initial_streams_count(0), 1)
        self.assertEqual(self.lib.get_display_initial_stream_uuid(0), b'MAIN-UUID-0000')
        self.assertEqual(self.lib.get_display_initial_stream_zindex(0), 0)
        # displays[1] exact v1256 structure
        self.assertEqual(self.lib.get_display_uid_str(1), b'C1057E12-A0D1-4E20-B0C0-1057E12A0D10')
        self.assertEqual(self.lib.get_display_properties_count(), 1)
        self.assertEqual(self.lib.get_display_property_at(0), b'Instrument Cluster')
        self.assertEqual(self.lib.get_display_limited_ui_elements_count(1), 0)
        self.assertEqual(self.lib.get_display_initial_streams_count(1), 1)
        self.assertEqual(self.lib.get_display_initial_stream_uuid(1), b'D1057E12-A0D1-4E20-B0C0-1057E12A0D11')
        self.assertEqual(self.lib.get_display_initial_stream_zindex(1), 0)
        self.assertEqual(self.lib.get_display_adjacent_count(), 0)
        self.assertEqual(self.lib.get_view_zindex(), -1)
        self.assertEqual(self.lib.get_display_initial_url(), b'')
        self.assertEqual([self.lib.get_view_safe_size(i) for i in range(4)], [940, 370, 500, 155])
        # hidDevices linking: missing displayUUID gets dpy0 uuid, existing preserved
        self.assertEqual(self.lib.get_hid_count(), 2)
        self.assertEqual(self.lib.get_hid_display_uuid(0), b'MAIN-UUID-0000')
        self.assertEqual(self.lib.get_hid_display_uuid(1), b'KEEP-EXISTING')
        log = self.log()
        self.assertIn('CAP second display applied', log)
        self.assertIn('CAP v1256 schema dpy0uuid=1 hidLinked=1 night=0', log)

    def test_capability_setup_adds_enabled_features(self):
        self.lib.configure_session_setup(1)
        self.lib.observer_test_initialize()
        request = self.lib.get_request()
        response = c.c_void_p(self.lib.get_response())
        self.assertEqual(self.lib.observer_test_cap_setup(request, c.byref(response), 0), 1)
        self.assertEqual(self.lib.get_resp_enabled_count(), 3)
        self.assertEqual({self.lib.get_resp_enabled_name(i) for i in range(3)},
                         {b'stockFeat', b'altScreen', b'viewAreas'})
        self.assertIn('CAP setup enabledFeatures applied', self.log())

    def test_capability_setup_appends_stream111_response(self):
        self.lib.configure_stream111_setup(1)
        self.lib.observer_test_initialize()
        request = self.lib.get_request()
        response = c.c_void_p(self.lib.get_response())
        self.assertEqual(self.lib.observer_test_cap_setup(request, c.byref(response), 0), 1)
        self.assertEqual(self.lib.get_resp_streams_count(), 1)
        self.assertEqual(self.lib.get_resp_stream_field(0, b'type'), 111)
        self.assertEqual(self.lib.get_resp_stream_field(0, b'dataPort'), 6100)
        self.assertIn('CAP setup 111 resp dataPort=6100 conn=123456789012345', self.log())

    def test_capability_setup_skips_without_features_key(self):
        self.lib.configure_empty_setup(1, 0)
        self.lib.observer_test_initialize()
        request = self.lib.get_request()
        response = c.c_void_p(self.lib.get_response())
        self.assertEqual(self.lib.observer_test_cap_setup(request, c.byref(response), 0), 0)
        self.assertEqual(self.lib.get_resp_enabled_count(), -1)
        self.assertEqual(self.lib.get_resp_streams_count(), -1)

    def test_info_one_display(self):
        self.init()
        self.assertIsNotNone(self.lib.AirPlayCopyServerInfo(0, 0, 0))
        log = self.log()
        self.assertIn('P2873-observer: INFO displays=1 altScreen=0 panels=-1 features=-1', log)
        self.assertIn('P2873-observer: INFO dpy0 name=Main type=110 w=1540 h=720 fps=60', log)

    def test_info_two_displays_and_alt_screen(self):
        self.lib.configure_two_displays(1)
        self.lib.observer_test_initialize()
        self.assertIsNotNone(self.lib.AirPlayCopyServerInfo(0, 0, 0))
        log = self.log()
        self.assertIn('displays=2 altScreen=1 panels=1 features=1', log)
        self.assertIn('dpy1 name=Instrument Cluster type=111 w=1920 h=720 fps=30', log)
        self.assertIn('wmm=292 hmm=110', log)

    def test_setup_logs_request_and_response_streams(self):
        self.init()
        request = self.lib.get_request()
        response = c.c_void_p(0)
        self.assertEqual(self.lib.AirPlayReceiverSessionSetup(0x11, request, c.byref(response)), 0)
        self.assertNotEqual(response.value, 0)
        self.assertEqual(self.lib.get_bad(), 0)
        log = self.log()
        self.assertIn('SETUP result=0 reqStreams=2 respStreams=2', log)
        self.assertIn('req0 type=110 port=7000 conn=-1', log)
        self.assertIn('req1 type=111 port=6100 conn=123456789', log)
        self.assertIn('resp1 type=111 port=6100', log)
        self.assertEqual(self.lib.get_error(), 73)

    def test_setup_failure_without_response(self):
        self.init(result=-9)
        self.lib.set_resp_wanted(0)
        request = self.lib.get_request()
        response = c.c_void_p(0xabc)
        self.assertEqual(self.lib.AirPlayReceiverSessionSetup(0x11, request, c.byref(response)), -9)
        self.assertEqual(response.value, 0xabc)
        log = self.log()
        self.assertIn('SETUP result=-9 reqStreams=2 respStreams=-1', log)

    def test_empty_setup_does_not_crash(self):
        self.lib.configure_empty_setup(1, 0)
        self.lib.observer_test_initialize()
        request = self.lib.get_request()
        response = c.c_void_p(0)
        self.assertEqual(self.lib.AirPlayReceiverSessionSetup(0x11, request, c.byref(response)), 0)
        self.assertIn('reqStreams=-1 respStreams=-1', self.log())

    def test_null_arguments_are_passed_through(self):
        self.init(result=-2)
        self.lib.set_resp_wanted(0)
        self.assertEqual(self.lib.AirPlayReceiverSessionSetup(None, None, None), -2)
        self.assertIn('reqStreams=-1 respStreams=-1', self.log())

    def test_disabled_forwards_without_logging(self):
        self.init(enabled=0, result=-3)
        request = self.lib.get_request()
        response = c.c_void_p(0x111)
        self.assertEqual(self.lib.AirPlayReceiverSessionSetup(0x11, request, c.byref(response)), -3)
        self.assertEqual(self.lib.get_calls(), 1)
        self.assertEqual(self.lib.get_writes(), 0)
        self.assertEqual(self.lib.get_error(), 73)

    def test_bounded_logging_keeps_forwarding(self):
        self.init()
        request = self.lib.get_request()
        for _ in range(100):
            self.lib.AirPlayReceiverSessionSetup(0x11, request, None)
        self.assertEqual(self.lib.get_calls(), 100)
        self.assertLessEqual(self.lib.get_writes(), 64)
        self.assertEqual(self.lib.get_bad(), 0)

    def test_info_and_setup_hooks_are_independent(self):
        self.init()
        self.lib.AirPlayCopyServerInfo(0, 0, 0)
        request = self.lib.get_request()
        self.lib.AirPlayReceiverSessionSetup(0x11, request, None)
        self.assertEqual(self.lib.get_info_calls(), 1)
        self.assertEqual(self.lib.get_calls(), 1)
        self.assertEqual(self.lib.get_bad(), 0)


if __name__ == '__main__':
    unittest.main()
