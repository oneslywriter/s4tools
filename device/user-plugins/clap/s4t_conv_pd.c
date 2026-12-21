/* S4T IR*, as Pd plugins: the convolution reverb of conv_engine.h as a Pd external, s4t_<slug>~ (s4t_irhall~ and so
 * on), which each reverb's patch (written by build_clap.py) runs between adc~ and dac~ and feeds with its knobs.
 *
 * Why Pd and not CLAP: the S-4 (OS 2.2.0) never connects a CLAP plugin's knobs (device/user-plugins/README.md), but
 * a Pd patch's knobs work: the S-4 shows them by name, its own knobs and its modulators move them, MIDI CCs reach
 * them (s4tools' Live sends them) and a project stores them. The app's libpd loads a compiled external from the
 * patch's folder, so the same engine runs behind a patch.
 *
 * Messages: "knob INDEX VALUE", INDEX counting from 0 in the order of KN below (build_clap.py's conv_knobs declares
 * them to the S-4 in that order). Mix, Pre, LoCut, HiCut, Width and Level act at once. Decay, Size, Bright, Dark,
 * Attack, Early and Reverse change the IR: a worker thread builds the new one (25-330 ms on the S-4) and
 * hands it over, and the old IR rings out what it holds (cfx_offer in conv_engine.h).
 *
 * The start: settings.txt in the plugin's folder gives every knob's starting value and the engine's settings. The
 * S-4 sends a project's stored knob values just after it makes the plugin, and every knob at its minimum (or 0) on
 * a fresh pick. So, as the pack's plugins do, the values of the 50 ms from the first one are held: if each is at its
 * minimum or 0, they are dropped and settings.txt's values stay; otherwise they apply. The 50 ms are counted in
 * the audio played (as the pack's [delay 50] counts them), and px_perform ends the hold, on the thread the knob values
 * come on: on time, whatever the worker is doing. The first IR is built from settings.txt at once, and again if the
 * project's values change it.
 *
 * Threads: the S-4 runs the patch on its track's audio thread (jack_trackN, SCHED_FIFO) and makes it on its GUI
 * thread. The knob values come on the audio thread too, between its 64-sample ticks (Pd never runs px_knob and
 * px_perform at once). The audio thread only does arithmetic and swaps pointers; the worker (SCHED_OTHER, set
 * explicitly) builds IRs, frees replaced ones and writes the log, /tmp/<NAME>.log (log = on; up to LOG_MAX bytes
 * from each copy). With nothing to do the worker sleeps IDLE_S at a time, and a change of an IR knob wakes it at
 * once.
 *
 * The output has a soft limit (soft_limit): the dry at full level up to Mix 0.5 with the wet added, Level up to
 * +12 dB, and a held note on a frequency where the IR rings over its average can all pass full scale.
 */
#include "s4pd.h"
#include "conv_engine.h"

#include <dlfcn.h>
#include <errno.h>
#include <pthread.h>
#include <sched.h>
#include <semaphore.h>
#include <stdarg.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>

#ifndef CONV_SLUG
#define CONV_SLUG conv
#endif
#define STR2(x) #x
#define STR(x) STR2(x)
#define CAT3(a, b, c) a##b##c
#define SETUP_FN(s) CAT3(s4t_, s, _tilde_setup)
#define CLASSNAME "s4t_" STR(CONV_SLUG) "~"

#define HOLD_S 0.05    /* the start's values are held for this much audio from the first one */
#define HOLD_MAX_S 1.5 /* with no value in this much audio, there's nothing to hold */
#define LIM_KNEE 0.9f  /* the output's soft limit is linear up to here (-0.9 dBFS) */
#define SETTLE_S 0.1   /* an IR knob is rebuilt once it has been still this long */
#define EVERY_S 0.35   /* or this long after it started moving, while it keeps moving */
#define REPORTS 20
#define BUSY_S 0.02    /* the worker's sleep while something is under way */
#define IDLE_S 0.25    /* and while nothing is */
#define LOG_MAX (1 << 20) /* bytes of log from each copy; a longer file is started afresh when a copy is made */

