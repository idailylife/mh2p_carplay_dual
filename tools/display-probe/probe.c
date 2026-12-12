/* Host build writes a PGM sequence. QNX build posts the same pixels to a child window. */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifdef __QNXNTO__
#include <errno.h>
#include <screen/screen.h>
#include <signal.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>
#endif

enum { frames = 100, fps = 10 };
#ifdef __QNXNTO__
enum layer_test { NO_LAYER_TEST, REGISTER_62, PATTERN_62, FILM_62 };
#endif

static int dimension(const char *s)
{
    char *end;
    long n = strtol(s, &end, 10);
    return *s && !*end && n >= 64 && n <= 4096 ? (int)n : 0;
}

static void draw(uint8_t *base, size_t stride, int w, int h, int frame, int channels, int centered)
{
    static const char *digits[] = {
        "111101101101111", "010110010010111", "111001111100111",
        "111001111001111", "101101111001001", "111100111001111",
        "111100111101111", "111001001001001", "111101111101111",
        "111101111001111"
    };
    int scale = h / 16;
    if (scale > w / 12) scale = w / 12;
    int columns = centered ? 11 : 7;
    int left = centered ? (w - columns * scale) / 2 : 4;
    int top = centered ? (h - 5 * scale) / 2 : 4;
    int numbers[] = {frame / 100, frame / 10 % 10, frame % 10};
    int bar = 2 + (frame % frames) * (w - 6) / (frames - 1);
    for (int y = 0; y < h; ++y) {
        uint8_t *p = base + y * stride;
        for (int x = 0; x < w; ++x, p += channels) {
            int value = (!centered && x >= bar && x < bar + 2) ? 128 : 24;
            int dx = (x - left) / scale, dy = (y - top) / scale;
            if (x >= left && y >= top && dx < columns && dx % 4 < 3 && dy < 5) {
                int d = numbers[dx / 4 + !centered];
                if (digits[d][dy * 3 + dx % 4] == '1') value = 255;
            }
            if (x < 2 || y < 2 || x >= w - 2 || y >= h - 2) value = 255;
            memset(p, value, channels);
            if (channels == 4) p[3] = 255;
        }
    }
}

#ifdef __QNXNTO__
static int prepare_window(screen_window_t win, int w, int h, int buffers)
{
    int size[] = {w, h};
    int usage = SCREEN_USAGE_WRITE, format = SCREEN_FORMAT_RGBA8888;
    int visible = 1;
    return screen_set_window_property_iv(win, SCREEN_PROPERTY_USAGE, &usage) ||
           screen_set_window_property_iv(win, SCREEN_PROPERTY_FORMAT, &format) ||
           screen_set_window_property_iv(win, SCREEN_PROPERTY_BUFFER_SIZE, size) ||
           screen_set_window_property_iv(win, SCREEN_PROPERTY_SIZE, size) ||
           screen_set_window_property_iv(win, SCREEN_PROPERTY_VISIBLE, &visible) ||
           screen_create_window_buffers(win, buffers);
}

static int post_parent(screen_window_t parent, int w, int h)
{
    void *buffers[2], *pixels;
    int stride;
    int dirty[] = {0, 0, w, h};
    if (screen_get_window_property_pv(parent, SCREEN_PROPERTY_RENDER_BUFFERS, buffers) ||
        screen_get_buffer_property_pv(buffers[0], SCREEN_PROPERTY_POINTER, &pixels) ||
        screen_get_buffer_property_iv(buffers[0], SCREEN_PROPERTY_STRIDE, &stride))
        return -1;
    if (!pixels || stride < w * 4) {
        errno = EINVAL;
        return -1;
    }
    for (int y = 0; y < h; ++y)
        memset((uint8_t *)pixels + (size_t)y * stride, 0, (size_t)w * 4);
    return screen_post_window(parent, buffers[0], 1, dirty, 0);
}

