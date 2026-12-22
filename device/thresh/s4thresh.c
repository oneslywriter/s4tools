/* s4-thresh in C: threshold recording on the S-4 itself, as s4-thresh.py does, with the REC note sent from
 * inside the audio callback (no wait for a second thread) and a callback of a few microseconds.
 *
 *   s4-thresh [--thresh -30] [--target t1|t2|t3|t4|main] [--hold 2] [--in PORT,PORT] [--dry-run]
 *             [--seconds N] [--once] [--keep WAV] [--delay MS] [--parent PID] [--rec-dest CLIENT:PORT]
 *   s4-thresh --version
 *
 * The options mean what they mean in s4-thresh.py (its docstring and README.md). Three are in this build only,
 * for MIDI feedback (device/midi-bridge), which starts it for one take when s4tools arms threshold REC:
 *   --parent PID            stop (as on SIGTERM) when the process that started it, PID, ends; if PID has gone
 *                           already, exit before changing any connection
 *   --rec-dest CLIENT:PORT  the ALSA sequencer port the REC notes go to (32:0, the app's USB MIDI input while
 *                           the bridge runs on this S-4)
 *   --version               print the version and exit, without loading JACK or ALSA (a check that it runs)
 * JACK and ALSA are opened with dlopen, so it builds with no Linux libraries:
 *
 *   zig cc -target aarch64-linux-gnu.2.36 -O2 -std=c11 -D_GNU_SOURCE -Wall -Wextra -o s4-thresh s4thresh.c
 */
#include <dirent.h>
#include <dlfcn.h>
#include <errno.h>
#include <math.h>
#include <signal.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/prctl.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#define MAXP 4
#define REC_CH 16
#define VERSION "1.0.0"

/* ---------- JACK, by dlopen ---------- */
typedef int (*process_fn)(uint32_t, void *);
typedef int (*xrun_fn)(void *);
static struct {
    void *(*client_open)(const char *, int, int *, ...);
    void *(*port_register)(void *, const char *, const char *, unsigned long, unsigned long);
    int (*set_process_callback)(void *, process_fn, void *);
    int (*set_xrun_callback)(void *, xrun_fn, void *);
    int (*activate)(void *);
    int (*deactivate)(void *);
    int (*client_close)(void *);
    int (*connect)(void *, const char *, const char *);
    int (*disconnect)(void *, const char *, const char *);
    void *(*port_get_buffer)(void *, uint32_t);
    uint32_t (*get_sample_rate)(void *);
    uint32_t (*get_buffer_size)(void *);
    uint32_t (*last_frame_time)(void *);
    uint32_t (*frame_time)(void *);
    void *(*port_by_name)(void *, const char *);
    const char **(*port_get_all_connections)(void *, void *);
    void (*free)(void *);
} J;

/* ---------- ALSA sequencer, by dlopen ---------- */
static struct {
    int (*open)(void **, const char *, int, int);
    int (*set_client_name)(void *, const char *);
    int (*create_simple_port)(void *, const char *, unsigned int, unsigned int);
    int (*event_output_direct)(void *, void *);
} A;

static void *need(void *lib, const char *name)
{
    void *f = dlsym(lib, name);
    if (!f) { fprintf(stderr, "missing %s\n", name); exit(1); }
    return f;
}

