/* SPDX-License-Identifier: CC-BY-NC-SA-4.0
 *
 * p2873_cluster_player — Standalone QNX 6.6 / Tegra K1 NvMedia H.264 decoder
 * and QNX Screen Layer 62 renderer for Audi A8 (D5) MH2p P2873.
 * Derived from fifthBro/mh2p-cluster (v1256, CC BY-NC-SA 4.0) /cluster_h264_shm
 * ring buffer layout and Screen Layer "62" window registration design.
 *
 * Supports:
 *   --file <path.h264>   Play a raw Annex-B H.264 file (e.g. captured alt111.h264)
 *   --shm [name]         Consume live Annex-B stream from POSIX shm ring buffer
 *                        (default /cluster_h264_shm, magic 0x48323634)
 *   --width <px>         Output Screen window width  (default 1920)
 *   --height <px>        Output Screen window height (default 720)
 *   --mode <m>           fill | stretch | letter | native (default fill)
 *   --blit <b>           screen | mixer | 2d | direct (default screen)
 *   --id <str>           SCREEN_PROPERTY_ID_STRING (default "62")
 *   --fps <n>            Target playback fps in --file mode (default 30)
 *   --loop               Loop playback in --file mode
 *   --timeout <sec>      Auto-exit watchdog timeout in seconds (0 = unlimited)
 *   --verbose            Extra per-callback diagnostics
 */

#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#include <screen/screen.h>

/* -------------------------------------------------------------------------- */
/*  Shared-memory ring buffer layout (compatible with 16 MiB + 16 B header)   */
/* -------------------------------------------------------------------------- */
#define CLUSTER_SHM_DEFAULT_NAME "/cluster_h264_shm"
#define CLUSTER_SHM_MAGIC        0x48323634u
#define CLUSTER_RING_SIZE        (16u * 1024u * 1024u)

typedef struct {
    volatile uint32_t magic;
    volatile uint32_t write_pos;
    volatile uint32_t total_bytes;
    volatile uint32_t flags;
    uint8_t ring[CLUSTER_RING_SIZE];
} cluster_h264_shm_t;

/* -------------------------------------------------------------------------- */
/*  NvMedia / NvParser dynamic function pointers (loaded via dlopen/dlsym)    */
/* -------------------------------------------------------------------------- */
typedef void *(*fn_NvMediaDeviceCreate)(void);
typedef void  (*fn_NvMediaDeviceDestroy)(void *device);

typedef void *(*fn_NvMediaVideoDecoderCreateEx)(
    uint32_t codec, uint32_t width, uint32_t height,
    uint32_t max_ref, uint32_t max_bs_size, uint32_t max_buffering,
    uint32_t flags);
typedef void  (*fn_NvMediaVideoDecoderDestroy)(void *decoder);
typedef int   (*fn_NvMediaVideoDecoderSetAttributes)(void *decoder, uint32_t mask, void *attr);
typedef int   (*fn_NvMediaVideoDecoderRender)(
    void *decoder, void *target_surface, void *pic_info,
    uint32_t num_bs_bufs, void *bs_bufs);

typedef int   (*fn_NvMediaVideoSurfaceWaitForCompletion)(void *surface, uint32_t timeout_ms);
typedef int   (*fn_NvxScreenCreateNvMediaVideoSurfaceSibling)(
    void *device, screen_buffer_t buf, void **surface_out);
typedef void  (*fn_NvxScreenDestroyNvMediaVideoSurfaceSibling)(void *surface);

typedef void *(*fn_NvMediaVideoMixerCreate)(
    void *device, uint32_t w, uint32_t h, float aspect,
    uint32_t a4, uint32_t a5, uint32_t a6, uint32_t a7,
    uint32_t a8, uint32_t a9, uint32_t a10, uint32_t a11,
    uint32_t features, uint32_t flags);
typedef void  (*fn_NvMediaVideoMixerDestroy)(void *mixer);
typedef int   (*fn_NvMediaVideoMixerRender)(
    void *mixer, void *dst_surface, void *bg, void *primary_video,
    void *sec_video, void *graphics0, void *graphics1);

typedef void *(*fn_NvMedia2DCreate)(void *device);
typedef void  (*fn_NvMedia2DDestroy)(void *i2d);
typedef int   (*fn_NvMedia2DBlit)(
    void *i2d, void *dst_surf, void *dst_rect,
    void *src_surf, void *src_rect, void *params);

typedef void *(*fn_video_parser_create)(void *params);
typedef int   (*fn_video_parser_set_attribute)(void *parser, uint32_t attr, uint32_t size, void *val);
typedef int   (*fn_video_parser_parse)(void *parser, void *pkt);
typedef int   (*fn_video_parser_flush)(void *parser);
typedef void  (*fn_video_parser_destroy)(void *parser);

typedef struct {
    void *lib_nvmedia;
    void *lib_nvparser;

    fn_NvMediaDeviceCreate                       DeviceCreate;
    fn_NvMediaDeviceDestroy                      DeviceDestroy;
    fn_NvMediaVideoDecoderCreateEx               DecoderCreateEx;
    fn_NvMediaVideoDecoderDestroy                DecoderDestroy;
    fn_NvMediaVideoDecoderSetAttributes          DecoderSetAttr;
    fn_NvMediaVideoDecoderRender                 DecoderRender;
    fn_NvMediaVideoSurfaceWaitForCompletion      SurfaceWait;
    fn_NvxScreenCreateNvMediaVideoSurfaceSibling SiblingCreate;
    fn_NvxScreenDestroyNvMediaVideoSurfaceSibling SiblingDestroy;
    fn_NvMediaVideoMixerCreate                   MixerCreate;
    fn_NvMediaVideoMixerDestroy                  MixerDestroy;
    fn_NvMediaVideoMixerRender                   MixerRender;
    fn_NvMedia2DCreate                           TwoDCreate;
    fn_NvMedia2DDestroy                          TwoDDestroy;
    fn_NvMedia2DBlit                             TwoDBlit;
    fn_NvMedia2DBlit                             TwoDBlitExt;

    fn_video_parser_create                       ParserCreate;
    fn_video_parser_set_attribute                ParserSetAttr;
    fn_video_parser_parse                        ParserParse;
    fn_video_parser_flush                        ParserFlush;
    fn_video_parser_destroy                      ParserDestroy;
} nv_api_t;

/* -------------------------------------------------------------------------- */
/*  Configuration & runtime state                                             */
/* -------------------------------------------------------------------------- */
#define MAX_SURFACES 8

enum blit_mode {
    BLIT_SCREEN = 0,
    BLIT_MIXER  = 1,
    BLIT_2D     = 2,
    BLIT_DIRECT = 3
};

enum scale_mode {
    SCALE_FILL    = 0,
    SCALE_STRETCH = 1,
    SCALE_LETTER  = 2,
    SCALE_NATIVE  = 3
};

typedef struct {
    const char *file_path;
    const char *shm_name;
    const char *win_id;
    const char *active_flag;
    int out_w;
    int out_h;
    int fps;
    int loop;
    int daemon;
    int timeout_sec;
    int verbose;
    enum blit_mode blit;
    enum scale_mode scale;
} player_cfg_t;

typedef struct {
    void *device;
    void *decoder;
    void *mixer;
    void *nvm2d;
    void *parser;

    screen_context_t scr_ctx;
    screen_window_t  decode_win;
    screen_window_t  post_win;

    screen_buffer_t  decode_bufs[MAX_SURFACES];
    void            *decode_siblings[MAX_SURFACES];

    screen_buffer_t  post_bufs[MAX_SURFACES];
    void            *post_siblings[MAX_SURFACES];

    void *surfaces[MAX_SURFACES];
    int   surf_refcount[MAX_SURFACES];
    int   pic_bufs[MAX_SURFACES][6];
    int   num_surfaces;

    int src_w;
    int src_h;
    int post_w;
    int post_h;
    int post_buf_idx;
    int last_posted_idx;
    int scr_ready;

    int frame_counter;
    int frames_decoded;
    int frames_displayed;
    int blit_errors;
    int active_flag_written;
    int shutting_down;
    uint64_t last_post_us;
    uint64_t last_flag_us;
} decoder_state_t;

