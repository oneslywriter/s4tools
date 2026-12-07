/* s4shim: an LD_PRELOAD library for the S-4 app (/usr/bin/S4) that can press its buttons and turn its knobs.
 *
 * The app reads the panel (21 buttons, 9 encoders that turn and press) as a few bytes over SPI from shift
 * registers (/dev/spidev3.0). This library sits under the app's ioctl() and read() calls on that device: it
 * logs what the app reads when it changes, and can lay timed patterns over those bytes, so the app sees presses
 * and turns that no one made. It also hooks SDL_GL_SwapWindow, to read a frame back when a screenshot is asked
 * for, and watches what the app writes over I2C (the LEDs, on /dev/i2c-6), keeping a copy of every register
 * written. Nothing else is touched: every other call goes straight through.
 *
 * Commands, one per line, to the FIFO /tmp/s4shim/cmd (s4panel.py writes them):
 *   f MS AND OR   add a frame: for at least MS ms (and at least one read), each panel byte i is shown as
 *                 (byte & AND[i]) | OR[i]; AND and OR are hex, byte 0 first (missing bytes: unchanged)
 *   h MS AND OR   hold: lay these masks over every read for MS ms (under the frames), e.g. CTRL held while
 *                 other buttons are pressed; a new h replaces it, and it lets go by itself when MS runs out
 *   h             let go of the hold
 *   x             drop the frames not yet shown, and let go of the hold
 *   s             screenshot: the next frame the app draws is written to /tmp/s4shim/screen.ppm
 *   d             dump to /tmp/s4shim/state: "panel B0 ... B5", the last bytes read from the panel itself (no
 *                 frame or hold laid over them), then a line per I2C address, "i2c AA R0 ... R255", the registers
 *                 as last written (never written: 00). All in hex.
 *   i 1 / i 0     log the I2C bytes that change ("i2c 0xAA @RR: reg=value ..."), or stop (the default: an LED
 *                 that pulses with the beat would fill the log in minutes)
 *   v MS FPS [S]  video: for MS ms (10 minutes at most), stream the frames the app draws, at most FPS a second, to
 *                 the FIFO /tmp/s4shim/video, which a reader must already have open (s4video.py: ssh ... cat). S 2
 *                 halves the size. Each frame: "S4VF", then little-endian u32 width, height, frame number, u64
 *                 microseconds since the start, u32 length, then that many bytes: zlib of the frame's RGB (GL's
 *                 rows, bottom first) XOR the frame before (zeros before the first). At each due frame the app's
 *                 render thread has the GPU copy the frame (scaled) into a framebuffer of the shim's own, and
 *                 reads it a frame or two later, once a fence says it's done; a thread of the shim's own packs
 *                 and writes it. While that thread is busy frames are dropped, so a slow reader costs frames,
 *                 never the app's time. The copy does cost the render thread about 22 ms a frame (gpu_issue).
 *   v             stop the video
 * Frames are shown in order; when none are left the real panel shows again. The log is /tmp/s4shim/shim.log
 * (times as in the app's torso.log), up to 2 MB.
 *
 * Only the app itself is affected: in any other program (the app's children inherit LD_PRELOAD, which this
 * removes from the environment at once) it does nothing.
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/i2c-dev.h>
#include <linux/i2c.h>
#include <linux/spi/spidev.h>
#include <pthread.h>
#include <signal.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#define DIR "/tmp/s4shim"
#define NB 8                  /* bytes a frame can cover (the panel sends 6) */
#define QMAX 1024
#define MAXFD 1024
#define LOG_MAX (2L << 20)

static int (*real_ioctl)(int, unsigned long, ...);
static ssize_t (*real_read)(int, void *, size_t);
static int (*real_close)(int);
static ssize_t (*real_write)(int, const void *, size_t);
static unsigned char i2cfd[MAXFD];
static unsigned char i2caddr[MAXFD];
static unsigned char shadow[128][256], known[128][32];
static long i2cwrites;
static int i2clog;
static unsigned char lastreal[32];
static size_t lastreallen;
static bool (*real_swap)(void *);
static int shot_req;   /* set by the panel thread, taken by the app's render thread */

static int active, logfd = -1, cmdfd = -1, setup_logged;
static long logged, nreads;
static unsigned char spifd[MAXFD];
static unsigned char lastrx[32];
static size_t lastlen;
static int lastforced;

struct frame { long ms; unsigned char andm[NB], orm[NB]; };
static struct frame q[QMAX];
static int qhead, qlen, qshown;
static struct timespec qstart;
static unsigned char hand[NB], hor[NB];
static int holding;
static struct timespec hold_until;
static char cmd[1024];
static size_t cmdlen;

static void say(const char *fmt, ...)
{
    if (logfd < 0 || logged > LOG_MAX) return;
    char b[512];
    struct timespec ts;
    clock_gettime(CLOCK_REALTIME, &ts);
    int n = snprintf(b, sizeof b, "%02ld:%02ld:%02ld.%06ld ", (long)(ts.tv_sec / 3600 % 24), (long)(ts.tv_sec / 60 % 60),
                     (long)(ts.tv_sec % 60), ts.tv_nsec / 1000);
    va_list ap;
    va_start(ap, fmt);
    n += vsnprintf(b + n, sizeof b - n, fmt, ap);
    va_end(ap);
    if (n > (int)sizeof b - 1) n = sizeof b - 1;
    if (write(logfd, b, n) > 0) logged += n;
}