static void load(void)
{
    void *j = dlopen("libjack.so.0", RTLD_NOW);
    if (!j) { fprintf(stderr, "dlopen libjack.so.0: %s\n", dlerror()); exit(1); }
    *(void **)&J.client_open = need(j, "jack_client_open");
    *(void **)&J.port_register = need(j, "jack_port_register");
    *(void **)&J.set_process_callback = need(j, "jack_set_process_callback");
    *(void **)&J.set_xrun_callback = need(j, "jack_set_xrun_callback");
    *(void **)&J.activate = need(j, "jack_activate");
    *(void **)&J.deactivate = need(j, "jack_deactivate");
    *(void **)&J.client_close = need(j, "jack_client_close");
    *(void **)&J.connect = need(j, "jack_connect");
    *(void **)&J.disconnect = need(j, "jack_disconnect");
    *(void **)&J.port_get_buffer = need(j, "jack_port_get_buffer");
    *(void **)&J.get_sample_rate = need(j, "jack_get_sample_rate");
    *(void **)&J.get_buffer_size = need(j, "jack_get_buffer_size");
    *(void **)&J.last_frame_time = need(j, "jack_last_frame_time");
    *(void **)&J.frame_time = need(j, "jack_frame_time");
    *(void **)&J.port_by_name = need(j, "jack_port_by_name");
    *(void **)&J.port_get_all_connections = need(j, "jack_port_get_all_connections");
    *(void **)&J.free = need(j, "jack_free");
}

static void load_alsa(void)
{
    void *a = dlopen("libasound.so.2", RTLD_NOW);
    if (!a) { fprintf(stderr, "dlopen libasound.so.2: %s\n", dlerror()); exit(1); }
    *(void **)&A.open = need(a, "snd_seq_open");
    *(void **)&A.set_client_name = need(a, "snd_seq_set_client_name");
    *(void **)&A.create_simple_port = need(a, "snd_seq_create_simple_port");
    *(void **)&A.event_output_direct = need(a, "snd_seq_event_output_direct");
}

/* ---------- state ---------- */
static void *client, *seq, *in_port[MAXP], *out_port[MAXP];
static int seq_port, nports, note, dry;
static int rec_client = 32, rec_port = 0;  /* --rec-dest */
static uint32_t sr, bs;
static float thr;
static long quiet_frames;

/* set and read by the callback only */
static atomic_int armed = 1;    /* the main thread re-arms after writing a keep */
static int taking;
static long quiet;
/* the callback tells the main thread through these */
static atomic_int ev_start, ev_stop, xruns;
static atomic_uint fired_at, sent_at;
static atomic_int send_err;
/* callback timing */
static double t_sum, t_max;
static long t_n;
static float peak_all;

/* --keep: a ring of whole periods (about 1 s) before the crossing, then up to 20 s of take */
static float *ring[MAXP], *post[MAXP];
static long ring_n, post_n, ring_pos, ring_at, post_len;
static atomic_int keeping;      /* 1 while the callback fills post; the main thread writes the file after */

/* --delay: dp periods per port */
static float *dring[MAXP];
static long dp, di;

static void tap(int on)
{
    /* snd_seq_event_t, 28 bytes: type, flags, tag, queue, time (8), source (2), dest (2), data (12) */
    unsigned char ev[28] = {0};
    ev[0] = on ? 6 : 7;              /* NOTEON / NOTEOFF */
    ev[3] = 253;                     /* SND_SEQ_QUEUE_DIRECT */
    ev[13] = (unsigned char)seq_port;
    ev[14] = (unsigned char)rec_client;  /* 32:0 by default: the app's USB MIDI input while the bridge runs */
    ev[15] = (unsigned char)rec_port;
    ev[16] = REC_CH - 1; ev[17] = (unsigned char)note; ev[18] = on ? 127 : 0;
    if (A.event_output_direct(seq, ev) < 0) atomic_store(&send_err, 1);
}

static void press_rec(void)
{
    if (dry) return;
    tap(1);
    tap(0);
}

static double now_s(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec + t.tv_nsec * 1e-9;
}