/* The first ten are the ones a CC reaches in the SPACE slot (CC 110-119; 120 and up are channel-mode messages). */
enum { K_MIX, K_DECAY, K_PRE, K_SIZE, K_BRIGHT, K_DARK, K_LOWCUT, K_HIGHCUT, K_WIDTH, K_LEVEL, K_ATTACK, K_EARLY,
       K_REVERSE, NK };
/* the knobs: label (as build_clap.py declares it), minimum (what a fresh pick sends), and whether a change makes a
 * new IR */
static const struct {
    const char *label;
    double min;
    int rebuild;
} KN[NK] = {
    {"Mix", 0, 0},   {"Decay", 0.1, 1}, {"Pre", 0, 0},     {"Size", 0, 1},  {"Bright", 200, 1},
    {"Dark", 100, 1}, {"LoCut", 20, 0},  {"HiCut", 1000, 0}, {"Width", 0, 0}, {"Level", -24, 0},
    {"Attack", 0, 1}, {"Early", 0, 1},   {"Reverse", 0, 1},
};

static double conf_knob(const conv_conf_t *c, int k) {
    switch (k) {
    case K_MIX: return c->mix;
    case K_DECAY: return c->decay;
    case K_PRE: return c->predelay;
    case K_SIZE: return c->size;
    case K_BRIGHT: return c->bright;
    case K_DARK: return c->dark;
    case K_LOWCUT: return c->lowcut;
    case K_HIGHCUT: return c->highcut;
    case K_WIDTH: return c->width;
    case K_ATTACK: return c->attack;
    case K_EARLY: return c->early;
    case K_REVERSE: return c->reverse;
    case K_LEVEL: return c->level;
    }
    return 0;
}

static void conf_set_knob(conv_conf_t *c, int k, double v) {
    switch (k) {
    case K_MIX: c->mix = v; break;
    case K_DECAY: c->decay = v; break;
    case K_PRE: c->predelay = v; break;
    case K_SIZE: c->size = v; break;
    case K_BRIGHT: c->bright = v; break;
    case K_DARK: c->dark = v; break;
    case K_LOWCUT: c->lowcut = v; break;
    case K_HIGHCUT: c->highcut = v; break;
    case K_WIDTH: c->width = v; break;
    case K_ATTACK: c->attack = v; break;
    case K_EARLY: c->early = v; break;
    case K_REVERSE: c->reverse = v >= 0.5; break;
    case K_LEVEL: c->level = v; break;
    }
}

typedef struct {
    t_object obj;
    char pad[64];                 /* room, in case Pd's t_object is larger than s4pd.h's */
    t_float f;                    /* the main signal inlet's float */
    int id;
    char dir[1024], name[128], log[1200];
    long logged_bytes;            /* written to the log by this copy (worker; GUI thread before and after it) */
    conv_conf_t conf;             /* settings.txt */
    double sr;
    cfx_t fx;
    /* knobs, from whichever thread sends them */
    double inst[NK];              /* (atomic) the knobs that act at once, for the audio thread */
    uint32_t dirty;               /* (atomic) which of them changed */
    double want[NK];              /* (atomic) the IR knobs, for the worker */
    uint32_t gen;                 /* (atomic) bumped by each change of an IR knob */
    double changed_at;            /* (atomic) when, on the monotonic clock */
    int holding;                  /* (atomic) the start's values are being held */
    /* the hold, on Pd's thread (px_knob, px_perform); the worker reads it for the log once hold_done is 1 */
    int hold_seen;                /* the first knob value has come */
    uint64_t hold_from;           /* frames played when it came */
    uint64_t hold_len, hold_max;  /* HOLD_S and HOLD_MAX_S in frames */
    int hold_done;                /* (atomic) 1: the hold has ended, the worker is to log it; 2: logged */
    int hold_n, hold_trivial;     /* how many values were held; whether each was a minimum or 0 */
    double held[NK];
    int has[NK];
    int rev_inv;                  /* the object's argument 1: Reverse's knob runs ON, OFF (its position 0 is ON) */
    /* the worker */
    pthread_t th;
    int th_ok, stop;
    sem_t wake;                   /* posted by a change of an IR knob, and to stop */
    int wake_ok;
    /* timing, from the audio thread to the worker's log */
    double t_sum, c_sum, t_max;
    uint64_t calls, frames, rep_frames, next_rep;
    uint32_t reps, max_n;
    int ready;                    /* (atomic) rep holds a report for the worker */
    struct {
        double secs, avg_us, cpu_us, max_us, per_us;
        uint64_t calls;
        uint32_t max_n;
    } rep;
    int msg_seen;                 /* (atomic) 1: msg_thread names the thread the first knob value came on */
    char msg_thread[16];
    double logged[NK];            /* the knob values last written to the log */
    int first;                    /* (atomic) 1: the first call's thread is in first_* */
    int first_core, first_policy, first_prio;
    char first_thread[16];
} t_conv;

