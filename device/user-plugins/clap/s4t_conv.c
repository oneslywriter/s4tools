/* S4T IR*: convolution reverbs for the S-4, as CLAP plugins. One source, built once per example by build_clap.py
 * (-DCONV_SLUG=irhall -DCONV_TAG=IRHALL), each in its own .torsoplugin folder with a settings.txt.
 *
 * The DSP is in conv_engine.h. This file is the CLAP side: it reads settings.txt from the plugin's folder when
 * a copy is made, builds the IR and the convolver when the host activates it (the host's thread, not the audio
 * one), and runs the effect in process().
 *
 * Knobs: 1 Mix, 2 Pre-delay, 3 Low cut, 4 High cut, 5 Width. In S-4 OS 2.2.0 the host sends every knob as 0.0 in
 * every block whatever its position, so with "knobs = auto" (the default) the plugin keeps settings.txt's values
 * until a knob arrives with any other value, and follows the knobs from then on. "knobs = on" follows them
 * always, "knobs = off" never.
 *
 * Log: /tmp/<NAME>.log (log = on): the settings and what was built and how long it took. With timing = on, also
 * where process() first runs and, for the first minute every 10 s and after that every minute (20 reports in all),
 * the time it takes: on average and at most, in microseconds and as a share of the block's length. Those open a
 * file on the audio thread, which a finished plugin wouldn't do; they are there to measure the plugin in the app.
 */
#include <clap/clap.h>
#include <dlfcn.h>
#include <sched.h>
#include <stdarg.h>
#include <time.h>

#include "conv_engine.h"

#ifndef CONV_SLUG
#define CONV_SLUG conv
#endif
#ifndef CONV_TAG
#define CONV_TAG CONV
#endif
#define STR2(x) #x
#define STR(x) STR2(x)

#define NPARAMS 5
static const struct {
    const char *name, *unit;
    double min, max;
} P[NPARAMS] = {
    {"Mix", "", 0, 1},
    {"Pre-delay", "ms", 0, CV_MAXPRE_MS},
    {"Low cut", "Hz", 20, 1000},
    {"High cut", "Hz", 1000, 20000},
    {"Width", "", 0, 2},
};

static char g_dir[1024] = ".", g_name[128] = "S4T_" STR(CONV_TAG), g_log[1200];
static int g_instances;

static void flog(const char *fmt, ...) {
    if (!g_log[0])
        return;
    FILE *f = fopen(g_log, "a");
    if (!f)
        return;
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    fprintf(f, "%ld.%03ld ", (long)ts.tv_sec, ts.tv_nsec / 1000000);
    va_list ap;
    va_start(ap, fmt);
    vfprintf(f, fmt, ap);
    va_end(ap);
    fputc('\n', f);
    fclose(f);
}

static double now_us(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec * 1e6 + ts.tv_nsec * 1e-3;
}

/* The audio thread's own CPU time: unlike the clock, it leaves out time other threads took from it. */
static double cpu_us(void) {
    struct timespec ts;
    clock_gettime(CLOCK_THREAD_CPUTIME_ID, &ts);
    return ts.tv_sec * 1e6 + ts.tv_nsec * 1e-3;
}

typedef struct {
    clap_plugin_t plugin;
    const clap_host_t *host;
    int idx;
    conv_conf_t conf;
    cfx_t fx;
    int active;
    double sr;
    double value[NPARAMS];
    int live;                 /* following the knobs */
    /* timing */
    double t_sum, t_max, c_sum;
    int cpu_seen;
    uint64_t t_frames, t_calls, frames, next_report;
    uint32_t reports, max_block;
} conv_plugin_t;