static void resolve(void)
{
    if (!real_ioctl) real_ioctl = (int (*)(int, unsigned long, ...))dlsym(RTLD_NEXT, "ioctl");
    if (!real_read) real_read = (ssize_t (*)(int, void *, size_t))dlsym(RTLD_NEXT, "read");
    if (!real_close) real_close = (int (*)(int))dlsym(RTLD_NEXT, "close");
    if (!real_write) real_write = (ssize_t (*)(int, const void *, size_t))dlsym(RTLD_NEXT, "write");
}

__attribute__((constructor)) static void init(void)
{
    resolve();
    unsetenv("LD_PRELOAD");   /* the app's children (sh, amidi, awk ...) start without it */
    char exe[64] = {0};
    ssize_t n = readlink("/proc/self/exe", exe, sizeof exe - 1);
    if (n <= 0 || strcmp(exe, "/usr/bin/S4") != 0) return;
    mkdir(DIR, 0755);
    logfd = open(DIR "/shim.log", O_WRONLY | O_CREAT | O_APPEND | O_CLOEXEC, 0644);
    mkfifo(DIR "/cmd", 0600);
    cmdfd = open(DIR "/cmd", O_RDWR | O_NONBLOCK | O_CLOEXEC);   /* read-write: never sees end-of-file */
    active = 1;
    say("s4shim loaded in pid %d (commands: %s)\n", (int)getpid(), cmdfd >= 0 ? "on" : "unavailable");
}

static int hexbytes(const char *s, unsigned char *out, unsigned char fill)
{
    for (int i = 0; i < NB; i++) out[i] = fill;
    for (int i = 0; i < NB && s[2 * i] && s[2 * i + 1]; i++) {
        char h[3] = {s[2 * i], s[2 * i + 1], 0};
        char *end;
        long v = strtol(h, &end, 16);
        if (*end) return -1;
        out[i] = (unsigned char)v;
    }
    return 0;
}

static void dump_state(void)
{
    int fd = open(DIR "/state.tmp", O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0644);
    if (fd < 0) return;
    char b[8 + 3 * 256 + 2];
    int n = snprintf(b, sizeof b, "panel"), ok = 1;
    for (size_t i = 0; i < lastreallen; i++) n += snprintf(b + n, sizeof b - n, " %02x", lastreal[i]);
    b[n++] = '\n';
    ok &= real_write(fd, b, n) == n;
    for (int a = 0; a < 128; a++) {
        int any = 0;
        for (int k = 0; k < 32; k++) any |= known[a][k];
        if (!any) continue;
        n = snprintf(b, sizeof b, "i2c %02x", a);
        for (int r = 0; r < 256; r++) n += snprintf(b + n, sizeof b - n, " %02x", shadow[a][r]);
        b[n++] = '\n';
        ok &= real_write(fd, b, n) == n;
    }
    real_close(fd);
    if (ok) rename(DIR "/state.tmp", DIR "/state");
}

/* Video. vid_state hands vid_px from the app's render thread to the writer thread: 0 free, 1 the render thread
 * is filling it, 2 a frame waits for the writer, 3 the writer is packing it. */
static int vid_on, vid_stop, vid_state, vid_scale, vid_w, vid_h, vid_scaled;   /* scaled: by the GPU already */
static long vid_interval_us, vid_ms, vid_taken, vid_skipped, vid_read_us;
static long vid_issue_us, vid_issued, vid_collect_us, vid_lost;   /* the asynchronous reads (half size) */
static long vid_blit_us, vid_fence_us;
static int vid_gen;                          /* counts videos, so the render thread drops reads from the last */
static int64_t vid_t_us;                     /* the waiting frame's time */
static struct timespec vid_t0, vid_due;
static unsigned char *vid_px;                /* RGBA as GL gives it; allocated once and kept */
static size_t vid_pxsize;
static int vid_fd = -1;
static int (*z_compress2)(unsigned char *, unsigned long *, const unsigned char *, unsigned long, int);
static unsigned long (*z_bound)(unsigned long);

static int64_t us_since(const struct timespec *a, const struct timespec *b)
{
    return (int64_t)(b->tv_sec - a->tv_sec) * 1000000 + (b->tv_nsec - a->tv_nsec) / 1000;
}

static int write_all(int fd, const void *buf, size_t n)
{
    const unsigned char *p = buf;
    while (n) {
        ssize_t r = real_write(fd, p, n);
        if (r < 0 && errno == EINTR) continue;
        if (r <= 0) return -1;
        p += r;
        n -= (size_t)r;
    }
    return 0;
}

static void put32(unsigned char *b, uint32_t v) { for (int i = 0; i < 4; i++) b[i] = v >> 8 * i; }
static void put64(unsigned char *b, uint64_t v) { for (int i = 0; i < 8; i++) b[i] = v >> 8 * i; }