static t_class *g_class;
static int g_ids;

static double mono_s(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec + ts.tv_nsec * 1e-9;
}
static double cpu_us(void) {
    struct timespec ts;
    clock_gettime(CLOCK_THREAD_CPUTIME_ID, &ts);
    return ts.tv_sec * 1e6 + ts.tv_nsec * 1e-3;
}

static void flog(t_conv *x, const char *fmt, ...) {
    if (!x->log[0] || x->logged_bytes > LOG_MAX)
        return;
    FILE *f = fopen(x->log, "a");
    if (!f)
        return;
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    int n = fprintf(f, "%ld.%03ld #%d ", (long)ts.tv_sec, ts.tv_nsec / 1000000, x->id);
    va_list ap;
    va_start(ap, fmt);
    n += vfprintf(f, fmt, ap);
    va_end(ap);
    fputc('\n', f);
    x->logged_bytes += n + 1;
    if (x->logged_bytes > LOG_MAX)
        fprintf(f, "#%d the log is full: nothing more from this copy\n", x->id);
    fclose(f);
}

/* ---- knobs ---- */
static void knob_apply(t_conv *x, int k, double v) {
    if (k == K_EARLY)
        v = floor(v + 0.5);
    if (k == K_REVERSE) /* the knob's position, rounded down as the S-4's screen shows it, then on or off */
        v = (v >= 0.999) != x->rev_inv;
    if (KN[k].rebuild) {
        double cur;
        __atomic_load(&x->want[k], &cur, __ATOMIC_RELAXED);
        if (fabs(cur - v) < 1e-6 * (1 + fabs(v))) /* the same: Pd's floats have 24 bits, settings.txt's 53 */
            return;
        __atomic_store(&x->want[k], &v, __ATOMIC_RELAXED);
        double t = mono_s();
        __atomic_store(&x->changed_at, &t, __ATOMIC_RELAXED);
        __atomic_add_fetch(&x->gen, 1, __ATOMIC_RELEASE);
        if (x->wake_ok)
            sem_post(&x->wake); /* the worker may be in its idle sleep (a futex wake: no lock, no allocation) */
    } else {
        __atomic_store(&x->inst[k], &v, __ATOMIC_RELAXED);
        __atomic_or_fetch(&x->dirty, 1u << k, __ATOMIC_RELEASE);
    }
}

static void px_knob(t_conv *x, t_floatarg fk, t_floatarg fv) {
    const int k = (int)fk;
    if (k < 0 || k >= NK)
        return;
    int none = 0;
    if (!__atomic_load_n(&x->msg_seen, __ATOMIC_RELAXED) &&
        __atomic_compare_exchange_n(&x->msg_seen, &none, 2, 0, __ATOMIC_ACQ_REL, __ATOMIC_RELAXED)) {
        pthread_getname_np(pthread_self(), x->msg_thread, sizeof x->msg_thread);
        __atomic_store_n(&x->msg_seen, 1, __ATOMIC_RELEASE);
    }
    if (__atomic_load_n(&x->holding, __ATOMIC_RELAXED)) {
        if (!x->hold_seen) {
            x->hold_seen = 1;
            x->hold_from = x->frames;
        }
        x->held[k] = fv;
        x->has[k] = 1;
        return;
    }
    knob_apply(x, k, fv);
}