static void apply(conv_plugin_t *s, int id, double v) {
    if (id < 0 || id >= NPARAMS)
        return;
    v = cv_clamp(v, P[id].min, P[id].max);
    s->value[id] = v;
    if (!s->active)
        return;
    switch (id) {
    case 0: cfx_set_mix(&s->fx, v); break;
    case 1: cfx_set_pre(&s->fx, v); break;
    case 2: cfx_set_lowcut(&s->fx, v); break;
    case 3: cfx_set_highcut(&s->fx, v); break;
    case 4: cfx_set_width(&s->fx, v); break;
    }
}

static void handle_event(conv_plugin_t *s, const clap_event_header_t *h) {
    if (h->space_id != CLAP_CORE_EVENT_SPACE_ID || h->type != CLAP_EVENT_PARAM_VALUE)
        return;
    const clap_event_param_value_t *e = (const void *)h;
    if (s->conf.knobs == 0)
        return;
    if (s->conf.knobs == 2 && !s->live) {
        if (e->value == 0.0)
            return;
        s->live = 1;
        flog("#%d a knob sent %.4f: following the knobs from now on", s->idx, e->value);
    }
    apply(s, (int)e->param_id, e->value);
}

/* ---- params ---- */
static uint32_t params_count(const clap_plugin_t *p) { (void)p; return NPARAMS; }

static bool params_get_info(const clap_plugin_t *p, uint32_t i, clap_param_info_t *info) {
    conv_plugin_t *s = p->plugin_data;
    if (i >= NPARAMS)
        return false;
    memset(info, 0, sizeof *info);
    info->id = i;
    info->flags = CLAP_PARAM_IS_AUTOMATABLE;
    snprintf(info->name, sizeof info->name, "%s", P[i].name);
    info->min_value = P[i].min;
    info->max_value = P[i].max;
    info->default_value = s->value[i];
    return true;
}

static bool params_get_value(const clap_plugin_t *p, clap_id id, double *v) {
    if (id >= NPARAMS)
        return false;
    *v = ((conv_plugin_t *)p->plugin_data)->value[id];
    return true;
}

static bool params_value_to_text(const clap_plugin_t *p, clap_id id, double v, char *out, uint32_t size) {
    (void)p;
    if (id >= NPARAMS)
        return false;
    if (id == 0)
        snprintf(out, size, "%.0f%%", v * 100);
    else if (id == 4)
        snprintf(out, size, "%.2f", v);
    else
        snprintf(out, size, "%.0f %s", v, P[id].unit);
    return true;
}

static bool params_text_to_value(const clap_plugin_t *p, clap_id id, const char *text, double *v) {
    (void)p;
    if (id >= NPARAMS)
        return false;
    *v = atof(text) / (id == 0 && strchr(text, '%') ? 100.0 : 1.0);
    return true;
}

static void params_flush(const clap_plugin_t *p, const clap_input_events_t *in, const clap_output_events_t *out) {
    (void)out;
    conv_plugin_t *s = p->plugin_data;
    const uint32_t n = in->size(in);
    for (uint32_t i = 0; i < n; i++)
        handle_event(s, in->get(in, i));
}

static const clap_plugin_params_t s_params = {params_count, params_get_info, params_get_value, params_value_to_text,
                                              params_text_to_value, params_flush};

/* ---- audio ports: one stereo in, one stereo out ---- */
static uint32_t ports_count(const clap_plugin_t *p, bool is_input) { (void)p; (void)is_input; return 1; }

static bool ports_get(const clap_plugin_t *p, uint32_t i, bool is_input, clap_audio_port_info_t *info) {
    (void)p;
    if (i)
        return false;
    memset(info, 0, sizeof *info);
    info->id = 0;
    snprintf(info->name, sizeof info->name, "%s", is_input ? "In" : "Out");
    info->flags = CLAP_AUDIO_PORT_IS_MAIN;
    info->channel_count = 2;
    info->port_type = CLAP_PORT_STEREO;
    info->in_place_pair = 0;
    return true;
}

static const clap_plugin_audio_ports_t s_ports = {ports_count, ports_get};