static void *video_writer(void *arg)
{
    (void)arg;
    sigset_t s;
    sigemptyset(&s);
    sigaddset(&s, SIGPIPE);
    pthread_sigmask(SIG_BLOCK, &s, NULL);   /* a reader that goes away: EPIPE here, not a signal for the app */
    struct sched_param sp = {0};
    pthread_setschedparam(pthread_self(), SCHED_IDLE, &sp);   /* only CPU time nothing else wants */
    unsigned char *prev = NULL, *rgb = NULL, *out = NULL;
    size_t cap = 0;
    unsigned long outcap = 0;
    long frames = 0, kb = 0, pack_us = 0;
    const char *why = "time's up";
    for (;;) {
        struct timespec now;
        clock_gettime(CLOCK_MONOTONIC, &now);
        if (__atomic_load_n(&vid_stop, __ATOMIC_ACQUIRE)) { why = "stopped"; break; }
        if (us_since(&vid_t0, &now) > vid_ms * 1000) break;
        int st = 2;
        if (!__atomic_compare_exchange_n(&vid_state, &st, 3, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {
            struct timespec ts = {0, 3000000};
            nanosleep(&ts, NULL);
            continue;
        }
        int w = vid_w, h = vid_h, sc = vid_scaled ? 1 : vid_scale, ow = w / sc, oh = h / sc;
        size_t n = (size_t)ow * oh * 3;
        if (n != cap) {   /* the first frame */
            free(prev), free(rgb), free(out);
            outcap = z_bound(n);
            prev = calloc(n, 1), rgb = malloc(n), out = malloc(outcap);
            cap = n;
            if (!prev || !rgb || !out) { __atomic_store_n(&vid_state, 0, __ATOMIC_RELEASE); why = "no memory"; break; }
        }
        for (int y = 0; y < oh; y++) {
            for (int x = 0; x < ow; x++) {
                size_t o = 3 * ((size_t)y * ow + x);
                for (int k = 0; k < 3; k++) {
                    unsigned v;
                    if (sc == 1) {
                        v = vid_px[4 * ((size_t)y * w + x) + k];
                    } else {   /* the mean of a 2 x 2 block */
                        const unsigned char *p = vid_px + 4 * ((size_t)2 * y * w + 2 * x) + k;
                        v = (p[0] + p[4] + p[4 * w] + p[4 * w + 4] + 2) / 4;
                    }
                    rgb[o + k] = (unsigned char)v ^ prev[o + k];
                    prev[o + k] = (unsigned char)v;
                }
            }
        }
        int64_t t = vid_t_us;
        __atomic_store_n(&vid_state, 0, __ATOMIC_RELEASE);   /* the render thread may fill it again */
        unsigned long zl = outcap;
        if (z_compress2(out, &zl, rgb, n, 1) != 0) { why = "zlib failed"; break; }
        struct timespec done;
        clock_gettime(CLOCK_MONOTONIC, &done);
        pack_us += us_since(&now, &done);
        unsigned char hdr[28];
        memcpy(hdr, "S4VF", 4);
        put32(hdr + 4, ow), put32(hdr + 8, oh), put32(hdr + 12, frames), put64(hdr + 16, t < 0 ? 0 : t), put32(hdr + 24, zl);
        if (write_all(vid_fd, hdr, sizeof hdr) || write_all(vid_fd, out, zl)) { why = "the reader went away"; break; }
        frames++;
        kb += (sizeof hdr + zl) / 1024;
    }
    real_close(vid_fd);
    vid_fd = -1;
    long taken = vid_taken, issued = vid_issued;
    if (issued)
        say("video: %s; %ld frames sent, %ld dropped (GPU or writer busy), %ld KB; a frame took the app %ld us to "
            "start reading (the blit %ld, the fence %ld) and %ld to collect, the writer %ld to pack\n", why, frames,
            vid_skipped + vid_lost, kb, vid_issue_us / issued, vid_blit_us / issued, vid_fence_us / issued,
            taken ? vid_collect_us / taken : 0, frames ? pack_us / frames : 0);
    else
        say("video: %s; %ld frames sent, %ld skipped while busy, %ld KB; a frame took %ld us to read, %ld to pack\n",
            why, frames, vid_skipped, kb, taken ? vid_read_us / taken : 0, frames ? pack_us / frames : 0);
    free(prev), free(rgb), free(out);
    __atomic_store_n(&vid_on, 0, __ATOMIC_RELEASE);
    return NULL;
}

/* "v MS FPS [S]", from the panel thread. The reader must have the FIFO open already. */
static void video_start(long ms, long fps, long scale)
{
    if (__atomic_load_n(&vid_on, __ATOMIC_ACQUIRE)) { say("video: already on\n"); return; }
    if (!z_compress2) {
        void *z = dlopen("libz.so.1", RTLD_NOW | RTLD_LOCAL);
        if (z) {
            z_bound = (unsigned long (*)(unsigned long))dlsym(z, "compressBound");
            z_compress2 = (int (*)(unsigned char *, unsigned long *, const unsigned char *, unsigned long, int))dlsym(z, "compress2");
        }
        if (!z_compress2 || !z_bound) { z_compress2 = NULL; say("video: no zlib\n"); return; }
    }
    int fd = open(DIR "/video", O_WRONLY | O_NONBLOCK | O_CLOEXEC);
    struct stat st;
    if (fd < 0 || fstat(fd, &st) || !S_ISFIFO(st.st_mode)) {
        say("video: no reader on " DIR "/video (%s)\n", fd < 0 ? strerror(errno) : "not a FIFO");
        if (fd >= 0) real_close(fd);
        return;
    }
    fcntl(fd, F_SETFL, fcntl(fd, F_GETFL) & ~O_NONBLOCK);   /* the writer thread may wait; the app never does */
    vid_fd = fd;
    vid_ms = ms < 1 ? 1 : ms > 600000 ? 600000 : ms;
    vid_interval_us = 1000000 / (fps < 1 ? 1 : fps > 60 ? 60 : fps);
    vid_scale = scale == 2 ? 2 : 1;
    vid_taken = vid_skipped = vid_read_us = 0;
    int left = 2;
    __atomic_compare_exchange_n(&vid_state, &left, 0, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE);   /* an old frame */
    clock_gettime(CLOCK_MONOTONIC, &vid_t0);
    vid_due = vid_t0;
    vid_stop = 0;
    __atomic_add_fetch(&vid_gen, 1, __ATOMIC_ACQ_REL);
    __atomic_store_n(&vid_on, 1, __ATOMIC_RELEASE);
    pthread_t th;
    pthread_attr_t at;
    pthread_attr_init(&at);
    pthread_attr_setdetachstate(&at, PTHREAD_CREATE_DETACHED);
    if (pthread_create(&th, &at, video_writer, NULL)) {
        __atomic_store_n(&vid_on, 0, __ATOMIC_RELEASE);
        real_close(fd);
        vid_fd = -1;
        say("video: no thread\n");
    } else {
        say("video: on for %ld ms, at most %ld frames a second%s\n", vid_ms, 1000000 / vid_interval_us,
            vid_scale == 2 ? ", half size" : "");
    }
    pthread_attr_destroy(&at);
}

static void command(char *line)
{
    char a[64], o[64];
    long ms;
    if (line[0] == 'v') {
        long fps = 30, sc = 1;
        if (sscanf(line, "v %ld %ld %ld", &ms, &fps, &sc) >= 1) video_start(ms, fps, sc);
        else __atomic_store_n(&vid_stop, 1, __ATOMIC_RELEASE);
    } else if (line[0] == 's') {
        __atomic_store_n(&shot_req, 1, __ATOMIC_RELEASE);
    } else if (line[0] == 'd') {
        dump_state();
    } else if (line[0] == 'i') {
        i2clog = line[1] == ' ' && line[2] == '1';
    } else if (line[0] == 'h') {
        if (sscanf(line, "h %ld %63s %63s", &ms, a, o) == 3) {
            if (hexbytes(a, hand, 0xff) || hexbytes(o, hor, 0x00)) { holding = 0; say("bad hold: %s\n", line); return; }
            if (ms < 0) ms = 0;
            if (ms > 60000) ms = 60000;
            clock_gettime(CLOCK_MONOTONIC, &hold_until);
            hold_until.tv_sec += ms / 1000;
            hold_until.tv_nsec += (ms % 1000) * 1000000L;
            if (hold_until.tv_nsec >= 1000000000L) { hold_until.tv_sec++; hold_until.tv_nsec -= 1000000000L; }
            holding = 1;
        } else {
            holding = 0;
            say("hold let go\n");
        }
    } else if (line[0] == 'x') {
        qlen = 0;
        qshown = 0;
        holding = 0;
        say("cleared\n");
    } else if (sscanf(line, "f %ld %63s %63s", &ms, a, o) == 3) {
        if (qlen >= QMAX) { say("queue full, frame dropped\n"); return; }
        struct frame *f = &q[(qhead + qlen) % QMAX];
        if (hexbytes(a, f->andm, 0xff) || hexbytes(o, f->orm, 0x00)) { say("bad frame: %s\n", line); return; }
        f->ms = ms < 0 ? 0 : ms;
        qlen++;
    } else if (line[0]) {
        say("unknown command: %s\n", line);
    }
}

static void poll_commands(void)
{
    if (cmdfd < 0) return;
    for (;;) {
        ssize_t r = real_read(cmdfd, cmd + cmdlen, sizeof cmd - 1 - cmdlen);
        if (r <= 0) break;
        cmdlen += r;
        char *nl;
        while ((nl = memchr(cmd, '\n', cmdlen))) {
            *nl = 0;
            command(cmd);
            size_t used = nl - cmd + 1;
            memmove(cmd, nl + 1, cmdlen - used);
            cmdlen -= used;
        }
        if (cmdlen == sizeof cmd - 1) cmdlen = 0;   /* a line too long: drop it */
    }
}

static long ms_since(const struct timespec *a, const struct timespec *b)
{
    return (b->tv_sec - a->tv_sec) * 1000 + (b->tv_nsec - a->tv_nsec) / 1000000;
}

/* Lay the hold, then the current frame, over the bytes just read. Each frame is shown on at least one read, so
 * a quick sequence (an encoder's steps) is never skipped even if the app reads late. */
static int overlay(unsigned char *rx, size_t len)
{
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    int forced = 0;
    if (holding) {
        if (ms_since(&hold_until, &now) >= 0) {
            holding = 0;
            say("hold ran out\n");
        } else {
            for (size_t i = 0; i < NB && i < len; i++) rx[i] = (rx[i] & hand[i]) | hor[i];
            forced = 1;
        }
    }
    if (!qlen) return forced;
    if (!qshown) { qstart = now; qshown = 1; }
    else if (ms_since(&qstart, &now) >= q[qhead].ms) {
        qhead = (qhead + 1) % QMAX;
        qlen--;
        qstart = now;
        if (!qlen) { qshown = 0; return forced; }
    }
    struct frame *f = &q[qhead];
    for (size_t i = 0; i < NB && i < len; i++) rx[i] = (rx[i] & f->andm[i]) | f->orm[i];
    return 1;
}

static void panel(unsigned char *rx, size_t len, int fd, char how)
{
    nreads++;
    size_t keep = len < sizeof lastreal ? len : sizeof lastreal;
    memcpy(lastreal, rx, keep);   /* as the panel sent it, before any frame or hold */
    lastreallen = keep;
    poll_commands();
    int forced = overlay(rx, len);
    size_t m = len < sizeof lastrx ? len : sizeof lastrx;
    if (m != lastlen || forced != lastforced || memcmp(rx, lastrx, m)) {
        char hex[3 * sizeof lastrx + 1];
        for (size_t i = 0; i < m; i++) snprintf(hex + 3 * i, 4, "%02x ", rx[i]);
        say("%c fd %d len %zu%s: %s\n", how, fd, len, forced ? " (shim)" : "", hex);
        memcpy(lastrx, rx, m);
        lastlen = m;
        lastforced = forced;
    }
    if (nreads % 20000 == 0) say("%ld panel reads\n", nreads);
}

/* A write of n bytes to I2C address addr: b[0] is the register, the rest its data (register address counting
 * up). Logs the registers whose value changes (or is written for the first time). */
static void i2c_bytes(unsigned addr, const unsigned char *b, size_t n)
{
    if (!active || addr > 127 || n < 2) return;
    i2cwrites++;
    char line[400];
    int len = snprintf(line, sizeof line, "i2c 0x%02x @%02x:", addr, b[0]), changed = 0;
    for (size_t i = 1; i < n; i++) {
        unsigned r = (b[0] + i - 1) & 0xff;
        int was = known[addr][r >> 3] >> (r & 7) & 1;
        if (was && shadow[addr][r] == b[i]) continue;
        if (len < (int)sizeof line - 16) len += snprintf(line + len, sizeof line - len, " %02x=%02x", r, b[i]);
        shadow[addr][r] = b[i];
        known[addr][r >> 3] |= 1 << (r & 7);
        changed++;
    }
    if (changed && i2clog) say("%s\n", line);
    if (i2cwrites % 20000 == 0) say("%ld i2c writes\n", i2cwrites);
}

static void i2c_ioctl(int fd, unsigned long req, void *arg)
{
    if (req == I2C_SLAVE || req == I2C_SLAVE_FORCE) {
        if (!i2cfd[fd]) { i2cfd[fd] = 1; say("i2c on fd %d\n", fd); }
        i2caddr[fd] = (unsigned long)arg & 0x7f;
    } else if (req == I2C_RDWR) {
        struct i2c_rdwr_ioctl_data *d = arg;
        if (!i2cfd[fd]) { i2cfd[fd] = 1; say("i2c on fd %d\n", fd); }
        for (unsigned i = 0; d && i < d->nmsgs; i++)
            if (!(d->msgs[i].flags & I2C_M_RD)) i2c_bytes(d->msgs[i].addr, d->msgs[i].buf, d->msgs[i].len);
    } else if (req == I2C_SMBUS) {
        struct i2c_smbus_ioctl_data *d = arg;
        if (!d || d->read_write != I2C_SMBUS_WRITE || !d->data) return;
        unsigned char b[2 + I2C_SMBUS_BLOCK_MAX] = {d->command};
        size_t n = 1;
        if (d->size == I2C_SMBUS_BYTE_DATA) b[n++] = d->data->byte;
        else if (d->size == I2C_SMBUS_WORD_DATA) { b[n++] = d->data->word & 0xff; b[n++] = d->data->word >> 8; }
        else if (d->size == I2C_SMBUS_I2C_BLOCK_DATA || d->size == I2C_SMBUS_BLOCK_DATA)
            for (unsigned k = 1; k <= d->data->block[0] && k <= I2C_SMBUS_BLOCK_MAX; k++) b[n++] = d->data->block[k];
        i2c_bytes(i2caddr[fd], b, n);
    }
}

ssize_t write(int fd, const void *buf, size_t n)
{
    resolve();
    ssize_t r = real_write(fd, buf, n);
    if (active && r > 0 && fd >= 0 && fd < MAXFD && i2cfd[fd]) i2c_bytes(i2caddr[fd], buf, (size_t)r);
    return r;
}

int ioctl(int fd, unsigned long req, ...)
{
    va_list ap;
    va_start(ap, req);
    void *arg = va_arg(ap, void *);
    va_end(ap);
    resolve();
    int r = real_ioctl(fd, req, arg);
    if (active && r >= 0 && fd >= 0 && fd < MAXFD && (req == I2C_SLAVE || req == I2C_SLAVE_FORCE || req == I2C_RDWR || req == I2C_SMBUS))
        i2c_ioctl(fd, req, arg);
    if (active && r >= 0 && _IOC_TYPE(req) == SPI_IOC_MAGIC && fd >= 0 && fd < MAXFD) {
        if (!spifd[fd]) { spifd[fd] = 1; say("spidev on fd %d\n", fd); }
        if (_IOC_NR(req) == 0 && _IOC_DIR(req) == _IOC_WRITE) {   /* SPI_IOC_MESSAGE(n) */
            struct spi_ioc_transfer *t = arg;
            unsigned n = _IOC_SIZE(req) / sizeof *t;
            for (unsigned i = 0; i < n; i++)
                if (t[i].rx_buf && t[i].len) panel((unsigned char *)(uintptr_t)t[i].rx_buf, t[i].len, fd, 'm');
        } else if (setup_logged < 16) {
            setup_logged++;
            say("spi setup ioctl on fd %d: %#lx\n", fd, req);
        }
    }
    return r;
}

ssize_t read(int fd, void *buf, size_t n)
{
    resolve();
    ssize_t r = real_read(fd, buf, n);
    if (active && r > 0 && fd >= 0 && fd < MAXFD && spifd[fd]) panel(buf, (size_t)r, fd, 'r');
    return r;
}

/* The app's render thread only (screenshots and video). */
static void (*gl_readpx)(int, int, int, int, unsigned, unsigned, void *);
static void (*gl_getiv)(unsigned, int *);
static void (*gl_bindfb)(unsigned, unsigned);
static bool (*sdl_getsize)(void *, int *, int *);

/* The window's size in pixels, the GL functions looked up; 0 if anything is missing. */
static int gl_size(void *win, int *w, int *h)
{
    if (!gl_readpx) {
        void *(*getproc)(const char *) = (void *(*)(const char *))dlsym(RTLD_DEFAULT, "SDL_GL_GetProcAddress");
        sdl_getsize = (bool (*)(void *, int *, int *))dlsym(RTLD_DEFAULT, "SDL_GetWindowSizeInPixels");
        if (!getproc || !sdl_getsize) return 0;
        gl_getiv = (void (*)(unsigned, int *))getproc("glGetIntegerv");
        gl_bindfb = (void (*)(unsigned, unsigned))getproc("glBindFramebuffer");
        if (!gl_getiv || !gl_bindfb) return 0;
        gl_readpx = (void (*)(int, int, int, int, unsigned, unsigned, void *))getproc("glReadPixels");
        if (!gl_readpx) return 0;
    }
    *w = *h = 0;
    return sdl_getsize(win, w, h) && *w > 0 && *h > 0 && *w <= 4096 && *h <= 4096;
}

/* Read the frame the app just drew (the window's back buffer, before the swap): RGBA, GL's rows (bottom first). */
static void gl_read(int w, int h, unsigned char *px)
{
    int prev = 0;
    gl_getiv(0x8CA6, &prev);                       /* GL_FRAMEBUFFER_BINDING (GLES 2 has no separate read binding) */
    gl_bindfb(0x8D40, 0);                          /* GL_FRAMEBUFFER: the window's own */
    gl_readpx(0, 0, w, h, 0x1908, 0x1401, px);     /* GL_RGBA, GL_UNSIGNED_BYTE */
    gl_bindfb(0x8D40, (unsigned)prev);
}

/* GLES 3 calls for the video's half-size, asynchronous reads, looked up on their first use. */
static void (*gl_genfb)(int, unsigned *), (*gl_genrb)(int, unsigned *), (*gl_bindrb)(unsigned, unsigned);
static void (*gl_rbstorage)(unsigned, unsigned, int, int), (*gl_fbrb)(unsigned, unsigned, unsigned, unsigned);
static void (*gl_blit)(int, int, int, int, int, int, int, int, unsigned, unsigned);
static void (*gl_enable)(unsigned), (*gl_disable)(unsigned), (*gl_bindbuf)(unsigned, unsigned);
static unsigned char (*gl_isenabled)(unsigned);
static unsigned (*gl_checkfb)(unsigned);
static void *(*gl_fence)(unsigned, unsigned);
static unsigned (*gl_waitsync)(void *, unsigned, uint64_t);
static void (*gl_delsync)(void *);

#define NBUF 3
static unsigned vid_fbo[NBUF], vid_rbo[NBUF];
static void *vid_sync[NBUF];
static int64_t vid_buf_t[NBUF];
static int vid_fbw, vid_fbh, vid_gpu = -1;   /* -1 not set up yet, 0 not available, 1 ready */
static int vid_first, vid_pending, vid_gen_seen;

static void *proc(const char *name)
{
    void *(*getproc)(const char *) = (void *(*)(const char *))dlsym(RTLD_DEFAULT, "SDL_GL_GetProcAddress");
    return getproc ? getproc(name) : NULL;
}

/* Set up NBUF RGBA8 framebuffers of the shim's own, the frame's size over sc (1 or 2); again only if that
 * changes. The app's bindings are put back. */
static int gpu_setup(int w, int h, int sc)
{
    int fw = w / sc, fh = h / sc;
    if (vid_gpu == 1 && vid_fbw == fw && vid_fbh == fh) return 1;
    if (vid_gpu == 0) return 0;
    if (vid_gpu < 0) {
        vid_gpu = 0;
        gl_genfb = (void (*)(int, unsigned *))proc("glGenFramebuffers");
        gl_genrb = (void (*)(int, unsigned *))proc("glGenRenderbuffers");
        gl_bindrb = (void (*)(unsigned, unsigned))proc("glBindRenderbuffer");
        gl_rbstorage = (void (*)(unsigned, unsigned, int, int))proc("glRenderbufferStorage");
        gl_fbrb = (void (*)(unsigned, unsigned, unsigned, unsigned))proc("glFramebufferRenderbuffer");
        gl_blit = (void (*)(int, int, int, int, int, int, int, int, unsigned, unsigned))proc("glBlitFramebuffer");
        gl_enable = (void (*)(unsigned))proc("glEnable");
        gl_disable = (void (*)(unsigned))proc("glDisable");
        gl_bindbuf = (void (*)(unsigned, unsigned))proc("glBindBuffer");
        gl_isenabled = (unsigned char (*)(unsigned))proc("glIsEnabled");
        gl_checkfb = (unsigned (*)(unsigned))proc("glCheckFramebufferStatus");
        gl_fence = (void *(*)(unsigned, unsigned))proc("glFenceSync");
        gl_waitsync = (unsigned (*)(void *, unsigned, uint64_t))proc("glClientWaitSync");
        gl_delsync = (void (*)(void *))proc("glDeleteSync");
        if (!gl_genfb || !gl_genrb || !gl_bindrb || !gl_rbstorage || !gl_fbrb || !gl_blit || !gl_enable ||
            !gl_disable || !gl_bindbuf || !gl_isenabled || !gl_checkfb || !gl_fence || !gl_waitsync || !gl_delsync) {
            say("video: no GLES 3 calls; reading the window directly\n");
            return 0;
        }
        gl_genfb(NBUF, vid_fbo);
        gl_genrb(NBUF, vid_rbo);
    }
    int dfb = 0, rb = 0, ok = 1;
    gl_getiv(0x8CA6, &dfb);                      /* GL_DRAW_FRAMEBUFFER_BINDING */
    gl_getiv(0x8CA7, &rb);                       /* GL_RENDERBUFFER_BINDING */
    for (int i = 0; i < NBUF; i++) {
        gl_bindrb(0x8D41, vid_rbo[i]);           /* GL_RENDERBUFFER */
        gl_rbstorage(0x8D41, 0x8058, fw, fh);    /* GL_RGBA8 */
        gl_bindfb(0x8CA9, vid_fbo[i]);           /* GL_DRAW_FRAMEBUFFER */
        gl_fbrb(0x8CA9, 0x8CE0, 0x8D41, vid_rbo[i]);   /* GL_COLOR_ATTACHMENT0 */
        ok &= gl_checkfb(0x8CA9) == 0x8CD5;      /* GL_FRAMEBUFFER_COMPLETE */
    }
    gl_bindrb(0x8D41, (unsigned)rb);
    gl_bindfb(0x8CA9, (unsigned)dfb);
    if (!ok) { say("video: the shim's framebuffers aren't complete; reading the window directly\n"); return 0; }
    vid_fbw = fw, vid_fbh = fh, vid_gpu = 1;
    return 1;
}

/* Copy the frame into framebuffer i, at half size (the GPU averages each 2 x 2 block: a linear blit at exactly
 * half) or whole, and put a fence after it. On this driver the blit waits for the GPU to finish the app's frame
 * (about 22 ms, measured 2026-12-06); everything after it doesn't. Reading the window directly costs more (27-36
 * ms, on the CPU, and the whole frame), and glReadPixels into a buffer object waits just the same. */
static void gpu_issue(int w, int h, int i)
{
    int rfb = 0, dfb = 0, scissor = gl_isenabled(0x0C11);   /* GL_SCISSOR_TEST */
    gl_getiv(0x8CAA, &rfb);                      /* GL_READ_FRAMEBUFFER_BINDING */
    gl_getiv(0x8CA6, &dfb);
    if (scissor) gl_disable(0x0C11);
    gl_bindfb(0x8CA8, 0);                        /* GL_READ_FRAMEBUFFER: the window's */
    gl_bindfb(0x8CA9, vid_fbo[i]);
    struct timespec a, b, c;
    clock_gettime(CLOCK_MONOTONIC, &a);
    gl_blit(0, 0, w, h, 0, 0, vid_fbw, vid_fbh, 0x4000, vid_fbw < w ? 0x2601 : 0x2600);   /* COLOR, LINEAR or NEAREST */
    clock_gettime(CLOCK_MONOTONIC, &b);
    vid_sync[i] = gl_fence(0x9117, 0);           /* GL_SYNC_GPU_COMMANDS_COMPLETE */
    clock_gettime(CLOCK_MONOTONIC, &c);
    vid_blit_us += us_since(&a, &b);
    vid_fence_us += us_since(&b, &c);
    if (scissor) gl_enable(0x0C11);
    gl_bindfb(0x8CA8, (unsigned)rfb);
    gl_bindfb(0x8CA9, (unsigned)dfb);
}

/* The oldest copy, if the GPU has finished it: read into vid_px for the writer if it's free, else dropped. The
 * read finds nothing left to wait for. */
static void gpu_collect(void)
{
    if (!vid_pending) return;
    int i = vid_first;
    unsigned r = gl_waitsync(vid_sync[i], 0, 0);
    if (r != 0x911A && r != 0x911C) return;      /* GL_ALREADY_SIGNALED, GL_CONDITION_SATISFIED: done */
    gl_delsync(vid_sync[i]);
    vid_sync[i] = NULL;
    vid_first = (i + 1) % NBUF;
    vid_pending--;
    int st = 0;
    if (!__atomic_compare_exchange_n(&vid_state, &st, 1, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {
        vid_lost++;   /* the writer is still busy with the one before */
        return;
    }
    struct timespec a, b;
    clock_gettime(CLOCK_MONOTONIC, &a);
    size_t n = (size_t)vid_fbw * vid_fbh * 4;
    if (n > vid_pxsize && !(vid_px = realloc(vid_px, n))) {
        vid_pxsize = 0;
        __atomic_store_n(&vid_state, 0, __ATOMIC_RELEASE);
        __atomic_store_n(&vid_stop, 1, __ATOMIC_RELEASE);
        say("video: no memory for a frame\n");
        return;
    }
    if (n > vid_pxsize) vid_pxsize = n;
    int rfb = 0, pack = 0;
    gl_getiv(0x8CAA, &rfb);                      /* GL_READ_FRAMEBUFFER_BINDING */
    gl_getiv(0x88ED, &pack);                     /* GL_PIXEL_PACK_BUFFER_BINDING */
    gl_bindfb(0x8CA8, vid_fbo[i]);
    if (pack) gl_bindbuf(0x88EB, 0);             /* GL_PIXEL_PACK_BUFFER: none, into vid_px */
    gl_readpx(0, 0, vid_fbw, vid_fbh, 0x1908, 0x1401, vid_px);
    if (pack) gl_bindbuf(0x88EB, (unsigned)pack);
    gl_bindfb(0x8CA8, (unsigned)rfb);
    clock_gettime(CLOCK_MONOTONIC, &b);
    vid_collect_us += us_since(&a, &b);
    vid_taken++;
    vid_w = vid_fbw, vid_h = vid_fbh, vid_scaled = 1, vid_t_us = vid_buf_t[i];
    __atomic_store_n(&vid_state, 2, __ATOMIC_RELEASE);
}

/* Called at each swap while a video is on: collect a finished copy, then start the next if one is due. Without
 * GLES 3 it reads the window there and then (slower, and on the CPU). */
static void video_frame(void *win)
{
    struct timespec now, done;
    clock_gettime(CLOCK_MONOTONIC, &now);
    int w, h;
    if (!gl_size(win, &w, &h)) {
        __atomic_store_n(&vid_stop, 1, __ATOMIC_RELEASE);
        say("video: no window size\n");
        return;
    }
    int gen = __atomic_load_n(&vid_gen, __ATOMIC_ACQUIRE);
    if (gen != vid_gen_seen) {   /* a new video: reads left from the last one are dropped */
        for (int i = 0; i < NBUF; i++)
            if (vid_sync[i]) gl_delsync(vid_sync[i]), vid_sync[i] = NULL;
        vid_first = vid_pending = 0;
        vid_issue_us = vid_issued = vid_collect_us = vid_lost = vid_blit_us = vid_fence_us = 0;
        vid_gen_seen = gen;
    }
    int async = gpu_setup(w, h, vid_scale);
    if (async) gpu_collect();
    if (us_since(&vid_due, &now) < 0) return;
    vid_due.tv_nsec += vid_interval_us * 1000;   /* the next one: on a steady grid, so the rate holds */
    while (vid_due.tv_nsec >= 1000000000L) { vid_due.tv_sec++; vid_due.tv_nsec -= 1000000000L; }
    if (us_since(&vid_due, &now) > vid_interval_us) vid_due = now;   /* fallen behind: start the grid again */
    if (async) {
        if (vid_pending == NBUF) { vid_skipped++; return; }
        int i = (vid_first + vid_pending) % NBUF;
        gpu_issue(w, h, i);
        vid_buf_t[i] = us_since(&vid_t0, &now);
        vid_pending++;
        clock_gettime(CLOCK_MONOTONIC, &done);
        vid_issue_us += us_since(&now, &done);
        vid_issued++;
        return;
    }
    int st = 0;
    if (!__atomic_compare_exchange_n(&vid_state, &st, 1, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {
        vid_skipped++;
        return;
    }
    size_t n = (size_t)w * h * 4;
    if (n > vid_pxsize && !(vid_px = realloc(vid_px, n))) {
        vid_pxsize = 0;
        __atomic_store_n(&vid_state, 0, __ATOMIC_RELEASE);
        __atomic_store_n(&vid_stop, 1, __ATOMIC_RELEASE);
        say("video: no memory for a frame\n");
        return;
    }
    if (n > vid_pxsize) vid_pxsize = n;
    gl_read(w, h, vid_px);
    clock_gettime(CLOCK_MONOTONIC, &done);
    vid_read_us += us_since(&now, &done);
    vid_taken++;
    vid_w = w, vid_h = h, vid_scaled = 0, vid_t_us = us_since(&vid_t0, &now);
    __atomic_store_n(&vid_state, 2, __ATOMIC_RELEASE);
}

/* Write the frame the app just drew as a PPM. */
static void screenshot(void *win)
{
    int w, h;
    if (!gl_size(win, &w, &h)) { say("screenshot: no GL functions or no window size\n"); return; }
    unsigned char *px = malloc((size_t)w * h * 4), *row = malloc((size_t)w * 3);
    if (!px || !row) { free(px); free(row); return; }
    gl_read(w, h, px);
    int fd = open(DIR "/screen.ppm.tmp", O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0644);
    if (fd >= 0) {
        char hdr[32];
        int n = snprintf(hdr, sizeof hdr, "P6\n%d %d\n255\n", w, h), ok = write(fd, hdr, n) == n;
        for (int y = h - 1; ok && y >= 0; y--) {   /* GL's rows start at the bottom */
            for (int x = 0; x < w; x++) memcpy(row + 3 * x, px + 4 * ((size_t)y * w + x), 3);
            ok = write(fd, row, (size_t)w * 3) == (ssize_t)w * 3;
        }
        real_close(fd);
        if (ok) rename(DIR "/screen.ppm.tmp", DIR "/screen.ppm");
        say("screenshot %dx%d%s\n", w, h, ok ? "" : " (write failed)");
    }
    free(px);
    free(row);
}

bool SDL_GL_SwapWindow(void *win)
{
    if (!real_swap) real_swap = (bool (*)(void *))dlsym(RTLD_NEXT, "SDL_GL_SwapWindow");
    if (active && __atomic_exchange_n(&shot_req, 0, __ATOMIC_ACQ_REL)) screenshot(win);
    if (active && __atomic_load_n(&vid_on, __ATOMIC_ACQUIRE)) video_frame(win);
    return real_swap(win);
}

int close(int fd)
{
    resolve();
    if (fd >= 0 && fd < MAXFD) spifd[fd] = i2cfd[fd] = 0;
    return real_close(fd);
}