static nv_api_t        g_nv;
static player_cfg_t    g_cfg;
static decoder_state_t g_dec;
static volatile sig_atomic_t g_stop = 0;

static void log_msg(const char *fmt, ...)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    fprintf(stderr, "[%ld.%03ld] ", (long)ts.tv_sec, ts.tv_nsec / 1000000L);
    va_list ap;
    va_start(ap, fmt);
    vfprintf(stderr, fmt, ap);
    va_end(ap);
    fflush(stderr);
}

static uint64_t now_us(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)(uint32_t)ts.tv_sec * 1000000ULL + (uint64_t)((uint32_t)ts.tv_nsec / 1000u);
}

static void touch_active_flag(int force)
{
    if (!g_cfg.active_flag || !g_cfg.active_flag[0]) return;
    uint64_t now = now_us();
    if (!force && g_dec.active_flag_written && (now - g_dec.last_flag_us) < 1000000ULL) {
        return;
    }
    int fd = open(g_cfg.active_flag, O_WRONLY | O_CREAT | O_TRUNC, 0666);
    if (fd >= 0) {
        char ch = '1';
        (void)write(fd, &ch, 1);
        close(fd);
        if (!g_dec.active_flag_written) {
            log_msg("active flag created: %s\n", g_cfg.active_flag);
            g_dec.active_flag_written = 1;
        }
        g_dec.last_flag_us = now;
    }
}

static void clear_active_flag(void)
{
    if (g_cfg.active_flag && g_cfg.active_flag[0]) {
        if (unlink(g_cfg.active_flag) == 0 && g_dec.active_flag_written) {
            log_msg("active flag removed: %s\n", g_cfg.active_flag);
        }
    }
    g_dec.active_flag_written = 0;
    g_dec.last_flag_us = 0;
}

static void on_signal(int sig)
{
    g_stop = sig;
}

/* -------------------------------------------------------------------------- */
/*  Dynamic loading of libnvmedia.so and libnvparser.so                       */
/* -------------------------------------------------------------------------- */
static int load_nvmedia(void)
{
    g_nv.lib_nvmedia = dlopen("libnvmedia.so", RTLD_NOW | RTLD_GLOBAL);
    if (!g_nv.lib_nvmedia) {
        log_msg("dlopen(libnvmedia.so) failed: %s\n", dlerror());
        return -1;
    }
    g_nv.lib_nvparser = dlopen("libnvparser.so", RTLD_NOW | RTLD_GLOBAL);
    if (!g_nv.lib_nvparser) {
        log_msg("dlopen(libnvparser.so) failed: %s\n", dlerror());
        return -1;
    }

#define LOAD_SYM(lib, field, name) \
    g_nv.field = dlsym(g_nv.lib, name)

    LOAD_SYM(lib_nvmedia, DeviceCreate,    "NvMediaDeviceCreate");
    LOAD_SYM(lib_nvmedia, DeviceDestroy,   "NvMediaDeviceDestroy");
    LOAD_SYM(lib_nvmedia, DecoderCreateEx, "NvMediaVideoDecoderCreateEx");
    LOAD_SYM(lib_nvmedia, DecoderDestroy,  "NvMediaVideoDecoderDestroy");
    LOAD_SYM(lib_nvmedia, DecoderSetAttr,  "NvMediaVideoDecoderSetAttributes");
    LOAD_SYM(lib_nvmedia, DecoderRender,   "NvMediaVideoDecoderRender");
    LOAD_SYM(lib_nvmedia, SurfaceWait,     "NvMediaVideoSurfaceWaitForCompletion");
    LOAD_SYM(lib_nvmedia, SiblingCreate,   "NvxScreenCreateNvMediaVideoSurfaceSibling");
    LOAD_SYM(lib_nvmedia, SiblingDestroy,  "NvxScreenDestroyNvMediaVideoSurfaceSibling");
    LOAD_SYM(lib_nvmedia, MixerCreate,     "NvMediaVideoMixerCreate");
    LOAD_SYM(lib_nvmedia, MixerDestroy,    "NvMediaVideoMixerDestroy");
    LOAD_SYM(lib_nvmedia, MixerRender,     "NvMediaVideoMixerRender");
    LOAD_SYM(lib_nvmedia, TwoDCreate,      "NvMedia2DCreate");
    LOAD_SYM(lib_nvmedia, TwoDDestroy,     "NvMedia2DDestroy");
    LOAD_SYM(lib_nvmedia, TwoDBlit,        "NvMedia2DBlit");
    LOAD_SYM(lib_nvmedia, TwoDBlitExt,     "NvMedia2DBlitExt");

    LOAD_SYM(lib_nvparser, ParserCreate,   "video_parser_create");
    LOAD_SYM(lib_nvparser, ParserSetAttr,  "video_parser_set_attribute");
    LOAD_SYM(lib_nvparser, ParserParse,    "video_parser_parse");
    LOAD_SYM(lib_nvparser, ParserFlush,    "video_parser_flush");
    LOAD_SYM(lib_nvparser, ParserDestroy,  "video_parser_destroy");
#undef LOAD_SYM

    log_msg("nvmedia loaded: DeviceCreate=%p DecoderCreateEx=%p DecoderRender=%p "
            "SiblingCreate=%p MixerRender=%p TwoDBlit=%p ParserCreate=%p\n",
            (void *)g_nv.DeviceCreate, (void *)g_nv.DecoderCreateEx,
            (void *)g_nv.DecoderRender, (void *)g_nv.SiblingCreate,
            (void *)g_nv.MixerRender, (void *)g_nv.TwoDBlit,
            (void *)g_nv.ParserCreate);

    if (!g_nv.DeviceCreate || !g_nv.DecoderCreateEx || !g_nv.DecoderRender ||
        !g_nv.SiblingCreate || !g_nv.ParserCreate || !g_nv.ParserParse) {
        log_msg("ERROR: required NvMedia/NvParser symbol missing\n");
        return -1;
    }
    return 0;
}

/* -------------------------------------------------------------------------- */
/*  QNX Screen window setup                                                   */
/* -------------------------------------------------------------------------- */
static int create_window_buffers_retry(screen_window_t win, int count)
{
    int rc;
    do {
        rc = screen_create_window_buffers(win, count);
    } while (rc < 0 && errno == EINTR);
    return rc;
}