/* ---- plugin ---- */
static bool plugin_init(const clap_plugin_t *p) {
    conv_plugin_t *s = p->plugin_data;
    conf_defaults(&s->conf);
    char path[1200], bad[300];
    snprintf(path, sizeof path, "%s/settings.txt", g_dir);
    const int rc = conf_load(&s->conf, path, bad, sizeof bad);
    if (!s->conf.log)
        g_log[0] = 0;
    flog("%s #%d init. Host: %s / %s / %s. Folder %s", g_name, s->idx, s->host->name, s->host->vendor,
         s->host->version, g_dir);
    if (rc < 0)
        flog("#%d no %s: using the built-in settings", s->idx, path);
    else if (rc > 0)
        flog("#%d settings.txt: couldn't use %s", s->idx, bad);
    flog("#%d settings: ir %s, decay %.2f s, bright %.0f, dark %.0f, size %.0f ms, early %.0f, attack %.3f s, "
         "length %.2f, gain %.1f dB, reverse %d, normalize %d | mix %.2f, predelay %.0f ms, lowcut %.0f, highcut %.0f, "
         "width %.2f | partitions %d %d %d %d (%d), knobs %s",
         s->idx, s->conf.ir, s->conf.decay, s->conf.bright, s->conf.dark, s->conf.size, s->conf.early,
         s->conf.attack, s->conf.length, s->conf.gain, s->conf.reverse, s->conf.normalize, s->conf.mix,
         s->conf.predelay, s->conf.lowcut, s->conf.highcut, s->conf.width, s->conf.blocks[0],
         s->conf.nblocks > 1 ? s->conf.blocks[1] : 0, s->conf.nblocks > 2 ? s->conf.blocks[2] : 0,
         s->conf.nblocks > 3 ? s->conf.blocks[3] : 0, s->conf.nblocks,
         s->conf.knobs == 2 ? "auto" : s->conf.knobs ? "on" : "off");
    s->value[0] = s->conf.mix;
    s->value[1] = s->conf.predelay;
    s->value[2] = s->conf.lowcut;
    s->value[3] = s->conf.highcut;
    s->value[4] = s->conf.width;
    return true;
}

static void plugin_destroy(const clap_plugin_t *p) {
    conv_plugin_t *s = p->plugin_data;
    flog("#%d destroy", s->idx);
    cfx_free(&s->fx);
    free(s);
}

static bool plugin_activate(const clap_plugin_t *p, double sr, uint32_t min_frames, uint32_t max_frames) {
    conv_plugin_t *s = p->plugin_data;
    cfx_free(&s->fx);
    s->sr = sr;
    const double t0 = now_us();
    char err[300];
    const int rc = cfx_init(&s->fx, &s->conf, g_dir, sr, err, sizeof err);
    const double ms = (now_us() - t0) / 1000;
    s->active = 1;
    for (int i = 0; i < NPARAMS; i++)
        apply(s, i, s->value[i]);
    s->fx.dry = s->fx.dry_t;
    s->fx.wet = s->fx.wet_t;
    s->fx.pd_cur = s->fx.pd_target;
    if (rc)
        flog("#%d activate %.0f Hz, %u-%u frames: FAILED (%s), passing the dry signal", s->idx, sr, min_frames,
             max_frames, err);
    else
        flog("#%d activate %.0f Hz, %u-%u frames: %s; built in %.1f ms", s->idx, sr, min_frames, max_frames,
             s->fx.info, ms);
    s->frames = s->t_frames = s->t_calls = 0;
    s->t_sum = s->t_max = s->c_sum = 0;
    s->cpu_seen = 0;
    s->max_block = 0;
    s->next_report = (uint64_t)(sr * 10);
    return true;
}

static void plugin_deactivate(const clap_plugin_t *p) {
    conv_plugin_t *s = p->plugin_data;
    flog("#%d deactivate", s->idx);
    s->active = 0;
    cfx_free(&s->fx);
}

