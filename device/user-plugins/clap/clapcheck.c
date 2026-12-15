/* clapcheck: run a CLAP plugin offline on the S-4, without touching the app, as pdtest.py does for Pd patches.
 *
 *     clapcheck PLUGIN.clap [--seconds S] [--set ID=VALUE[@T]] [--tempo BPM] [--input chord|silence|burst]
 *                           [--block N]
 *
 * Loads the plugin the way a host does (clap_entry, factory, first plugin, init, activate at 48 kHz with
 * N-frame blocks: 256 by default, the S-4's JACK period; the app calls its plugins with 128), lists its parameters,
 * then plays a test chord through it in stereo with a transport that plays at --tempo. --input burst plays a 10 ms
 * noise burst at the start and then silence, to hear a reverb's tail. Prints per channel per half second the
 * output's peak, RMS and f~ (its RMS frequency) and the half second's slowest call; at the end how long activate
 * took, how much of one core the plugin took (its thread's CPU time), and its slowest call against the block's
 * length. Exit code 1 if loading fails or the output isn't finite. Build with build_clap.py.
 */
#include <clap/clap.h>
#include <dlfcn.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#define SR 48000
#define MAXBLOCK 4096
#define MAXEV 64

static void host_log(const clap_host_t *h, clap_log_severity sev, const char *msg) {
    (void)h;
    printf("   plugin log [%d]: %s\n", sev, msg);
}
static const clap_host_log_t HOST_LOG = {host_log};
static const void *host_ext(const clap_host_t *h, const char *id) {
    (void)h;
    return !strcmp(id, CLAP_EXT_LOG) ? &HOST_LOG : NULL;
}
static void host_noop(const clap_host_t *h) { (void)h; }
static const clap_host_t HOST = {CLAP_VERSION_INIT, NULL, "clapcheck", "s4tools", "", "0.1",
                                 host_ext, host_noop, host_noop, host_noop};

typedef struct {
    const clap_event_header_t *ev[MAXEV];
    uint32_t n;
} evlist_t;
static uint32_t ev_size(const clap_input_events_t *l) { return ((const evlist_t *)l->ctx)->n; }
static const clap_event_header_t *ev_get(const clap_input_events_t *l, uint32_t i) {
    return ((const evlist_t *)l->ctx)->ev[i];
}
static bool ev_push(const clap_output_events_t *l, const clap_event_header_t *e) { (void)l; (void)e; return true; }

typedef struct {
    uint32_t id;
    double value, at;
    int done;
} set_t;

static double now(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec + ts.tv_nsec * 1e-9;
}

static double cpu_now(void) {
    struct timespec ts;
    clock_gettime(CLOCK_THREAD_CPUTIME_ID, &ts);
    return ts.tv_sec + ts.tv_nsec * 1e-9;
}