/* the start's values: dropped if each is at its minimum or 0 (a fresh pick, a pick saved untouched and loaded
 * again, or a swap: each sends every knob its minimum, or 0 where the range crosses 0, measured 2026-12-16), applied
 * otherwise, so a project that stores knobs at settings.txt's values (as Build does) plays them. They are the knobs'
 * positions as the S-4 sent them (Reverse's turned into on or off by knob_apply).
 * px_perform calls it once HOLD_S of audio has played since the first value (HOLD_MAX_S with none), on the thread the
 * knob values come on, so it neither sleeps, locks, allocates nor writes the log (the worker logs it: hold_log).
 * Until 2026-12-19 the worker ended the hold, between IR builds: a knob turned while it built the first IR (IRVAST:
 * 0.3 s) was held with a fresh pick's minimums, and then all of them applied as a project's values (HiCut 1 kHz,
 * Decay 0.1 s, Width 0...; pdtest's minimums also Level -24 dB). */
static void hold_end(t_conv *x) {
    int n = 0, trivial = 1;
    for (int k = 0; k < NK; k++)
        if (x->has[k]) {
            n++;
            if (!(fabs(x->held[k] - KN[k].min) < 1e-4 || fabs(x->held[k]) < 1e-4))
                trivial = 0;
        }
    __atomic_store_n(&x->holding, 0, __ATOMIC_RELEASE);
    if (n && !trivial)
        for (int k = 0; k < NK; k++)
            if (x->has[k])
                knob_apply(x, k, x->held[k]);
    x->hold_n = n;
    x->hold_trivial = trivial;
    __atomic_store_n(&x->hold_done, 1, __ATOMIC_RELEASE);
}

/* the worker's log line for the hold's end */
static void hold_log(t_conv *x) {
    char seen[600] = "";
    for (int k = 0; k < NK; k++) {
        if (!x->has[k])
            continue;
        const double v = x->held[k];
        /* Reverse as on or off (1 reversed), as the knob log has it, not as the knob's position */
        const double shown = k == K_REVERSE ? (double)((v >= 0.999) != x->rev_inv) : v;
        snprintf(seen + strlen(seen), sizeof seen - strlen(seen), " %s %.4g", KN[k].label, shown);
    }
    if (!x->hold_n)
        flog(x, "no knob values in the first %.1f s: settings.txt's values", HOLD_MAX_S);
    else if (x->hold_trivial)
        flog(x, "the first %.0f ms gave each knob its minimum or 0 (a fresh pick): settings.txt's values stay.%s",
             HOLD_S * 1000, seen);
    else
        flog(x, "the project's knob values (applied):%s", seen);
}

