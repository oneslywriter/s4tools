/* convtest: checks conv_engine.h on a computer, and renders the S4T IR* examples to WAV files to listen to.
 *
 *     convtest [--out DIR] [SETTINGS.txt ...]
 *
 * 1. The real FFT against a plain DFT, and its inverse.
 * 2. The partitioned convolver against direct convolution, for IR lengths around every stage boundary and
 *    several partition plans (one stage, as a plain uniform convolver, up to four).
 * 3. The WAV reader: an IR written as float, 16- and 24-bit, mono at 96 kHz, read back.
 * 4. Each settings file given: builds the effect at 48 kHz, prints what it built, the wet level against the dry
 *    one on pink noise and how alike its two sides are, and this computer's time per 128-frame call (on average,
 *    the 99th percentile and the slowest); with --out, renders a test phrase through it to DIR/<NAME>.wav (and
 *    the dry phrase to DIR/dry.wav). The folder's name gives NAME.
 *
 * Exit code 1 if a check fails. build_clap.py --test builds and runs it.
 */
#include "conv_engine.h"

#include <time.h>
#ifdef _WIN32
#include <windows.h>
static double now(void) {
    LARGE_INTEGER f, c;
    QueryPerformanceFrequency(&f);
    QueryPerformanceCounter(&c);
    return (double)c.QuadPart / f.QuadPart;
}
#else
static double now(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec + ts.tv_nsec * 1e-9;
}
#endif

#define SR 48000.0
static int g_fail;

static void check(int ok, const char *fmt, double v) {
    printf("   %s %s %.3g\n", ok ? "ok  " : "FAIL", fmt, v);
    if (!ok)
        g_fail = 1;
}

static float frand(uint32_t *s) { return (float)(cv_uni(s) * 2.0 - 1.0); }

static void test_fft(void) {
    printf("== real FFT\n");
    uint32_t rs = 12345;
    for (int n = 16; n <= 8192; n *= 2) {
        rfft_t p;
        rfft_init(&p, n, NULL);
        float *x = malloc(2 * n * sizeof(float)), *Xr = malloc((n + 1) * sizeof(float)),
              *Xi = malloc((n + 1) * sizeof(float)), *y = malloc(n * sizeof(float));
        for (int i = 0; i < 2 * n; i++)
            x[i] = frand(&rs);
        rfft_fwd(&p, x, Xr, Xi);
        double err = 0, mag = 0;
        if (n <= 512) /* against a plain DFT */
            for (int k = 0; k <= n; k++) {
                double re = 0, im = 0;
                for (int i = 0; i < 2 * n; i++) {
                    re += x[i] * cos(M_PI * k * i / n);
                    im -= x[i] * sin(M_PI * k * i / n);
                }
                err = fmax(err, fmax(fabs(re - Xr[k]), fabs(im - Xi[k])));
                mag = fmax(mag, fmax(fabs(re), fabs(im)));
            }
        rfft_inv_tail(&p, Xr, Xi, y);
        double ierr = 0;
        for (int i = 0; i < n; i++)
            ierr = fmax(ierr, fabs(y[i] / (2.0 * n) - x[n + i]));
        char what[80];
        if (n <= 512) {
            snprintf(what, sizeof what, "n %5d: forward vs DFT, max error / max bin", 2 * n);
            check(err / mag < 1e-5, what, err / mag);
        }
        snprintf(what, sizeof what, "n %5d: inverse, max error", 2 * n);
        check(ierr < 1e-5, what, ierr);
        free(x);
        free(Xr);
        free(Xi);
        free(y);
        rfft_free(&p);
    }
}

/* Runs the convolver over x (len samples, both channels the same input but different IRs) and compares samples
 * with the direct sum: the first 3000 in full and 3000 more at random. */
static double conv_error(int irlen, const int *blocks, int nb, int flags, int *nst) {
    uint32_t rs = 777 + irlen;
    float *ir[2] = {malloc(irlen * sizeof(float)), malloc(irlen * sizeof(float))};
    for (int ch = 0; ch < 2; ch++)
        for (int i = 0; i < irlen; i++)
            ir[ch][i] = frand(&rs) * expf(-3.0f * i / irlen);
    const int B = blocks[0], len = ((irlen + 20000) / B + 1) * B;
    float *x = malloc(len * sizeof(float)), *y[2] = {malloc(len * sizeof(float)), malloc(len * sizeof(float))};
    for (int i = 0; i < len; i++)
        x[i] = frand(&rs);
    conv_t c;
    if (conv_build(&c, ir, irlen, blocks, nb, flags)) {
        printf("   conv_build failed\n");
        return 1e9;
    }
    *nst = c.nst;
    for (int i = 0; i < len; i += B)
        conv_step(&c, x + i, x + i, y[0] + i, y[1] + i);
    double err = 0, ref_rms = 0;
    int cnt = 0;
    for (int k = 0; k < 6000; k++) {
        const int t = k < 3000 ? k : (int)(cv_uni(&rs) * len);
        for (int ch = 0; ch < 2; ch++) {
            double ref = 0;
            for (int j = 0; j < irlen && j <= t; j++)
                ref += (double)ir[ch][j] * x[t - j];
            err = fmax(err, fabs(ref - y[ch][t]));
            ref_rms += ref * ref;
            cnt++;
        }
    }
    conv_free(&c);
    free(ir[0]);
    free(ir[1]);
    free(x);
    free(y[0]);
    free(y[1]);
    return err / sqrt(ref_rms / cnt);
}