static int setup_screen(int src_w, int src_h)
{
    int rc;
    int out_w = (g_cfg.out_w > 0) ? g_cfg.out_w : src_w;
    int out_h = (g_cfg.out_h > 0) ? g_cfg.out_h : src_h;
    g_dec.post_w = out_w;
    g_dec.post_h = out_h;

    rc = screen_create_context(&g_dec.scr_ctx, SCREEN_APPLICATION_CONTEXT);
    if (rc) {
        log_msg("screen_create_context failed rc=%d errno=%d\n", rc, errno);
        return -1;
    }

    if (g_cfg.blit == BLIT_DIRECT) {
        /* Direct zero-copy YV12 post_win: decoder writes directly into post_win siblings */
        rc = screen_create_window_type(&g_dec.post_win, g_dec.scr_ctx, SCREEN_APPLICATION_WINDOW);
        if (rc) {
            log_msg("create direct post_win failed rc=%d errno=%d\n", rc, errno);
            return -1;
        }
        int bh_yv12 = ((src_h * 3 / 2) + 63) & ~63;
        int vis_size[2] = { src_w, src_h };
        int buf_size[2] = { src_w, bh_yv12 };
        int fmt = SCREEN_FORMAT_YV12;
        int usage = SCREEN_USAGE_VIDEO | SCREEN_USAGE_OVERLAY; /* 0x480 */
        int sens = SCREEN_SENSITIVITY_NEVER;
        int vis = 1;

        screen_set_window_property_iv(g_dec.post_win, SCREEN_PROPERTY_SIZE, vis_size);
        screen_set_window_property_iv(g_dec.post_win, SCREEN_PROPERTY_BUFFER_SIZE, buf_size);
        screen_set_window_property_iv(g_dec.post_win, SCREEN_PROPERTY_FORMAT, &fmt);
        screen_set_window_property_iv(g_dec.post_win, SCREEN_PROPERTY_USAGE, &usage);
        screen_set_window_property_iv(g_dec.post_win, SCREEN_PROPERTY_SENSITIVITY, &sens);
        int id_rc = screen_set_window_property_cv(g_dec.post_win, SCREEN_PROPERTY_ID_STRING,
                                                  (int)strlen(g_cfg.win_id), g_cfg.win_id);
        int vis_rc = screen_set_window_property_iv(g_dec.post_win, SCREEN_PROPERTY_VISIBLE, &vis);
        screen_flush_context(g_dec.scr_ctx, 0);

        rc = create_window_buffers_retry(g_dec.post_win, MAX_SURFACES);
        if (rc) {
            log_msg("direct post_win buffers failed rc=%d errno=%d\n", rc, errno);
            return -1;
        }
        screen_get_window_property_pv(g_dec.post_win, SCREEN_PROPERTY_RENDER_BUFFERS,
                                      (void **)g_dec.post_bufs);
        for (int i = 0; i < MAX_SURFACES; i++) {
            int sr = g_nv.SiblingCreate(g_dec.device, g_dec.post_bufs[i], &g_dec.decode_siblings[i]);
            if (sr != 0) {
                log_msg("direct sibling[%d] failed rc=%d\n", i, sr);
                return -1;
            }
            g_dec.decode_bufs[i] = g_dec.post_bufs[i];
        }
        g_dec.post_w = src_w;
        g_dec.post_h = src_h;
        log_msg("direct YV12 post_win ready: %dx%d (bh=%d) id=\"%s\" id_rc=%d vis_rc=%d\n",
                src_w, src_h, bh_yv12, g_cfg.win_id, id_rc, vis_rc);
        g_dec.scr_ready = 1;
        return 0;
    }

    /* Two-window path: YV12 decode_win (hidden) + RGBX8888 post_win (id_string="62") */
    rc = screen_create_window_type(&g_dec.decode_win, g_dec.scr_ctx, SCREEN_APPLICATION_WINDOW);
    if (rc) {
        log_msg("create decode_win failed rc=%d errno=%d\n", rc, errno);
        return -1;
    }
    int bh_yv12 = ((src_h * 3 / 2) + 63) & ~63;
    int dec_vis_size[2] = { src_w, src_h };
    int dec_buf_size[2] = { src_w, bh_yv12 };
    int dec_fmt = SCREEN_FORMAT_YV12;
    int dec_usage = SCREEN_USAGE_VIDEO | SCREEN_USAGE_OVERLAY; /* 0x480 */

    screen_set_window_property_iv(g_dec.decode_win, SCREEN_PROPERTY_SIZE, dec_vis_size);
    screen_set_window_property_iv(g_dec.decode_win, SCREEN_PROPERTY_BUFFER_SIZE, dec_buf_size);
    screen_set_window_property_iv(g_dec.decode_win, SCREEN_PROPERTY_FORMAT, &dec_fmt);
    screen_set_window_property_iv(g_dec.decode_win, SCREEN_PROPERTY_USAGE, &dec_usage);

    rc = create_window_buffers_retry(g_dec.decode_win, MAX_SURFACES);
    if (rc) {
        log_msg("create decode_win buffers failed rc=%d errno=%d\n", rc, errno);
        return -1;
    }
    screen_get_window_property_pv(g_dec.decode_win, SCREEN_PROPERTY_RENDER_BUFFERS,
                                  (void **)g_dec.decode_bufs);
    for (int i = 0; i < MAX_SURFACES; i++) {
        int sr = g_nv.SiblingCreate(g_dec.device, g_dec.decode_bufs[i], &g_dec.decode_siblings[i]);
        if (sr != 0) {
            log_msg("decode_sibling[%d] failed rc=%d\n", i, sr);
            g_dec.decode_siblings[i] = NULL;
            return -1;
        }
    }
    log_msg("decode_win ready: YV12 %dx%d (bh=%d) sibling[0]=%p\n",
            src_w, src_h, bh_yv12, g_dec.decode_siblings[0]);

    /* post_win: RGBX8888 displayable window bound to ID_STRING="62" */
    rc = screen_create_window_type(&g_dec.post_win, g_dec.scr_ctx, SCREEN_APPLICATION_WINDOW);
    if (rc) {
        log_msg("create post_win failed rc=%d errno=%d\n", rc, errno);
        return -1;
    }
    int post_size[2] = { out_w, out_h };
    int pfmt = SCREEN_FORMAT_RGBX8888;
    int pusage = SCREEN_USAGE_NATIVE | SCREEN_USAGE_WRITE | SCREEN_USAGE_OPENGL_ES2;
    int sens = SCREEN_SENSITIVITY_NEVER;
    int transp = SCREEN_TRANSPARENCY_SOURCE_OVER;
    int vis = 1;

    screen_set_window_property_iv(g_dec.post_win, SCREEN_PROPERTY_SIZE, post_size);
    screen_set_window_property_iv(g_dec.post_win, SCREEN_PROPERTY_BUFFER_SIZE, post_size);
    screen_set_window_property_iv(g_dec.post_win, SCREEN_PROPERTY_FORMAT, &pfmt);
    screen_set_window_property_iv(g_dec.post_win, SCREEN_PROPERTY_USAGE, &pusage);
    screen_set_window_property_iv(g_dec.post_win, SCREEN_PROPERTY_SENSITIVITY, &sens);
    screen_set_window_property_iv(g_dec.post_win, SCREEN_PROPERTY_TRANSPARENCY, &transp);
    int id_rc = screen_set_window_property_cv(g_dec.post_win, SCREEN_PROPERTY_ID_STRING,
                                              (int)strlen(g_cfg.win_id), g_cfg.win_id);
    int vis_rc = screen_set_window_property_iv(g_dec.post_win, SCREEN_PROPERTY_VISIBLE, &vis);
    screen_flush_context(g_dec.scr_ctx, 0);

    rc = create_window_buffers_retry(g_dec.post_win, MAX_SURFACES);
    if (rc) {
        log_msg("create post_win buffers failed rc=%d errno=%d\n", rc, errno);
        return -1;
    }
    screen_get_window_property_pv(g_dec.post_win, SCREEN_PROPERTY_RENDER_BUFFERS,
                                  (void **)g_dec.post_bufs);

    /* Also create NvMedia siblings for post_bufs so mixer/2d fallback is ready */
    int post_sib_ok = 0;
    for (int i = 0; i < MAX_SURFACES; i++) {
        int sr = g_nv.SiblingCreate(g_dec.device, g_dec.post_bufs[i], &g_dec.post_siblings[i]);
        if (sr == 0) post_sib_ok++;
        else g_dec.post_siblings[i] = NULL;
    }

    char got_id[32] = {0};
    int got_vis = -1;
    screen_get_window_property_cv(g_dec.post_win, SCREEN_PROPERTY_ID_STRING,
                                  (int)sizeof(got_id) - 1, got_id);
    screen_get_window_property_iv(g_dec.post_win, SCREEN_PROPERTY_VISIBLE, &got_vis);
    log_msg("post_win ready: RGBX8888 %dx%d id_rc=%d vis_rc=%d got_id=\"%s\" "
            "got_vis=%d post_siblings=%d/%d\n",
            out_w, out_h, id_rc, vis_rc, got_id, got_vis, post_sib_ok, MAX_SURFACES);

    g_dec.scr_ready = 1;
    return 0;
}

