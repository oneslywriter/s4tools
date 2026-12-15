/* conv_engine.h: the convolution reverb behind the S4T IR* CLAP plugins (s4t_conv.c) and their PC test
 * (convtest.c). Plain C, header only.
 *
 * The IR is split into stages. Stage 0 convolves its first part in blocks of B samples (64 by default) as each block
 * arrives. Each later stage takes a longer part in bigger blocks (512, then 4096 samples): stage s starts 2*N_s
 * samples into the IR, so it has a whole block of time to do one block's work. It cuts that work into units of
 * about the same size (each pass of each FFT, each partition's multiply-add) and does an equal share of them in each
 * B-sample step of the next block. Each audio call then does about the same amount of work:
 * no big FFT lands in one call.
 *
 * The effect around it (cfx_t): pre-delay, the convolver (which adds B samples of delay, taken out of the
 * pre-delay), low and high cut on the wet signal, stereo width, and a dry/wet mix.
 *
 * The IR is either made from the settings (ir = synth: filtered noise with an exponential decay that darkens
 * as it goes, early reflections, an optional slow attack or reversal), or read from a WAV file beside the plugin.
 */
#ifndef CONV_ENGINE_H
#define CONV_ENGINE_H

#include <ctype.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#if defined(__ARM_NEON) || defined(__aarch64__)
#include <arm_neon.h>
#define CV_NEON 1
#endif

#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif

#define CV_MAXST 4         /* stages */
#define CV_MAXB 256        /* largest first block */
#define CV_MAXN 16384      /* largest block of any stage */
#define CV_MAXLEN_S 12.0   /* longest IR, seconds */
#define CV_MAXPRE_MS 250.0 /* longest pre-delay */

/* Zeroed and written, so its pages are mapped now and not on the audio thread. */
static void *cv_alloc(size_t n, size_t *total) {
    void *p = malloc(n ? n : 1);
    if (!p)
        return NULL;
    memset(p, 0, n ? n : 1);
    if (total)
        *total += n;
    return p;
}

/* ---------------------------------------------------------------------------------------------------------------
 * FFT: a radix-2 complex FFT on split arrays (re[], im[]), and a real FFT of size 2n built on it.
 * ------------------------------------------------------------------------------------------------------------ */
typedef struct {
    int n, logn;          /* complex size; the real FFT is 2n */
    int *rev;             /* bit reversal */
    float *twr, *twi;     /* the pass with half-span h has its h twiddles at [h-1, 2h-1) */
    float *pc, *ps;       /* cos and sin of pi k / n, k = 0..n, for the real FFT */
    float *zr, *zi;       /* scratch */
} rfft_t;

static int rfft_init(rfft_t *p, int n, size_t *total) {
    memset(p, 0, sizeof *p);
    p->n = n;
    int bits = 0;
    while ((1 << bits) < n)
        bits++;
    p->logn = bits;
    p->rev = cv_alloc(n * sizeof(int), total);
    p->twr = cv_alloc(n * sizeof(float), total);
    p->twi = cv_alloc(n * sizeof(float), total);
    p->pc = cv_alloc((n + 1) * sizeof(float), total);
    p->ps = cv_alloc((n + 1) * sizeof(float), total);
    p->zr = cv_alloc(n * sizeof(float), total);
    p->zi = cv_alloc(n * sizeof(float), total);
    if (!p->rev || !p->twr || !p->twi || !p->pc || !p->ps || !p->zr || !p->zi)
        return -1;
    for (int i = 0; i < n; i++) {
        int r = 0;
        for (int b = 0; b < bits; b++)
            if (i & (1 << b))
                r |= 1 << (bits - 1 - b);
        p->rev[i] = r;
    }
    for (int h = 1; h < n; h <<= 1)
        for (int j = 0; j < h; j++) {
            p->twr[h - 1 + j] = (float)cos(M_PI * j / h);
            p->twi[h - 1 + j] = (float)-sin(M_PI * j / h);
        }
    for (int k = 0; k <= n; k++) {
        p->pc[k] = (float)cos(M_PI * k / n);
        p->ps[k] = (float)sin(M_PI * k / n);
    }
    return 0;
}

static void rfft_free(rfft_t *p) {
    free(p->rev);
    free(p->twr);
    free(p->twi);
    free(p->pc);
    free(p->ps);
    free(p->zr);
    free(p->zi);
    memset(p, 0, sizeof *p);
}

/* One pass of an in-place, unscaled radix-2 FFT on data already in bit-reversed order: butterflies of half-span h
 * (4, 8 ... n/2). sign 1: forward (e^-i), -1: inverse. NEON on the S-4: four butterflies at a time. */
static void cfft_pass(const rfft_t *p, float *re, float *im, int h, float sign) {
    const int n = p->n;
    const float *wr = p->twr + h - 1, *wi = p->twi + h - 1;
    for (int i = 0; i < n; i += 2 * h) {
        float *ar = re + i, *ai = im + i, *br = re + i + h, *bi = im + i + h;
#ifdef CV_NEON
        const float32x4_t sg = vdupq_n_f32(sign);
        for (int j = 0; j < h; j += 4) {
            const float32x4_t c = vld1q_f32(wr + j), s = vmulq_f32(sg, vld1q_f32(wi + j));
            const float32x4_t xr = vld1q_f32(br + j), xi = vld1q_f32(bi + j);
            const float32x4_t tr = vfmsq_f32(vmulq_f32(xr, c), xi, s), ti = vfmaq_f32(vmulq_f32(xr, s), xi, c);
            const float32x4_t yr = vld1q_f32(ar + j), yi = vld1q_f32(ai + j);
            vst1q_f32(br + j, vsubq_f32(yr, tr));
            vst1q_f32(bi + j, vsubq_f32(yi, ti));
            vst1q_f32(ar + j, vaddq_f32(yr, tr));
            vst1q_f32(ai + j, vaddq_f32(yi, ti));
        }
#else
        for (int j = 0; j < h; j++) {
            const float c = wr[j], s = sign * wi[j];
            const float tr = br[j] * c - bi[j] * s, ti = br[j] * s + bi[j] * c;
            br[j] = ar[j] - tr;
            bi[j] = ai[j] - ti;
            ar[j] += tr;
            ai[j] += ti;
        }
#endif
    }
}

/* The first two passes (half-spans 1 and 2) at once: their twiddles are 1 and -i (forward) or +i (inverse). */
static void cfft_first(const rfft_t *p, float *re, float *im, float sign) {
    for (int i = 0; i < p->n; i += 4) {
        float *r = re + i, *m = im + i;
        const float a0r = r[0] + r[1], a0i = m[0] + m[1], a1r = r[0] - r[1], a1i = m[0] - m[1];
        const float a2r = r[2] + r[3], a2i = m[2] + m[3], a3r = r[2] - r[3], a3i = m[2] - m[3];
        const float tr = sign * a3i, ti = -sign * a3r; /* a3 times -i (forward) or +i (inverse) */
        r[0] = a0r + a2r;
        m[0] = a0i + a2i;
        r[2] = a0r - a2r;
        m[2] = a0i - a2i;
        r[1] = a1r + tr;
        m[1] = a1i + ti;
        r[3] = a1r - tr;
        m[3] = a1i - ti;
    }
}

/* How many phases a real FFT of this size takes (rfft_fwd_phase, rfft_inv_phase). n is at least 8. */
static int rfft_phases(const rfft_t *p) { return p->logn + 1; }

/* The real FFT of x[0..2n) to X[0..n] (split arrays, exact forward transform) in phases of about n operations each:
 * 0 loads x into the scratch in bit-reversed order, 1 is the first two passes, 2..logn-1 the others (half-span
 * 4 to n/2), logn makes X. */
static void rfft_fwd_phase(const rfft_t *p, int ph, const float *x, float *Xr, float *Xi) {
    const int n = p->n;
    float *zr = p->zr, *zi = p->zi;
    if (ph == 0) {
        for (int k = 0; k < n; k++) {
            const int j = p->rev[k];
            zr[j] = x[2 * k];
            zi[j] = x[2 * k + 1];
        }
    } else if (ph == 1) {
        cfft_first(p, zr, zi, 1.0f);
    } else if (ph < p->logn) {
        cfft_pass(p, zr, zi, 1 << ph, 1.0f);
    } else {
        /* X[k] and X[n-k] together: both come from Z[k] and Z[n-k] */
        for (int k = 0; k <= n / 2; k++) {
            const int k2 = k == 0 ? 0 : n - k;
            const float a = zr[k], b = zi[k], c = zr[k2], d = zi[k2];
            const float er = 0.5f * (a + c), ei = 0.5f * (b - d), or_ = 0.5f * (b + d), oi = -0.5f * (a - c);
            const float wc = p->pc[k], ws = p->ps[k];
            Xr[k] = er + wc * or_ + ws * oi;
            Xi[k] = ei + wc * oi - ws * or_;
            /* for n-k: E and O become their conjugates, and the twiddle is (-wc, ws) */
            Xr[n - k] = er - wc * or_ - ws * oi;
            Xi[n - k] = -ei + wc * oi - ws * or_;
        }
    }
}

/* The inverse, scaled by 2n, keeping only the last half: out[0..n) = 2n * x[n..2n). Phases: 0 turns X into the
 * half-size complex spectrum (in bit-reversed order), 1..logn-1 are the passes as above, logn writes out. */