static void test_conv(void) {
    printf("== partitioned convolver vs direct convolution (max error / RMS of the output): stereo and mono in, "
           "float and 16-bit tail\n");
    static const int plans[][4] = {{64, 0}, {64, 512, 0}, {64, 512, 4096, 0}, {128, 1024, 8192, 0},
                                   {32, 256, 2048, 16384}, {16, 64, 256, 1024}};
    static const int lens[] = {1, 63, 64, 65, 1000, 1023, 1024, 1025, 3000, 8191, 8192, 8193, 20000, 70000};
    for (size_t p = 0; p < sizeof plans / sizeof plans[0]; p++) {
        int nb = 0;
        while (nb < 4 && plans[p][nb])
            nb++;
        for (size_t l = 0; l < sizeof lens / sizeof lens[0]; l++)
            for (int flags = 0; flags < 4; flags++) {
                int nst = 0;
                const double e = conv_error(lens[l], plans[p], nb, flags, &nst);
                char what[160], plan[40] = "";
                for (int i = 0; i < nb; i++)
                    snprintf(plan + strlen(plan), sizeof plan - strlen(plan), "%s%d", i ? " " : "", plans[p][i]);
                snprintf(what, sizeof what, "plan %-18s IR %6d (%d stage%s), %s in, %s", plan, lens[l], nst,
                         nst > 1 ? "s" : "", flags & CV_MONO ? "mono" : "stereo", flags & CV_HALF ? "16-bit" : "float");
                check(e < (flags & CV_HALF && nst > 1 ? 3e-3 : 2e-5), what, e);
            }
    }
}

/* A cut knob that jumps (a CC from 2 kHz to 20 kHz at once) must not click: the filter glides to the new frequency.
 * A steady sine goes through the effect; at a block boundary the cut moves. A click is a burst near Nyquist (as the
 * S-4 recorded it: samples alternating in sign), which the 4th difference picks out (+24 dB an octave), not the
 * filter's own settling at its cutoff. Its largest value over the next 30 ms must stay within 6 dB of the larger of
 * the steady ones before and after, or 70 dB under the sine. Built with -DCFX_GLIDE_S=1e-9 (no glide) it fails.
 * First, standing still the cuts' state-variable filters must give what the biquads did (bq_design): both against
 * the same biquad in double precision, as the float biquad itself rounds badly at a low cutoff. */