static bool plugin_start(const clap_plugin_t *p) { (void)p; return true; }
static void plugin_stop(const clap_plugin_t *p) { (void)p; }
static void plugin_reset(const clap_plugin_t *p) { cfx_reset(&((conv_plugin_t *)p->plugin_data)->fx); }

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

static clap_process_status plugin_process(const clap_plugin_t *p, const clap_process_t *pr) {
    conv_plugin_t *s = p->plugin_data;
    const int timed = s->conf.timing; /* off: no clock reads and no file writes on the audio thread */
    const double t0 = timed ? now_us() : 0, c0 = timed ? cpu_us() : 0;
    const uint64_t fpcr = ftz_on();
    const uint32_t nev = pr->in_events ? pr->in_events->size(pr->in_events) : 0;
    for (uint32_t i = 0; i < nev; i++) /* applied at the block's start */
        handle_event(s, pr->in_events->get(pr->in_events, i));

    const uint32_t n = pr->frames_count;
    const float *in[2] = {NULL, NULL};
    float *out[8] = {NULL};
    uint32_t ich = 0, och = 0;
    if (pr->audio_inputs_count && pr->audio_inputs[0].data32) {
        ich = pr->audio_inputs[0].channel_count;
        for (uint32_t c = 0; c < ich && c < 2; c++)
            in[c] = pr->audio_inputs[0].data32[c];
    }
    if (pr->audio_outputs_count && pr->audio_outputs[0].data32) {
        och = pr->audio_outputs[0].channel_count;
        for (uint32_t c = 0; c < och && c < 8; c++)
            out[c] = pr->audio_outputs[0].data32[c];
    }
    if (!in[1])
        in[1] = in[0];
    static const float zeros[256];
    float spare[256];
    for (uint32_t off = 0; off < n; off += 256) {
        const int k = n - off < 256 ? (int)(n - off) : 256;
        const float *il = in[0] ? in[0] + off : zeros, *ir = in[1] ? in[1] + off : zeros;
        float *ol = och > 0 ? out[0] + off : spare, *orr = och > 1 ? out[1] + off : spare;
        if (och == 1) /* mono out: the left side */
            orr = spare;
        cfx_process(&s->fx, il, ir, ol, orr, k);
    }
    for (uint32_t c = 2; c < och && c < 8; c++)
        memset(out[c], 0, n * sizeof(float));
    ftz_off(fpcr);

    if (!timed)
        return CLAP_PROCESS_CONTINUE;
    const double dt = now_us() - t0;
    s->c_sum += cpu_us() - c0;
    s->t_sum += dt;
    if (!s->cpu_seen) { /* where the host runs it */
        struct sched_param sp = {0};
        const int pol = sched_getscheduler(0);
        sched_getparam(0, &sp);
        flog("#%d first process: core %d, policy %s, priority %d", s->idx, sched_getcpu(),
             pol == SCHED_FIFO ? "FIFO" : pol == SCHED_RR ? "RR" : "other", sp.sched_priority);
        s->cpu_seen = 1;
    }
    if (dt > s->t_max)
        s->t_max = dt;
    if (n > s->max_block)
        s->max_block = n;
    s->t_calls++;
    s->t_frames += n;
    s->frames += n;
    if (s->frames >= s->next_report && s->reports < 20 && s->t_calls) {
        const double avg = s->t_sum / s->t_calls, per = s->t_frames / (double)s->t_calls / s->sr * 1e6;
        const double cavg = s->c_sum / s->t_calls;
        flog("#%d t %.0f s: %llu calls of %.0f frames (max %u): %.1f us on average = %.2f%% of one core (its "
             "thread's CPU time: %.1f us = %.2f%%), slowest %.1f us = %.1f%% of a %u-frame block",
             s->idx, s->frames / s->sr, (unsigned long long)s->t_calls, s->t_frames / (double)s->t_calls,
             s->max_block, avg, avg / per * 100, cavg, cavg / per * 100, s->t_max,
             s->t_max / (s->max_block / s->sr * 1e6) * 100, s->max_block);
        s->reports++;
        s->next_report += (uint64_t)(s->sr * (s->reports < 6 ? 10 : 60));
        s->t_sum = s->t_max = s->c_sum = 0;
        s->t_calls = s->t_frames = 0;
    }
    return CLAP_PROCESS_CONTINUE;
}

