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
 * Frames are shown in order; when none are left the real panel shows again. The log is /tmp/s4shim/shim.log
 * (times as in the app's torso.log), up to 2 MB.
 *
 * Only the app itself is affected: in any other program (the app's children inherit LD_PRELOAD, which this
 * removes from the environment at once) it does nothing.
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <fcntl.h>
#include <linux/i2c-dev.h>
#include <linux/i2c.h>
#include <linux/spi/spidev.h>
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

static void command(char *line)
{
    char a[64], o[64];
    long ms;
    if (line[0] == 's') {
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

/* Read the frame the app just drew (the window's back buffer, before the swap) and write it as a PPM. */
static void screenshot(void *win)
{
    void *(*getproc)(const char *) = (void *(*)(const char *))dlsym(RTLD_DEFAULT, "SDL_GL_GetProcAddress");
    bool (*getsize)(void *, int *, int *) = (bool (*)(void *, int *, int *))dlsym(RTLD_DEFAULT, "SDL_GetWindowSizeInPixels");
    if (!getproc || !getsize) { say("screenshot: SDL functions not found\n"); return; }
    void (*readpx)(int, int, int, int, unsigned, unsigned, void *) =
        (void (*)(int, int, int, int, unsigned, unsigned, void *))getproc("glReadPixels");
    void (*getiv)(unsigned, int *) = (void (*)(unsigned, int *))getproc("glGetIntegerv");
    void (*bindfb)(unsigned, unsigned) = (void (*)(unsigned, unsigned))getproc("glBindFramebuffer");
    int w = 0, h = 0;
    if (!readpx || !getiv || !bindfb || !getsize(win, &w, &h) || w <= 0 || h <= 0 || w > 4096 || h > 4096) {
        say("screenshot: no GL functions or no window size\n");
        return;
    }
    unsigned char *px = malloc((size_t)w * h * 4), *row = malloc((size_t)w * 3);
    if (!px || !row) { free(px); free(row); return; }
    int prev = 0;
    getiv(0x8CA6, &prev);                       /* GL_FRAMEBUFFER_BINDING (GLES 2 has no separate read binding) */
    bindfb(0x8D40, 0);                          /* GL_FRAMEBUFFER: the window's own */
    readpx(0, 0, w, h, 0x1908, 0x1401, px);     /* GL_RGBA, GL_UNSIGNED_BYTE */
    bindfb(0x8D40, (unsigned)prev);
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
    return real_swap(win);
}

int close(int fd)
{
    resolve();
    if (fd >= 0 && fd < MAXFD) spifd[fd] = i2cfd[fd] = 0;
    return real_close(fd);
}