static int process(uint32_t n, void *arg)
{
    (void)arg;
    double t0 = now_s();
    float *in[MAXP];
    float pk = 0;
    for (int p = 0; p < nports; p++) {
        in[p] = J.port_get_buffer(in_port[p], n);
        for (uint32_t i = 0; i < n; i++) {
            float v = fabsf(in[p][i]);
            if (v > pk) pk = v;
        }
    }
    if (pk > peak_all) peak_all = pk;
    if (dp) {
        for (int p = 0; p < nports; p++) {
            float *o = J.port_get_buffer(out_port[p], n);
            if (n == bs) {
                float *slot = dring[p] + di * bs;
                memcpy(o, slot, n * sizeof(float));      /* what came in dp periods ago */
                memcpy(slot, in[p], n * sizeof(float));
            } else {
                memset(o, 0, n * sizeof(float));
            }
        }
        di = (di + 1) % dp;
    }
    if (armed && pk >= thr) {
        armed = 0; taking = 1; quiet = 0;
        atomic_store(&fired_at, J.last_frame_time(client));
        press_rec();
        atomic_store(&sent_at, J.frame_time(client));
        if (ring[0]) { ring_at = ring_pos; post_len = 0; atomic_store(&keeping, 1); }
        atomic_fetch_add(&ev_start, 1);
    }
    if (ring[0]) {
        int kp = atomic_load(&keeping);
        if (kp == 1) {
            if (post_len + n <= post_n) {
                for (int p = 0; p < nports; p++) memcpy(post[p] + post_len, in[p], n * sizeof(float));
                post_len += n;
            }
        } else if (!kp && armed && n == bs) {
            for (int p = 0; p < nports; p++) memcpy(ring[p] + ring_pos, in[p], n * sizeof(float));
            ring_pos = (ring_pos + n) % ring_n;
        }
    }
    if (taking && quiet_frames) {
        quiet = pk >= thr ? 0 : quiet + n;
        if (quiet >= quiet_frames) {
            taking = 0;
            press_rec();
            if (ring[0]) atomic_store(&keeping, 2);     /* 2: done, the main thread writes it */
            atomic_fetch_add(&ev_stop, 1);
            /* re-armed by the main thread once the keep is written (or at once with no --keep) */
            if (!ring[0]) armed = 1;
        }
    }
    double d = now_s() - t0;
    t_sum += d; t_n++;
    if (d > t_max) t_max = d;
    return 0;
}

static int on_xrun(void *arg) { (void)arg; atomic_fetch_add(&xruns, 1); return 0; }

static volatile sig_atomic_t stop_now;
static void on_signal(int s) { (void)s; stop_now = 1; }

static void put32(FILE *f, uint32_t v) { fwrite(&v, 4, 1, f); }
static void put16(FILE *f, uint16_t v) { fwrite(&v, 2, 1, f); }

static void write_keep(const char *pattern, int take_no)
{
    char path[512];
    const char *at = strstr(pattern, "{n}");
    if (at) snprintf(path, sizeof path, "%.*s%d%s", (int)(at - pattern), pattern, take_no, at + 3);
    else snprintf(path, sizeof path, "%s", pattern);
    FILE *f = fopen(path, "wb");
    if (!f) { fprintf(stderr, "%s: %s\n", path, strerror(errno)); return; }
    long n = ring_n + post_len;
    uint32_t bytes = (uint32_t)(n * nports * 4);
    fwrite("RIFF", 1, 4, f); put32(f, 36 + bytes); fwrite("WAVEfmt ", 1, 8, f);
    put32(f, 16); put16(f, 3); put16(f, (uint16_t)nports); put32(f, sr); put32(f, sr * 4 * nports);
    put16(f, (uint16_t)(4 * nports)); put16(f, 32);
    fwrite("data", 1, 4, f); put32(f, bytes);
    for (long i = 0; i < n; i++)
        for (int p = 0; p < nports; p++) {
            float v = i < ring_n ? ring[p][(ring_at + i) % ring_n] : post[p][i - ring_n];
            fwrite(&v, 4, 1, f);
        }
    fclose(f);
    printf("kept the input in %s: the crossing period starts at %.4f s\n", path, (double)ring_n / sr);
}

static void usage(void)
{
    fprintf(stderr, "s4-thresh [--thresh -30] [--target t1|t2|t3|t4|main] [--hold 2] [--in PORT,PORT] [--dry-run]\n"
                    "          [--seconds N] [--once] [--keep WAV] [--delay MS] [--parent PID]\n"
                    "          [--rec-dest CLIENT:PORT]\n"
                    "s4-thresh --version\n");
    exit(2);
}