static void test_cut_jump(void) {
    printf("== the cuts standing still: the state-variable filter (and the float biquad it replaced) against the biquad "
           "in double precision (max difference / RMS, noise)\n");
    for (int hp = 0; hp < 2; hp++)
        for (int f = 0; f < 3; f++) {
            const double hz = hp ? (double[]){20, 150, 1000}[f] : (double[]){1000, 5000, 20000}[f];
            cv_bq_t b = {0};
            cv_svf_t v = {0};
            bq_design(&b, hp, hz, SR);
            svf_design(&v, hz, SR);
            const double w = 2.0 * M_PI * hz / SR, cw = cos(w), al = sin(w) / (2.0 * 0.70710678), a0 = 1.0 + al;
            const double d0 = (hp ? (1.0 + cw) / 2.0 : (1.0 - cw) / 2.0) / a0, d1 = (hp ? -(1.0 + cw) : 1.0 - cw) / a0;
            const double da1 = -2.0 * cw / a0, da2 = (1.0 - al) / a0;
            double z1 = 0, z2 = 0;
            uint32_t rs = 5;
            double ev = 0, eb = 0, rms = 0;
            for (int i = 0; i < (int)SR; i++) {
                const float in = 0.5f * frand(&rs), yb = bq_run(&b, in), yv = svf_run(&v, in, hp);
                const double y = d0 * in + z1;
                z1 = d1 * in - da1 * y + z2;
                z2 = d0 * in - da2 * y;
                ev = fmax(ev, fabs(yv - y));
                eb = fmax(eb, fabs(yb - y));
                rms += y * y;
            }
            rms = sqrt(rms / SR);
            char what[100];
            snprintf(what, sizeof what, "%s at %.0f Hz (the float biquad: %.2g)", hp ? "LoCut" : "HiCut", hz, eb / rms);
            check(ev / rms < 1e-4, what, ev / rms);
        }
    printf("== a cut knob that jumps (largest 4th difference in 30 ms after it, dB under the sine; steady)\n");
    static const struct { int high; double from, to, hz; } T[] = {
        {1, 2000, 20000, 3000}, {1, 20000, 1000, 3000}, {0, 1000, 20, 150}, {0, 20, 1000, 300}};
    for (int t = 0; t < 8; t++) {
        const int blk = t < 4 ? 64 : 128; /* Pd's block, and the app's for a CLAP plugin */
        conv_conf_t a;
        conf_defaults(&a);
        a.decay = 0.3, a.mix = 1, a.predelay = 0, a.width = 1, a.early = 0;
        a.lowcut = T[t % 4].high ? 20 : T[t % 4].from;
        a.highcut = T[t % 4].high ? T[t % 4].from : 20000;
        char err[300];
        cfx_t x;
        if (cfx_init(&x, &a, ".", SR, err, sizeof err)) {
            printf("   FAIL %s\n", err);
            g_fail = 1;
            return;
        }
        const int n = (int)(1.6 * SR) / 128 * 128, s = (int)(0.9 * SR) / 128 * 128;
        float *in = malloc(n * sizeof(float)), *ol = malloc(n * sizeof(float)), *orr = malloc(n * sizeof(float));
        for (int i = 0; i < n; i++)
            in[i] = (float)(0.3 * sin(2 * M_PI * T[t % 4].hz * i / SR));
        for (int i = 0; i < n; i += blk) {
            if (i == s) {
                if (T[t % 4].high)
                    cfx_set_highcut(&x, T[t % 4].to);
                else
                    cfx_set_lowcut(&x, T[t % 4].to);
            }
            cfx_process(&x, in + i, in + i, ol + i, orr + i, blk);
        }
        double jump = 0, before = 0, after = 0;
        for (int i = 4; i < n; i++) {
            const double d = fabs(ol[i] - 4 * ol[i - 1] + 6 * ol[i - 2] - 4 * ol[i - 3] + ol[i - 4]);
            if (i >= s && i < s + (int)(0.03 * SR))
                jump = fmax(jump, d);
            else if (i >= s - (int)(0.3 * SR) && i < s)
                before = fmax(before, d);
            else if (i >= s + (int)(0.35 * SR))
                after = fmax(after, d);
        }
        const double ref = fmax(before, after);
        double peak = 0;
        for (int i = s - (int)(0.3 * SR); i < n; i++)
            if (i < s || i >= s + (int)(0.35 * SR))
                peak = fmax(peak, fabs(ol[i]));
        const double under = -20 * log10(jump / 16 / peak), steady = -20 * log10(ref / 16 / peak);
        char what[200];
        snprintf(what, sizeof what, "%s %.0f -> %.0f Hz on a %.0f Hz sine, %d-sample calls (steady %.1f dB)",
                 T[t % 4].high ? "HiCut" : "LoCut", T[t % 4].from, T[t % 4].to, T[t % 4].hz, blk, steady);
        check(under >= steady - 6 || under >= 70, what, under);
        free(in), free(ol), free(orr);
        cfx_free(&x);
    }
}

/* The effect's hand-over (cfx_offer): after a new convolver takes over at block s, the output must be the old one's
 * response to the input before s plus the new one's response to the input from s on, until the old tail's fade
 * starts. Checked against two effects that each get only their part of the input. The new convolver's later stages
 * are framed from s rather than from 0, which rounds differently: hence a looser bound than test_conv's. */