static void rfft_inv_phase(const rfft_t *p, int ph, const float *Xr, const float *Xi, float *out) {
    const int n = p->n;
    float *zr = p->zr, *zi = p->zi;
    if (ph == 0) {
        for (int k = 0; k <= n / 2; k++) {
            const float a = Xr[k], b = Xi[k], c = Xr[n - k], d = Xi[n - k];
            const float er = a + c, ei = b - d, tr = a - c, ti = b + d;
            const float wc = p->pc[k], ws = p->ps[k];
            const float or_ = tr * wc - ti * ws, oi = tr * ws + ti * wc;
            int j = p->rev[k];
            zr[j] = er - oi;
            zi[j] = ei + or_;
            if (k == 0 || 2 * k == n)
                continue;
            /* for n-k: E is conj(E); T is -conj(T) and the twiddle (-wc, ws) */
            const float or2 = tr * wc - ti * ws, oi2 = -(tr * ws + ti * wc);
            j = p->rev[n - k];
            zr[j] = er - oi2;
            zi[j] = -ei + or2;
        }
    } else if (ph == 1) {
        cfft_first(p, zr, zi, -1.0f);
    } else if (ph < p->logn) {
        cfft_pass(p, zr, zi, 1 << ph, -1.0f);
    } else {
        for (int k = 0; k < n / 2; k++) {
            out[2 * k] = zr[n / 2 + k];
            out[2 * k + 1] = zi[n / 2 + k];
        }
    }
}

static void rfft_fwd(const rfft_t *p, const float *x, float *Xr, float *Xi) {
    for (int ph = 0; ph < rfft_phases(p); ph++)
        rfft_fwd_phase(p, ph, x, Xr, Xi);
}

static void rfft_inv_tail(const rfft_t *p, const float *Xr, const float *Xi, float *out) {
    for (int ph = 0; ph < rfft_phases(p); ph++)
        rfft_inv_phase(p, ph, Xr, Xi, out);
}

/* ---------------------------------------------------------------------------------------------------------------
 * The partitioned convolver: one IR per output channel. Stereo in: left in to left out, right in to right out.
 * Mono in (CV_MONO): the caller passes one signal, and both IRs take it; it saves a forward FFT per block and the
 * second input history. Half (CV_HALF): after stage 0, the IR's spectra and the input's are kept as 16-bit floats,
 * which halves the memory read for them: in the S-4 app that memory traffic, not the arithmetic, is what costs most
 * (four reverbs running at once each take about twice the CPU of one alone). The error is under 1/600 of the
 * output's RMS (about -56 dB) at its worst.
 * ------------------------------------------------------------------------------------------------------------ */
#define CV_MONO 1
#define CV_HALF 2

typedef struct {
    int N, m, P, start, F, U;         /* block size, B-steps per block, partitions, IR offset, FFT phases, units */
    int nin, half;                    /* input channels (1 or 2); the spectra (IR's and input's) are 16-bit */
    rfft_t fft;
    float *Hr[2], *Hi[2];             /* the IR's partitions, P x (N+1) bins, scaled by 1/(2N); or as 16-bit: */
    uint16_t *Gr[2], *Gi[2];          /* the same times gain[ch], which the inverse FFT's output takes out */
    float gain[2];
    float *Xr[2], *Xi[2];             /* the last P input blocks' spectra (a ring), per input channel; or as 16-bit: */
    uint16_t *Yr[2], *Yi[2];          /* the same times xs = 1/sqrt(2N), which keeps them in half precision's range */
    float *Tr, *Ti, xs;               /* (16-bit) the forward FFT's output, before it goes into the ring */
    float *Ar[2], *Ai[2];             /* the sum being built, N+1 bins */
    float *tin[2], *snap[2];          /* input: [previous block | block being filled], and the copy being worked on */
    float *ready[2], *next[2];        /* output being played, and the one being made */
    int head, r;                      /* newest spectrum in the ring; step within the block */
} cv_stage_t;

typedef struct {
    int B, nst, len, nin;
    cv_stage_t st[CV_MAXST];
    size_t bytes;
} conv_t;

/* IEEE half precision, by hand (the S-4 reads them with NEON; the PC test does it this way). */
static uint16_t cv_f2h(float f) {
    uint32_t x;
    memcpy(&x, &f, 4);
    const uint32_t sign = (x >> 16) & 0x8000, m = x & 0x7fffff;
    const int e = (int)((x >> 23) & 0xff) - 127 + 15;
    if (e >= 31)
        return (uint16_t)(sign | 0x7bff); /* clamp to the largest */
    if (e <= 0) {
        if (e < -10)
            return (uint16_t)sign;
        const uint32_t mm = m | 0x800000, t = (uint32_t)(14 - e);
        uint32_t hm = mm >> t;
        if ((mm >> (t - 1)) & 1)
            hm++;
        return (uint16_t)(sign | hm);
    }
    uint32_t h = sign | ((uint32_t)e << 10) | (m >> 13);
    if (m & 0x1000)
        h++;
    return (uint16_t)h;
}

static float cv_h2f(uint16_t h) {
    const uint32_t s = (uint32_t)(h & 0x8000) << 16, e = (h >> 10) & 0x1f, m = h & 0x3ff;
    uint32_t bits;
    if (e == 0) {
        const float f = m * (1.0f / 16777216.0f);
        return s ? -f : f;
    }
    bits = e == 31 ? (s | 0x7f800000 | (m << 13)) : (s | ((e + 112) << 23) | (m << 13));
    float f;
    memcpy(&f, &bits, 4);
    return f;
}

#ifdef CV_NOPF
#define CV_PF(p) ((void)(p))
#else
#define CV_PF(p) __builtin_prefetch((p) + 64) /* 256 bytes ahead (for 16-bit, 128) */
#endif
/* dst = 16-bit (src * g), n values. */
static void cv_store_h(uint16_t *restrict dst, const float *restrict src, float g, int n) {
    int k = 0;
#ifdef CV_NEON
    for (; k + 4 <= n; k += 4)
        vst1_u16(dst + k, vreinterpret_u16_f16(vcvt_f16_f32(vmulq_n_f32(vld1q_f32(src + k), g))));
#endif
    for (; k < n; k++)
        dst[k] = cv_f2h(src[k] * g);
}

static void cv_cmac(float *restrict ar, float *restrict ai, const float *restrict xr, const float *restrict xi,
                    const float *restrict hr, const float *restrict hi, int n) {
    int k = 0;
#ifdef CV_NEON
    for (; k + 4 <= n; k += 4) {
        if (!(k & 15)) {
            CV_PF(xr + k), CV_PF(xi + k), CV_PF(hr + k), CV_PF(hi + k);
        }
        const float32x4_t a = vld1q_f32(xr + k), b = vld1q_f32(xi + k), c = vld1q_f32(hr + k), d = vld1q_f32(hi + k);
        vst1q_f32(ar + k, vfmsq_f32(vfmaq_f32(vld1q_f32(ar + k), a, c), b, d));
        vst1q_f32(ai + k, vfmaq_f32(vfmaq_f32(vld1q_f32(ai + k), a, d), b, c));
    }
#endif
    for (; k < n; k++) {
        ar[k] += xr[k] * hr[k] - xi[k] * hi[k];
        ai[k] += xr[k] * hi[k] + xi[k] * hr[k];
    }
}

#define CV_LDH(p) vcvt_f32_f16(vreinterpret_f16_u16(vld1_u16(p)))
static void cv_cmac_h(float *restrict ar, float *restrict ai, const uint16_t *restrict xr,
                      const uint16_t *restrict xi, const uint16_t *restrict hr, const uint16_t *restrict hi, int n) {
    int k = 0;
#ifdef CV_NEON
    for (; k + 4 <= n; k += 4) {
        if (!(k & 31)) {
            CV_PF(xr + k), CV_PF(xi + k), CV_PF(hr + k), CV_PF(hi + k);
        }
        const float32x4_t a = CV_LDH(xr + k), b = CV_LDH(xi + k), c = CV_LDH(hr + k), d = CV_LDH(hi + k);
        vst1q_f32(ar + k, vfmsq_f32(vfmaq_f32(vld1q_f32(ar + k), a, c), b, d));
        vst1q_f32(ai + k, vfmaq_f32(vfmaq_f32(vld1q_f32(ai + k), a, d), b, c));
    }
#endif
    for (; k < n; k++) {
        const float a = cv_h2f(xr[k]), b = cv_h2f(xi[k]), c = cv_h2f(hr[k]), d = cv_h2f(hi[k]);
        ar[k] += a * c - b * d;
        ai[k] += a * d + b * c;
    }
}

/* Mono in: both outputs from one read of the input's spectrum, the memory traffic being what limits these loops in
 * the S-4 app (its other threads share the cache and the memory). */