/* -------------------------------------------------------------------------- */
/*  NvParser -> NvMedia H.264 picture-descriptor translation                  */
/* -------------------------------------------------------------------------- */
static void translate_h264_pd(const void *parser_pd, void *nv_pic_info_out)
{
    const uint8_t *pd = (const uint8_t *)parser_pd;
    uint8_t *pi = (uint8_t *)nv_pic_info_out;

    memset(pi, 0, 0x2e0);

    *(uint32_t *)(pi + 0x00) = *(const uint32_t *)(pd + 0xc8);
    *(uint32_t *)(pi + 0x04) = *(const uint32_t *)(pd + 0xcc);
    *(uint32_t *)(pi + 0x08) = *(const uint32_t *)(pd + 0x24);

    *(uint16_t *)(pi + 0x0c) = *(const uint16_t *)(pd + 0x2c);
    *(uint16_t *)(pi + 0x0e) = *(const uint16_t *)(pd + 0xc4);

    pi[0x10] = pd[0x0c];
    pi[0x11] = pd[0x10];
    pi[0x12] = pd[0x90];
    pi[0x13] = pd[0xbe];
    pi[0x14] = pd[0xbf];
    pi[0x15] = pd[0xac];
    pi[0x16] = pd[0xb0];
    pi[0x17] = pd[0x88];
    pi[0x18] = pd[0xbd];
    pi[0x19] = pd[0xc2];
    pi[0x1a] = pd[0xc3];
    pi[0x1b] = pd[0xb4];
    pi[0x1c] = pd[0xa4];
    pi[0x1d] = pd[0xa8];
    pi[0x1e] = pd[0x78];
    pi[0x1f] = pd[0x7c];
    pi[0x20] = pd[0x80];
    pi[0x21] = pd[0x84];
    pi[0x22] = pd[0x8c];
    pi[0x23] = pd[0xc0];
    pi[0x24] = pd[0xc1];
    pi[0x25] = pd[0xbc];
    pi[0x26] = pd[0xb8];
    pi[0x27] = pd[0xd2];
    pi[0x28] = pd[0xd3];

    *(uint32_t *)(pi + 0x2c) = *(const uint32_t *)(pd + 0xd8);
    *(uint32_t *)(pi + 0x30) = *(const uint32_t *)(pd + 0xdc);

    pi[0x34] = pd[0xd0];
    pi[0x35] = pd[0xd1];

    memcpy(pi + 0x36, pd + 0x6a8, 0x60);
    memcpy(pi + 0x96, pd + 0x708, 0x80);

    *(uint32_t *)(pi + 0x2d8) = *(const uint32_t *)(pd + 0x44);
    *(uint32_t *)(pi + 0x2dc) = *(const uint32_t *)(pd + 0x48);

    uint8_t *rpi = pi;
    const uint8_t *rpd = pd;
    for (int i = 0; i < 16; i++) {
        int32_t  ref_obj = *(const int32_t *)(rpd + 0xe8);
        uint32_t flags   = *(const uint32_t *)(rpd + 0xfc);

        *(uint16_t *)(rpi + 0x4c * 4) = (uint16_t)*(const uint32_t *)(rpd + 0xec);
        *(uint32_t *)(rpi + 0x47 * 4) = *(const uint32_t *)(rpd + 0xf0);
        *(uint32_t *)(rpi + 0x4a * 4) = *(const uint32_t *)(rpd + 0x100);
        *(uint32_t *)(rpi + 0x48 * 4) = flags & 1u;
        *(uint32_t *)(rpi + 0x49 * 4) = (flags << 30) >> 31;
        *(uint32_t *)(rpi + 0x4b * 4) = *(const uint32_t *)(rpd + 0x104);

        uint32_t ref_handle = 0;
        if (ref_obj != 0) {
            ref_handle = *(const uint32_t *)((uintptr_t)ref_obj + 8);
        }
        *(uint32_t *)(rpi + 0x46 * 4) = ref_handle;

        rpi += 7 * 4;
        rpd += 0x20;
    }
}

/* -------------------------------------------------------------------------- */
/*  NvParser callbacks                                                        */
/* -------------------------------------------------------------------------- */
static int cb_begin_sequence(void *user, int *si)
{
    (void)user;
    if (!si) return 0;

    int w = si[10];
    int h = si[11];
    int dpb = si[5];
    int bs_size = si[22];
    if (bs_size < 0x80000) bs_size = 0x100000;
    int nbuf = dpb + 4;
    if (nbuf < 4) nbuf = 4;
    if (nbuf > MAX_SURFACES) nbuf = MAX_SURFACES;

    log_msg("BeginSequence: %dx%d dpb=%d bs_size=0x%x nbuf=%d\n", w, h, dpb, bs_size, nbuf);
    g_dec.src_w = w;
    g_dec.src_h = h;

    if (!g_dec.scr_ready) {
        if (setup_screen(w, h) != 0) {
            log_msg("setup_screen failed!\n");
            return 0;
        }
    }

    if (!g_dec.decoder) {
        g_dec.decoder = g_nv.DecoderCreateEx(0 /* H264 */, (uint32_t)w, (uint32_t)h,
                                             (uint32_t)dpb, (uint32_t)bs_size,
                                             (uint32_t)nbuf, 0);
        log_msg("NvMediaVideoDecoderCreateEx -> %p\n", g_dec.decoder);
        if (g_dec.decoder && g_nv.DecoderSetAttr) {
            int dpb_val = dpb;
            g_nv.DecoderSetAttr(g_dec.decoder, 1, &dpb_val);
        }
    }

    if (!g_dec.mixer && g_nv.MixerCreate && g_cfg.blit != BLIT_DIRECT) {
        float aspect = (float)w / (float)h;
        g_dec.mixer = g_nv.MixerCreate(g_dec.device, (uint32_t)w, (uint32_t)h, aspect,
                                       0, 0, 0, 0, 0, 0, 0, 0, 0x20000, 0);
        log_msg("NvMediaVideoMixerCreate -> %p\n", g_dec.mixer);
    }

    g_dec.num_surfaces = MAX_SURFACES;
    for (int i = 0; i < MAX_SURFACES; i++) {
        g_dec.surfaces[i] = g_dec.decode_siblings[i];
        g_dec.surf_refcount[i] = 0;
    }

    return nbuf;
}

static int cb_decode_picture(void *user, void *pic_info)
{
    (void)user;
    if (!pic_info || !g_dec.decoder) return 1;

    int *pi = (int *)pic_info;
    int *curr_pic = (int *)(uintptr_t)pi[2];
    if (!curr_pic) return 1;
    void *target_surface = (void *)(uintptr_t)curr_pic[2];
    if (!target_surface) return 1;

    g_dec.frame_counter++;
    curr_pic[5] = g_dec.frame_counter;

    static struct {
        void    *pBitstreamData;
        uint32_t nBitstreamDataLen;
        uint32_t pad[6];
    } bs_desc __attribute__((aligned(8)));

    bs_desc.pBitstreamData    = (void *)(uintptr_t)pi[14];
    bs_desc.nBitstreamDataLen = (uint32_t)pi[13];

    static uint8_t nv_pi[1024] __attribute__((aligned(8)));
    translate_h264_pd(pic_info, nv_pi);

    int rc = g_nv.DecoderRender(g_dec.decoder, target_surface, nv_pi, 1, &bs_desc);
    g_dec.frames_decoded++;
    if (g_dec.frames_decoded <= 5 || (g_dec.frames_decoded % 100) == 0 || rc != 0) {
        log_msg("DecodePicture: frame=%d rc=%d surf=%p bs_len=%u\n",
                g_dec.frames_decoded, rc, target_surface, bs_desc.nBitstreamDataLen);
    }
    return 1;
}