static void test_handover(void) {
    printf("== hand-over to a new convolver mid-stream (max error / RMS of the output, before the old tail fades)\n");
    for (int half = 0; half < 2; half++)
        for (int mono = 0; mono < 2; mono++) {
            conv_conf_t a, b;
            conf_defaults(&a);
            a.decay = 0.6, a.mix = 1, a.predelay = 0, a.lowcut = 100, a.highcut = 15000, a.width = 1.3;
            a.half = half, a.mono_in = mono;
            b = a;
            b.decay = 1.1, b.seed = 7, b.bright = 4000;
            char err[300];
            const int n = (int)(2.5 * SR) / 128 * 128, s = 64 * 300; /* the switch: a block boundary, 0.4 s in */
            float *in = malloc(n * sizeof(float)), *pre = calloc(n, sizeof(float)), *post = calloc(n, sizeof(float));
            float *ol = malloc(n * sizeof(float)), *orr = malloc(n * sizeof(float));
            float *al = malloc(n * sizeof(float)), *ar = malloc(n * sizeof(float));
            float *bl = malloc(n * sizeof(float)), *br = malloc(n * sizeof(float));
            uint32_t rs = 99;
            for (int i = 0; i < n; i++) {
                in[i] = 0.3f * frand(&rs);
                (i < s ? pre : post)[i] = in[i];
            }
            cfx_t x, ya, yb;
            cv_built_t *nb = cv_make(&b, ".", SR, err, sizeof err);
            if (cfx_init(&x, &a, ".", SR, err, sizeof err) || cfx_init(&ya, &a, ".", SR, err, sizeof err) ||
                cfx_init(&yb, &b, ".", SR, err, sizeof err) || !nb) {
                printf("   FAIL %s\n", err);
                g_fail = 1;
                return;
            }
            for (int i = 0; i < n; i += 128) {
                if (i == s)
                    cfx_offer(&x, nb);
                cfx_process(&x, in + i, in + i, ol + i, orr + i, 128);
                cfx_process(&ya, pre + i, pre + i, al + i, ar + i, 128);
                cfx_process(&yb, post + i, post + i, bl + i, br + i, 128);
            }
            const int ring = x.swaps == 1 ? (int)fmin(ya.cur->len + 2 * ya.cur->cv.B, CFX_RING_S * SR) : 0;
            const int upto = s + ring - (int)(CFX_FADE_S * SR);
            double e = 0, rms = 0;
            for (int i = 0; i < upto && i < n; i++) {
                const double dl = ol[i] - (al[i] + bl[i]), dr = orr[i] - (ar[i] + br[i]);
                e = fmax(e, fmax(fabs(dl), fabs(dr)));
                rms += (double)ol[i] * ol[i];
            }
            rms = sqrt(rms / upto);
            /* nothing jumps at the switch: the largest step there against the largest step anywhere else */
            double jump = 0, step = 0;
            for (int i = 1; i < n; i++) {
                const double d = fabs(ol[i] - ol[i - 1]);
                if (i >= s - 64 && i < s + 256)
                    jump = fmax(jump, d);
                else
                    step = fmax(step, d);
            }
            char what[200];
            snprintf(what, sizeof what, "%s in, %s: taken %u time, tail rang %.2f s; output equals the two parts",
                     mono ? "mono" : "stereo", half ? "16-bit" : "float", x.swaps, ring / SR);
            check(x.swaps == 1 && e / rms < (half ? 3e-3 : 5e-4), what, e / rms);
            snprintf(what, sizeof what, "%s in, %s: largest step around the switch / largest step elsewhere",
                     mono ? "mono" : "stereo", half ? "16-bit" : "float");
            check(jump <= step, what, jump / step);
            /* a third convolver offered while the second one's predecessor still rings: that tail goes over
             * CFX_CUT_S, then the third takes over, with no jump (in loud noise; test_stale_tail checks in
             * silence that the cut tail leaves nothing behind) */
            if (!half && !mono) {
                cv_built_t *nc = cv_make(&a, ".", SR, err, sizeof err), *nd = cv_make(&b, ".", SR, err, sizeof err);
                cfx_reset(&x);
                cv_destroy(cfx_take_old(&x));
                double big = 0, at_cut = 0;
                int freed = 0;
                for (int i = 0; i < n; i += 128) {
                    if (i == 128 * 40)
                        cfx_offer(&x, nc);
                    if (i == 128 * 80)
                        cfx_offer(&x, nd);
                    cfx_process(&x, in + i, in + i, ol + i, orr + i, 128);
                    cv_built_t *o = cfx_take_old(&x);
                    freed += o != NULL;
                    cv_destroy(o);
                    for (int j = i ? i : 1; j < i + 128; j++) {
                        const double d = fabs(ol[j] - ol[j - 1]);
                        if (j >= 128 * 80 && j < 128 * 80 + (int)(CFX_CUT_S * SR) + 256)
                            at_cut = fmax(at_cut, d);
                        else
                            big = fmax(big, d);
                    }
                }
                snprintf(what, sizeof what, "three in a row: %u taken, %d freed; largest step during the quick fade "
                         "/ largest step elsewhere", x.swaps, freed);
                check(x.swaps == 3 && freed == 2 && at_cut <= big, what, at_cut / big);
            }
            cv_destroy(cfx_take_old(&x));
            cfx_free(&x);
            cfx_free(&ya);
            cfx_free(&yb);
            free(in), free(pre), free(post), free(ol), free(orr), free(al), free(ar), free(bl), free(br);
        }
}

/* A tail cut short leaves nothing behind for the next hand-over. Noise until 0.3 s, then silence; a second
 * convolver at 0.5 s (it only ever hears silence), so the first one rings out its tail as the old one. That tail is
 * then cut short: by a third convolver offered 16 blocks after the second, at 0.54 s (cut over CFX_CUT_S), or, with a
 * 9 s IR, by CFX_RING_S and a third one offered at 3.5 s. When the third takes over, the second becomes the old one,
 * and its tail is silent: so is the right output. The cut tail is freed 20 ms late, so the third takes over once the
 * low cut (200 Hz) has rung out what came before. Measured: the largest output over 0.1 s from that take on, against
 * the largest output of the first one's tail in the 20 ms before it was cut or began to fade. */