/* ---- the worker: builds IRs, frees replaced ones, writes the log ---- */
static void *worker(void *arg) {
    t_conv *x = arg;
    pthread_setname_np(pthread_self(), STR(CONV_SLUG) "_wk"); /* irhall_wk: its own name in /proc, for timing */
    setpriority(PRIO_PROCESS, (id_t)syscall(SYS_gettid), 5);
    const int synth = !strcmp(x->conf.ir, "synth");
    uint32_t built = __atomic_load_n(&x->gen, __ATOMIC_ACQUIRE) - 1; /* not built yet */
    double since = 0, last_knoblog = 0;
    int first = 1;
    for (int k = 0; k < NK; k++)
        x->logged[k] = conf_knob(&x->conf, k);
    while (!__atomic_load_n(&x->stop, __ATOMIC_ACQUIRE)) {
        if (__atomic_load_n(&x->hold_done, __ATOMIC_ACQUIRE) == 1) {
            hold_log(x);
            __atomic_store_n(&x->hold_done, 2, __ATOMIC_RELEASE);
        }
        cv_built_t *old = cfx_take_old(&x->fx);
        if (old) {
            flog(x, "the replaced IR has rung out (%u hand-overs so far)", x->fx.swaps);
            cv_destroy(old);
        }
        if (__atomic_load_n(&x->first, __ATOMIC_ACQUIRE) == 1) {
            flog(x, "first audio call: thread %s, core %d, policy %s, priority %d", x->first_thread, x->first_core,
                 x->first_policy == SCHED_FIFO ? "FIFO" : x->first_policy == SCHED_RR ? "RR" : "other", x->first_prio);
            __atomic_store_n(&x->first, 2, __ATOMIC_RELEASE);
        }
        if (__atomic_load_n(&x->msg_seen, __ATOMIC_ACQUIRE) == 1) {
            flog(x, "knob values arrive on thread %s", x->msg_thread);
            __atomic_store_n(&x->msg_seen, 3, __ATOMIC_RELEASE);
        }
        if (__atomic_load_n(&x->hold_done, __ATOMIC_ACQUIRE) == 2 && mono_s() - last_knoblog >= 0.5) {
            char moved[400] = "";
            for (int k = 0; k < NK; k++) {
                double v;
                if (KN[k].rebuild)
                    __atomic_load(&x->want[k], &v, __ATOMIC_RELAXED);
                else
                    __atomic_load(&x->inst[k], &v, __ATOMIC_RELAXED);
                if (fabs(v - x->logged[k]) >= 1e-6 * (1 + fabs(v))) {
                    snprintf(moved + strlen(moved), sizeof moved - strlen(moved), " %s %.4g", KN[k].label, v);
                    x->logged[k] = v;
                }
            }
            if (moved[0])
                flog(x, "knobs:%s", moved);
            last_knoblog = mono_s();
        }
        if (__atomic_load_n(&x->ready, __ATOMIC_ACQUIRE)) {
            flog(x, "t %.0f s: %llu calls of up to %u frames: %.1f us on average = %.2f%% of one core (its thread's "
                    "CPU time: %.1f us = %.2f%%), slowest %.1f us",
                 x->rep.secs, (unsigned long long)x->rep.calls, x->rep.max_n, x->rep.avg_us,
                 x->rep.avg_us / x->rep.per_us * 100, x->rep.cpu_us, x->rep.cpu_us / x->rep.per_us * 100,
                 x->rep.max_us);
            __atomic_store_n(&x->ready, 0, __ATOMIC_RELEASE);
        }
        const uint32_t g = __atomic_load_n(&x->gen, __ATOMIC_ACQUIRE);
        if (g != built && !first && !synth) { /* an IR from a WAV file: the IR knobs don't change it */
            flog(x, "ir = %s: Decay, Size, Bright, Dark, Attack, Early and Reverse change only a made IR", x->conf.ir);
            built = g;
        }
        if (g != built && !cfx_busy(&x->fx)) {
            double t = mono_s();
            double ch;
            __atomic_load(&x->changed_at, &ch, __ATOMIC_RELAXED);
            if (!since)
                since = t;
            if (first || t - ch >= SETTLE_S || t - since >= EVERY_S) {
                conv_conf_t c = x->conf;
                for (int k = 0; k < NK; k++)
                    if (KN[k].rebuild) {
                        double v;
                        __atomic_load(&x->want[k], &v, __ATOMIC_RELAXED);
                        conf_set_knob(&c, k, v);
                    }
                conf_clamp(&c);
                char err[300];
                const double t1 = mono_s();
                cv_built_t *b = cv_make(&c, x->dir, x->sr, err, sizeof err);
                const double ms = (mono_s() - t1) * 1000;
                if (!b)
                    flog(x, "couldn't make the IR: %s", err);
                else if (!cfx_offer(&x->fx, b)) {
                    flog(x, "the effect hadn't taken the last IR: dropped this one");
                    cv_destroy(b);
                } else
                    flog(x, "%s IR (decay %.2f s, size %.0f ms, bright %.0f, dark %.0f, attack %.3f s, early %.0f, "
                            "reverse %d): %s; built in %.0f ms",
                         first ? "first" : "new", c.decay, c.size, c.bright, c.dark, c.attack, c.early, c.reverse,
                         b->info, ms);
                built = g;
                since = 0;
                first = 0;
            }
        }
        /* sleep: briefly while the first IR is due or anything is under way, else until IDLE_S or a knob */
        double s = first ? 0.002 : IDLE_S;
        if (!first && (__atomic_load_n(&x->holding, __ATOMIC_ACQUIRE) ||
                       __atomic_load_n(&x->hold_done, __ATOMIC_ACQUIRE) == 1 || cfx_busy(&x->fx) ||
                       __atomic_load_n(&x->gen, __ATOMIC_ACQUIRE) != built ||
                       __atomic_load_n(&x->first, __ATOMIC_ACQUIRE) == 1 ||
                       __atomic_load_n(&x->msg_seen, __ATOMIC_ACQUIRE) == 1 || since))
            s = BUSY_S;
        if (x->wake_ok) {
            struct timespec until;
            clock_gettime(CLOCK_MONOTONIC, &until);
            until.tv_nsec += (long)(s * 1e9);
            until.tv_sec += until.tv_nsec / 1000000000;
            until.tv_nsec %= 1000000000;
            while (sem_clockwait(&x->wake, CLOCK_MONOTONIC, &until) && errno == EINTR) {
            }
            while (!sem_trywait(&x->wake)) { /* one pass serves every post so far */
            }
        } else {
            struct timespec ts = {0, (long)(s * 1e9)};
            nanosleep(&ts, NULL);
        }
    }
    return NULL;
}