static void compute_blit_rects(int src_w, int src_h, int dst_w, int dst_h,
                               int *sx, int *sy, int *sw, int *sh,
                               int *dx, int *dy, int *dw, int *dh)
{
    *sx = 0; *sy = 0; *sw = src_w; *sh = src_h;
    *dx = 0; *dy = 0; *dw = dst_w; *dh = dst_h;

    if (g_cfg.scale == SCALE_STRETCH) {
        return;
    }
    if (g_cfg.scale == SCALE_NATIVE) {
        int nw = src_w < dst_w ? src_w : dst_w;
        int nh = src_h < dst_h ? src_h : dst_h;
        *dx = (dst_w - nw) / 2;
        *dy = (dst_h - nh) / 2;
        *dw = nw;
        *dh = nh;
        *sx = (src_w - nw) / 2;
        *sy = (src_h - nh) / 2;
        *sw = nw;
        *sh = nh;
        return;
    }
    /* Dimensions are <= 4096, so w*h <= 16M fits in 32-bit signed int without 64-bit div */
    int32_t lhs = (int32_t)src_w * (int32_t)dst_h;
    int32_t rhs = (int32_t)dst_w * (int32_t)src_h;
    if (g_cfg.scale == SCALE_FILL) {
        if (lhs > rhs) {
            /* Source wider than dest -> crop left/right */
            int new_sw = ((int32_t)src_h * (int32_t)dst_w) / (int32_t)dst_h;
            *sx = (src_w - new_sw) / 2;
            *sw = new_sw;
        } else if (lhs < rhs) {
            /* Source taller than dest -> crop top/bottom */
            int new_sh = ((int32_t)src_w * (int32_t)dst_h) / (int32_t)dst_w;
            *sy = (src_h - new_sh) / 2;
            *sh = new_sh;
        }
    } else {
        /* SCALE_LETTER */
        if (lhs > rhs) {
            int new_dh = ((int32_t)dst_w * (int32_t)src_h) / (int32_t)src_w;
            *dy = (dst_h - new_dh) / 2;
            *dh = new_dh;
        } else if (lhs < rhs) {
            int new_dw = ((int32_t)dst_h * (int32_t)src_w) / (int32_t)src_h;
            *dx = (dst_w - new_dw) / 2;
            *dw = new_dw;
        }
    }
}

static int cb_display_picture(void *user, void *disp_info)
{
    (void)user;
    g_dec.frames_displayed++;
    if (!disp_info || !g_dec.scr_ready) return 1;

    int *di = (int *)disp_info;
    void *yuv_surface = (void *)(uintptr_t)di[2];
    if (!yuv_surface) return 1;

    uint64_t t0 = now_us();
    if (g_nv.SurfaceWait) {
        g_nv.SurfaceWait(yuv_surface, 0);
    }
    uint64_t t1 = now_us();

    int didx = -1;
    for (int i = 0; i < MAX_SURFACES; i++) {
        if (g_dec.decode_siblings[i] == yuv_surface) {
            didx = i;
            break;
        }
    }
    if (didx < 0) didx = 0;

    int dirty[4] = { 0, 0, g_dec.post_w, g_dec.post_h };
    int br = 0;
    int post_rc = 0;
    int posted_idx = didx;

    if (g_cfg.blit == BLIT_DIRECT) {
        post_rc = screen_post_window(g_dec.post_win, g_dec.post_bufs[didx], 1, dirty, 0);
        screen_flush_context(g_dec.scr_ctx, 0);
        posted_idx = didx;
    } else {
        int pidx = g_dec.post_buf_idx;
        g_dec.post_buf_idx = (pidx + 1) % MAX_SURFACES;
        posted_idx = pidx;

        if (g_cfg.blit == BLIT_SCREEN) {
            int sx, sy, sw, sh, dx, dy, dw, dh;
            compute_blit_rects(g_dec.src_w, g_dec.src_h, g_dec.post_w, g_dec.post_h,
                               &sx, &sy, &sw, &sh, &dx, &dy, &dw, &dh);
            int blit_attribs[] = {
                SCREEN_BLIT_SOURCE_X,           sx,
                SCREEN_BLIT_SOURCE_Y,           sy,
                SCREEN_BLIT_SOURCE_WIDTH,       sw,
                SCREEN_BLIT_SOURCE_HEIGHT,      sh,
                SCREEN_BLIT_DESTINATION_X,      dx,
                SCREEN_BLIT_DESTINATION_Y,      dy,
                SCREEN_BLIT_DESTINATION_WIDTH,  dw,
                SCREEN_BLIT_DESTINATION_HEIGHT, dh,
                SCREEN_BLIT_END
            };
            br = screen_blit(g_dec.scr_ctx, g_dec.post_bufs[pidx],
                             g_dec.decode_bufs[didx], blit_attribs);
            if (br != 0) {
                g_dec.blit_errors++;
                if (g_dec.blit_errors <= 3) {
                    log_msg("screen_blit failed rc=%d errno=%d; trying fallback\n", br, errno);
                }
                if (g_dec.mixer && g_nv.MixerRender && g_dec.post_siblings[pidx]) {
                    g_cfg.blit = BLIT_MIXER;
                    log_msg("switching blit path to NvMediaVideoMixerRender\n");
                } else if (g_dec.nvm2d && g_nv.TwoDBlit && g_dec.post_siblings[pidx]) {
                    g_cfg.blit = BLIT_2D;
                    log_msg("switching blit path to NvMedia2DBlit\n");
                }
            }
        }
        if (g_cfg.blit == BLIT_MIXER) {
            void *dst_sib = g_dec.post_siblings[pidx];
            if (dst_sib && g_dec.mixer && g_nv.MixerRender) {
                uint32_t video_desc[7] = {0};
                video_desc[0] = 0x20000;
                video_desc[2] = (uint32_t)(uintptr_t)yuv_surface;
                br = g_nv.MixerRender(g_dec.mixer, dst_sib, NULL, video_desc, NULL, NULL, NULL);
                if (g_nv.SurfaceWait) g_nv.SurfaceWait(dst_sib, 0);
            } else {
                br = -1;
            }
        } else if (g_cfg.blit == BLIT_2D) {
            void *dst_sib = g_dec.post_siblings[pidx];
            if (dst_sib && g_dec.nvm2d && (g_nv.TwoDBlit || g_nv.TwoDBlitExt)) {
                fn_NvMedia2DBlit fn = g_nv.TwoDBlit ? g_nv.TwoDBlit : g_nv.TwoDBlitExt;
                br = fn(g_dec.nvm2d, dst_sib, NULL, yuv_surface, NULL, NULL);
                if (g_nv.SurfaceWait) g_nv.SurfaceWait(dst_sib, 0);
            } else {
                br = -1;
            }
        }

        post_rc = screen_post_window(g_dec.post_win, g_dec.post_bufs[pidx], 1, dirty, 0);
        screen_flush_context(g_dec.scr_ctx, 0);
    }

    uint64_t t2 = now_us();
    g_dec.last_posted_idx = posted_idx;
    g_dec.last_post_us = t2;
    if (post_rc == 0 && !g_dec.shutting_down) {
        touch_active_flag(g_dec.frames_displayed == 1);
    }

    if (g_dec.frames_displayed <= 5 || (g_dec.frames_displayed % 100) == 0 || br != 0 || post_rc != 0) {
        log_msg("DisplayPicture: frame=%d didx=%d pidx=%d blit_rc=%d post_rc=%d "
                "wait=%lluus blit+post=%lluus\n",
                g_dec.frames_displayed, didx, posted_idx, br, post_rc,
                (unsigned long long)(t1 - t0), (unsigned long long)(t2 - t1));
    }
    return 1;
}