static void test_stale_tail(void) {
    printf("== a tail cut short leaves nothing behind (largest output after it / its level before the cut)\n");
    for (int how = 0; how < 2; how++)
        for (int b = 64; b <= 128; b *= 2) {
            conv_conf_t a;
            conf_defaults(&a);
            a.mix = 1, a.predelay = 0, a.lowcut = 200, a.highcut = 20000, a.mono_in = 0, a.half = 0;
            a.decay = how ? 9.0 : 0.8;
            a.blocks[0] = b, a.blocks[1] = b * 8, a.blocks[2] = b * 64, a.nblocks = 3;
            char err[300];
            const int n = (int)((how ? 4.0 : 1.2) * SR) / 128 * 128;
            const int t1 = (int)(0.5 * SR) / 128 * 128;                        /* the second one */
            const int t2 = how ? (int)(3.5 * SR) / 128 * 128 : t1 + 128 * 16;   /* the third */
            const int t_cut = how ? t1 + (int)((CFX_RING_S - CFX_FADE_S) * SR) : t2;
            float *in = calloc(n, sizeof(float)), *ol = malloc(n * sizeof(float)), *orr = malloc(n * sizeof(float));
            uint32_t rs = 5;
            for (int i = 0; i < (int)(0.3 * SR); i++)
                in[i] = 0.3f * frand(&rs);
            cfx_t x;
            cv_built_t *c1 = cv_make(&a, ".", SR, err, sizeof err), *c2 = cv_make(&a, ".", SR, err, sizeof err);
            if (!c1 || !c2 || cfx_init(&x, &a, ".", SR, err, sizeof err)) {
                printf("   FAIL %s\n", err);
                g_fail = 1;
                return;
            }
            int dropped = -1, had_old = 0, taken = -1;
            for (int i = 0; i < n; i += 128) {
                if (i == t1)
                    cfx_offer(&x, c1);
                if (i == t2)
                    cfx_offer(&x, c2);
                cfx_process(&x, in + i, in + i, ol + i, orr + i, 128);
                if (had_old && !x.old && dropped < 0)
                    dropped = i; /* the old one went in this call */
                had_old = x.old != NULL;
                if (x.swaps == 2 && taken < 0)
                    taken = i; /* the third one took over in this call */
                if (dropped < 0 || i >= dropped + (int)(0.02 * SR))
                    cv_destroy(cfx_take_old(&x));
            }
            double before = 0, after = 0;
            for (int i = t_cut - (int)(0.02 * SR); i < t_cut; i++)
                before = fmax(before, fmax(fabs(ol[i]), fabs(orr[i])));
            for (int i = taken; i >= 0 && i < taken + (int)(0.1 * SR) && i < n; i++)
                after = fmax(after, fmax(fabs(ol[i]), fabs(orr[i])));
            char what[200];
            snprintf(what, sizeof what, "%s, %d-sample blocks: %u taken, the tail gone at %.3f s, the third at %.3f s",
                     how ? "cut by CFX_RING_S, the third later" : "cut by the third", b, x.swaps, dropped / SR,
                     taken / SR);
            check(x.swaps == 2 && dropped > 0 && taken >= dropped && before > 0.01 && after < 1e-3 * before, what,
                  after / before);
            cv_destroy(cfx_take_old(&x));
            cfx_free(&x);
            free(in), free(ol), free(orr);
        }
}

/* Pre gliding stays inside the pre-delay buffer: NaN put just past each buffer's end must not reach the output.
 * Toward 0 the glide never lands, and -tiny + pdsize rounded to pdsize, one past the end (the snap to the target
 * keeps it out). 8.5 ms is a target a hair above a whole sample (344.00000000000006 with 64-sample blocks), which the
 * glide does land on, so pdw - target rounds the same way when pdw is that sample (the wrap keeps it out). */