static void cv_cmac2(float *restrict ar0, float *restrict ai0, float *restrict ar1, float *restrict ai1,
                     const float *restrict xr, const float *restrict xi, const float *restrict hr0,
                     const float *restrict hi0, const float *restrict hr1, const float *restrict hi1, int n) {
    int k = 0;
#ifdef CV_NEON
    for (; k + 4 <= n; k += 4) {
        if (!(k & 15)) {
            CV_PF(xr + k), CV_PF(xi + k), CV_PF(hr0 + k), CV_PF(hi0 + k), CV_PF(hr1 + k), CV_PF(hi1 + k);
        }
        const float32x4_t a = vld1q_f32(xr + k), b = vld1q_f32(xi + k);
        const float32x4_t c0 = vld1q_f32(hr0 + k), d0 = vld1q_f32(hi0 + k);
        const float32x4_t c1 = vld1q_f32(hr1 + k), d1 = vld1q_f32(hi1 + k);
        vst1q_f32(ar0 + k, vfmsq_f32(vfmaq_f32(vld1q_f32(ar0 + k), a, c0), b, d0));
        vst1q_f32(ai0 + k, vfmaq_f32(vfmaq_f32(vld1q_f32(ai0 + k), a, d0), b, c0));
        vst1q_f32(ar1 + k, vfmsq_f32(vfmaq_f32(vld1q_f32(ar1 + k), a, c1), b, d1));
        vst1q_f32(ai1 + k, vfmaq_f32(vfmaq_f32(vld1q_f32(ai1 + k), a, d1), b, c1));
    }
#endif
    for (; k < n; k++) {
        ar0[k] += xr[k] * hr0[k] - xi[k] * hi0[k];
        ai0[k] += xr[k] * hi0[k] + xi[k] * hr0[k];
        ar1[k] += xr[k] * hr1[k] - xi[k] * hi1[k];
        ai1[k] += xr[k] * hi1[k] + xi[k] * hr1[k];
    }
}

static void cv_cmac2_h(float *restrict ar0, float *restrict ai0, float *restrict ar1, float *restrict ai1,
                       const uint16_t *restrict xr, const uint16_t *restrict xi, const uint16_t *restrict hr0,
                       const uint16_t *restrict hi0, const uint16_t *restrict hr1, const uint16_t *restrict hi1,
                       int n) {
    int k = 0;
#ifdef CV_NEON
    for (; k + 4 <= n; k += 4) {
        if (!(k & 31)) {
            CV_PF(xr + k), CV_PF(xi + k), CV_PF(hr0 + k), CV_PF(hi0 + k), CV_PF(hr1 + k), CV_PF(hi1 + k);
        }
        const float32x4_t a = CV_LDH(xr + k), b = CV_LDH(xi + k);
        const float32x4_t c0 = CV_LDH(hr0 + k), d0 = CV_LDH(hi0 + k), c1 = CV_LDH(hr1 + k), d1 = CV_LDH(hi1 + k);
        vst1q_f32(ar0 + k, vfmsq_f32(vfmaq_f32(vld1q_f32(ar0 + k), a, c0), b, d0));
        vst1q_f32(ai0 + k, vfmaq_f32(vfmaq_f32(vld1q_f32(ai0 + k), a, d0), b, c0));
        vst1q_f32(ar1 + k, vfmsq_f32(vfmaq_f32(vld1q_f32(ar1 + k), a, c1), b, d1));
        vst1q_f32(ai1 + k, vfmaq_f32(vfmaq_f32(vld1q_f32(ai1 + k), a, d1), b, c1));
    }
#endif
    for (; k < n; k++) {
        const float a = cv_h2f(xr[k]), b = cv_h2f(xi[k]);
        const float c0 = cv_h2f(hr0[k]), d0 = cv_h2f(hi0[k]), c1 = cv_h2f(hr1[k]), d1 = cv_h2f(hi1[k]);
        ar0[k] += a * c0 - b * d0;
        ai0[k] += a * d0 + b * c0;
        ar1[k] += a * c1 - b * d1;
        ai1[k] += a * d1 + b * c1;
    }
}

static void conv_free(conv_t *c) {
    for (int s = 0; s < CV_MAXST; s++) {
        cv_stage_t *st = &c->st[s];
        rfft_free(&st->fft);
        free(st->Tr);
        free(st->Ti);
        for (int ch = 0; ch < 2; ch++) {
            free(st->Hr[ch]);
            free(st->Hi[ch]);
            free(st->Gr[ch]);
            free(st->Gi[ch]);
            free(st->Xr[ch]);
            free(st->Xi[ch]);
            free(st->Yr[ch]);
            free(st->Yi[ch]);
            free(st->Ar[ch]);
            free(st->Ai[ch]);
            free(st->tin[ch]);
            free(st->snap[ch]);
            free(st->ready[ch]);
            free(st->next[ch]);
        }
    }
    memset(c, 0, sizeof *c);
}

/* blocks: increasing powers of two, the first at most CV_MAXB. ir[0] and ir[1]: len samples each. flags: CV_MONO,
 * CV_HALF. */
static int conv_build(conv_t *c, float *const ir[2], int len, const int *blocks, int nblocks, int flags) {
    memset(c, 0, sizeof *c);
    if (len < 1 || nblocks < 1)
        return -1;
    c->B = blocks[0];
    c->len = len;
    c->nin = flags & CV_MONO ? 1 : 2;
    for (int s = 0; s < nblocks && s < CV_MAXST; s++) {
        const int N = blocks[s], start = s ? 2 * N : 0;
        if (start >= len)
            break;
        const int end = (s + 1 < nblocks && 2 * blocks[s + 1] < len) ? 2 * blocks[s + 1] : len;
        cv_stage_t *st = &c->st[c->nst++];
        st->N = N;
        st->m = N / c->B;
        st->start = start;
        st->P = (end - start + N - 1) / N;
        st->nin = c->nin;
        st->half = s > 0 && (flags & CV_HALF);
        if (rfft_init(&st->fft, N, &c->bytes))
            goto fail;
        st->F = rfft_phases(&st->fft);
        st->U = (st->nin + 2) * st->F + (st->nin == 1 ? st->P : 2 * st->P);
        const size_t N1 = (size_t)N + 1, nbins = (size_t)st->P * N1, spec = nbins * sizeof(float);
        st->xs = 1.0f / sqrtf(2.0f * N);
        if (st->half) {
            st->Tr = cv_alloc(N1 * sizeof(float), &c->bytes);
            st->Ti = cv_alloc(N1 * sizeof(float), &c->bytes);
            if (!st->Tr || !st->Ti)
                goto fail;
        }
        float *buf = malloc(2 * (size_t)N * sizeof(float));
        if (!buf)
            goto fail;
        for (int ch = 0; ch < 2; ch++) {
            st->Hr[ch] = cv_alloc(spec, NULL); /* kept only in full precision */
            st->Hi[ch] = cv_alloc(spec, NULL);
            if (ch < st->nin && st->half) {
                st->Yr[ch] = cv_alloc(nbins * sizeof(uint16_t), &c->bytes);
                st->Yi[ch] = cv_alloc(nbins * sizeof(uint16_t), &c->bytes);
            } else if (ch < st->nin) {
                st->Xr[ch] = cv_alloc(spec, &c->bytes);
                st->Xi[ch] = cv_alloc(spec, &c->bytes);
            }
            if (ch < st->nin) {
                st->snap[ch] = cv_alloc(2 * (size_t)N * sizeof(float), &c->bytes);
                st->tin[ch] = cv_alloc(2 * (size_t)N * sizeof(float), &c->bytes);
            }
            st->Ar[ch] = cv_alloc(N1 * sizeof(float), &c->bytes);
            st->Ai[ch] = cv_alloc(N1 * sizeof(float), &c->bytes);
            st->ready[ch] = cv_alloc((size_t)N * sizeof(float), &c->bytes);
            st->next[ch] = cv_alloc((size_t)N * sizeof(float), &c->bytes);
            if (!st->Hr[ch] || !st->Hi[ch] || (ch < st->nin && (!(st->half ? (void *)st->Yr[ch] : st->Xr[ch]) ||
                !(st->half ? (void *)st->Yi[ch] : st->Xi[ch]) || !st->tin[ch] || !st->snap[ch])) || !st->Ar[ch] || !st->Ai[ch] || !st->ready[ch] || !st->next[ch]) {
                free(buf);
                goto fail;
            }
            const float scale = 1.0f / (2.0f * N);
            float peak = 0;
            for (int j = 0; j < st->P; j++) {
                const int a = start + j * N, b = a + N < end ? a + N : end;
                memset(buf, 0, 2 * (size_t)N * sizeof(float));
                memcpy(buf, ir[ch] + a, (size_t)(b - a) * sizeof(float));
                float *hr = st->Hr[ch] + j * N1, *hi = st->Hi[ch] + j * N1;
                rfft_fwd(&st->fft, buf, hr, hi);
                for (size_t k = 0; k < N1; k++) {
                    hr[k] *= scale;
                    hi[k] *= scale;
                    peak = fmaxf(peak, fmaxf(fabsf(hr[k]), fabsf(hi[k])));
                }
            }
            if (st->half) { /* scaled so the largest bin is near 1, well inside half precision's range */
                st->gain[ch] = peak > 0 ? exp2f(floorf(log2f(1.0f / peak))) : 1.0f;
                st->Gr[ch] = cv_alloc(nbins * sizeof(uint16_t), &c->bytes);
                st->Gi[ch] = cv_alloc(nbins * sizeof(uint16_t), &c->bytes);
                if (!st->Gr[ch] || !st->Gi[ch]) {
                    free(buf);
                    goto fail;
                }
                for (size_t k = 0; k < nbins; k++) {
                    st->Gr[ch][k] = cv_f2h(st->Hr[ch][k] * st->gain[ch]);
                    st->Gi[ch][k] = cv_f2h(st->Hi[ch][k] * st->gain[ch]);
                }
                free(st->Hr[ch]);
                free(st->Hi[ch]);
                st->Hr[ch] = st->Hi[ch] = NULL;
            } else {
                st->gain[ch] = 1;
                c->bytes += 2 * spec;
            }
        }
        free(buf);
    }
    return 0;
fail:
    conv_free(c);
    return -1;
}