/* ---- audio ---- */
#if defined(__aarch64__)
static inline uint64_t ftz_on(void) {
    uint64_t old;
    __asm__ volatile("mrs %0, fpcr" : "=r"(old));
    __asm__ volatile("msr fpcr, %0" ::"r"(old | (1ull << 24)));
    return old;
}
static inline void ftz_off(uint64_t old) { __asm__ volatile("msr fpcr, %0" ::"r"(old)); }
#else
static inline uint64_t ftz_on(void) { return 0; }
static inline void ftz_off(uint64_t old) { (void)old; }
#endif

/* Linear up to LIM_KNEE, then bending smoothly (slope 1 at the knee) toward full scale, which it never reaches:
 * 1.0 comes out at 0.95, 2.0 (+6 dBFS) at 0.99. */
static inline float soft_limit(float y) {
    const float a = fabsf(y);
    if (!(a > LIM_KNEE))
        return y;
    const float t = (a - LIM_KNEE) * (1.0f / (1.0f - LIM_KNEE));
    const float r = LIM_KNEE + (1.0f - LIM_KNEE) * t / (1.0f + t);
    return y < 0 ? -r : r;
}

static void apply_dirty(t_conv *x) {
    const uint32_t d = __atomic_exchange_n(&x->dirty, 0, __ATOMIC_ACQUIRE);
    for (int k = 0; d && k < NK; k++)
        if (d & (1u << k)) {
            double v;
            __atomic_load(&x->inst[k], &v, __ATOMIC_RELAXED);
            switch (k) {
            case K_MIX: cfx_set_mix(&x->fx, v); break;
            case K_PRE: cfx_set_pre(&x->fx, v); break;
            case K_LOWCUT: cfx_set_lowcut(&x->fx, v); break;
            case K_HIGHCUT: cfx_set_highcut(&x->fx, v); break;
            case K_WIDTH: cfx_set_width(&x->fx, v); break;
            case K_LEVEL: cfx_set_level(&x->fx, v); break;
            }
        }
}