static void test_pre_zero(void) {
    printf("== Pre gliding to 0 and to 8.5 ms reads only inside its buffer (NaN placed just past the end)\n");
    for (int b = 64; b <= 128; b *= 2)
        for (int to = 0; to < 2; to++) {
            conv_conf_t a;
            conf_defaults(&a);
            a.decay = 0.3, a.mix = 0.5, a.predelay = 10, a.mono_in = 0, a.half = 0;
            a.blocks[0] = b, a.blocks[1] = b * 8, a.nblocks = 2;
            char err[300];
            cfx_t x;
            if (cfx_init(&x, &a, ".", SR, err, sizeof err)) {
                printf("   FAIL %s\n", err);
                g_fail = 1;
                return;
            }
            for (int ch = 0; ch < 2; ch++) { /* the same buffers with two NaN after them */
                float *p = malloc((x.pdsize + 2) * sizeof(float));
                memcpy(p, x.pd[ch], x.pdsize * sizeof(float));
                p[x.pdsize] = p[x.pdsize + 1] = NAN;
                free(x.pd[ch]);
                x.pd[ch] = p;
            }
            const int n = (int)(40 * SR) / 128 * 128;
            float in[128], ol[128], orr[128];
            uint32_t rs = 11;
            int bad = -1;
            for (int i = 0; i < n && bad < 0; i += 128) {
                if (i == (int)SR / 128 * 128)
                    cfx_set_pre(&x, to ? 8.5 : 0.0);
                for (int j = 0; j < 128; j++)
                    in[j] = 0.3f * frand(&rs);
                cfx_process(&x, in, in, ol, orr, 128);
                for (int j = 0; j < 128 && bad < 0; j++)
                    if (!isfinite(ol[j]) || !isfinite(orr[j]))
                        bad = i + j;
            }
            char what[200];
            snprintf(what, sizeof what, "%d-sample blocks, Pre 10 -> %g ms, 40 s: first bad sample (-1: none)", b,
                     to ? 8.5 : 0.0);
            check(bad < 0, what, bad);
            cfx_free(&x);
        }
}

static void wav_write(const char *path, float *const ch[2], int n, int nch, int bits, int rate) {
    FILE *f = fopen(path, "wb");
    if (!f) {
        printf("   can't write %s\n", path);
        g_fail = 1;
        return;
    }
    const int bps = bits / 8, fmt = bits == 32 ? 3 : 1;
    const uint32_t data = (uint32_t)n * nch * bps;
    unsigned char h[44];
    memcpy(h, "RIFF", 4);
    uint32_t v = 36 + data;
    memcpy(h + 4, &v, 4);
    memcpy(h + 8, "WAVEfmt ", 8);
    v = 16;
    memcpy(h + 16, &v, 4);
    uint16_t s = (uint16_t)fmt;
    memcpy(h + 20, &s, 2);
    s = (uint16_t)nch;
    memcpy(h + 22, &s, 2);
    v = (uint32_t)rate;
    memcpy(h + 24, &v, 4);
    v = (uint32_t)(rate * nch * bps);
    memcpy(h + 28, &v, 4);
    s = (uint16_t)(nch * bps);
    memcpy(h + 32, &s, 2);
    s = (uint16_t)bits;
    memcpy(h + 34, &s, 2);
    memcpy(h + 36, "data", 4);
    memcpy(h + 40, &data, 4);
    fwrite(h, 1, 44, f);
    for (int i = 0; i < n; i++)
        for (int c = 0; c < nch; c++) {
            float x = ch[c][i];
            if (bits == 32) {
                fwrite(&x, 4, 1, f);
                continue;
            }
            x = x > 1 ? 1 : x < -1 ? -1 : x;
            int32_t q = (int32_t)lrint(x * (bits == 16 ? 32767.0 : 8388607.0));
            unsigned char b[3] = {(unsigned char)q, (unsigned char)(q >> 8), (unsigned char)(q >> 16)};
            fwrite(b, 1, bps, f);
        }
    fclose(f);
}

static void test_wav(const char *dir) {
    printf("== WAV reader\n");
    conv_conf_t c;
    conf_defaults(&c);
    c.decay = 0.5;
    float *ir[2];
    int len;
    ir_synth(&c, SR, ir, &len, NULL);
    static const struct {
        int bits, nch, rate;
        double tol;
    } T[] = {{32, 2, 48000, 1e-7}, {16, 2, 48000, 2.0 / 32768}, {24, 2, 48000, 2.0 / 8388608}, {24, 1, 96000, 0}};
    /* the writer scales by 2^(bits-1) - 1 and the reader by 2^(bits-1): up to 2 steps apart */
    for (size_t t = 0; t < sizeof T / sizeof T[0]; t++) {
        char path[600], err[300], what[120];
        snprintf(path, sizeof path, "%s/convtest_ir.wav", dir);
        float peak = 0;
        for (int i = 0; i < len; i++)
            peak = fmaxf(peak, fmaxf(fabsf(ir[0][i]), fabsf(ir[1][i])));
        float *sc[2] = {malloc(len * sizeof(float)), malloc(len * sizeof(float))};
        for (int i = 0; i < len; i++)
            sc[0][i] = ir[0][i] / peak * 0.9f, sc[1][i] = ir[1][i] / peak * 0.9f;
        wav_write(path, sc, len, T[t].nch, T[t].bits, T[t].rate);
        float *back[2] = {NULL, NULL};
        int blen = 0;
        if (wav_load(path, SR, back, &blen, err, sizeof err, NULL)) {
            printf("   FAIL %s\n", err);
            g_fail = 1;
        } else if (T[t].rate == 48000) {
            double e = 0;
            for (int i = 0; i < len && i < blen; i++)
                e = fmax(e, fmax(fabs(back[0][i] - sc[0][i]), fabs(back[1][i] - sc[1][i])));
            snprintf(what, sizeof what, "%d-bit stereo: %d of %d samples, max error", T[t].bits, blen, len);
            check(blen == len && e <= T[t].tol * 1.01, what, e);
        } else {
            double same = 0;
            for (int i = 0; i < blen; i++)
                same = fmax(same, fabs(back[0][i] - back[1][i]));
            snprintf(what, sizeof what, "%d-bit mono at %d Hz: %d samples (want %d), L-R difference", T[t].bits,
                     T[t].rate, blen, len / 2);
            check(abs(blen - len / 2) <= 1 && same == 0, what, same);
        }
        free(back[0]);
        free(back[1]);
        free(sc[0]);
        free(sc[1]);
        remove(path);
    }
    free(ir[0]);
    free(ir[1]);
}