static void conv_reset(conv_t *c) {
    for (int s = 0; s < c->nst; s++) {
        cv_stage_t *st = &c->st[s];
        const size_t N = st->N, N1 = N + 1, spec = (size_t)st->P * N1 * sizeof(float);
        for (int ch = 0; ch < 2; ch++) {
            if (ch < st->nin && st->half) {
                memset(st->Yr[ch], 0, spec / 2);
                memset(st->Yi[ch], 0, spec / 2);
            } else if (ch < st->nin) {
                memset(st->Xr[ch], 0, spec);
                memset(st->Xi[ch], 0, spec);
            }
            if (ch < st->nin) {
                memset(st->tin[ch], 0, 2 * N * sizeof(float));
                memset(st->snap[ch], 0, 2 * N * sizeof(float));
            }
            memset(st->Ar[ch], 0, N1 * sizeof(float));
            memset(st->Ai[ch], 0, N1 * sizeof(float));
            memset(st->ready[ch], 0, N * sizeof(float));
            memset(st->next[ch], 0, N * sizeof(float));
        }
        st->head = st->r = 0;
    }
}

/* Both outputs' acc += X[slot] * H[ch][j], for one partition (mono in). */
static void cv_mac2(cv_stage_t *st, int j, int slot) {
    const size_t N1 = (size_t)st->N + 1, x = (size_t)slot * N1, h = (size_t)j * N1;
    if (st->half)
        cv_cmac2_h(st->Ar[0], st->Ai[0], st->Ar[1], st->Ai[1], st->Yr[0] + x, st->Yi[0] + x, st->Gr[0] + h,
                   st->Gi[0] + h, st->Gr[1] + h, st->Gi[1] + h, (int)N1);
    else
        cv_cmac2(st->Ar[0], st->Ai[0], st->Ar[1], st->Ai[1], st->Xr[0] + x, st->Xi[0] + x, st->Hr[0] + h,
                 st->Hi[0] + h, st->Hr[1] + h, st->Hi[1] + h, (int)N1);
}

/* acc[ch] += X[slot] * H[ch][j], for one partition. */
static void cv_mac(cv_stage_t *st, int ch, int j, int slot) {
    const size_t N1 = (size_t)st->N + 1, x = (size_t)slot * N1, h = (size_t)j * N1;
    const int xc = st->nin > 1 ? ch : 0;
    if (st->half)
        cv_cmac_h(st->Ar[ch], st->Ai[ch], st->Yr[xc] + x, st->Yi[xc] + x, st->Gr[ch] + h, st->Gi[ch] + h, (int)N1);
    else
        cv_cmac(st->Ar[ch], st->Ai[ch], st->Xr[xc] + x, st->Xi[xc] + x, st->Hr[ch] + h, st->Hi[ch] + h, (int)N1);
}

/* One unit of a later stage's work. In order: the forward FFT of each input channel, phase by phase; a
 * multiply-add per partition, L and R in turn (each a whole spectrum, read straight through: on the S-4 that is
 * faster than slices); the inverse FFTs of L and R, phase by phase. With mono in, a unit does both outputs' multiply-add for its partition. The FFTs share one scratch, so they run one
 * after the other. */
static void cv_unit(cv_stage_t *st, int u) {
    const int F = st->F, FI = st->nin * F, M = FI + (st->nin == 1 ? st->P : 2 * st->P);
    const size_t N1 = (size_t)st->N + 1;
    if (u < FI) {
        const int ch = u / F, ph = u - ch * F;
        if (ph == 0) {
            if (ch == 0)
                st->head = st->head + 1 == st->P ? 0 : st->head + 1;
            memset(st->Ar[ch], 0, N1 * sizeof(float));
            memset(st->Ai[ch], 0, N1 * sizeof(float));
            if (st->nin == 1) {
                memset(st->Ar[1], 0, N1 * sizeof(float));
                memset(st->Ai[1], 0, N1 * sizeof(float));
            }
        }
        const size_t o = (size_t)st->head * N1;
        if (st->half) {
            rfft_fwd_phase(&st->fft, ph, st->snap[ch], st->Tr, st->Ti);
            if (ph == F - 1) {
                cv_store_h(st->Yr[ch] + o, st->Tr, st->xs, (int)N1);
                cv_store_h(st->Yi[ch] + o, st->Ti, st->xs, (int)N1);
            }
        } else {
            rfft_fwd_phase(&st->fft, ph, st->snap[ch], st->Xr[ch] + o, st->Xi[ch] + o);
        }
    } else if (u < M) {
        const int j = st->nin == 1 ? u - FI : (u - FI) >> 1, ch = (u - FI) & 1;
        int slot = st->head - j;
        if (slot < 0)
            slot += st->P;
        if (st->nin == 1)
            cv_mac2(st, j, slot);
        else
            cv_mac(st, ch, j, slot);
    } else {
        const int ch = u - M >= F, ph = u - M - ch * F;
        rfft_inv_phase(&st->fft, ph, st->Ar[ch], st->Ai[ch], st->next[ch]);
        if (ph == F - 1 && st->half) {
            const float g = 1.0f / (st->gain[ch] * st->xs);
            for (int i = 0; i < st->N; i++)
                st->next[ch][i] *= g;
        }
    }
}

/* One step: B samples in per input channel (in1 is ignored with CV_MONO), the same B samples' output out (no
 * delay of its own). */
static void conv_step(conv_t *c, const float *in0, const float *in1, float *out0, float *out1) {
    const int B = c->B, nin = c->nin;
    const float *in[2] = {in0, in1};
    float *out[2] = {out0, out1};

    cv_stage_t *s0 = &c->st[0];
    const size_t B1 = (size_t)B + 1;
    s0->head = s0->head + 1 == s0->P ? 0 : s0->head + 1;
    for (int ch = 0; ch < nin; ch++) {
        float *tin = s0->tin[ch];
        memcpy(tin + B, in[ch], (size_t)B * sizeof(float));
        const size_t o = (size_t)s0->head * B1;
        rfft_fwd(&s0->fft, tin, s0->Xr[ch] + o, s0->Xi[ch] + o);
        memcpy(tin, tin + B, (size_t)B * sizeof(float));
    }
    for (int ch = 0; ch < 2; ch++) {
        memset(s0->Ar[ch], 0, B1 * sizeof(float));
        memset(s0->Ai[ch], 0, B1 * sizeof(float));
    }
    int slot = s0->head;
    for (int j = 0; j < s0->P; j++) {
        if (nin == 1) {
            cv_mac2(s0, j, slot);
        } else {
            cv_mac(s0, 0, j, slot);
            cv_mac(s0, 1, j, slot);
        }
        slot = slot ? slot - 1 : s0->P - 1;
    }
    for (int ch = 0; ch < 2; ch++)
        rfft_inv_tail(&s0->fft, s0->Ar[ch], s0->Ai[ch], out[ch]);

    for (int s = 1; s < c->nst; s++) {
        cv_stage_t *st = &c->st[s];
        const int N = st->N, r = st->r;
        for (int ch = 0; ch < nin; ch++)
            memcpy(st->tin[ch] + N + r * B, in[ch], (size_t)B * sizeof(float));
        for (int ch = 0; ch < 2; ch++) {
            const float *rd = st->ready[ch] + r * B;
            for (int i = 0; i < B; i++)
                out[ch][i] += rd[i];
        }
        const int u0 = r * st->U / st->m, u1 = (r + 1) * st->U / st->m;
        for (int u = u0; u < u1; u++)
            cv_unit(st, u);
        if (r == st->m - 1) {
            for (int ch = 0; ch < 2; ch++) {
                float *t = st->ready[ch];
                st->ready[ch] = st->next[ch];
                st->next[ch] = t;
            }
            for (int ch = 0; ch < nin; ch++) {
                memcpy(st->snap[ch], st->tin[ch], 2 * (size_t)N * sizeof(float));
                memcpy(st->tin[ch], st->tin[ch] + N, (size_t)N * sizeof(float));
            }
            st->r = 0;
        } else {
            st->r = r + 1;
        }
    }
}

/* "64x16 512x14 4096x29": each stage's block size and partition count. */
static void conv_describe(const conv_t *c, char *out, size_t n) {
    out[0] = 0;
    for (int s = 0; s < c->nst; s++)
        snprintf(out + strlen(out), n - strlen(out), "%s%dx%d", s ? " " : "", c->st[s].N, c->st[s].P);
}

/* ---------------------------------------------------------------------------------------------------------------
 * Settings: settings.txt beside the plugin, "key = value" lines, # starts a comment.
 * ------------------------------------------------------------------------------------------------------------ */