static int cb_alloc_picture(void *user, void **pic_buf)
{
    (void)user;
    if (!pic_buf) return 0;
    for (int i = 0; i < g_dec.num_surfaces; i++) {
        if (g_dec.surf_refcount[i] == 0 && g_dec.surfaces[i]) {
            g_dec.pic_bufs[i][0] = i;
            g_dec.pic_bufs[i][1] = 0;
            g_dec.pic_bufs[i][2] = (int)(uintptr_t)g_dec.surfaces[i];
            g_dec.pic_bufs[i][3] = 0;
            g_dec.pic_bufs[i][4] = 1;
            g_dec.pic_bufs[i][5] = g_dec.frames_decoded;
            g_dec.surf_refcount[i] = 1;
            *pic_buf = &g_dec.pic_bufs[i][0];
            return 1;
        }
    }
    log_msg("AllocPictureBuffer: no free surfaces! (decoded=%d displayed=%d)\n",
            g_dec.frames_decoded, g_dec.frames_displayed);
    return 0;
}

static int cb_release(void *user, void *pic)
{
    (void)user;
    if (!pic) return 1;
    int *p = (int *)pic;
    int idx = p[0];
    if (idx >= 0 && idx < MAX_SURFACES) {
        if (g_dec.surf_refcount[idx] > 0) g_dec.surf_refcount[idx]--;
        if (p[4] > 0) p[4]--;
    }
    return 1;
}

static int cb_addref(void *user, void *pic)
{
    (void)user;
    if (!pic) return 1;
    int *p = (int *)pic;
    int idx = p[0];
    p[4]++;
    if (idx >= 0 && idx < MAX_SURFACES) {
        g_dec.surf_refcount[idx]++;
    }
    return 1;
}

static int cb_stub(void *user, void *p)
{
    (void)user;
    (void)p;
    return 0;
}

/* -------------------------------------------------------------------------- */
/*  Parser & decoder initialization / teardown                                */
/* -------------------------------------------------------------------------- */
static int init_nvmedia_pipeline(void)
{
    g_dec.last_posted_idx = -1;

    g_dec.device = g_nv.DeviceCreate();
    if (!g_dec.device) {
        log_msg("NvMediaDeviceCreate failed\n");
        return -1;
    }
    log_msg("NvMediaDeviceCreate -> %p\n", g_dec.device);

    if (g_nv.TwoDCreate) {
        g_dec.nvm2d = g_nv.TwoDCreate(g_dec.device);
        if (g_cfg.verbose) {
            log_msg("NvMedia2DCreate -> %p\n", g_dec.nvm2d);
        }
    }

    static uint8_t fake_renderer[512];
    memset(fake_renderer, 0, sizeof(fake_renderer));
    void **cbs = (void **)(fake_renderer + 0x28);
    cbs[0] = (void *)cb_begin_sequence;
    cbs[1] = (void *)cb_decode_picture;
    cbs[2] = (void *)cb_display_picture;
    cbs[3] = (void *)cb_stub;
    cbs[4] = (void *)cb_alloc_picture;
    cbs[5] = (void *)cb_release;
    cbs[6] = (void *)cb_addref;
    for (int i = 7; i < 15; i++) {
        cbs[i] = (void *)cb_stub;
    }
    *(void **)(fake_renderer + 0xd0) = g_dec.device;

    uint32_t params[6] = {0};
    params[0] = (uint32_t)(uintptr_t)(fake_renderer + 0x28);
    params[1] = (uint32_t)(uintptr_t)fake_renderer;
    params[4] = 4; /* H.264 */

    g_dec.parser = g_nv.ParserCreate(params);
    if (!g_dec.parser) {
        log_msg("video_parser_create failed\n");
        return -1;
    }
    log_msg("video_parser_create -> %p\n", g_dec.parser);

    if (g_nv.ParserSetAttr) {
        float fps = (g_cfg.fps > 0) ? (float)g_cfg.fps : 30.0f;
        g_nv.ParserSetAttr(g_dec.parser, 9, 4, &fps);
    }
    return 0;
}

static void cleanup_session(void)
{
    g_dec.shutting_down = 1;
    clear_active_flag();
    if (g_dec.parser && g_nv.ParserFlush) {
        g_nv.ParserFlush(g_dec.parser);
    }
    if (g_dec.parser && g_nv.ParserDestroy) {
        g_nv.ParserDestroy(g_dec.parser);
        g_dec.parser = NULL;
    }
    if (g_dec.decoder && g_nv.DecoderDestroy) {
        g_nv.DecoderDestroy(g_dec.decoder);
        g_dec.decoder = NULL;
    }
    if (g_dec.mixer && g_nv.MixerDestroy) {
        g_nv.MixerDestroy(g_dec.mixer);
        g_dec.mixer = NULL;
    }
    if (g_nv.SiblingDestroy) {
        for (int i = 0; i < MAX_SURFACES; i++) {
            if (g_dec.decode_siblings[i]) {
                g_nv.SiblingDestroy(g_dec.decode_siblings[i]);
                g_dec.decode_siblings[i] = NULL;
            }
            if (g_dec.post_siblings[i]) {
                g_nv.SiblingDestroy(g_dec.post_siblings[i]);
                g_dec.post_siblings[i] = NULL;
            }
            g_dec.surfaces[i] = NULL;
            g_dec.surf_refcount[i] = 0;
        }
    }
    if (g_dec.post_win) {
        screen_destroy_window(g_dec.post_win);
        g_dec.post_win = NULL;
    }
    if (g_dec.decode_win) {
        screen_destroy_window(g_dec.decode_win);
        g_dec.decode_win = NULL;
    }
    if (g_dec.scr_ctx) {
        screen_destroy_context(g_dec.scr_ctx);
        g_dec.scr_ctx = NULL;
    }
    g_dec.scr_ready = 0;
    g_dec.num_surfaces = 0;
    g_dec.post_buf_idx = 0;
    g_dec.last_posted_idx = -1;
    g_dec.frame_counter = 0;
    g_dec.frames_decoded = 0;
    g_dec.frames_displayed = 0;
    g_dec.blit_errors = 0;
    g_dec.shutting_down = 0;
}

static void cleanup_all(void)
{
    cleanup_session();
    if (g_dec.nvm2d && g_nv.TwoDDestroy) {
        g_nv.TwoDDestroy(g_dec.nvm2d);
        g_dec.nvm2d = NULL;
    }
    if (g_dec.device && g_nv.DeviceDestroy) {
        g_nv.DeviceDestroy(g_dec.device);
        g_dec.device = NULL;
    }
}

static int init_parser_only(void)
{
    static uint8_t fake_renderer[512];
    memset(fake_renderer, 0, sizeof(fake_renderer));
    void **cbs = (void **)(fake_renderer + 0x28);
    cbs[0] = (void *)cb_begin_sequence;
    cbs[1] = (void *)cb_decode_picture;
    cbs[2] = (void *)cb_display_picture;
    cbs[3] = (void *)cb_stub;
    cbs[4] = (void *)cb_alloc_picture;
    cbs[5] = (void *)cb_release;
    cbs[6] = (void *)cb_addref;
    for (int i = 7; i < 15; i++) {
        cbs[i] = (void *)cb_stub;
    }
    *(void **)(fake_renderer + 0xd0) = g_dec.device;

    uint32_t params[6] = {0};
    params[0] = (uint32_t)(uintptr_t)(fake_renderer + 0x28);
    params[1] = (uint32_t)(uintptr_t)fake_renderer;
    params[4] = 4; /* H.264 */

    g_dec.parser = g_nv.ParserCreate(params);
    if (!g_dec.parser) {
        log_msg("video_parser_create failed\n");
        return -1;
    }
    if (g_nv.ParserSetAttr) {
        float fps = (g_cfg.fps > 0) ? (float)g_cfg.fps : 30.0f;
        g_nv.ParserSetAttr(g_dec.parser, 9, 4, &fps);
    }
    return 0;
}