/* As cap_memory() in s4-thresh.py: on the S-4 (about 900 MB, no swap), keeps this program from getting the S-4 app
 * killed. Caps its address space at mb MB plus JACK's shared memory (which it maps), so a runaway fails to allocate,
 * and makes it the first process the kernel kills if memory runs out anyway (otherwise the app, which has the
 * highest oom_score). Does nothing on a computer. */
static void cap_memory(unsigned long long mb)
{
    struct stat st;
    if (stat("/usr/bin/S4", &st)) return;
    unsigned long long lim = mb << 20;
    DIR *d = opendir("/dev/shm");
    for (struct dirent *e; d && (e = readdir(d));) {
        char path[300];
        snprintf(path, sizeof path, "/dev/shm/%s", e->d_name);
        if (!strncmp(e->d_name, "jack-", 5) && !stat(path, &st)) lim += (unsigned long long)st.st_size;
    }
    if (d) closedir(d);
    struct rlimit r;
    if (!getrlimit(RLIMIT_AS, &r)) {
        if (r.rlim_cur != RLIM_INFINITY && r.rlim_cur < lim) lim = r.rlim_cur;
        if (r.rlim_max != RLIM_INFINITY && r.rlim_max < lim) lim = r.rlim_max;
        r.rlim_cur = lim;
        setrlimit(RLIMIT_AS, &r);
    }
    FILE *f = fopen("/proc/self/oom_score_adj", "w");
    if (f) { fputs("1000", f); fclose(f); }
}