typedef struct {
    char ir[200];                      /* "synth", or a WAV file in the plugin's folder */
    double decay, bright, dark, size, early, attack, length, gain, seed;
    int reverse, normalize;
    double mix, predelay, lowcut, highcut, width, level;
    int blocks[CV_MAXST], nblocks;
    int mono_in, half;                 /* input = mono; half = on (conv_build's CV_MONO, CV_HALF) */
    int knobs;                         /* 0 off, 1 on, 2 auto */
    int log;
    int timing;                        /* time each audio call and log it (log = on) */
} conv_conf_t;

static void conf_defaults(conv_conf_t *c) {
    memset(c, 0, sizeof *c);
    snprintf(c->ir, sizeof c->ir, "synth");
    c->decay = 2.0;
    c->bright = 9000;
    c->dark = 2000;
    c->size = 20;
    c->early = 8;
    c->attack = 0.01;
    c->length = 0;
    c->gain = 0;
    c->seed = 1;
    c->reverse = 0;
    c->normalize = 1;
    c->mix = 0.35;
    c->predelay = 10;
    c->lowcut = 120;
    c->highcut = 12000;
    c->width = 1;
    c->level = 0;
    c->blocks[0] = 64;
    c->blocks[1] = 512;
    c->blocks[2] = 4096;
    c->nblocks = 3;
    c->mono_in = 1;
    c->half = 1;
    c->knobs = 2;
    c->log = 1;
}

static double cv_clamp(double v, double lo, double hi) { return v < lo ? lo : v > hi ? hi : v; }

static void conf_clamp(conv_conf_t *c) {
    c->decay = cv_clamp(c->decay, 0.05, CV_MAXLEN_S);
    c->bright = cv_clamp(c->bright, 200, 20000);
    c->dark = cv_clamp(c->dark, 100, 20000);
    c->size = cv_clamp(c->size, 0, 200);
    c->early = cv_clamp(c->early, 0, 64);
    c->attack = cv_clamp(c->attack, 0, 6);
    c->length = cv_clamp(c->length, 0, CV_MAXLEN_S);
    c->gain = cv_clamp(c->gain, -40, 24);
    c->mix = cv_clamp(c->mix, 0, 1);
    c->predelay = cv_clamp(c->predelay, 0, CV_MAXPRE_MS);
    c->lowcut = cv_clamp(c->lowcut, 20, 1000);
    c->highcut = cv_clamp(c->highcut, 1000, 20000);
    c->width = cv_clamp(c->width, 0, 2);
    c->level = cv_clamp(c->level, -60, 24);
}

static int conf_onoff(const char *v) {
    return !strcmp(v, "on") || !strcmp(v, "yes") || !strcmp(v, "true") || !strcmp(v, "1");
}

static char *cv_trim(char *s) {
    while (*s && isspace((unsigned char)*s))
        s++;
    char *e = s + strlen(s);
    while (e > s && isspace((unsigned char)e[-1]))
        *--e = 0;
    return s;
}

/* Parses settings text. Returns how many lines it couldn't use, and lists their keys in bad. */
static int conf_parse(conv_conf_t *c, const char *text, char *bad, size_t badn) {
    int nbad = 0;
    if (bad && badn)
        bad[0] = 0;
    const char *p = text;
    while (*p) {
        char line[512];
        size_t n = strcspn(p, "\n");
        size_t k = n < sizeof line - 1 ? n : sizeof line - 1;
        memcpy(line, p, k);
        line[k] = 0;
        p += n + (p[n] == '\n');
        char *hash = strchr(line, '#');
        if (hash)
            *hash = 0;
        char *eq = strchr(line, '=');
        char *key = cv_trim(line);
        if (!*key)
            continue;
        if (!eq) {
            nbad++;
            if (bad)
                snprintf(bad + strlen(bad), badn - strlen(bad), "%s%s", *bad ? ", " : "", key);
            continue;
        }
        *eq = 0;
        key = cv_trim(key);
        char *raw = cv_trim(eq + 1);
        char val[200];
        snprintf(val, sizeof val, "%s", raw);
        for (char *q = key; *q; q++)
            *q = (char)tolower((unsigned char)*q);
        for (char *q = val; *q; q++)
            *q = (char)tolower((unsigned char)*q);
        const double d = atof(val);
        int ok = 1;
        if (!strcmp(key, "ir"))
            snprintf(c->ir, sizeof c->ir, "%s", !strcmp(val, "synth") ? "synth" : raw);
        else if (!strcmp(key, "decay"))
            c->decay = d;
        else if (!strcmp(key, "bright"))
            c->bright = d;
        else if (!strcmp(key, "dark"))
            c->dark = d;
        else if (!strcmp(key, "size"))
            c->size = d;
        else if (!strcmp(key, "early"))
            c->early = d;
        else if (!strcmp(key, "attack"))
            c->attack = d;
        else if (!strcmp(key, "length"))
            c->length = d;
        else if (!strcmp(key, "gain"))
            c->gain = d;
        else if (!strcmp(key, "seed"))
            c->seed = d;
        else if (!strcmp(key, "reverse"))
            c->reverse = conf_onoff(val);
        else if (!strcmp(key, "normalize"))
            c->normalize = conf_onoff(val);
        else if (!strcmp(key, "mix"))
            c->mix = d;
        else if (!strcmp(key, "predelay"))
            c->predelay = d;
        else if (!strcmp(key, "lowcut"))
            c->lowcut = d;
        else if (!strcmp(key, "highcut"))
            c->highcut = d;
        else if (!strcmp(key, "width"))
            c->width = d;
        else if (!strcmp(key, "level"))
            c->level = d;
        else if (!strcmp(key, "knobs"))
            c->knobs = !strcmp(val, "auto") ? 2 : conf_onoff(val);
        else if (!strcmp(key, "log"))
            c->log = conf_onoff(val);
        else if (!strcmp(key, "timing"))
            c->timing = conf_onoff(val);
        else if (!strcmp(key, "input"))
            ok = !strcmp(val, "mono") || !strcmp(val, "stereo"), c->mono_in = !strcmp(val, "mono");
        else if (!strcmp(key, "half"))
            c->half = conf_onoff(val);
        else if (!strcmp(key, "partitions")) {
            int b[CV_MAXST], nb = 0;
            char *q = val;
            while (*q && nb < CV_MAXST) {
                long v = strtol(q, &q, 10);
                if (v <= 0)
                    break;
                b[nb++] = (int)v;
                while (*q && !isdigit((unsigned char)*q))
                    q++;
            }
            ok = nb > 0 && b[0] >= 16 && b[0] <= CV_MAXB;
            for (int i = 0; ok && i < nb; i++)
                ok = (b[i] & (b[i] - 1)) == 0 && b[i] <= CV_MAXN && (i == 0 || b[i] > b[i - 1]);
            if (ok) {
                memcpy(c->blocks, b, sizeof b);
                c->nblocks = nb;
            }
        } else
            ok = 0;
        if (!ok) {
            nbad++;
            if (bad)
                snprintf(bad + strlen(bad), badn - strlen(bad), "%s%s", *bad ? ", " : "", key);
        }
    }
    conf_clamp(c);
    return nbad;
}

/* Reads a settings file over c. -1 if it can't be read, else conf_parse's count. */
static int conf_load(conv_conf_t *c, const char *path, char *bad, size_t badn) {
    FILE *f = fopen(path, "rb");
    if (!f)
        return -1;
    char text[8192];
    size_t n = fread(text, 1, sizeof text - 1, f);
    fclose(f);
    text[n] = 0;
    for (size_t i = 0; i < n; i++)
        if (text[i] == '\r')
            text[i] = ' ';
    return conf_parse(c, text, bad, badn);
}

/* ---------------------------------------------------------------------------------------------------------------
 * Impulse responses
 * ------------------------------------------------------------------------------------------------------------ */
static uint32_t cv_rand(uint32_t *s) {
    uint32_t x = *s;
    x ^= x << 13;
    x ^= x >> 17;
    x ^= x << 5;
    return *s = x;
}
static double cv_uni(uint32_t *s) { return (cv_rand(s) >> 8) * (1.0 / 16777216.0); }

/* Noise through a one-pole lowpass that closes from `bright` to `dark` Hz over the decay, under an envelope that
 * falls 60 dB in `decay` seconds and rises over `attack` seconds; plus `early` reflections in the first `size` ms;
 * the last tenth faded out; reversed if asked. Each channel has its own noise. */