/* The test phrase: a snare, a kick and a hat, a chord stab, four plucks, a held chord, then silence for the tail. */
static float *phrase(int *n_out) {
    const int n = (int)(9.0 * SR);
    float *x = calloc(n, sizeof(float));
    uint32_t rs = 99;
    double lp = 0, hp = 0;
    for (int i = 0; i < n; i++) {
        const double t = i / SR;
        double v = 0, nz = frand(&rs);
        lp += 0.3 * (nz - lp);
        hp = nz - lp;
        if (t < 0.25) /* snare */
            v += 0.5 * lp * exp(-t / 0.05) + 0.4 * sin(2 * M_PI * 185 * t) * exp(-t / 0.04);
        if (t >= 1.0 && t < 1.5) { /* kick */
            const double u = t - 1.0;
            v += 0.8 * sin(2 * M_PI * (45 * u + 105 * 0.04 * (1 - exp(-u / 0.04)))) * exp(-u / 0.15);
        }
        if (t >= 1.5 && t < 1.6) /* hat */
            v += 0.4 * hp * exp(-(t - 1.5) / 0.012);
        static const double chord[3] = {220.0, 261.63, 329.63};
        if (t >= 2.0 && t < 2.8) { /* stab */
            const double u = t - 2.0, env = fmin(1, u / 0.005) * exp(-u / 0.25);
            for (int k = 0; k < 3; k++)
                for (int h = 1; h <= 4; h++)
                    v += 0.12 / h * sin(2 * M_PI * chord[k] * h * u) * env;
        }
        static const double notes[4] = {440.0, 523.25, 659.26, 880.0};
        for (int k = 0; k < 4; k++) { /* plucks */
            const double u = t - (3.0 + 0.25 * k);
            if (u >= 0 && u < 0.6)
                for (int h = 1; h <= 3; h++)
                    v += 0.2 / h * sin(2 * M_PI * notes[k] * h * u) * fmin(1, u / 0.003) * exp(-u / (0.12 / h));
        }
        if (t >= 4.5 && t < 6.0) { /* held chord */
            const double u = t - 4.5, env = fmin(1, u / 0.02) * (u > 1.2 ? exp(-(u - 1.2) / 0.05) : 1);
            for (int k = 0; k < 3; k++)
                for (int h = 1; h <= 3; h++)
                    v += 0.08 / h * sin(2 * M_PI * chord[k] / 2 * h * u) * env;
        }
        x[i] = (float)v;
    }
    *n_out = n;
    return x;
}

static int cmp_double(const void *a, const void *b) {
    const double x = *(const double *)a, y = *(const double *)b;
    return x < y ? -1 : x > y;
}