static void maybe_heartbeat_post(void)
{
    if (!g_dec.scr_ready || g_dec.last_posted_idx < 0) return;
    uint64_t now = now_us();
    if (now - g_dec.last_post_us >= 100000ULL) {
        int dirty[4] = { 0, 0, g_dec.post_w, g_dec.post_h };
        screen_post_window(g_dec.post_win, g_dec.post_bufs[g_dec.last_posted_idx],
                           1, dirty, 0);
        screen_flush_context(g_dec.scr_ctx, 0);
        g_dec.last_post_us = now;
    }
}

static int feed_parser(const uint8_t *buf, uint32_t len)
{
    uint32_t pkt[9] = {0};
    pkt[0] = (uint32_t)(uintptr_t)buf;
    pkt[1] = len;
    return g_nv.ParserParse(g_dec.parser, pkt);
}

/* -------------------------------------------------------------------------- */
/*  Mode A: Offline Annex-B file playback                                     */
/* -------------------------------------------------------------------------- */
static size_t find_next_start_code(const uint8_t *data, size_t len, size_t from)
{
    for (size_t i = from; i + 4 <= len; i++) {
        if (data[i] == 0 && data[i + 1] == 0 && data[i + 2] == 0 && data[i + 3] == 1) {
            return i;
        }
    }
    return len;
}

static int run_file_mode(uint64_t deadline_us)
{
    FILE *fp = fopen(g_cfg.file_path, "rb");
    if (!fp) {
        log_msg("fopen(%s) failed: %s\n", g_cfg.file_path, strerror(errno));
        return 1;
    }
    if (fseek(fp, 0, SEEK_END) != 0) {
        fclose(fp);
        return 1;
    }
    long fsz = ftell(fp);
    if (fsz <= 0 || fsz > 64L * 1024L * 1024L) {
        log_msg("invalid file size %ld\n", fsz);
        fclose(fp);
        return 1;
    }
    rewind(fp);
    uint8_t *data = (uint8_t *)malloc((size_t)fsz);
    if (!data) {
        fclose(fp);
        return 1;
    }
    size_t nread = fread(data, 1, (size_t)fsz, fp);
    fclose(fp);
    if (nread != (size_t)fsz) {
        free(data);
        return 1;
    }

    log_msg("file mode: loaded %zu bytes from %s (fps=%d loop=%d)\n",
            nread, g_cfg.file_path, g_cfg.fps, g_cfg.loop);

    uint64_t frame_period_us = (g_cfg.fps > 0) ? (uint64_t)(1000000u / (uint32_t)g_cfg.fps) : 33333ULL;
    int pass = 0;

    while (!g_stop) {
        pass++;
        size_t pos = find_next_start_code(data, nread, 0);
        uint64_t next_tick = now_us();

        while (pos < nread && !g_stop) {
            if (deadline_us && now_us() >= deadline_us) {
                log_msg("timeout reached (%ds)\n", g_cfg.timeout_sec);
                g_stop = SIGTERM;
                break;
            }
            /* Group non-VCL NALs (SPS/PPS/SEI/AUD) with the following VCL NAL (1 or 5) */
            size_t au_start = pos;
            size_t cur = pos;
            int has_vcl = 0;
            while (cur < nread) {
                size_t nxt = find_next_start_code(data, nread, cur + 4);
                uint8_t nal_type = (cur + 4 < nread) ? (data[cur + 4] & 0x1fu) : 0;
                if (nal_type == 1 || nal_type == 5) {
                    if (has_vcl) {
                        /* Next frame starts here */
                        break;
                    }
                    has_vcl = 1;
                }
                cur = nxt;
                if (has_vcl) break;
            }

            size_t au_len = cur - au_start;
            if (au_len > 0) {
                int pr = feed_parser(data + au_start, (uint32_t)au_len);
                if (g_cfg.verbose && (g_dec.frames_decoded <= 10 || pr < 0)) {
                    log_msg("pass=%d feed au_len=%zu pr=%d dec=%d disp=%d\n",
                            pass, au_len, pr, g_dec.frames_decoded, g_dec.frames_displayed);
                }
            }
            pos = cur;

            next_tick += frame_period_us;
            uint64_t cur_us = now_us();
            if (next_tick > cur_us) {
                uint64_t wait_us = next_tick - cur_us;
                if (wait_us > 200000ULL) wait_us = 200000ULL;
                usleep((useconds_t)wait_us);
            } else if (cur_us - next_tick > 200000ULL) {
                next_tick = cur_us;
            }
        }

        log_msg("pass %d finished: decoded=%d displayed=%d\n",
                pass, g_dec.frames_decoded, g_dec.frames_displayed);

        if (!g_cfg.loop) break;
        if (g_nv.ParserFlush) {
            g_nv.ParserFlush(g_dec.parser);
        }
    }

    free(data);
    return 0;
}

/* -------------------------------------------------------------------------- */
/*  Mode B: Live shared memory ring buffer (/cluster_h264_shm)                */
/* -------------------------------------------------------------------------- */
static int run_shm_mode(uint64_t deadline_us)
{
    const char *name = g_cfg.shm_name ? g_cfg.shm_name : CLUSTER_SHM_DEFAULT_NAME;
    log_msg("shm mode: waiting for %s ...\n", name);

    int sfd = -1;
    while (!g_stop) {
        if (deadline_us && now_us() >= deadline_us) {
            log_msg("timeout waiting for shm %s\n", name);
            return 0;
        }
        sfd = shm_open(name, O_RDONLY, 0);
        if (sfd >= 0) break;
        usleep(100000);
    }
    if (g_stop || sfd < 0) return 0;

    cluster_h264_shm_t *shm = (cluster_h264_shm_t *)mmap(
        NULL, sizeof(*shm), PROT_READ, MAP_SHARED, sfd, 0);
    close(sfd);
    if (shm == MAP_FAILED) {
        log_msg("mmap(%s) failed: %s\n", name, strerror(errno));
        return 1;
    }

    while (!g_stop && shm->magic != CLUSTER_SHM_MAGIC) {
        if (deadline_us && now_us() >= deadline_us) {
            munmap(shm, sizeof(*shm));
            return 0;
        }
        usleep(50000);
    }
    if (g_stop) {
        munmap(shm, sizeof(*shm));
        return 0;
    }

    /*
     * If producer has written less than one full ring so far, start from offset 0
     * so we don't miss the initial SPS/PPS/IDR written right before we attached.
     * Otherwise start from the current write_pos.
     */
    uint32_t last_total = shm->total_bytes;
    uint32_t read_pos = (last_total > 0 && last_total < CLUSTER_RING_SIZE) ? 0u : shm->write_pos;
    if (read_pos == 0 && last_total > 0) {
        last_total = 0; /* force immediate catch-up read of initial frames */
    }
    log_msg("shm active: magic=0x%08x total=%u wp=%u start_rp=%u\n",
            shm->magic, shm->total_bytes, shm->write_pos, read_pos);

    uint8_t *chunk = NULL;
    size_t chunk_cap = 0;

    while (!g_stop) {
        if (deadline_us && now_us() >= deadline_us) {
            log_msg("timeout reached (%ds)\n", g_cfg.timeout_sec);
            break;
        }
        /* Handle stream disconnect (observer sets shm->flags = 0 on ALT111 close) */
        if (shm->flags == 0) {
            if (g_dec.scr_ready || g_dec.active_flag_written || g_dec.frames_decoded > 0) {
                log_msg("shm stream closed (flags=0): decoded=%d displayed=%d — releasing layer 62\n",
                        g_dec.frames_decoded, g_dec.frames_displayed);
                cleanup_session();
                if (!g_cfg.daemon) break;
                if (init_parser_only() != 0) break;
                read_pos = 0;
                last_total = 0;
            }
            usleep(50000);
            continue;
        }

        if (g_dec.frames_displayed > 0) {
            touch_active_flag(0);
        }
        maybe_heartbeat_post();

        uint32_t total = shm->total_bytes;
        if (total == last_total) {
            usleep(2000);
            continue;
        }
        if (total < last_total) {
            log_msg("shm producer reset detected (total %u -> %u)\n", last_total, total);
            read_pos = 0;
            last_total = 0;
        }

        uint32_t wp = shm->write_pos;
        if (wp >= CLUSTER_RING_SIZE) {
            usleep(2000);
            continue;
        }
        if (total - last_total >= CLUSTER_RING_SIZE) {
            log_msg("shm ring overrun (%u bytes), resyncing to wp=%u\n", total - last_total, wp);
            read_pos = wp;
            last_total = total;
            continue;
        }
        uint32_t avail = (wp >= read_pos) ? (wp - read_pos)
                                          : (CLUSTER_RING_SIZE - read_pos + wp);
        if (avail == 0) {
            last_total = total;
            continue;
        }

        if (avail > chunk_cap) {
            uint8_t *nc = (uint8_t *)realloc(chunk, avail);
            if (!nc) {
                log_msg("realloc(%u) failed\n", avail);
                last_total = total;
                read_pos = wp;
                continue;
            }
            chunk = nc;
            chunk_cap = avail;
        }

        if (read_pos + avail <= CLUSTER_RING_SIZE) {
            memcpy(chunk, shm->ring + read_pos, avail);
        } else {
            uint32_t first = CLUSTER_RING_SIZE - read_pos;
            memcpy(chunk, shm->ring + read_pos, first);
            memcpy(chunk + first, shm->ring, avail - first);
        }
        read_pos = (read_pos + avail) % CLUSTER_RING_SIZE;
        last_total = total;

        int pr = feed_parser(chunk, avail);
        if (g_cfg.verbose && (g_dec.frames_decoded <= 10 || pr < 0)) {
            log_msg("shm feed %u bytes -> pr=%d dec=%d disp=%d\n",
                    avail, pr, g_dec.frames_decoded, g_dec.frames_displayed);
        }
    }

    free(chunk);
    munmap(shm, sizeof(*shm));
    return 0;
}