static int ir_synth(const conv_conf_t *c, double sr, float *ir[2], int *len_out, size_t *bytes) {
    double secs = c->length > 0 ? c->length : c->decay + c->attack;
    if (secs > CV_MAXLEN_S)
        secs = CV_MAXLEN_S;
    int len = (int)(secs * sr);
    if (len < 64)
        len = 64;
    const double nyq = 0.45 * sr;
    for (int ch = 0; ch < 2; ch++) {
        float *h = ir[ch] = cv_alloc((size_t)len * sizeof(float), bytes);
        if (!h)
            return -1;
        uint32_t rs = (uint32_t)((uint32_t)(c->seed * 7919.0 + 1.0) * 2654435761u) ^ (ch ? 0x9e3779b9u : 0x85ebca6bu);
        if (!rs)
            rs = 1;
        double y = 0, fc = c->bright, env = 1;
        const double fstep = pow(c->dark / c->bright, 1.0 / (c->decay * sr));
        const double estep = pow(10.0, -3.0 / (c->decay * sr));
        for (int i = 0; i < len; i++) {
            const double t = i / sr;
            const double nz = (cv_uni(&rs) + cv_uni(&rs) + cv_uni(&rs) + cv_uni(&rs) - 2.0) * 1.7320508;
            const double a = 1.0 - exp(-2.0 * M_PI * (fc < nyq ? fc : nyq) / sr);
            y += a * (nz - y);
            const double rise = c->attack > 0 && t < c->attack ? 0.5 - 0.5 * cos(M_PI * t / c->attack) : 1.0;
            h[i] = (float)(y * env * rise);
            fc *= fstep;
            env *= estep;
        }
        const double size_s = c->size / 1000.0;
        if (size_s > 0)
            for (int e = 0; e < (int)c->early; e++) {
                const double te = size_s * (0.05 + 0.95 * cv_uni(&rs));
                const int at = (int)(te * sr);
                const double g = (cv_uni(&rs) < 0.5 ? -0.8 : 0.8) * (1.0 - 0.6 * te / size_s);
                if (at + 2 < len) {
                    h[at] += (float)(0.5 * g);
                    h[at + 1] += (float)g;
                    h[at + 2] += (float)(0.5 * g);
                }
            }
        const int f0 = len - len / 10;
        for (int i = f0; i < len; i++)
            h[i] *= (float)(0.5 + 0.5 * cos(M_PI * (i - f0) / (double)(len - f0)));
        if (c->reverse)
            for (int i = 0, j = len - 1; i < j; i++, j--) {
                float t = h[i];
                h[i] = h[j];
                h[j] = t;
            }
    }
    *len_out = len;
    return 0;
}

static uint32_t cv_u16(const unsigned char *b) { return b[0] | (uint32_t)b[1] << 8; }
static uint32_t cv_u32(const unsigned char *b) { return cv_u16(b) | cv_u16(b + 2) << 16; }

/* A WAV file: PCM 16, 24 or 32 bit, or float 32, any channel count (the first two are used; mono feeds both), any
 * rate (resampled to sr, linearly). */
static int wav_load(const char *path, double sr, float *ir[2], int *len_out, char *err, size_t errn, size_t *bytes) {
    FILE *f = fopen(path, "rb");
    if (!f) {
        snprintf(err, errn, "can't open %s", path);
        return -1;
    }
    unsigned char hd[12], ck[8], fmt[40];
    uint32_t tag = 0, nch = 0, rate = 0, bits = 0;
    long data_at = -1;
    uint32_t data_size = 0;
    int have_fmt = 0;
    if (fread(hd, 1, 12, f) != 12 || memcmp(hd, "RIFF", 4) || memcmp(hd + 8, "WAVE", 4)) {
        snprintf(err, errn, "%s isn't a WAV file", path);
        fclose(f);
        return -1;
    }
    while (fread(ck, 1, 8, f) == 8) {
        const uint32_t sz = cv_u32(ck + 4);
        const long at = ftell(f);
        if (!memcmp(ck, "fmt ", 4) && sz >= 16) {
            size_t k = sz < sizeof fmt ? sz : sizeof fmt;
            if (fread(fmt, 1, k, f) != k)
                break;
            tag = cv_u16(fmt);
            nch = cv_u16(fmt + 2);
            rate = cv_u32(fmt + 4);
            bits = cv_u16(fmt + 14);
            if (tag == 0xFFFE && k >= 26)
                tag = cv_u16(fmt + 24);
            have_fmt = 1;
        } else if (!memcmp(ck, "data", 4)) {
            data_at = at;
            data_size = sz;
        }
        if (have_fmt && data_at >= 0)
            break;
        if (fseek(f, at + (long)sz + (long)(sz & 1), SEEK_SET))
            break;
    }
    if (!have_fmt || data_at < 0 || !nch || !rate ||
        !((tag == 1 && (bits == 16 || bits == 24 || bits == 32)) || (tag == 3 && bits == 32))) {
        snprintf(err, errn, "%s: needs PCM 16/24/32-bit or float 32-bit (format %u, %u bits)", path, tag, bits);
        fclose(f);
        return -1;
    }
    const uint32_t bps = bits / 8, frame = bps * nch;
    uint32_t frames = data_size / frame;
    const uint32_t maxf = (uint32_t)(CV_MAXLEN_S * rate);
    if (frames > maxf)
        frames = maxf;
    if (frames < 1) {
        snprintf(err, errn, "%s has no audio", path);
        fclose(f);
        return -1;
    }
    unsigned char *raw = malloc((size_t)frames * frame);
    float *tmp[2] = {malloc(frames * sizeof(float)), malloc(frames * sizeof(float))};
    if (!raw || !tmp[0] || !tmp[1] || fseek(f, data_at, SEEK_SET) || fread(raw, frame, frames, f) != frames) {
        snprintf(err, errn, "%s: read failed", path);
        free(raw);
        free(tmp[0]);
        free(tmp[1]);
        fclose(f);
        return -1;
    }
    fclose(f);
    for (uint32_t i = 0; i < frames; i++)
        for (int ch = 0; ch < 2; ch++) {
            const unsigned char *b = raw + (size_t)i * frame + (size_t)(ch < (int)nch ? ch : 0) * bps;
            float v;
            if (tag == 3) {
                uint32_t u = cv_u32(b);
                memcpy(&v, &u, 4);
            } else if (bits == 16)
                v = (int16_t)cv_u16(b) / 32768.0f;
            else if (bits == 24)
                v = (int32_t)((uint32_t)b[0] << 8 | (uint32_t)b[1] << 16 | (uint32_t)b[2] << 24) / 2147483648.0f;
            else
                v = (int32_t)cv_u32(b) / 2147483648.0f;
            tmp[ch][i] = isfinite(v) ? v : 0.0f;
        }
    free(raw);
    const double ratio = rate / sr;
    int len = (int)(frames / ratio);
    if (len < 1)
        len = 1;
    for (int ch = 0; ch < 2; ch++) {
        ir[ch] = cv_alloc((size_t)len * sizeof(float), bytes);
        if (!ir[ch]) {
            free(tmp[0]);
            free(tmp[1]);
            snprintf(err, errn, "out of memory");
            return -1;
        }
        for (int i = 0; i < len; i++) {
            const double pos = i * ratio;
            const uint32_t i0 = (uint32_t)pos;
            const double fr = pos - i0;
            const float a = tmp[ch][i0 < frames ? i0 : frames - 1], b = tmp[ch][i0 + 1 < frames ? i0 + 1 : frames - 1];
            ir[ch][i] = (float)(a + (b - a) * fr);
        }
    }
    free(tmp[0]);
    free(tmp[1]);
    *len_out = len;
    return 0;
}

/* ---------------------------------------------------------------------------------------------------------------
 * The effect
 * ------------------------------------------------------------------------------------------------------------ */
typedef struct {
    float b0, b1, b2, a1, a2, z1, z2;
} cv_bq_t;

static void bq_design(cv_bq_t *q, int hp, double f, double sr) {
    if (f > 0.45 * sr)
        f = 0.45 * sr;
    const double w = 2.0 * M_PI * f / sr, cw = cos(w), al = sin(w) / (2.0 * 0.70710678), a0 = 1.0 + al;
    const double b0 = hp ? (1.0 + cw) / 2.0 : (1.0 - cw) / 2.0, b1 = hp ? -(1.0 + cw) : 1.0 - cw;
    q->b0 = (float)(b0 / a0);
    q->b1 = (float)(b1 / a0);
    q->b2 = (float)(b0 / a0);
    q->a1 = (float)(-2.0 * cw / a0);
    q->a2 = (float)((1.0 - al) / a0);
}

static inline float bq_run(cv_bq_t *q, float x) {
    const float y = q->b0 * x + q->z1;
    q->z1 = q->b1 * x - q->a1 * y + q->z2;
    q->z2 = q->b2 * x - q->a2 * y;
    return y;
}

/* The wet signal's cuts: a state-variable filter in the topology-preserving form (after A. Simper), 12 dB an octave
 * with Q 0.707. It is the same bilinear Butterworth as bq_design's, so it sounds the same while it stands still,
 * but its two states are the integrators' own, which stay right when the frequency moves; a biquad's don't, and a
 * cut that jumps then clicks. */
typedef struct {
    float a1, a2, a3, k, s1, s2;
} cv_svf_t;

static void svf_design(cv_svf_t *q, double f, double sr) {
    if (f > 0.45 * sr)
        f = 0.45 * sr;
    const double g = tan(M_PI * f / sr), k = 1.41421356, a1 = 1.0 / (1.0 + g * (g + k));
    q->a1 = (float)a1;
    q->a2 = (float)(g * a1);
    q->a3 = (float)(g * g * a1);
    q->k = (float)k;
}

/* One sample; hp picks the highpass, else the lowpass. */
static inline float svf_run(cv_svf_t *q, float x, int hp) {
    const float v3 = x - q->s2, v1 = q->a1 * q->s1 + q->a2 * v3, v2 = q->s2 + q->a2 * q->s1 + q->a3 * v3;
    q->s1 = 2 * v1 - q->s1;
    q->s2 = 2 * v2 - q->s2;
    return hp ? x - q->k * v1 - v2 : v2;
}