static int target_main_display(screen_context_t ctx, screen_window_t win)
{
    int count;
    int position[] = {48, 96}, order = 4;
    if (screen_get_context_property_iv(ctx, SCREEN_PROPERTY_DISPLAY_COUNT, &count))
        return -1;
    if (count < 1 || count > 32) {
        errno = EINVAL;
        return -1;
    }
    void *displays[32];
    if (screen_get_context_property_pv(ctx, SCREEN_PROPERTY_DISPLAYS, displays))
        return -1;
    for (int i = 0; i < count; ++i) {
        int id;
        if (screen_get_display_property_iv(displays[i], SCREEN_PROPERTY_ID, &id))
            return -1;
        if (id == 1) {
            return screen_set_window_property_pv(win, SCREEN_PROPERTY_DISPLAY, &displays[i]) ||
                   screen_set_window_property_iv(win, SCREEN_PROPERTY_POSITION, position) ||
                   screen_set_window_property_iv(win, SCREEN_PROPERTY_ZORDER, &order);
        }
    }
    errno = ENODEV;
    return -1;
}

static int run(int w, int h, const char *group, int main_display, enum layer_test layer)
{
    screen_context_t ctx = NULL;
    screen_window_t win = NULL, parent = NULL;
    int sensitivity = SCREEN_SENSITIVITY_NEVER;
    char own_group[64];
    int rc = 1;
    if (screen_create_context(&ctx, SCREEN_APPLICATION_CONTEXT)) goto done;
    if (!group && !main_display && !layer) {
        int transparency = SCREEN_TRANSPARENCY_SOURCE_OVER;
        snprintf(own_group, sizeof own_group, "p2873-probe-%ld", (long)getpid());
        group = own_group;
        if (screen_create_window_type(&parent, ctx, SCREEN_APPLICATION_WINDOW) ||
            screen_create_window_group(parent, group) ||
            screen_set_window_property_iv(parent, SCREEN_PROPERTY_SENSITIVITY, &sensitivity) ||
            screen_set_window_property_iv(parent, SCREEN_PROPERTY_TRANSPARENCY, &transparency) ||
            prepare_window(parent, w, h, 2)) goto done;
        fputs("Posting Screen parent buffer\n", stderr);
        if (post_parent(parent, w, h)) goto done;
        fputs("Screen parent buffer posted\n", stderr);
    }
    int window_type = (main_display || layer) ? SCREEN_APPLICATION_WINDOW : SCREEN_CHILD_WINDOW;
    if (screen_create_window_type(&win, ctx, window_type) ||
        (main_display && target_main_display(ctx, win)) ||
        (group && screen_join_window_group(win, group)) ||
        ((parent || main_display || layer) &&
         screen_set_window_property_iv(win, SCREEN_PROPERTY_SENSITIVITY, &sensitivity))) goto done;
    if (layer) {
        int transparency = SCREEN_TRANSPARENCY_SOURCE_OVER;
        if (screen_set_window_property_iv(win, SCREEN_PROPERTY_TRANSPARENCY, &transparency) ||
            screen_set_window_property_cv(win, SCREEN_PROPERTY_ID_STRING, 2, "62")) goto done;
    }
    if (prepare_window(win, w, h, 2)) goto done;
    if (layer == REGISTER_62) {
        if (post_parent(win, w, h)) goto done;
        fputs("Posted transparent window with ID 62\n", stderr);
        sleep(8);
        rc = 0;
        goto cleanup;
    }
    int dirty[] = {0, 0, w, h};
    int centered = layer == FILM_62;
    int frame_count = centered ? 340 : frames;
    for (int i = 0; i < frame_count; ++i) {
        void *buffers[2], *pixels;
        int stride;
        if (screen_get_window_property_pv(win, SCREEN_PROPERTY_RENDER_BUFFERS, buffers) ||
            screen_get_buffer_property_pv(buffers[0], SCREEN_PROPERTY_POINTER, &pixels) ||
            screen_get_buffer_property_iv(buffers[0], SCREEN_PROPERTY_STRIDE, &stride)) goto done;
        if (!pixels || stride < 4 * w) {
            fprintf(stderr, "Invalid render buffer\n");
            goto cleanup;
        }
        draw(pixels, (size_t)stride, w, h, i, 4, centered);
        if (i == 0) fputs("Posting first Screen test frame\n", stderr);
        if (screen_post_window(win, buffers[0], 1, dirty, 0)) goto done;
        if (i == 0) fputs("First Screen test frame posted\n", stderr);
        usleep(1000000 / fps);
    }
    fputs("All Screen test frames posted\n", stderr);
    rc = 0;
done:
    if (rc) perror("QNX Screen");
cleanup:
    if (win && screen_destroy_window(win)) {
        perror("Destroy Screen test window");
        rc = 1;
    }
    if (parent && screen_destroy_window(parent)) {
        perror("Destroy Screen parent");
        rc = 1;
    }
    if (ctx && screen_destroy_context(ctx)) {
        perror("Destroy Screen context");
        rc = 1;
    }
    return rc;
}