static t_int *px_perform(t_int *w) {
    t_conv *x = (t_conv *)w[1];
    const t_sample *il = (t_sample *)w[2], *ir = (t_sample *)w[3];
    t_sample *ol = (t_sample *)w[4], *orr = (t_sample *)w[5];
    const int n = (int)w[6];
    const int timed = x->conf.timing; /* off: no clock reads (one is a system call) */
    struct timespec ts;
    double t0 = 0, c0 = 0;
    if (timed) {
        clock_gettime(CLOCK_MONOTONIC, &ts);
        t0 = ts.tv_sec * 1e6 + ts.tv_nsec * 1e-3, c0 = cpu_us();
    }
    if (__atomic_load_n(&x->holding, __ATOMIC_RELAXED) &&
        (x->hold_seen ? x->frames - x->hold_from >= x->hold_len : x->frames >= x->hold_max))
        hold_end(x);
    const uint64_t fpcr = ftz_on();
    apply_dirty(x);
    cfx_process(&x->fx, il, ir, ol, orr, n);
    for (int i = 0; i < n; i++) {
        ol[i] = soft_limit(ol[i]);
        orr[i] = soft_limit(orr[i]);
    }
    ftz_off(fpcr);
    if (timed) {
        clock_gettime(CLOCK_MONOTONIC, &ts);
        const double dt = ts.tv_sec * 1e6 + ts.tv_nsec * 1e-3 - t0;
        x->c_sum += cpu_us() - c0;
        x->t_sum += dt;
        if (dt > x->t_max)
            x->t_max = dt;
    }
    if ((uint32_t)n > x->max_n)
        x->max_n = n;
    x->calls++;
    x->frames += n;
    x->rep_frames += n;
    if (!__atomic_load_n(&x->first, __ATOMIC_RELAXED)) {
        struct sched_param sp = {0};
        x->first_policy = sched_getscheduler(0);
        sched_getparam(0, &sp);
        x->first_prio = sp.sched_priority;
        x->first_core = sched_getcpu();
        pthread_getname_np(pthread_self(), x->first_thread, sizeof x->first_thread);
        __atomic_store_n(&x->first, 1, __ATOMIC_RELEASE);
    }
    if (timed && x->frames >= x->next_rep && x->reps < REPORTS && !__atomic_load_n(&x->ready, __ATOMIC_ACQUIRE)) {
        x->rep.secs = x->frames / x->sr;
        x->rep.calls = x->calls;
        x->rep.avg_us = x->t_sum / x->calls;
        x->rep.cpu_us = x->c_sum / x->calls;
        x->rep.max_us = x->t_max;
        x->rep.per_us = (double)x->rep_frames / x->calls / x->sr * 1e6;
        x->rep.max_n = x->max_n;
        x->reps++;
        x->next_rep += (uint64_t)(x->sr * (x->reps < 6 ? 10 : 60));
        x->t_sum = x->c_sum = x->t_max = 0;
        x->calls = x->rep_frames = 0;
        __atomic_store_n(&x->ready, 1, __ATOMIC_RELEASE);
    }
    return w + 7;
}

static void px_dsp(t_conv *x, t_signal **sp) {
    if (sp[0]->s_sr > 0 && fabs(sp[0]->s_sr - x->sr) > 0.5)
        flog(x, "Pd runs at %.0f Hz, not the %.0f Hz the effect was made for", sp[0]->s_sr, x->sr);
    dsp_add(px_perform, 6, x, sp[0]->s_vec, sp[1]->s_vec, sp[2]->s_vec, sp[3]->s_vec, (t_int)sp[0]->s_n);
}