/* The IR's level in 200 Hz-4 kHz, compared with a unit impulse's: the gain that puts it at 0 dB there. */
static double ir_norm_gain(float *const ir[2], int len, double sr) {
    double e_ir = 0, e_ref = 0;
    for (int ch = 0; ch < 3; ch++) { /* 0, 1: the IR's channels; 2: a unit impulse */
        cv_bq_t hp, lp;
        memset(&hp, 0, sizeof hp);
        memset(&lp, 0, sizeof lp);
        bq_design(&hp, 1, 200, sr);
        bq_design(&lp, 0, 4000, sr);
        const int n = ch < 2 ? len : 8192;
        double e = 0;
        for (int i = 0; i < n; i++) {
            const float x = ch < 2 ? ir[ch][i] : (i == 0 ? 1.0f : 0.0f);
            const float y = bq_run(&lp, bq_run(&hp, x));
            e += (double)y * y;
        }
        if (ch < 2)
            e_ir += e / 2;
        else
            e_ref = e;
    }
    return e_ir > 1e-30 ? sqrt(e_ref / e_ir) : 1.0;
}

/* A convolver built from settings, ready to hand to an effect: the IR made or read, set to its level, and split
 * into stages. cv_make allocates it (on any thread but the audio one); cv_destroy frees it. */
typedef struct {
    conv_t cv;
    int len;                               /* IR samples */
    double gain_db;                        /* the level given to the IR */
    char info[300];                        /* what was built, for a log */
} cv_built_t;

static void cv_destroy(cv_built_t *b) {
    if (!b)
        return;
    conv_free(&b->cv);
    free(b);
}

/* Builds conf's IR and convolver at sample rate sr; dir is the plugin's folder (for ir = FILE.wav). Returns NULL
 * with err set when it can't. */
static cv_built_t *cv_make(const conv_conf_t *conf, const char *dir, double sr, char *err, size_t errn) {
    err[0] = 0;
    cv_built_t *b = calloc(1, sizeof *b);
    if (!b) {
        snprintf(err, errn, "out of memory");
        return NULL;
    }
    float *ir[2] = {NULL, NULL};
    int len = 0, rc;
    size_t irbytes = 0;
    if (!strcmp(conf->ir, "synth")) {
        rc = ir_synth(conf, sr, ir, &len, &irbytes);
        if (rc)
            snprintf(err, errn, "out of memory making the IR");
    } else {
        char path[1200];
        snprintf(path, sizeof path, "%s/%s", dir && *dir ? dir : ".", conf->ir);
        rc = wav_load(path, sr, ir, &len, err, errn, &irbytes);
    }
    double g = 1;
    if (!rc) {
        g = (conf->normalize ? ir_norm_gain(ir, len, sr) : 1.0) * pow(10.0, conf->gain / 20.0);
        for (int ch = 0; ch < 2; ch++)
            for (int i = 0; i < len; i++)
                ir[ch][i] *= (float)g;
        rc = conv_build(&b->cv, ir, len, conf->blocks, conf->nblocks,
                        (conf->mono_in ? CV_MONO : 0) | (conf->half ? CV_HALF : 0));
        if (rc)
            snprintf(err, errn, "out of memory building the convolver");
    }
    free(ir[0]);
    free(ir[1]);
    if (rc) {
        cv_destroy(b);
        return NULL;
    }
    b->len = len;
    b->gain_db = 20 * log10(g);
    char parts[100];
    conv_describe(&b->cv, parts, sizeof parts);
    snprintf(b->info, sizeof b->info, "IR %s, %.2f s (%d samples), gain %.1f dB; %s in; stages %s%s; %.1f MB",
             conf->ir, len / sr, len, b->gain_db, conf->mono_in ? "mono" : "stereo", parts,
             conf->half ? " (16-bit tail)" : "", b->cv.bytes / 1048576.0);
    return b;
}

#define CFX_RING_S 2.5  /* longest a replaced convolver rings on */
#define CFX_FADE_S 0.3  /* and the fade at the end of that */
#define CFX_CUT_S 0.08  /* the fade when another convolver is already waiting: the oldest tail goes quickly */
#ifndef CFX_GLIDE_S
#define CFX_GLIDE_S 0.01 /* a cut's time constant: a knob that jumps glides there */
#endif
#define CFX_GLIDE_N 8    /* in steps of this many samples */

/* The effect. Its convolver can be replaced while it plays (cfx_offer, from another thread): at the next block the
 * new one takes the input, and the old one stops taking input and rings out what it holds, for at most CFX_RING_S
 * seconds, fading out over the last CFX_FADE_S. So a new IR (a turned Decay knob, say) neither cuts the tail
 * already sounding nor clicks. At most two run at once: if another is offered while the old one still rings, the
 * old one fades out over CFX_CUT_S and the waiting one then takes over. The audio thread never allocates or frees:
 * a replaced convolver goes to cfx_take_old for the other thread to free. Both hand-overs are single pointers,
 * swapped atomically. */
typedef struct {
    conv_conf_t conf;
    double sr;
    int ok;                                /* the effect is set up (pre-delay buffers); else it passes the dry sound */
    cv_built_t *cur;                       /* the convolver taking the input; NULL: none yet, the wet sound is silent */
    cv_built_t *old;                       /* the one ringing out, fed silence */
    cv_built_t *offer;                     /* (atomic) the next one, from another thread */
    cv_built_t *done;                      /* (atomic) a replaced one, for that thread to free */
    int old_left, old_fade, old_fade_cut;  /* samples the old one still rings; its fade length; CFX_CUT_S */
    int B, fill;
    float fin[2][CV_MAXB], fout[2][CV_MAXB], fold[2][CV_MAXB], zero[2][CV_MAXB];
    float *pd[2];
    int pdsize, pdw;
    double pd_cur, pd_target;
    cv_svf_t hp[2], lp[2];
    double mix, pre_ms, lowcut, highcut, width, level_db;
    double lc_cur, hc_cur;                 /* the cuts' frequencies now, gliding to lowcut and highcut */
    float dry, wet, dry_t, wet_t, gslew;
    uint32_t swaps;                        /* convolvers taken over, for a log */
    size_t bytes;                          /* the effect's own buffers */
    char info[300];                        /* what was built first, for the log (cfx_init) */
} cfx_t;

static void cfx_gains(cfx_t *x) {
    const double lv = pow(10.0, x->level_db / 20.0);
    x->dry_t = (float)(x->mix < 0.5 ? 1.0 : 2.0 * (1.0 - x->mix));
    x->wet_t = (float)((x->mix > 0.5 ? 1.0 : 2.0 * x->mix) * lv);
    if (!x->ok)
        x->dry_t = 1, x->wet_t = 0;
}
static void cfx_set_mix(cfx_t *x, double v) {
    x->mix = cv_clamp(v, 0, 1);
    cfx_gains(x);
}
/* the wet signal's level in dB, on top of the IR's own */
static void cfx_set_level(cfx_t *x, double db) {
    x->level_db = cv_clamp(db, -60, 24);
    cfx_gains(x);
}
static void cfx_set_pre(cfx_t *x, double ms) {
    x->pre_ms = cv_clamp(ms, 0, CV_MAXPRE_MS);
    double d = x->pre_ms / 1000.0 * x->sr - x->B; /* the convolver's own B samples count as pre-delay */
    x->pd_target = d > 0 ? d : 0;
}
/* The cuts: the knobs set where they go, and cfx_process glides them there (CFX_GLIDE_S). */
static void cfx_set_lowcut(cfx_t *x, double f) { x->lowcut = cv_clamp(f, 20, 1000); }
static void cfx_set_highcut(cfx_t *x, double f) { x->highcut = cv_clamp(f, 1000, 20000); }
static void cfx_design_cuts(cfx_t *x, int lc, int hc) {
    for (int ch = 0; ch < 2; ch++) {
        if (lc)
            svf_design(&x->hp[ch], x->lc_cur, x->sr);
        if (hc)
            svf_design(&x->lp[ch], x->hc_cur, x->sr);
    }
}
/* One call's step, on a log scale: k of the way there. */
static void cfx_glide(double *cur, double to, double k) {
    const double r = log(to / *cur);
    *cur = fabs(r) < 1e-4 ? to : *cur * exp(r * k);
}
static void cfx_set_width(cfx_t *x, double w) { x->width = cv_clamp(w, 0, 2); }

/* From another thread: hand over a new convolver. Returns 0 if the effect hasn't taken the last one yet (try
 * again later; b stays the caller's). */
static int cfx_offer(cfx_t *x, cv_built_t *b) {
    cv_built_t *none = NULL;
    return __atomic_compare_exchange_n(&x->offer, &none, b, 0, __ATOMIC_RELEASE, __ATOMIC_RELAXED);
}
/* From another thread: a replaced convolver to free, or NULL. */
static cv_built_t *cfx_take_old(cfx_t *x) { return __atomic_exchange_n(&x->done, NULL, __ATOMIC_ACQUIRE); }
/* Whether a hand-over is still under way: offered and not taken, or the replaced one not yet freed. An old one
 * that still rings doesn't count, so a knob that keeps moving brings a new convolver as soon as the last is taken,
 * and the one before it then goes over CFX_CUT_S (cfx_process). */
static int cfx_busy(cfx_t *x) {
    return __atomic_load_n(&x->offer, __ATOMIC_ACQUIRE) != NULL || __atomic_load_n(&x->done, __ATOMIC_ACQUIRE) != NULL;
}