int main(int argc, char **argv)
{
    double thresh_db = -30, hold = 2, seconds = 0, delay_ms = 0;
    const char *target = "t1", *ins = "system:capture_1,system:capture_2", *keep = NULL;
    int once = 0;
    long parent = 0;
    for (int i = 1; i < argc; i++) {
        const char *a = argv[i];
        const char *v = i + 1 < argc ? argv[i + 1] : NULL;
        if (!strcmp(a, "--thresh") && v) thresh_db = atof(argv[++i]);
        else if (!strcmp(a, "--target") && v) target = argv[++i];
        else if (!strcmp(a, "--hold") && v) hold = atof(argv[++i]);
        else if (!strcmp(a, "--in") && v) ins = argv[++i];
        else if (!strcmp(a, "--seconds") && v) seconds = atof(argv[++i]);
        else if (!strcmp(a, "--keep") && v) keep = argv[++i];
        else if (!strcmp(a, "--delay") && v) delay_ms = atof(argv[++i]);
        else if (!strcmp(a, "--dry-run")) dry = 1;
        else if (!strcmp(a, "--once")) once = 1;
        else if (!strcmp(a, "--version")) { puts("s4-thresh " VERSION); return 0; }
        else if (!strcmp(a, "--parent") && v) {
            char *end;
            parent = strtol(argv[++i], &end, 10);
            if (*end || parent <= 0) usage();
        } else if (!strcmp(a, "--rec-dest") && v) {
            int c, p;
            char extra;
            if (sscanf(argv[++i], "%d:%d%c", &c, &p, &extra) != 2 || c < 0 || c > 255 || p < 0 || p > 255) usage();
            rec_client = c;
            rec_port = p;
        } else usage();
    }
    if (!strcmp(target, "main")) note = 36;
    else if (target[0] == 't' && target[1] >= '1' && target[1] <= '4' && !target[2]) note = 36 + target[1] - '0';
    else usage();
    if (delay_ms > 0 && note == 36) { fprintf(stderr, "--delay needs a track target (t1-t4)\n"); return 2; }

    char srcs[MAXP][128];
    {
        char tmp[512];
        snprintf(tmp, sizeof tmp, "%s", ins);
        for (char *s = strtok(tmp, ","); s && nports < MAXP; s = strtok(NULL, ","))
            if (*s) snprintf(srcs[nports++], sizeof srcs[0], "%s", s);
    }
    if (!nports) usage();

    cap_memory(192);
    load();
    if (!dry) {
        load_alsa();
        if (A.open(&seq, "default", 1 /* OUTPUT */, 1 /* NONBLOCK */) < 0) { fprintf(stderr, "snd_seq_open failed\n"); return 1; }
        A.set_client_name(seq, "s4-thresh");
        seq_port = A.create_simple_port(seq, "out", 0x1 | 0x20, (1 << 1) | (1 << 20));
        if (seq_port < 0) { fprintf(stderr, "snd_seq_create_simple_port failed\n"); return 1; }
    }
    int status = 0;
    /* the exact name: JACK would rename a second copy, whose ports below would then be another copy's */
    client = J.client_open("s4-thresh", 0x01 | 0x02 /* JackNoStartServer | JackUseExactName */, &status);
    if (!client && (status & 0x04 /* JackNameNotUnique */)) {
        fprintf(stderr, "jack_client_open failed: another s4-thresh (or s4-thresh.py) is running\n");
        return 1;
    }
    if (!client) { fprintf(stderr, "jack_client_open failed (status %#x): is jackd running?\n", status); return 1; }
    sr = J.get_sample_rate(client);
    bs = J.get_buffer_size(client);
    thr = (float)pow(10, thresh_db / 20);
    quiet_frames = (long)(hold * sr);
    for (int p = 0; p < nports; p++) {
        char name[16];
        snprintf(name, sizeof name, "in_%d", p + 1);
        in_port[p] = J.port_register(client, name, "32 bit float mono audio", 0x1, 0);
    }
    if (delay_ms > 0) {
        dp = ((long)lround(delay_ms * sr / 1000) + bs - 1) / bs;
        for (int p = 0; p < nports; p++) {
            char name[16];
            snprintf(name, sizeof name, "out_%d", p + 1);
            out_port[p] = J.port_register(client, name, "32 bit float mono audio", 0x2, 0);
            dring[p] = calloc((size_t)(dp * bs), sizeof(float));
        }
    }
    if (keep) {
        ring_n = (long)bs * ((sr + bs - 1) / bs);
        post_n = 20L * sr;
        for (int p = 0; p < nports; p++) {
            ring[p] = calloc((size_t)ring_n, sizeof(float));
            post[p] = calloc((size_t)post_n, sizeof(float));
        }
    }
    J.set_process_callback(client, process, NULL);
    J.set_xrun_callback(client, on_xrun, NULL);
    signal(SIGINT, on_signal);
    signal(SIGTERM, on_signal);
    signal(SIGHUP, on_signal);
    /* when ssh without a terminal drops, nothing sends SIGHUP; the next fflush gets SIGPIPE, which would kill it
     * before the swaps are put back and a running take is stopped */
    signal(SIGPIPE, on_signal);
    /* --parent: SIGTERM when the parent ends (MIDI feedback killed hard, say), so the cleanup below still runs.
     * The check after it catches a parent that ended before the request. */
    if (parent) {
        prctl(PR_SET_PDEATHSIG, SIGTERM);
        if (getppid() != (pid_t)parent) stop_now = 1;
    }
    /* stopped already (the parent has gone, or a signal): leave JACK's connections and the track alone */
    if (stop_now) { fprintf(stderr, "stopped before it started listening\n"); J.client_close(client); return 0; }
    if (J.activate(client)) { fprintf(stderr, "jack_activate failed\n"); return 1; }
    for (int p = 0; p < nports; p++) {
        char dst[32];
        snprintf(dst, sizeof dst, "s4-thresh:in_%d", p + 1);
        if (J.connect(client, srcs[p], dst)) fprintf(stderr, "could not connect %s\n", srcs[p]);
    }

    /* --delay: swap each input's connections to the target track for the delayed copy's */
    struct { int p; char dst[128]; } swaps[16];
    int nswaps = 0;
    if (dp) {
        char track[16];
        snprintf(track, sizeof track, "track%c:", target[1]);
        for (int p = 0; p < nports; p++) {
            void *port = J.port_by_name(client, srcs[p]);
            const char **c = port ? J.port_get_all_connections(client, port) : NULL;
            for (int k = 0; c && c[k] && nswaps < 16; k++)
                if (!strncmp(c[k], track, strlen(track))) {
                    swaps[nswaps].p = p;
                    snprintf(swaps[nswaps].dst, sizeof swaps[0].dst, "%s", c[k]);
                    nswaps++;
                }
            if (c) J.free(c);
        }
        for (int k = 0; k < nswaps; k++) {
            char out[32];
            snprintf(out, sizeof out, "s4-thresh:out_%d", swaps[k].p + 1);
            J.disconnect(client, srcs[swaps[k].p], swaps[k].dst);
            J.connect(client, out, swaps[k].dst);
            printf("pre-roll: %s now hears %s %ld periods (%.1f ms) late; if this is killed hard, reconnect them"
                   " with jack_connect %s %s\n", swaps[k].dst, srcs[swaps[k].p], dp, dp * bs * 1000.0 / sr,
                   srcs[swaps[k].p], swaps[k].dst);
            fflush(stdout);  /* at once: MIDI feedback reads these to put the input back if this dies hard */
        }
        if (!nswaps) fprintf(stderr, "pre-roll: none of %s feeds %.*s, so nothing is delayed\n", ins,
                             (int)strlen(track) - 1, track);
    }
    printf("listening to %s at %u Hz, %u frames; threshold %g dB -> REC %s%s\n", ins, sr, bs, thresh_db, target,
           dry ? " (dry run)" : "");
    fflush(stdout);

    double t_end = seconds > 0 ? now_s() + seconds : 0;
    int seen_start = 0, seen_stop = 0, take_no = 1;
    while (!stop_now && (!t_end || now_s() < t_end)) {
        struct timespec ts = {0, 2000000};
        nanosleep(&ts, NULL);
        int s = atomic_load(&ev_start), e = atomic_load(&ev_stop);
        if (s != seen_start) {
            seen_start = s;
            uint32_t f = atomic_load(&fired_at), t = atomic_load(&sent_at);
            printf("start: REC %s%s, sent %.2f ms after the period that crossed began\n", target,
                   dry ? " (not sent: dry run)" : "", (double)(uint32_t)(t - f) * 1000 / sr);
            fflush(stdout);
        }
        if (e != seen_stop) {
            seen_stop = e;
            printf("stop: REC %s%s\n", target, dry ? " (not sent: dry run)" : "");
            fflush(stdout);  /* before the cleanup: MIDI feedback reads it to know the take has ended */
            if (keep && atomic_load(&keeping) == 2) {
                write_keep(keep, take_no++);
                ring_pos = 0;
                atomic_store(&keeping, 0);
                if (once) break;
                armed = 1;         /* the callback reads it next period */
            } else if (once) break;
            fflush(stdout);
        }
        if (atomic_load(&send_err)) { fprintf(stderr, "a REC note could not be sent\n"); atomic_store(&send_err, 0); }
    }
    /* put the track's own input back first */
    for (int k = 0; k < nswaps; k++) {
        char out[32];
        snprintf(out, sizeof out, "s4-thresh:out_%d", swaps[k].p + 1);
        J.disconnect(client, out, swaps[k].dst);
        J.connect(client, srcs[swaps[k].p], swaps[k].dst);
    }
    J.deactivate(client);
    J.client_close(client);
    if (taking && !dry) { tap(1); tap(0); printf("stop: REC %s, at exit\n", target); fflush(stdout); }
    if (keep && atomic_load(&keeping) == 1) { write_keep(keep, take_no); printf("(the take was still running)\n"); }
    printf("callbacks %ld, mean %.1f us, max %.1f us (period %.0f us), xruns %d, loudest %.1f dB\n", t_n,
           t_n ? t_sum / t_n * 1e6 : 0, t_max * 1e6, bs * 1e6 / sr, atomic_load(&xruns),
           20 * log10(peak_all > 1e-9 ? peak_all : 1e-9));
    return 0;
}
