#include <stdlib.h>
#include <unistd.h>
#include <signal.h>
#include <errno.h>
#include <string.h>
typedef void *screen_context_t;
typedef void *screen_window_t;
enum { SCREEN_APPLICATION_CONTEXT, SCREEN_CHILD_WINDOW, SCREEN_APPLICATION_WINDOW,
       SCREEN_PROPERTY_SENSITIVITY, SCREEN_SENSITIVITY_NEVER,
       SCREEN_PROPERTY_TRANSPARENCY, SCREEN_TRANSPARENCY_SOURCE_OVER, SCREEN_USAGE_WRITE,
       SCREEN_PROPERTY_DISPLAY_COUNT, SCREEN_PROPERTY_DISPLAYS, SCREEN_PROPERTY_ID,
       SCREEN_PROPERTY_DISPLAY, SCREEN_PROPERTY_POSITION, SCREEN_PROPERTY_ZORDER,
       SCREEN_PROPERTY_ID_STRING,
       SCREEN_FORMAT_RGBA8888, SCREEN_PROPERTY_USAGE, SCREEN_PROPERTY_FORMAT,
       SCREEN_PROPERTY_BUFFER_SIZE, SCREEN_PROPERTY_SIZE, SCREEN_PROPERTY_VISIBLE,
       SCREEN_PROPERTY_RENDER_BUFFERS, SCREEN_PROPERTY_POINTER, SCREEN_PROPERTY_STRIDE,
       SCREEN_WAIT_IDLE };
static unsigned char test_buffer[64*64*4];
static const char *test_group;
static int parent_open, child_open;
static int parent_handle, child_handle;
static int display_handle;
static int registered;
static int screen_create_context(void **c, int t) { (void)t; *c=test_buffer; return 0; }
static int screen_get_context_property_iv(void *c, int p, int *v)
    { (void)c; (void)p; *v=1; return 0; }
static int screen_get_context_property_pv(void *c, int p, void **v)
    { (void)c; (void)p; *v=&display_handle; return 0; }
static int screen_get_display_property_iv(void *d, int p, int *v)
    { (void)d; (void)p; *v=getenv("MOCK_WRONG_DISPLAY") ? 2 : 1; return 0; }
static int screen_set_window_property_pv(void *w, int p, void **v) {
    if (w != &parent_handle || p != SCREEN_PROPERTY_DISPLAY || *v != &display_handle) abort();
    return 0;
}
static int screen_set_window_property_cv(void *w, int p, int len, const char *v) {
    if (w != &parent_handle || p != SCREEN_PROPERTY_ID_STRING || len != 2 || strcmp(v, "62"))
        abort();
    registered = 1;
    return 0;
}
static int screen_create_window_type(void **w, void *c, int t) {
    (void)c;
    if (t == SCREEN_APPLICATION_WINDOW) {
        parent_open = 1;
        *w = &parent_handle;
    } else {
        child_open = 1;
        *w = &child_handle;
    }
    return 0;
}
static int screen_create_window_group(void *w, const char *g) {
    (void)w;
    test_group = g;
    return 0;
}
static int screen_join_window_group(void *w, const char *g) {
    (void)w;
    if (getenv("MOCK_ERROR")) { errno=ENOENT; return -1; }
    if (getenv("MOCK_OWN_GROUP") && (!test_group || strcmp(test_group, g))) {
        errno=EINVAL;
        return -1;
    }
    return 0;
}
static int screen_set_window_property_iv(void *w, int p, const int *v)
    { (void)w; (void)p; (void)v; return 0; }
static int screen_create_window_buffers(void *w, int n) { (void)w; (void)n; return 0; }
static int screen_get_window_property_pv(void *w, int p, void **v)
    { (void)w; (void)p; *v=test_buffer; return 0; }
static int screen_get_buffer_property_pv(void *b, int p, void **v) { (void)p; *v=b; return 0; }
static int screen_get_buffer_property_iv(void *b, int p, int *v) { (void)b; (void)p; *v=256; return 0; }
static int screen_post_window(void *w, void *b, int n, const int *r, int f) {
    (void)f;
    if (n != 1 || !r || r[0] != 0 || r[1] != 0 || r[2] != 64 || r[3] != 64)
        abort();
    if (w == &parent_handle && test_group) return 0;
    if (registered) {
        const unsigned char *pixels = b;
        if (getenv("MOCK_PATTERN_62")) {
            if (pixels[0] != 255 || pixels[3] != 255) abort();
        } else {
            for (size_t i = 0; i < sizeof test_buffer; ++i)
                if (pixels[i]) abort();
        }
        return 0;
    }
    if (getenv("MOCK_CRASH")) raise(SIGSEGV);
    if (getenv("MOCK_HANG")) for (;;) pause();
    return 0;
}
static int screen_destroy_window(void *w) {
    if (w == &child_handle) {
        child_open = 0;
    } else {
        if (child_open) abort();
        parent_open = 0;
    }
    return 0;
}
static int screen_destroy_context(void *c) {
    (void)c;
    if (child_open || parent_open) abort();
    return 0;
}