static volatile sig_atomic_t stop_signal;

static void request_stop(int signal_number)
{
    stop_signal = signal_number;
}

/* Start supervision before the renderer enters any Screen calls. */
static int supervise(int w, int h, const char *group, int main_display, enum layer_test layer)
{
    struct sigaction action = {0};
    struct timespec start, now;
    const struct timespec poll_interval = {0, 50000000};
    const time_t timeout_seconds = layer == FILM_62 ? 45 : 15;
    int status;

    action.sa_handler = request_stop;
    sigemptyset(&action.sa_mask);
    if (sigaction(SIGINT, &action, NULL) || sigaction(SIGTERM, &action, NULL) ||
        clock_gettime(CLOCK_MONOTONIC, &start)) {
        perror("Start watchdog");
        return 1;
    }
    pid_t child = fork();
    if (child < 0) {
        perror("fork");
        return 1;
    }
    if (child == 0)
        _exit(run(w, h, group, main_display, layer));

    int result = 1;
    for (;;) {
        pid_t finished = waitpid(child, &status, WNOHANG);
        if (finished == child)
            return WIFEXITED(status) ? WEXITSTATUS(status) : 128 + WTERMSIG(status);
        if (finished < 0 && errno != EINTR) {
            perror("waitpid");
            if (errno == ECHILD) return 1;
            break;
        }
        if (stop_signal) {
            result = 128 + stop_signal;
            break;
        }
        if (clock_gettime(CLOCK_MONOTONIC, &now)) {
            perror("Watchdog clock");
            break;
        }
        if (now.tv_sec - start.tv_sec > timeout_seconds ||
            (now.tv_sec - start.tv_sec == timeout_seconds && now.tv_nsec >= start.tv_nsec)) {
            fprintf(stderr, "Screen renderer timed out\n");
            result = 124;
            break;
        }
        nanosleep(&poll_interval, NULL);
    }
    if (kill(child, SIGKILL) && errno != ESRCH) {
        perror("Stop renderer");
        return 1;
    }
    while (waitpid(child, &status, 0) < 0) {
        if (errno != EINTR) {
            perror("Reap renderer");
            return 1;
        }
    }
    return result;
}
#endif

int main(int argc, char **argv)
{
#ifdef __QNXNTO__
    const int expected = 4;
#else
    const int expected = 3;
#endif
    if (argc != expected || !dimension(argv[1]) || !dimension(argv[2])) {
        fprintf(stderr, "Expected width height (64..4096) and, on QNX, GROUP, --own-group, --main-display, --register-62, --pattern-62 or --film-62\n");
        return 2;
    }
    int w = dimension(argv[1]), h = dimension(argv[2]);
#ifdef __QNXNTO__
    if (!argv[3][0]) {
        fprintf(stderr, "Expected a nonempty parent group name\n");
        return 2;
    }
    int main_display = !strcmp(argv[3], "--main-display");
    enum layer_test layer = NO_LAYER_TEST;
    if (!strcmp(argv[3], "--register-62")) layer = REGISTER_62;
    if (!strcmp(argv[3], "--pattern-62")) layer = PATTERN_62;
    if (!strcmp(argv[3], "--film-62")) layer = FILM_62;
    const char *group = main_display || layer || !strcmp(argv[3], "--own-group") ? NULL : argv[3];
    return supervise(w, h, group, main_display, layer);
#else
    size_t bytes = (size_t)w * h;
    uint8_t *pixels = malloc(bytes);
    if (!pixels) return 1;
    for (int i = 0; i < frames; ++i) {
        draw(pixels, w, w, h, i, 1, 0);
        if (printf("P5\n%d %d\n255\n", w, h) < 0 ||
            fwrite(pixels, 1, bytes, stdout) != bytes) {
            free(pixels);
            return 1;
        }
    }
    free(pixels);
    return fflush(stdout) != 0;
#endif
}