static const void *plugin_get_extension(const clap_plugin_t *p, const char *id) {
    (void)p;
    if (!strcmp(id, CLAP_EXT_PARAMS))
        return &s_params;
    if (!strcmp(id, CLAP_EXT_AUDIO_PORTS))
        return &s_ports;
    return NULL;
}

static void plugin_on_main_thread(const clap_plugin_t *p) { (void)p; }

static const char *FEATURES[] = {CLAP_PLUGIN_FEATURE_AUDIO_EFFECT, CLAP_PLUGIN_FEATURE_REVERB,
                                 CLAP_PLUGIN_FEATURE_STEREO, NULL};
static const clap_plugin_descriptor_t DESC = {
    CLAP_VERSION_INIT, "com.s4tools." STR(CONV_SLUG), "S4T " STR(CONV_TAG), "s4tools", "", "", "", "0.1.0",
    "Convolution reverb; settings in settings.txt beside the plugin.", FEATURES};

static const clap_plugin_t *create(const clap_host_t *host) {
    conv_plugin_t *s = calloc(1, sizeof *s);
    if (!s)
        return NULL;
    s->host = host;
    s->idx = ++g_instances;
    s->sr = 48000;
    s->plugin = (clap_plugin_t){&DESC,         s,           plugin_init,  plugin_destroy, plugin_activate,
                                plugin_deactivate, plugin_start, plugin_stop, plugin_reset,  plugin_process,
                                plugin_get_extension, plugin_on_main_thread};
    return &s->plugin;
}

/* ---- factory and entry ---- */
static uint32_t factory_count(const clap_plugin_factory_t *f) { (void)f; return 1; }
static const clap_plugin_descriptor_t *factory_desc(const clap_plugin_factory_t *f, uint32_t i) {
    (void)f;
    return i == 0 ? &DESC : NULL;
}
static const clap_plugin_t *factory_create(const clap_plugin_factory_t *f, const clap_host_t *host, const char *id) {
    (void)f;
    if (!clap_version_is_compatible(host->clap_version) || strcmp(id, DESC.id))
        return NULL;
    return create(host);
}
static const clap_plugin_factory_t FACTORY = {factory_count, factory_desc, factory_create};

/* The folder and name come from the path the host gives, or failing that from where the library was loaded. */
static bool entry_init(const char *path) {
    char buf[1024] = "";
    if (path && strchr(path, '/'))
        snprintf(buf, sizeof buf, "%s", path);
    else {
        Dl_info info;
        if (dladdr((void *)&entry_init, &info) && info.dli_fname)
            snprintf(buf, sizeof buf, "%s", info.dli_fname);
    }
    char *slash = strrchr(buf, '/');
    if (slash) {
        *slash = 0;
        snprintf(g_dir, sizeof g_dir, "%s", buf);
        char *base = slash + 1, *dot = strrchr(base, '.');
        if (dot && !strcmp(dot, ".clap"))
            *dot = 0;
        if (*base)
            snprintf(g_name, sizeof g_name, "%s", base);
    }
    snprintf(g_log, sizeof g_log, "/tmp/%s.log", g_name);
    flog("---- clap_entry.init %s", path ? path : "(null)");
    return true;
}
static void entry_deinit(void) { flog("clap_entry.deinit"); }
static const void *entry_get_factory(const char *id) { return !strcmp(id, CLAP_PLUGIN_FACTORY_ID) ? &FACTORY : NULL; }

CLAP_EXPORT const clap_plugin_entry_t clap_entry = {CLAP_VERSION_INIT, entry_init, entry_deinit, entry_get_factory};
