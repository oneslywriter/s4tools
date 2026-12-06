/* S4T CLAPPROBE: the first CLAP plugin for the S-4, and a probe of its CLAP host.
 *
 * As an effect it is a stereo tremolo: 1 Rate (Hz), 2 Depth, 3 Sync (FREE, or 1/4 to 1/32 of a beat, locked to
 * the host's transport if it sends one), 4 Gain. As a probe it writes what the host does to
 * /tmp/s4t_clapprobe.log, and to the host's log (clap.log): which extensions the host asks for and offers, the
 * sample rate and block sizes, the audio ports and channels it passes, the transport (tempo, beat position,
 * playing), and every kind of event it sends (parameter values and modulation, notes, MIDI). Once a second for
 * the first 30 seconds, then every 10 seconds.
 *
 * Build with build_clap.py (zig cc, aarch64 Linux, glibc). Plain C, no allocation or locks on the audio thread
 * except the log file, which is a probe's privilege.
 */
#include <clap/clap.h>
#include <math.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#define LOG_PATH "/tmp/s4t_clapprobe.log"
#define NPARAMS 4

static const struct {
    const char *name;
    double min, max, def;
    uint32_t flags;
} P[NPARAMS] = {
    {"Rate", 0.1, 20.0, 4.0, CLAP_PARAM_IS_AUTOMATABLE | CLAP_PARAM_IS_MODULATABLE},
    {"Depth", 0.0, 1.0, 0.5, CLAP_PARAM_IS_AUTOMATABLE | CLAP_PARAM_IS_MODULATABLE},
    {"Sync", 0.0, 4.0, 0.0, CLAP_PARAM_IS_AUTOMATABLE | CLAP_PARAM_IS_STEPPED},
    {"Gain", 0.0, 1.0, 1.0, CLAP_PARAM_IS_AUTOMATABLE | CLAP_PARAM_IS_MODULATABLE},
};
static const char *SYNC_NAMES[] = {"FREE", "1/4", "1/8", "1/16", "1/32"};