static void run_preset(const char *settings, const char *outdir, const float *dry, int n) {
    char dir[600], name[200], bad[300], err[300];
    snprintf(dir, sizeof dir, "%s", settings);
    for (char *q = dir; *q; q++)
        if (*q == '\\')
            *q = '/';
    char *slash = strrchr(dir, '/');
    if (slash)
        *slash = 0;
    else
        snprintf(dir, sizeof dir, ".");
    const char *base = strrchr(dir, '/') ? strrchr(dir, '/') + 1 : dir;
    snprintf(name, sizeof name, "%s", base);
    char *dot = strstr(name, ".torsoplugin");
    if (dot)
        *dot = 0;
    conv_conf_t c;
    conf_defaults(&c);
    const int rc = conf_load(&c, settings, bad, sizeof bad);
    printf("== %s\n", name);
    if (rc < 0) {
        printf("   FAIL can't read %s\n", settings);
        g_fail = 1;
        return;
    }
    if (rc > 0) {
        printf("   FAIL settings: couldn't use %s\n", bad);
        g_fail = 1;
    }
    cfx_t fx;
    double t0 = now();
    if (cfx_init(&fx, &c, dir, SR, err, sizeof err)) {
        printf("   FAIL %s\n", err);
        g_fail = 1;
        return;
    }
    printf("   %s; built in %.1f ms here\n", fx.info, (now() - t0) * 1000);

    /* wet level on pink noise (Paul Kellet's filter), mix 1, once the tail has built up */
    const int m = (int)(fmax(4.0, 2.0 * fx.cur->len / SR) * SR);
    float *a = malloc(m * sizeof(float)), *l = malloc(m * sizeof(float)), *r = malloc(m * sizeof(float));
    uint32_t rs = 4242;
    double p0 = 0, p1 = 0, p2 = 0;
    for (int i = 0; i < m; i++) {
        const double w = frand(&rs);
        p0 = 0.99765 * p0 + w * 0.0990460;
        p1 = 0.96300 * p1 + w * 0.2965164;
        p2 = 0.57000 * p2 + w * 1.0526913;
        a[i] = (float)(0.05 * (p0 + p1 + p2 + w * 0.1848));
    }
    cfx_set_mix(&fx, 1);
    fx.dry = fx.dry_t, fx.wet = fx.wet_t;
    for (int i = 0; i < m; i += 128)
        cfx_process(&fx, a + i, a + i, l + i, r + i, 128);
    double ein = 0, el = 0, er = 0, elr = 0;
    for (int i = m / 2; i < m; i++)
        ein += a[i] * a[i], el += l[i] * l[i], er += r[i] * r[i], elr += l[i] * r[i];
    printf("   wet alone on pink noise: L %+.1f dB, R %+.1f dB against the dry, L/R correlation %.2f\n",
           10 * log10(el / ein), 10 * log10(er / ein), elr / sqrt(el * er));
    free(a);
    free(l);
    free(r);

    /* the phrase, at the settings' mix, in 128-frame calls as on the S-4 */
    cfx_reset(&fx);
    cfx_set_mix(&fx, c.mix);
    fx.dry = fx.dry_t, fx.wet = fx.wet_t;
    float *ol = calloc(n, sizeof(float)), *orr = calloc(n, sizeof(float));
    const int calls = n / 128;
    double *dt = malloc(calls * sizeof(double)), secs = 0;
    for (int k = 0; k < calls; k++) {
        t0 = now();
        cfx_process(&fx, dry + k * 128, dry + k * 128, ol + k * 128, orr + k * 128, 128);
        dt[k] = now() - t0;
        secs += dt[k];
    }
    float peak = 0;
    for (int i = 0; i < n; i++)
        peak = fmaxf(peak, fmaxf(fabsf(ol[i]), fabsf(orr[i])));
    qsort(dt, calls, sizeof(double), cmp_double);
    printf("   phrase at mix %.2f: peak %.2f. Here (an x86 PC, not the S-4): %.2f%% of one core; a 128-frame call "
           "takes %.1f us on average, %.1f us at the 99th percentile, %.1f us at most\n",
           c.mix, peak, secs / (n / SR) * 100, secs / calls * 1e6, dt[calls * 99 / 100] * 1e6, dt[calls - 1] * 1e6);
    free(dt);
    if (outdir) {
        char path[800];
        snprintf(path, sizeof path, "%s/%s.wav", outdir, name);
        float *ch[2] = {ol, orr};
        wav_write(path, ch, n, 2, 16, (int)SR);
        printf("   wrote %s\n", path);
    }
    free(ol);
    free(orr);
    cfx_free(&fx);
}

int main(int argc, char **argv) {
    setvbuf(stdout, NULL, _IONBF, 0);
#if defined(__SSE__) || defined(_M_X64) || defined(__x86_64__)
    /* flush denormals, as the plugin does on the S-4 */
    unsigned int csr;
    __asm__ volatile("stmxcsr %0" : "=m"(csr));
    csr |= 0x8040;
    __asm__ volatile("ldmxcsr %0" ::"m"(csr));
#endif
    const char *outdir = NULL;
    int first = 1;
    if (argc > 2 && !strcmp(argv[1], "--out")) {
        outdir = argv[2];
        first = 3;
    }
    test_fft();
    test_conv();
    test_handover();
    test_stale_tail();
    test_pre_zero();
    test_cut_jump();
    test_wav(outdir ? outdir : ".");
    int n;
    float *dry = phrase(&n);
    if (outdir) {
        char path[800];
        snprintf(path, sizeof path, "%s/dry.wav", outdir);
        float *ch[2] = {dry, dry};
        wav_write(path, ch, n, 2, 16, (int)SR);
    }
    for (int i = first; i < argc; i++)
        run_preset(argv[i], outdir, dry, n);
    free(dry);
    printf(g_fail ? "FAILED\n" : "all passed\n");
    return g_fail;
}