static void cfx_free(cfx_t *x) {
    cv_destroy(x->cur);
    cv_destroy(x->old);
    cv_destroy(__atomic_exchange_n(&x->offer, NULL, __ATOMIC_ACQUIRE));
    cv_destroy(__atomic_exchange_n(&x->done, NULL, __ATOMIC_ACQUIRE));
    x->cur = x->old = NULL;
    free(x->pd[0]);
    free(x->pd[1]);
    x->pd[0] = x->pd[1] = NULL;
    x->ok = 0;
}

static void cfx_reset(cfx_t *x) {
    if (x->cur)
        conv_reset(&x->cur->cv);
    if (x->old)
        conv_reset(&x->old->cv);
    x->old_left = 0;
    memset(x->fin, 0, sizeof x->fin);
    memset(x->fout, 0, sizeof x->fout);
    memset(x->fold, 0, sizeof x->fold);
    x->fill = 0;
    if (x->pd[0]) {
        memset(x->pd[0], 0, x->pdsize * sizeof(float));
        memset(x->pd[1], 0, x->pdsize * sizeof(float));
    }
    for (int ch = 0; ch < 2; ch++)
        x->hp[ch].s1 = x->hp[ch].s2 = x->lp[ch].s1 = x->lp[ch].s2 = 0;
    x->lc_cur = x->lowcut;
    x->hc_cur = x->highcut;
    cfx_design_cuts(x, 1, 1);
    x->pd_cur = x->pd_target;
}

/* Sets up the effect without a convolver (the wet sound is silent until one is offered). conf's blocks[0] is the
 * block every later convolver must have. Returns 0, or -1 (out of memory: the effect passes the dry sound). */
static int cfx_setup(cfx_t *x, const conv_conf_t *conf, double sr) {
    memset(x, 0, sizeof *x);
    x->conf = *conf;
    x->sr = sr;
    x->B = conf->blocks[0];
    x->gslew = (float)(1.0 - exp(-1.0 / (0.02 * sr)));
    x->old_fade_cut = (int)(CFX_CUT_S * sr);
    x->pdsize = (int)(CV_MAXPRE_MS / 1000.0 * sr) + 4;
    x->pd[0] = cv_alloc(x->pdsize * sizeof(float), &x->bytes);
    x->pd[1] = cv_alloc(x->pdsize * sizeof(float), &x->bytes);
    x->ok = x->pd[0] && x->pd[1];
    x->level_db = conf->level;
    cfx_set_mix(x, conf->mix);
    cfx_set_pre(x, conf->predelay);
    cfx_set_lowcut(x, conf->lowcut);
    cfx_set_highcut(x, conf->highcut);
    cfx_set_width(x, conf->width);
    x->dry = x->dry_t;
    x->wet = x->wet_t;
    x->lc_cur = x->lowcut;
    x->hc_cur = x->highcut;
    cfx_design_cuts(x, 1, 1);
    x->pd_cur = x->pd_target;
    return x->ok ? 0 : -1;
}

/* Sets up the effect and builds its convolver from conf at sample rate sr, on this thread; dir is the plugin's
 * folder (for ir = FILE.wav). Returns 0, or -1 with err set: the effect then passes the dry signal. */
static int cfx_init(cfx_t *x, const conv_conf_t *conf, const char *dir, double sr, char *err, size_t errn) {
    if (cfx_setup(x, conf, sr)) {
        snprintf(err, errn, "out of memory");
        return -1;
    }
    x->cur = cv_make(conf, dir, sr, err, errn);
    if (!x->cur) {
        cfx_free(x);
        cfx_gains(x);
        x->dry = x->dry_t, x->wet = x->wet_t;
        return -1;
    }
    snprintf(x->info, sizeof x->info, "%s", x->cur->info);
    return 0;
}

/* At a block's start: take over an offered convolver, unless the last one is still ringing out or waiting to be
 * freed. */
static void cfx_take_offer(cfx_t *x) {
    if (x->old || __atomic_load_n(&x->done, __ATOMIC_RELAXED))
        return;
    cv_built_t *b = __atomic_exchange_n(&x->offer, NULL, __ATOMIC_ACQUIRE);
    if (!b)
        return;
    if (b->cv.B != x->B) { /* another first block: it can't take over mid-stream */
        __atomic_store_n(&x->done, b, __ATOMIC_RELEASE);
        return;
    }
    if (x->cur) {
        x->old = x->cur;
        /* its output for this block is already in fout, and fold takes its tail from the next one: fold still holds
         * the last old one's final block, which isn't silent if that tail was cut short */
        for (int ch = 0; ch < 2; ch++)
            memset(x->fold[ch], 0, x->B * sizeof(float));
        int ring = x->old->len + x->old->cv.B * 2;
        const int cap = (int)(CFX_RING_S * x->sr);
        x->old_left = ring < cap ? ring : cap;
        x->old_fade = (int)(CFX_FADE_S * x->sr);
        if (x->old_fade > x->old_left)
            x->old_fade = x->old_left;
    }
    x->cur = b;
    x->swaps++;
}

/* n frames of stereo. In and out may be the same buffers. */
static void cfx_process(cfx_t *x, const float *inL, const float *inR, float *outL, float *outR, int n) {
    if (!x->ok) {
        for (int i = 0; i < n; i++) {
            const float l = inL[i], r = inR[i];
            outL[i] = l;
            outR[i] = r;
        }
        return;
    }
    if (x->fill == 0)
        cfx_take_offer(x);
    const int gliding = x->lc_cur != x->lowcut || x->hc_cur != x->highcut;
    const double gk = gliding ? 1.0 - exp(-CFX_GLIDE_N / (CFX_GLIDE_S * x->sr)) : 0;
    const float side = (float)x->width, gs = x->gslew;
    const double pslew = 1.0 / (0.05 * x->sr);
    float *pdl = x->pd[0], *pdr = x->pd[1];
    for (int i = 0; i < n; i++) {
        if (gliding && i % CFX_GLIDE_N == 0) { /* the cuts move every CFX_GLIDE_N samples while they glide */
            const int lc = x->lc_cur != x->lowcut, hc = x->hc_cur != x->highcut;
            if (lc)
                cfx_glide(&x->lc_cur, x->lowcut, gk);
            if (hc)
                cfx_glide(&x->hc_cur, x->highcut, gk);
            cfx_design_cuts(x, lc, hc);
        }
        const float l = inL[i], r = inR[i];
        pdl[x->pdw] = l;
        pdr[x->pdw] = r;
        x->pd_cur += (x->pd_target - x->pd_cur) * pslew;
        if (fabs(x->pd_target - x->pd_cur) < 1e-6) /* there: a glide toward 0 never lands on it */
            x->pd_cur = x->pd_target;
        double rp = x->pdw - x->pd_cur;
        if (rp < 0)
            rp += x->pdsize;
        if (rp >= x->pdsize) /* -tiny + pdsize rounds to pdsize */
            rp -= x->pdsize;
        int i0 = (int)rp;
        const float fr = (float)(rp - i0);
        int i1 = i0 + 1 == x->pdsize ? 0 : i0 + 1;
        const float dl = pdl[i0] + (pdl[i1] - pdl[i0]) * fr, dr = pdr[i0] + (pdr[i1] - pdr[i0]) * fr;
        if (++x->pdw == x->pdsize)
            x->pdw = 0;

        if (x->conf.mono_in) {
            x->fin[0][x->fill] = 0.5f * (dl + dr);
        } else {
            x->fin[0][x->fill] = dl;
            x->fin[1][x->fill] = dr;
        }
        float wl = x->fout[0][x->fill], wr = x->fout[1][x->fill];
        if (x->old) { /* the replaced convolver's tail, fading out over its last old_fade samples */
            if (x->old_left > x->old_fade_cut && __atomic_load_n(&x->offer, __ATOMIC_RELAXED)) {
                const float g = x->old_left < x->old_fade ? (float)x->old_left / (float)x->old_fade : 1.0f;
                x->old_fade = (int)((float)x->old_fade_cut / g); /* the same gain now, then down to 0 over the cut */
                x->old_left = x->old_fade_cut;
            }
            const float g = x->old_left < x->old_fade ? (float)x->old_left / (float)x->old_fade : 1.0f;
            wl += g * x->fold[0][x->fill];
            wr += g * x->fold[1][x->fill];
            if (--x->old_left <= 0) {
                __atomic_store_n(&x->done, x->old, __ATOMIC_RELEASE);
                x->old = NULL;
            }
        }
        if (++x->fill == x->B) {
            if (x->cur)
                conv_step(&x->cur->cv, x->fin[0], x->fin[1], x->fout[0], x->fout[1]);
            if (x->old)
                conv_step(&x->old->cv, x->zero[0], x->zero[1], x->fold[0], x->fold[1]);
            x->fill = 0;
            if (i + 1 < n)
                cfx_take_offer(x);
        }
        wl = svf_run(&x->lp[0], svf_run(&x->hp[0], wl, 1), 0);
        wr = svf_run(&x->lp[1], svf_run(&x->hp[1], wr, 1), 0);
        const float mid = 0.5f * (wl + wr), sd = 0.5f * (wl - wr) * side;
        x->dry += (x->dry_t - x->dry) * gs;
        x->wet += (x->wet_t - x->wet) * gs;
        outL[i] = l * x->dry + (mid + sd) * x->wet;
        outR[i] = r * x->dry + (mid - sd) * x->wet;
    }
}

#endif