int main(int argc, char **argv) {
    if (argc < 2) {
        fprintf(stderr, "usage: clapcheck PLUGIN.clap [--seconds S] [--set ID=V[@T]] [--tempo BPM] "
                        "[--input chord|silence|burst] [--block N]\n");
        return 2;
    }
    double seconds = 2, tempo = 120;
    int silence = 0, burst = 0, BLOCK = 256;
    set_t sets[32];
    int nsets = 0;
    for (int i = 2; i < argc; i++) {
        if (!strcmp(argv[i], "--seconds") && i + 1 < argc)
            seconds = atof(argv[++i]);
        else if (!strcmp(argv[i], "--tempo") && i + 1 < argc)
            tempo = atof(argv[++i]);
        else if (!strcmp(argv[i], "--input") && i + 1 < argc) {
            i++;
            silence = !strcmp(argv[i], "silence");
            burst = !strcmp(argv[i], "burst");
        } else if (!strcmp(argv[i], "--block") && i + 1 < argc) {
            BLOCK = atoi(argv[++i]);
            if (BLOCK < 1 || BLOCK > MAXBLOCK)
                BLOCK = 256;
        }
        else if (!strcmp(argv[i], "--set") && i + 1 < argc && nsets < 32) {
            const char *s = argv[++i];
            sets[nsets].id = (uint32_t)atoi(s);
            const char *eq = strchr(s, '='), *at = strchr(s, '@');
            sets[nsets].value = eq ? atof(eq + 1) : 0;
            sets[nsets].at = at ? atof(at + 1) : 0;
            sets[nsets].done = 0;
            nsets++;
        }
    }

    void *lib = dlopen(argv[1], RTLD_NOW | RTLD_LOCAL);
    if (!lib) {
        printf("FAILED: dlopen: %s\n", dlerror());
        return 1;
    }
    const clap_plugin_entry_t *entry = dlsym(lib, "clap_entry");
    if (!entry || !entry->init(argv[1])) {
        printf("FAILED: clap_entry\n");
        return 1;
    }
    const clap_plugin_factory_t *fac = entry->get_factory(CLAP_PLUGIN_FACTORY_ID);
    if (!fac || !fac->get_plugin_count(fac)) {
        printf("FAILED: no plugin factory\n");
        return 1;
    }
    const clap_plugin_descriptor_t *d = fac->get_plugin_descriptor(fac, 0);
    printf("== %s (%s) %s, by %s\n", d->name, d->id, d->version, d->vendor);
    const clap_plugin_t *pl = fac->create_plugin(fac, &HOST, d->id);
    if (!pl || !pl->init(pl)) {
        printf("FAILED: create or init\n");
        return 1;
    }
    const clap_plugin_params_t *par = pl->get_extension(pl, CLAP_EXT_PARAMS);
    const clap_plugin_audio_ports_t *ports = pl->get_extension(pl, CLAP_EXT_AUDIO_PORTS);
    if (par)
        for (uint32_t i = 0; i < par->count(pl); i++) {
            clap_param_info_t info;
            par->get_info(pl, i, &info);
            printf("   param %u id %u %-12s %g to %g, default %g, flags %#x\n", i, info.id, info.name,
                   info.min_value, info.max_value, info.default_value, info.flags);
        }
    if (ports)
        for (int is_in = 1; is_in >= 0; is_in--)
            for (uint32_t i = 0; i < ports->count(pl, is_in); i++) {
                clap_audio_port_info_t info;
                ports->get(pl, i, is_in, &info);
                printf("   %s port %u: %s, %u channels\n", is_in ? "in" : "out", i, info.name, info.channel_count);
            }
    const double ta = now();
    if (!pl->activate(pl, SR, 1, BLOCK) || !pl->start_processing(pl)) {
        printf("FAILED: activate\n");
        return 1;
    }
    const double act_ms = (now() - ta) * 1000;

    static float inL[MAXBLOCK], inR[MAXBLOCK], outL[MAXBLOCK], outR[MAXBLOCK];
    float *ins[2] = {inL, inR}, *outs[2] = {outL, outR};
    clap_audio_buffer_t ain = {ins, NULL, 2, 0, 0}, aout = {outs, NULL, 2, 0, 0};
    evlist_t evs = {{0}, 0};
    clap_input_events_t in_events = {&evs, ev_size, ev_get};
    clap_output_events_t out_events = {NULL, ev_push};
    clap_event_param_value_t pev[32];
    clap_event_transport_t tr;
    memset(&tr, 0, sizeof tr);
    tr.header = (clap_event_header_t){sizeof tr, 0, CLAP_CORE_EVENT_SPACE_ID, CLAP_EVENT_TRANSPORT, 0};
    tr.flags = CLAP_TRANSPORT_HAS_TEMPO | CLAP_TRANSPORT_HAS_BEATS_TIMELINE | CLAP_TRANSPORT_HAS_SECONDS_TIMELINE |
               CLAP_TRANSPORT_HAS_TIME_SIGNATURE | CLAP_TRANSPORT_IS_PLAYING;
    tr.tempo = tempo;
    tr.tsig_num = tr.tsig_denom = 4;

    const int half = SR / 2 / BLOCK; /* blocks per half second (93 of 256 frames, about 0.496 s) */
    const int rows = (int)(seconds * 2);
    double busy = 0, cpu = 0, slowest = 0, t0 = 0, c0 = 0;
    uint32_t noise = 1;
    int bad = 0;
    uint64_t frame = 0;
    for (int r = 0; r < rows; r++) {
        double pk[2] = {0, 0}, sum[2] = {0, 0}, dsum[2] = {0, 0}, last[2] = {0, 0}, row_max = 0;
        long cnt = 0;
        for (int b = 0; b < half; b++) {
            double tsec = (double)frame / SR;
            evs.n = 0;
            for (int k = 0; k < nsets; k++)
                if (!sets[k].done && sets[k].at <= tsec && evs.n < MAXEV) {
                    clap_event_param_value_t *e = &pev[k];
                    memset(e, 0, sizeof *e);
                    e->header = (clap_event_header_t){sizeof *e, 0, CLAP_CORE_EVENT_SPACE_ID, CLAP_EVENT_PARAM_VALUE, 0};
                    e->param_id = sets[k].id;
                    e->value = sets[k].value;
                    e->note_id = e->port_index = e->channel = e->key = -1;
                    evs.ev[evs.n++] = &e->header;
                    sets[k].done = 1;
                    if (sets[k].at > 0)
                        printf("   %4.1fs set %u = %g\n", sets[k].at, sets[k].id, sets[k].value);
                }
            for (int i = 0; i < BLOCK; i++) {
                double t = (double)(frame + i) / SR, v = 0;
                if (burst) {
                    noise ^= noise << 13, noise ^= noise >> 17, noise ^= noise << 5;
                    v = t < 0.01 ? 0.5 * ((noise >> 8) / 8388608.0 - 1.0) : 0;
                } else if (!silence)
                    v = 0.12 * (sin(2 * M_PI * 110 * t) + sin(2 * M_PI * 220 * t) + sin(2 * M_PI * 261.5 * t) +
                                sin(2 * M_PI * 329.5 * t));
                inL[i] = inR[i] = (float)v;
            }
            tr.song_pos_seconds = (clap_sectime)(tsec * CLAP_SECTIME_FACTOR);
            tr.song_pos_beats = (clap_beattime)(tsec * tempo / 60.0 * CLAP_BEATTIME_FACTOR);
            clap_process_t pr = {(int64_t)frame, BLOCK, &tr, &ain, &aout, 1, 1, &in_events, &out_events};
            t0 = now();
            c0 = cpu_now();
            pl->process(pl, &pr);
            cpu += cpu_now() - c0;
            const double dt = now() - t0;
            busy += dt;
            if (dt > row_max)
                row_max = dt;
            for (int c = 0; c < 2; c++)
                for (int i = 0; i < BLOCK; i++) {
                    double x = outs[c][i];
                    if (!isfinite(x)) {
                        bad = 1;
                        continue;
                    }
                    if (fabs(x) > pk[c])
                        pk[c] = fabs(x);
                    sum[c] += x * x;
                    dsum[c] += (x - last[c]) * (x - last[c]);
                    last[c] = x;
                }
            cnt += BLOCK;
            frame += BLOCK;
        }
        printf("   %4.1fs", r / 2.0);
        for (int c = 0; c < 2; c++) {
            double rms = sqrt(sum[c] / cnt), f = rms > 1e-6 ? sqrt(dsum[c] / cnt) / rms * SR / (2 * M_PI) : 0;
            printf(" | %s peak %5.3f rms %5.3f f~ %5.0f", c ? "R" : "L", pk[c], rms, f);
        }
        printf(" | slowest %4.0f us\n", row_max * 1e6);
        if (row_max > slowest)
            slowest = row_max;
    }
    const double audio = (double)frame / SR, block_us = BLOCK / (double)SR * 1e6;
    printf("   activate: %.1f ms\n", act_ms);
    printf("   cpu: %.2f%% of one core (its thread's CPU time; clock time %.2f%%), %d-frame blocks; slowest call "
           "%.0f us = %.1f%% of a block (%.0f us)\n",
           cpu / audio * 100, busy / audio * 100, BLOCK, slowest * 1e6, slowest * 1e6 / block_us * 100, block_us);
    pl->stop_processing(pl);
    pl->deactivate(pl);
    pl->destroy(pl);
    entry->deinit();
    dlclose(lib);
    if (bad) {
        printf("FAILED: non-finite output\n");
        return 1;
    }
    return 0;
}