/* ---- making and freeing ---- */
static void *px_new(t_floatarg rev_inv) {
    t_conv *x = (t_conv *)pd_new(g_class);
    x->id = __atomic_add_fetch(&g_ids, 1, __ATOMIC_RELAXED);
    x->rev_inv = rev_inv != 0;
    signalinlet_new(&x->obj, 0);
    outlet_new(&x->obj, gensym("signal"));
    outlet_new(&x->obj, gensym("signal"));

    /* the plugin's folder: the patch's, else the external's */
    t_symbol *d = canvas_getdir(canvas_getcurrent());
    if (d && d->s_name[0])
        snprintf(x->dir, sizeof x->dir, "%s", d->s_name);
    else {
        Dl_info info;
        if (dladdr((void *)&px_new, &info) && info.dli_fname) {
            snprintf(x->dir, sizeof x->dir, "%s", info.dli_fname);
            char *slash = strrchr(x->dir, '/');
            if (slash)
                *slash = 0;
        } else
            snprintf(x->dir, sizeof x->dir, ".");
    }
    const char *base = strrchr(x->dir, '/');
    snprintf(x->name, sizeof x->name, "%s", base ? base + 1 : x->dir);
    char *dot = strstr(x->name, ".torsoplugin");
    if (dot)
        *dot = 0;
    snprintf(x->log, sizeof x->log, "/tmp/%s.log", x->name);

    conf_defaults(&x->conf);
    char path[1200], bad[300];
    snprintf(path, sizeof path, "%s/settings.txt", x->dir);
    const int rc = conf_load(&x->conf, path, bad, sizeof bad);
    if (!x->conf.log)
        x->log[0] = 0;
    struct stat st;
    if (x->log[0] && !stat(x->log, &st) && st.st_size > LOG_MAX) { /* /tmp is in memory: start it afresh */
        FILE *f = fopen(x->log, "w");
        if (f)
            fclose(f);
    }
    x->sr = sys_getsr() > 0 ? sys_getsr() : 48000;
    flog(x, "%s (Pd) made. Folder %s%s", x->name, x->dir, x->rev_inv ? ". Reverse's knob runs ON, OFF" : "");
    if (rc < 0)
        flog(x, "no %s: the built-in settings", path);
    else if (rc > 0)
        flog(x, "settings.txt: couldn't use %s", bad);
    flog(x, "settings: ir %s, decay %.2f s, bright %.0f, dark %.0f, size %.0f ms, early %.0f, attack %.3f s, "
            "length %.2f, gain %.1f dB, reverse %d, normalize %d | mix %.2f, predelay %.0f ms, lowcut %.0f, "
            "highcut %.0f, width %.2f, level %.1f dB | partitions %d %d %d %d (%d), input %s, half %d",
         x->conf.ir, x->conf.decay, x->conf.bright, x->conf.dark, x->conf.size, x->conf.early, x->conf.attack,
         x->conf.length, x->conf.gain, x->conf.reverse, x->conf.normalize, x->conf.mix, x->conf.predelay,
         x->conf.lowcut, x->conf.highcut, x->conf.width, x->conf.level, x->conf.blocks[0],
         x->conf.nblocks > 1 ? x->conf.blocks[1] : 0, x->conf.nblocks > 2 ? x->conf.blocks[2] : 0,
         x->conf.nblocks > 3 ? x->conf.blocks[3] : 0, x->conf.nblocks, x->conf.mono_in ? "mono" : "stereo",
         x->conf.half);

    if (cfx_setup(&x->fx, &x->conf, x->sr))
        flog(x, "out of memory: the plugin passes the dry sound");
    for (int k = 0; k < NK; k++) {
        x->inst[k] = x->want[k] = conf_knob(&x->conf, k);
    }
    x->next_rep = (uint64_t)(x->sr * 10);
    x->hold_len = (uint64_t)(HOLD_S * x->sr);
    x->hold_max = (uint64_t)(HOLD_MAX_S * x->sr);
    x->holding = 1;

    x->wake_ok = !sem_init(&x->wake, 0, 0);
    pthread_attr_t at;
    pthread_attr_init(&at);
    pthread_attr_setinheritsched(&at, PTHREAD_EXPLICIT_SCHED);
    pthread_attr_setschedpolicy(&at, SCHED_OTHER);
    struct sched_param sp = {0};
    pthread_attr_setschedparam(&at, &sp);
    pthread_attr_setstacksize(&at, 256 * 1024);
    x->th_ok = !pthread_create(&x->th, &at, worker, x);
    pthread_attr_destroy(&at);
    if (!x->th_ok) {
        flog(x, "couldn't start the worker thread: the reverb stays silent");
        __atomic_store_n(&x->holding, 0, __ATOMIC_RELEASE);
    }
    return x;
}

static void px_free(t_conv *x) {
    if (x->th_ok) {
        __atomic_store_n(&x->stop, 1, __ATOMIC_RELEASE);
        if (x->wake_ok)
            sem_post(&x->wake);
        pthread_join(x->th, NULL);
    }
    if (x->wake_ok)
        sem_destroy(&x->wake);
    flog(x, "freed after %u hand-overs", x->fx.swaps);
    cfx_free(&x->fx);
}

__attribute__((visibility("default"))) void SETUP_FN(CONV_SLUG)(void) {
    if (sys_getfloatsize() != (int)sizeof(t_float)) {
        pd_error(0, CLASSNAME ": this Pd's floats aren't 32-bit; the plugin needs the S-4's single-precision Pd");
        return;
    }
    /* px_new takes the creation argument: Pd calls it with the arguments A_DEFFLOAT declares, through a cast as in
     * every external (by way of void (*)(void), which compilers allow) */
    g_class = class_new(gensym(CLASSNAME), (t_newmethod)(void (*)(void))px_new, (t_method)px_free, sizeof(t_conv),
                        CLASS_DEFAULT, A_DEFFLOAT, A_NULL);
    CLASS_MAINSIGNALIN(g_class, t_conv, f);
    class_addmethod(g_class, (t_method)px_dsp, gensym("dsp"), A_CANT, A_NULL);
    class_addmethod(g_class, (t_method)px_knob, gensym("knob"), A_FLOAT, A_FLOAT, A_NULL);
}