static void flog(const char *fmt, ...) {
    FILE *f = fopen(LOG_PATH, "a");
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

static int g_instances; /* every copy shares the library, so this numbers them in the log */

typedef struct {
    clap_plugin_t plugin;
    int idx;
    const clap_host_t *host;
    const clap_host_log_t *hlog;
    double sr;
    double value[NPARAMS], mod[NPARAMS];
    double phase;
    uint64_t frames, next_report;
    uint32_t reports, calls;
    uint32_t events[16], other_space;
    clap_event_param_value_t last_value;
    clap_event_param_mod_t last_mod;
    clap_event_note_t last_note;
    clap_event_midi_t last_midi;
    int have_value, have_mod, have_note, have_midi;
    uint32_t dumps, get_value_calls, to_text_calls;
    double seen[NPARAMS];
    int seen_set[NPARAMS];
    double in_sum, out_sum;
    uint64_t level_n;
} probe_t;

static void hlog(probe_t *s, const char *fmt, ...) {
    char buf[512];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(buf, sizeof buf, fmt, ap);
    va_end(ap);
    flog("%s", buf);
    if (s->hlog && s->hlog->log)
        s->hlog->log(s->host, CLAP_LOG_INFO, buf);
}

static double clampd(double v, double lo, double hi) { return v < lo ? lo : v > hi ? hi : v; }
static double param(const probe_t *s, int i) { return clampd(s->value[i] + s->mod[i], P[i].min, P[i].max); }

/* ---- params ---- */
static uint32_t params_count(const clap_plugin_t *p) { (void)p; return NPARAMS; }

static bool params_get_info(const clap_plugin_t *p, uint32_t i, clap_param_info_t *info) {
    (void)p;
    if (i >= NPARAMS)
        return false;
    memset(info, 0, sizeof *info);
    info->id = i;
    info->flags = P[i].flags;
    snprintf(info->name, sizeof info->name, "%s", P[i].name);
    info->min_value = P[i].min;
    info->max_value = P[i].max;
    info->default_value = P[i].def;
    return true;
}

static bool params_get_value(const clap_plugin_t *p, clap_id id, double *v) {
    probe_t *s = p->plugin_data;
    s->get_value_calls++;
    if (id >= NPARAMS)
        return false;
    *v = s->value[id];
    return true;
}

static bool params_value_to_text(const clap_plugin_t *p, clap_id id, double v, char *out, uint32_t size) {
    ((probe_t *)p->plugin_data)->to_text_calls++;
    if (id >= NPARAMS)
        return false;
    if (id == 2)
        snprintf(out, size, "%s", SYNC_NAMES[(int)clampd(v + 0.5, 0, 4)]);
    else if (id == 0)
        snprintf(out, size, "%.2f Hz", v);
    else
        snprintf(out, size, "%.2f", v);
    return true;
}

static bool params_text_to_value(const clap_plugin_t *p, clap_id id, const char *text, double *v) {
    (void)p;
    if (id >= NPARAMS)
        return false;
    *v = atof(text);
    return true;
}

/* Log an event field by field and as bytes: the first blocks' events, then any parameter event whose value differs
 * from the last one seen for that id, up to 150 lines per copy. */
static void dump_event(probe_t *s, const clap_event_header_t *h, uint32_t i) {
    int show = s->calls < 2;
    if (h->space_id == CLAP_CORE_EVENT_SPACE_ID && h->type == CLAP_EVENT_PARAM_VALUE) {
        const clap_event_param_value_t *e = (const void *)h;
        if (e->param_id >= NPARAMS || !s->seen_set[e->param_id] || s->seen[e->param_id] != e->value)
            show = 1;
        if (e->param_id < NPARAMS) {
            s->seen[e->param_id] = e->value;
            s->seen_set[e->param_id] = 1;
        }
    }
    if (!show || s->dumps >= 150)
        return;
    s->dumps++;
    char hex[3 * 64 + 1] = "";
    const unsigned char *b = (const void *)h;
    for (uint32_t k = 0; k < h->size && k < 64; k++)
        snprintf(hex + 3 * k, 4, "%02x ", b[k]);
    if (h->space_id == CLAP_CORE_EVENT_SPACE_ID &&
        (h->type == CLAP_EVENT_PARAM_VALUE || h->type == CLAP_EVENT_PARAM_MOD)) {
        const clap_event_param_value_t *e = (const void *)h;
        flog("#%d call %u ev %u: size %u time %u space %u type %u flags %#x | param %u cookie %p note %d port %d "
             "ch %d key %d value %.6f | %s",
             s->idx, s->calls, i, h->size, h->time, h->space_id, h->type, h->flags, e->param_id, e->cookie,
             e->note_id, e->port_index, e->channel, e->key, e->value, hex);
    } else {
        flog("#%d call %u ev %u: size %u time %u space %u type %u flags %#x | %s", s->idx, s->calls, i, h->size,
             h->time, h->space_id, h->type, h->flags, hex);
    }
}

static void handle_event(probe_t *s, const clap_event_header_t *h) {
    if (h->space_id != CLAP_CORE_EVENT_SPACE_ID) {
        s->other_space++;
        return;
    }
    if (h->type < 16)
        s->events[h->type]++;
    switch (h->type) {
    case CLAP_EVENT_PARAM_VALUE: {
        const clap_event_param_value_t *e = (const void *)h;
        if (e->param_id < NPARAMS)
            s->value[e->param_id] = e->value;
        s->last_value = *e;
        s->have_value = 1;
        break;
    }
    case CLAP_EVENT_PARAM_MOD: {
        const clap_event_param_mod_t *e = (const void *)h;
        if (e->param_id < NPARAMS)
            s->mod[e->param_id] = e->amount;
        s->last_mod = *e;
        s->have_mod = 1;
        break;
    }
    case CLAP_EVENT_NOTE_ON:
        s->last_note = *(const clap_event_note_t *)h;
        s->have_note = 1;
        s->phase = 0; /* a note restarts the cycle, as S4T TREMOLO does */
        break;
    case CLAP_EVENT_MIDI:
        s->last_midi = *(const clap_event_midi_t *)h;
        s->have_midi = 1;
        if ((s->last_midi.data[0] & 0xf0) == 0x90 && s->last_midi.data[2])
            s->phase = 0;
        break;
    default:
        break;
    }
}

static void params_flush(const clap_plugin_t *p, const clap_input_events_t *in, const clap_output_events_t *out) {
    (void)out;
    probe_t *s = p->plugin_data;
    uint32_t n = in->size(in);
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
    info->in_place_pair = CLAP_INVALID_ID;
    return true;
}

static const clap_plugin_audio_ports_t s_ports = {ports_count, ports_get};

/* ---- note ports: one input, so a host that routes notes to plugins can send them ---- */
static uint32_t notes_count(const clap_plugin_t *p, bool is_input) { (void)p; return is_input ? 1 : 0; }

static bool notes_get(const clap_plugin_t *p, uint32_t i, bool is_input, clap_note_port_info_t *info) {
    (void)p;
    if (i || !is_input)
        return false;
    memset(info, 0, sizeof *info);
    info->id = 0;
    info->supported_dialects = CLAP_NOTE_DIALECT_CLAP | CLAP_NOTE_DIALECT_MIDI;
    info->preferred_dialect = CLAP_NOTE_DIALECT_CLAP;
    snprintf(info->name, sizeof info->name, "Notes");
    return true;
}

static const clap_plugin_note_ports_t s_notes = {notes_count, notes_get};

/* ---- state: the four values ---- */
static bool state_save(const clap_plugin_t *p, const clap_ostream_t *st) {
    probe_t *s = p->plugin_data;
    flog("#%d state.save", s->idx);
    return st->write(st, s->value, sizeof s->value) == (int64_t)sizeof s->value;
}

static bool state_load(const clap_plugin_t *p, const clap_istream_t *st) {
    probe_t *s = p->plugin_data;
    double v[NPARAMS];
    int64_t n = st->read(st, v, sizeof v);
    flog("#%d state.load: %lld bytes", s->idx, (long long)n);
    if (n != (int64_t)sizeof v)
        return false;
    memcpy(s->value, v, sizeof v);
    return true;
}

static const clap_plugin_state_t s_state = {state_save, state_load};

/* ---- plugin ---- */
static const char *HOST_EXTS[] = {CLAP_EXT_LOG, CLAP_EXT_PARAMS, CLAP_EXT_STATE, CLAP_EXT_AUDIO_PORTS,
                                  CLAP_EXT_NOTE_PORTS, CLAP_EXT_LATENCY, CLAP_EXT_TAIL, CLAP_EXT_GUI,
                                  CLAP_EXT_TIMER_SUPPORT, CLAP_EXT_POSIX_FD_SUPPORT, CLAP_EXT_THREAD_CHECK,
                                  CLAP_EXT_THREAD_POOL, CLAP_EXT_REMOTE_CONTROLS, CLAP_EXT_REMOTE_CONTROLS_COMPAT,
                                  "clap.transport-control", "clap.note-name", NULL};

static bool plugin_init(const clap_plugin_t *p) {
    probe_t *s = p->plugin_data;
    s->hlog = s->host->get_extension(s->host, CLAP_EXT_LOG);
    hlog(s, "S4T CLAPPROBE #%d init. Host: %s / %s / %s, CLAP %u.%u.%u", s->idx, s->host->name, s->host->vendor,
         s->host->version, s->host->clap_version.major, s->host->clap_version.minor, s->host->clap_version.revision);
    char line[400];
    snprintf(line, sizeof line, "#%d host offers:", s->idx);
    for (int i = 0; HOST_EXTS[i]; i++)
        if (s->host->get_extension(s->host, HOST_EXTS[i]))
            snprintf(line + strlen(line), sizeof line - strlen(line), " %s", HOST_EXTS[i]);
    hlog(s, "%s", line);
    for (int i = 0; i < NPARAMS; i++)
        s->value[i] = P[i].def;
    return true;
}

static void plugin_destroy(const clap_plugin_t *p) {
    flog("#%d destroy", ((probe_t *)p->plugin_data)->idx);
    free(p->plugin_data);
}

static bool plugin_activate(const clap_plugin_t *p, double sr, uint32_t min_frames, uint32_t max_frames) {
    probe_t *s = p->plugin_data;
    s->sr = sr;
    s->frames = 0;
    s->next_report = 0;
    hlog(s, "#%d activate: %.0f Hz, %u-%u frames", s->idx, sr, min_frames, max_frames);
    return true;
}

#define IDX(p) (((probe_t *)(p)->plugin_data)->idx)
static void plugin_deactivate(const clap_plugin_t *p) { flog("#%d deactivate", IDX(p)); }
static bool plugin_start(const clap_plugin_t *p) { flog("#%d start_processing", IDX(p)); return true; }
static void plugin_stop(const clap_plugin_t *p) { flog("#%d stop_processing", IDX(p)); }
static void plugin_reset(const clap_plugin_t *p) { flog("#%d reset", IDX(p)); ((probe_t *)p->plugin_data)->phase = 0; }

static void report(probe_t *s, const clap_process_t *pr) {
    const clap_event_transport_t *t = pr->transport;
    char tr[200] = "no transport";
    if (t)
        snprintf(tr, sizeof tr, "flags %#x tempo %.2f beats %.3f secs %.3f bar %d @%.2f tsig %u/%u%s",
                 t->flags, t->tempo, (double)t->song_pos_beats / CLAP_BEATTIME_FACTOR,
                 (double)t->song_pos_seconds / CLAP_SECTIME_FACTOR, t->bar_number,
                 (double)t->bar_start / CLAP_BEATTIME_FACTOR, t->tsig_num, t->tsig_denom,
                 (t->flags & CLAP_TRANSPORT_IS_PLAYING) ? " PLAYING" : "");
    uint32_t ich = pr->audio_inputs_count ? pr->audio_inputs[0].channel_count : 0;
    uint32_t och = pr->audio_outputs_count ? pr->audio_outputs[0].channel_count : 0;
    flog("#%d t %.1fs: %u calls, %u frames, ports in %u (%u ch, %s) out %u (%u ch), steady %lld | %s",
         s->idx, s->frames / s->sr, s->calls, pr->frames_count, pr->audio_inputs_count, ich,
         ich && pr->audio_inputs[0].data32 ? "f32" : "no f32", pr->audio_outputs_count, och,
         (long long)pr->steady_time, tr);
    flog("   events: note on %u off %u choke %u expr %u | param value %u mod %u gesture %u/%u | transport %u "
         "midi %u sysex %u midi2 %u | other spaces %u",
         s->events[CLAP_EVENT_NOTE_ON], s->events[CLAP_EVENT_NOTE_OFF], s->events[CLAP_EVENT_NOTE_CHOKE],
         s->events[CLAP_EVENT_NOTE_EXPRESSION], s->events[CLAP_EVENT_PARAM_VALUE], s->events[CLAP_EVENT_PARAM_MOD],
         s->events[CLAP_EVENT_PARAM_GESTURE_BEGIN], s->events[CLAP_EVENT_PARAM_GESTURE_END],
         s->events[CLAP_EVENT_TRANSPORT], s->events[CLAP_EVENT_MIDI], s->events[CLAP_EVENT_MIDI_SYSEX],
         s->events[CLAP_EVENT_MIDI2], s->other_space);
    flog("   params: Rate %.3f%+.3f Depth %.3f%+.3f Sync %.0f Gain %.3f%+.3f | get_value %u value_to_text %u | "
         "rms in %.4f out %.4f",
         s->value[0], s->mod[0], s->value[1], s->mod[1], s->value[2], s->value[3], s->mod[3], s->get_value_calls,
         s->to_text_calls, s->level_n ? sqrt(s->in_sum / s->level_n) : 0, s->level_n ? sqrt(s->out_sum / s->level_n) : 0);
    s->get_value_calls = s->to_text_calls = 0;
    s->in_sum = s->out_sum = 0;
    s->level_n = 0;
    if (s->have_value)
        flog("   last value: id %u value %.4f note_id %d port %d ch %d key %d", s->last_value.param_id,
             s->last_value.value, s->last_value.note_id, s->last_value.port_index, s->last_value.channel,
             s->last_value.key);
    if (s->have_mod)
        flog("   last mod: id %u amount %.4f note_id %d port %d ch %d key %d", s->last_mod.param_id,
             s->last_mod.amount, s->last_mod.note_id, s->last_mod.port_index, s->last_mod.channel, s->last_mod.key);
    if (s->have_note)
        flog("   last note: id %d port %d ch %d key %d vel %.3f", s->last_note.note_id, s->last_note.port_index,
             s->last_note.channel, s->last_note.key, s->last_note.velocity);
    if (s->have_midi)
        flog("   last midi: port %u %02x %02x %02x", s->last_midi.port_index, s->last_midi.data[0],
             s->last_midi.data[1], s->last_midi.data[2]);
    s->have_value = s->have_mod = s->have_note = s->have_midi = 0;
    memset(s->events, 0, sizeof s->events);
    s->other_space = 0;
    s->calls = 0;
}

static clap_process_status plugin_process(const clap_plugin_t *p, const clap_process_t *pr) {
    probe_t *s = p->plugin_data;
    uint32_t nev = pr->in_events ? pr->in_events->size(pr->in_events) : 0;
    for (uint32_t i = 0; i < nev; i++) { /* applied at the block's start: fine for a tremolo */
        const clap_event_header_t *h = pr->in_events->get(pr->in_events, i);
        dump_event(s, h, i);
        handle_event(s, h);
    }
    s->calls++;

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

    const double depth = param(s, 1), gain = param(s, 3);
    const int sync = (int)(s->value[2] + 0.5);
    const clap_event_transport_t *t = pr->transport;
    const int locked = sync > 0 && t && (t->flags & CLAP_TRANSPORT_HAS_TEMPO) &&
                       (t->flags & CLAP_TRANSPORT_HAS_BEATS_TIMELINE);
    const double per_beat = sync > 0 ? (double)(1 << (sync - 1)) : 0; /* 1/4 = once a beat ... 1/32 = 8 a beat */
    double inc = param(s, 0) / s->sr;
    if (locked) {
        s->phase = fmod((double)t->song_pos_beats / CLAP_BEATTIME_FACTOR * per_beat, 1.0);
        inc = t->tempo / 60.0 * per_beat / s->sr;
    } else if (sync > 0 && t && (t->flags & CLAP_TRANSPORT_HAS_TEMPO)) {
        inc = t->tempo / 60.0 * per_beat / s->sr;
    }
    for (uint32_t i = 0; i < n; i++) {
        double g = gain * (1.0 - depth * (0.5 - 0.5 * cos(2.0 * M_PI * s->phase)));
        s->phase += inc;
        if (s->phase >= 1.0)
            s->phase -= 1.0;
        for (uint32_t c = 0; c < och && c < 8; c++) {
            const float *src = in[c < ich && c < 2 ? c : 0];
            out[c][i] = src ? (float)(src[i] * g) : 0.0f;
        }
        if (in[0])
            s->in_sum += (double)in[0][i] * in[0][i];
        if (och)
            s->out_sum += (double)out[0][i] * out[0][i];
    }
    s->level_n += n;

    s->frames += n;
    if (s->frames >= s->next_report && s->reports < 60) {
        report(s, pr);
        s->reports++;
        s->next_report += (uint64_t)(s->sr * (s->reports < 30 ? 1 : 10));
    }
    return CLAP_PROCESS_CONTINUE;
}

static const void *plugin_get_extension(const clap_plugin_t *p, const char *id) {
    flog("#%d host asks for extension %s", IDX(p), id);
    if (!strcmp(id, CLAP_EXT_PARAMS))
        return &s_params;
    if (!strcmp(id, CLAP_EXT_AUDIO_PORTS))
        return &s_ports;
    if (!strcmp(id, CLAP_EXT_NOTE_PORTS))
        return &s_notes;
    if (!strcmp(id, CLAP_EXT_STATE))
        return &s_state;
    return NULL;
}

static void plugin_on_main_thread(const clap_plugin_t *p) { (void)p; }

static const char *FEATURES[] = {CLAP_PLUGIN_FEATURE_AUDIO_EFFECT, CLAP_PLUGIN_FEATURE_TREMOLO,
                                 CLAP_PLUGIN_FEATURE_STEREO, NULL};
static const clap_plugin_descriptor_t DESC = {
    CLAP_VERSION_INIT, "com.s4tools.clapprobe", "S4T CLAPPROBE", "s4tools", "", "", "", "0.1.0",
    "Synced tremolo and a probe of the S-4's CLAP host.", FEATURES};

static const clap_plugin_t *create(const clap_host_t *host) {
    probe_t *s = calloc(1, sizeof *s);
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
    flog("create_plugin %s", id);
    if (!clap_version_is_compatible(host->clap_version) || strcmp(id, DESC.id))
        return NULL;
    return create(host);
}
static const clap_plugin_factory_t FACTORY = {factory_count, factory_desc, factory_create};

static bool entry_init(const char *path) {
    flog("---- clap_entry.init %s", path);
    return true;
}
static void entry_deinit(void) { flog("clap_entry.deinit"); }
static const void *entry_get_factory(const char *id) {
    flog("get_factory %s", id);
    return !strcmp(id, CLAP_PLUGIN_FACTORY_ID) ? &FACTORY : NULL;
}

CLAP_EXPORT const clap_plugin_entry_t clap_entry = {CLAP_VERSION_INIT, entry_init, entry_deinit, entry_get_factory};