/* -------------------------------------------------------------------------- */
/*  CLI argument parsing                                                      */
/* -------------------------------------------------------------------------- */
static void usage(const char *prog)
{
    fprintf(stderr,
            "Usage: %s (--file <path.h264> | --shm [name]) [options]\n"
            "  --width <px>      output window width  (default 1920)\n"
            "  --height <px>     output window height (default 720)\n"
            "  --mode <m>        fill|stretch|letter|native (default fill)\n"
            "  --blit <b>        screen|mixer|2d|direct (default screen)\n"
            "  --id <str>        SCREEN_PROPERTY_ID_STRING (default 62)\n"
            "  --fps <n>         file playback fps (default 30)\n"
            "  --loop            loop file playback\n"
            "  --daemon          stay running across CarPlay disconnect/reconnect\n"
            "  --active-flag <p> heartbeat flag path (default /tmp/p2873_cluster_active in --shm)\n"
            "  --no-active-flag  disable active flag file\n"
            "  --timeout <sec>   exit after N seconds (default 0 = no limit)\n"
            "  --verbose         extra logs\n",
            prog);
}

int main(int argc, char **argv)
{
    memset(&g_cfg, 0, sizeof(g_cfg));
    g_cfg.win_id = "62";
    g_cfg.out_w  = 1920;
    g_cfg.out_h  = 720;
    g_cfg.fps    = 30;
    g_cfg.blit   = BLIT_SCREEN;
    g_cfg.scale  = SCALE_FILL;

    int use_shm = 0;

    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--file") == 0 && i + 1 < argc) {
            g_cfg.file_path = argv[++i];
        } else if (strcmp(argv[i], "--shm") == 0) {
            use_shm = 1;
            if (i + 1 < argc && argv[i + 1][0] == '/') {
                g_cfg.shm_name = argv[++i];
            }
        } else if (strcmp(argv[i], "--width") == 0 && i + 1 < argc) {
            g_cfg.out_w = atoi(argv[++i]);
        } else if (strcmp(argv[i], "--height") == 0 && i + 1 < argc) {
            g_cfg.out_h = atoi(argv[++i]);
        } else if (strcmp(argv[i], "--fps") == 0 && i + 1 < argc) {
            g_cfg.fps = atoi(argv[++i]);
        } else if (strcmp(argv[i], "--timeout") == 0 && i + 1 < argc) {
            g_cfg.timeout_sec = atoi(argv[++i]);
        } else if (strcmp(argv[i], "--id") == 0 && i + 1 < argc) {
            g_cfg.win_id = argv[++i];
        } else if (strcmp(argv[i], "--loop") == 0) {
            g_cfg.loop = 1;
        } else if (strcmp(argv[i], "--daemon") == 0) {
            g_cfg.daemon = 1;
        } else if (strcmp(argv[i], "--active-flag") == 0 && i + 1 < argc) {
            g_cfg.active_flag = argv[++i];
        } else if (strcmp(argv[i], "--no-active-flag") == 0) {
            g_cfg.active_flag = "";
        } else if (strcmp(argv[i], "--verbose") == 0) {
            g_cfg.verbose = 1;
        } else if (strcmp(argv[i], "--mode") == 0 && i + 1 < argc) {
            const char *m = argv[++i];
            if (strcmp(m, "fill") == 0) g_cfg.scale = SCALE_FILL;
            else if (strcmp(m, "stretch") == 0) g_cfg.scale = SCALE_STRETCH;
            else if (strcmp(m, "letter") == 0) g_cfg.scale = SCALE_LETTER;
            else if (strcmp(m, "native") == 0) g_cfg.scale = SCALE_NATIVE;
            else { usage(argv[0]); return 2; }
        } else if (strcmp(argv[i], "--blit") == 0 && i + 1 < argc) {
            const char *b = argv[++i];
            if (strcmp(b, "screen") == 0) g_cfg.blit = BLIT_SCREEN;
            else if (strcmp(b, "mixer") == 0) g_cfg.blit = BLIT_MIXER;
            else if (strcmp(b, "2d") == 0) g_cfg.blit = BLIT_2D;
            else if (strcmp(b, "direct") == 0) g_cfg.blit = BLIT_DIRECT;
            else { usage(argv[0]); return 2; }
        } else {
            usage(argv[0]);
            return 2;
        }
    }

    if (!g_cfg.file_path && !use_shm) {
        usage(argv[0]);
        return 2;
    }
    if (use_shm && g_cfg.active_flag == NULL) {
        g_cfg.active_flag = "/tmp/p2873_cluster_active";
    }

    struct sigaction sa;
    memset(&sa, 0, sizeof(sa));
    sa.sa_handler = on_signal;
    sigemptyset(&sa.sa_mask);
    sigaction(SIGINT, &sa, NULL);
    sigaction(SIGTERM, &sa, NULL);

    log_msg("p2873_cluster_player starting: out=%dx%d id=\"%s\" blit=%d scale=%d timeout=%ds\n",
            g_cfg.out_w, g_cfg.out_h, g_cfg.win_id, (int)g_cfg.blit, (int)g_cfg.scale,
            g_cfg.timeout_sec);

    if (load_nvmedia() != 0) {
        return 1;
    }
    if (init_nvmedia_pipeline() != 0) {
        cleanup_all();
        return 1;
    }

    uint64_t deadline_us = (g_cfg.timeout_sec > 0)
                               ? (now_us() + (uint64_t)g_cfg.timeout_sec * 1000000ULL)
                               : 0ULL;

    int rc = g_cfg.file_path ? run_file_mode(deadline_us) : run_shm_mode(deadline_us);

    log_msg("shutting down: decoded=%d displayed=%d blit_errors=%d sig=%d\n",
            g_dec.frames_decoded, g_dec.frames_displayed, g_dec.blit_errors, (int)g_stop);
    cleanup_all();
    log_msg("clean exit rc=%d\n", rc);
    return rc;
}
