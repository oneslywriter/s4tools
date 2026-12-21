"""The pictures the S-4 shows on a plugin's page: one GLSL fragment shader per plugin (<NAME>.glsl in its folder).

They are drawn as one family, in the manner of the S-4's own device pictures: black, one light ink, bold shapes
hatched at 45 degrees with a solid edge, centred, moving with the knobs and the sound. LIB has the shared parts.

    python pictures.py OUT_FOLDER     writes each picture as OUT_FOLDER/<NAME>.glsl, to look at them in a browser

The S-4 gives a shader `resolution`, `amplitude`, `energy`, `time` and `param1`-`param16`, with `in vec2 uv` (0 to 1,
y up) and `out vec4 color` (device/user-plugins/README.md, "The screen"). A param is its knob's value in the knob's
own units (S4T TREMOLO's Rate at 4 Hz arrives as 4; a stepped choice as its position), so glsl() turns each into
k1-k16, 0 to 1 over the knob's range, from the plugin's declared controls. The pictures use those.
"""
import json
import os
import sys

GLSL_HEAD = ('uniform vec2 resolution;\nuniform float amplitude;\nuniform float energy;\nuniform float time;\n\n'
             + ''.join(f'uniform float param{i};\n' for i in range(1, 17))
             + '\nin vec2 uv;\nout vec4 color;\n\n'
             '// uv: x 0 left to 1 right, y 0 bottom to 1 top. param1-16 are the knobs, each in its own units.\n')

LIB = """
// The s4tools look: black, one light ink, bold shapes hatched at 45 degrees with a solid edge.
const vec3 INK = vec3(0.86);
const vec3 DIM = vec3(0.24);
const float PI = 3.14159265;
float A;    // width / height
float PX;   // one pixel, in the units of P
const float S = 1.0 / 315.0;   // one pixel of the S-4's picture (about 960 x 315), so a smaller copy looks the same
vec2 P;     // this pixel, centred: x -A/2 to A/2, y -0.5 to 0.5 (the height is 1)

void setup() {
  knobs();
  A = resolution.x / resolution.y;
  PX = 1.0 / resolution.y;
  P = (uv - 0.5) * vec2(A, 1.0);
}
// how much of this pixel a shape covers, from its signed distance d (negative inside)
float fill(float d) { return clamp(0.5 - d / PX, 0.0, 1.0); }
// a line w wide along the edge of d (at least a faint pixel)
float stroke(float d, float w) { return fill(abs(d) - 0.5 * w) * min(1.0, w / PX + 0.25); }
// the hatching: stripes at 45 degrees (dir 1 or -1), 16 S-4 pixels apart, half the area
float hatch(float dir) {
  float per = 16.0 * S;
  float k = (P.x + dir * P.y) / per;
  return clamp(0.5 - (abs(fract(k) - 0.5) - 0.25) * per * 0.7071 / PX, 0.0, 1.0);
}
// the family's shape: hatched inside, a solid edge
float shape(float d) { return max(fill(d) * hatch(1.0), stroke(d, 3.0 * S)); }
float solid(float d) { return fill(d); }
// the sound's level, 0 to 1
float level() { return clamp(amplitude * 3.0, 0.0, 1.0); }
float circle(vec2 p, float r) { return length(p) - r; }
float box(vec2 p, vec2 b) { vec2 d = abs(p) - b; return length(max(d, 0.0)) + min(max(d.x, d.y), 0.0); }
float segment(vec2 p, vec2 a, vec2 b) {
  vec2 pa = p - a, ba = b - a;
  return length(pa - ba * clamp(dot(pa, ba) / dot(ba, ba), 0.0, 1.0));
}
// the state a stepped choice of n states is in, from its k: rounded down, as the S-4's screen shows it (FX._snap)
float pick(float k, float n) { return clamp(floor(k * (n - 1.0) + 0.001), 0.0, n - 1.0); }
float hash(float n) { return fract(sin(n * 12.9898) * 43758.5453); }
// ink over the dim layer
vec4 paint(float ink, float dim) { return vec4(max(INK * ink, DIM * dim), 1.0); }
"""

PICTURES = {}

# A ribbon that pinches and swells with the tremolo: top edge the left channel, bottom edge the right (Phase).
PICTURES['S4T_TREMOLO'] = """
float lfo(float ph) {
  float s = 0.5 + 0.5 * sin(2.0 * PI * ph);
  float t = 1.0 - abs(fract(ph + 0.25) * 2.0 - 1.0);
  float q = 0.5 + 0.5 * clamp(sin(2.0 * PI * ph) * 8.0, -1.0, 1.0);
  float sh = pick(k3, 3.0);
  return sh < 0.5 ? s : sh < 1.5 ? t : q;
}
float edge(float x, float ph0) {
  float ph = (x / A + 0.5) * (2.0 + 2.0 * k1) - time * (0.3 + 0.6 * k1) + ph0;
  return 0.06 + 0.36 * (1.0 - k2 * lfo(ph));
}
void main() {
  setup();
  float e = 0.002;
  float top = edge(P.x, 0.0), bot = -edge(P.x, 0.5 * k4);
  float st = (edge(P.x + e, 0.0) - edge(P.x - e, 0.0)) / (2.0 * e);
  float sb = (edge(P.x + e, 0.5 * k4) - edge(P.x - e, 0.5 * k4)) / (2.0 * e);
  float d = max((P.y - top) / sqrt(1.0 + st * st), (bot - P.y) / sqrt(1.0 + sb * sb));
  color = paint(shape(d), stroke(P.y, 2.0 * S));
}
"""

# A sine in blocks: Bits sets how many levels, Down how wide the columns; Drive squares it off.
PICTURES['S4T_CRUSH'] = """
void main() {
  setup();
  float cols = floor(mix(64.0, 6.0, sqrt(k2)));
  float cw = A / cols;
  float i = floor((P.x + 0.5 * A) / cw);
  float xc = -0.5 * A + (i + 0.5) * cw;
  float v = sin(2.0 * PI * ((xc / A) * 1.5 - 0.12 * time));
  v = clamp(v * (1.0 + 4.0 * k3), -1.0, 1.0) * (0.34 + 0.06 * level());
  float levels = min(exp2(1.0 + 15.0 * k1) * 0.5, 48.0);
  float q = floor(v / 0.4 * levels + 0.5) / levels * 0.4;
  float dx = abs(P.x - xc) - (0.5 * cw - 2.0 * S);
  float dy = abs(P.y - 0.5 * q) - max(0.5 * abs(q), 1.5 * S);
  color = paint(shape(max(dx, dy)), stroke(P.y, 2.0 * S));
}
"""

# A comb filter's peaks: Note spaces the teeth, Feedback sharpens them, Damp lowers the high ones.
PICTURES['S4T_COMB'] = """
float resp(float x) {
  float teeth = mix(11.0, 3.0, k1);
  float g = 0.15 + 0.6 * k2;
  float ph = 2.0 * PI * ((x / A + 0.5) * teeth - 0.03 * time);
  float m = sqrt((1.0 - g) / sqrt(1.0 + g * g - 2.0 * g * cos(ph)));
  m *= mix(1.0, 1.0 - 0.75 * (x / A + 0.5), k3);
  return -0.42 + 0.8 * m * (0.8 + 0.2 * level());
}
void main() {
  setup();
  float e = 0.001, h = resp(P.x), s = (resp(P.x + e) - resp(P.x - e)) / (2.0 * e);
  color = paint(shape((P.y - h) / sqrt(1.0 + s * s)), 0.0);
}
"""

# The frozen moment as a row of frames, each Decay smaller; a playhead runs through them, Length apart.
PICTURES['S4T_FREEZE'] = """
void main() {
  setup();
  float s = mix(0.3, 0.9, k1);
  float dec = 0.5 + 0.5 * k2;
  float x = P.x + 0.5 * A - 0.12;
  float n = floor(x / s);
  float lx = x - (n + 0.5) * s;
  float h = 0.38 * pow(dec, max(n, 0.0)) * (0.85 + 0.15 * level());
  float d = box(vec2(lx, P.y), vec2(0.36 * s, h) - 0.03) - 0.03;
  float play = fract(time * 1000.0 / (20.0 + 980.0 * k1) / 4.0);
  float head = stroke(lx - (play - 0.5) * 0.72 * s, 4.0 * S) * step(abs(P.y), h) * step(n, 0.5);
  float c = n < 0.0 ? 0.0 : n < 0.5 ? solid(d) * (1.0 - head) : shape(d);
  color = paint(c, stroke(P.y, 2.0 * S) * (1.0 - fill(d)));
}
"""

# Two reels and the tape between them; Wow and Flutter wobble their turning.
PICTURES['S4T_TAPE'] = """
float reel(vec2 p, float a) {
  float d = circle(p, 0.34);
  for (int k = 0; k < 3; k++) {
    float b = a + float(k) * 2.0 * PI / 3.0;
    d = max(d, -circle(p - 0.19 * vec2(cos(b), sin(b)), 0.085));
  }
  return max(d, -circle(p, 0.05));
}
void main() {
  setup();
  float a = -time * 1.4 - k1 * 0.5 * sin(time * 1.3) - k2 * 0.06 * sin(time * 29.0);
  vec2 l = vec2(-0.6, 0.08), r = vec2(0.6, 0.08);
  float c = max(shape(reel(P - l, a)), shape(reel(P - r, a * 1.2)));
  c = max(c, solid(circle(P - l, 0.022)));
  c = max(c, solid(circle(P - r, 0.022)));
  float t = min(segment(P, l + vec2(-0.34, 0.0), vec2(-0.62, -0.4)), segment(P, r + vec2(0.34, 0.0), vec2(0.62, -0.4)));
  t = min(t, segment(P, vec2(-0.62, -0.4), vec2(0.62, -0.4)));
  c = max(c, stroke(t, 3.0 * S));
  c = max(c, solid(box(P - vec2(0.0, -0.4), vec2(0.09, 0.035))));
  color = paint(c, 0.0);
}
"""

# A toothed ring: Note sets how many teeth, Shape rounds or squares them; it turns with the sound.
PICTURES['S4T_RING'] = """
void main() {
  setup();
  float r = length(P), a = atan(P.y, P.x);
  float n = floor(mix(6.0, 26.0, k1)) + floor(k2 * 2.0 + 0.5);
  float w = sin(n * a - time * 0.6);
  w = pick(k3, 2.0) < 0.5 ? w : clamp(w * 6.0, -1.0, 1.0);
  float outer = 0.38 + 0.05 * w * (0.6 + 0.4 * level());
  float d = max(r - outer, 0.2 - r);
  color = paint(max(shape(d * 0.7), solid(circle(P, 0.05))), 0.0);
}
"""

# Three voices, each a hatched wave drifting at its own speed; Width spreads them, Depth bends them.
PICTURES['S4T_CHORUS'] = """
float voice(float i, float x) {
  float ph = i * 2.1 + time * (0.15 + 0.9 * k1) * (1.0 + 0.35 * i);
  return (i - 1.0) * 0.16 * k3 * 2.0 + (0.12 + 0.16 * k2) * sin(x * 2.2 + ph);
}
void main() {
  setup();
  float c = 0.0, e = 0.002;
  for (int k = 0; k < 3; k++) {
    float i = float(k);
    float y = voice(i, P.x), s = (voice(i, P.x + e) - voice(i, P.x - e)) / (2.0 * e);
    float d = (abs(P.y - y) - 0.075 * (0.85 + 0.15 * level())) / sqrt(1.0 + s * s);
    c = max(c, max(fill(d) * hatch(k == 1 ? -1.0 : 1.0), stroke(d, 3.0 * S)));
  }
  color = paint(c, 0.0);
}
"""

# Chevrons that climb for a shift up and fall for a shift down; Feedback adds fainter stacks beside them.
PICTURES['S4T_SHIFT'] = """
float chevrons(vec2 p, float pitch) {
  float dir = pitch >= 0.0 ? 1.0 : -1.0;
  float bend = 0.55 * min(abs(pitch) / 12.0, 1.0);
  float y = p.y - dir * bend * abs(p.x) + dir * time * (0.05 + 0.25 * abs(pitch) / 24.0);
  float d = abs(fract(y / 0.24) * 0.24 - 0.12) - 0.045;
  return max(d, abs(p.x) - 0.62);
}
void main() {
  setup();
  float pitch = (k1 - 0.5) * 48.0 + (k2 - 0.5) * 2.0;
  float c = shape(chevrons(P, pitch));
  float side = fill(min(chevrons(P - vec2(1.4, 0.0), pitch), chevrons(P + vec2(1.4, 0.0), pitch)));
  color = paint(c, side * smoothstep(0.0, 0.5, k4) * 1.6);
}
"""

# Rings spreading from the sound: Size spaces them, Damp fades them sooner, Width widens them.
PICTURES['S4T_VERB'] = """
void main() {
  setup();
  vec2 p = P / vec2(mix(1.0, 2.2, k3), 1.0);
  float r = length(p);
  float sp = mix(0.05, 0.12, k1);
  float k = r / sp - time * (0.6 + 0.6 * (1.0 - k1));
  float ring = fill((abs(fract(k) - 0.5) - 0.2) * sp);
  float fade = exp(-max(r - 0.1, 0.0) * mix(1.5, 7.0, k2));
  float core = circle(P, 0.11 * (0.85 + 0.3 * level()));
  color = paint(max(shape(core), ring * fade * step(0.0, core)), 0.0);
}
"""

# The echoes: each smaller by Feedback, Div apart, and bouncing side to side with Ping.
PICTURES['S4T_DELAY'] = """
void main() {
  setup();
  float divs[6] = float[6](2.0, 1.0, 0.75, 0.5, 0.3333, 0.25);
  float div = divs[int(pick(k2, 6.0))];
  float sp = 0.22 + 0.2 * div;
  float fb = 0.45 + 0.5 * k3;
  float beat = time * (40.0 + 200.0 * k1) / 60.0 / div;
  float c = 0.0;
  for (int k = 0; k < 9; k++) {
    float i = float(k);
    float r = 0.2 * pow(fb, i) * (k == 0 ? 0.85 + 0.15 * level() : 1.0);
    vec2 at = vec2(-0.5 * A + 0.32 + i * sp, k4 * (mod(i, 2.0) < 0.5 ? 0.12 : -0.12));
    float d = circle(P - at, r);
    float lit = 1.0 - smoothstep(0.0, 0.4, fract(beat - i));
    c = max(c, k == 0 ? solid(d) : max(shape(d), solid(d) * lit * 0.5));
  }
  color = paint(c, 0.0);
}
"""

# Grains: short dashes that come and go, as many as Density, as long as Size, scattered by Spray.
PICTURES['S4T_CLOUD'] = """
void main() {
  setup();
  vec2 cell = vec2(A / 18.0, 1.0 / 7.0);
  vec2 g = floor((P + vec2(0.5 * A, 0.5)) / cell);
  vec2 f = (P + vec2(0.5 * A, 0.5)) - (g + 0.5) * cell;
  float id = g.x * 37.0 + g.y * 101.0;
  float r1 = hash(id), r2 = hash(id + 7.0), r3 = hash(id + 13.0);
  vec2 q = (g + 0.5) * cell - vec2(0.5 * A, 0.5);
  float inside = 1.0 - smoothstep(0.75, 1.0, length(q / vec2(0.46 * A * (0.4 + 0.6 * k1 + 0.3), 0.46)));
  float on = step(r1, (0.3 + 0.7 * sqrt(k3)) * inside);
  float life = fract(time * (0.25 + 0.5 * r2) + r3 * 7.0);
  float len = cell.x * mix(0.18, 0.46, k2) * (0.9 + 0.2 * level());
  f.y -= (r2 - 0.5) * cell.y * 0.6 * k5;
  float d = segment(f, vec2(-len, 0.0), vec2(len, 0.0)) - 0.03;
  float c = on * solid(d) * (life < 0.6 ? 1.0 : 0.0);
  float dim = on * solid(d) * (life >= 0.6 && life < 0.85 ? 1.0 : 0.0);
  color = paint(c, dim * 1.4);
}
"""

# The voice's wave, filled: Wave turns the saw to a square, Cutoff rounds it off, Detune shows a second one.
PICTURES['S4T_SYNTH'] = """
float osc(float x) {
  float ph = (x / A + 0.5) * 2.5 - 0.08 * time;
  float saw = 1.0 - 2.0 * fract(ph);
  float sq = clamp(sin(2.0 * PI * ph) * 12.0, -1.0, 1.0);
  float w = mix(saw, sq, k1);
  return mix(sin(2.0 * PI * ph) * 0.9, w, 0.25 + 0.75 * k3) * 0.36 * (0.8 + 0.2 * level());
}
void main() {
  setup();
  float e = 0.002, h = osc(P.x), s = (osc(P.x + e) - osc(P.x - e)) / (2.0 * e);
  float d = (abs(P.y - 0.5 * h) - 0.5 * abs(h)) / sqrt(1.0 + 0.25 * s * s);
  float h2 = osc(P.x + 0.05 + 0.25 * k2);
  color = paint(shape(d), max(stroke(P.y - h2, 3.0 * S) * step(0.02, k2), stroke(P.y, 2.0 * S)));
}
"""

# The wavetable: the wave at Position, large, over the bank's eight frames with the one in use lit.
PICTURES['S4T_WAVE'] = """
float frame(float x, float i) {
  float t = k1 * 3.0;
  float s = sin(x), q = i / 7.0;
  float basic = mix(s, clamp(s * (1.0 + 10.0 * q), -1.0, 1.0), q);
  float vocal = (s + 0.6 * sin(x * (3.0 + 4.0 * q)) + 0.35 * sin(x * (7.0 + 6.0 * q))) * 0.6;
  float organ = (s + 0.5 * sin(2.0 * x) * q + 0.33 * sin(3.0 * x) + 0.25 * sin(4.0 * x) * (1.0 - q)) * 0.65;
  float sync = sin(mod(x + PI, 2.0 * PI) * (1.0 + 3.0 * q) - PI) * 0.9;
  return t < 0.5 ? basic : t < 1.5 ? vocal : t < 2.5 ? organ : sync;
}
float wave(float x, float pos) {
  float a = floor(pos);
  return mix(frame(x, a), frame(x, min(a + 1.0, 7.0)), fract(pos));
}
void main() {
  setup();
  float pos = clamp(k2 + 0.25 * k3 * (level() - 0.3), 0.0, 1.0) * 7.0;
  // the wave in use
  float w = 1.15, x = P.x / w * 2.0 * PI - 0.3 * time;
  float e = 0.01, amp = 0.17 * (0.9 + 0.1 * level());
  float h = amp * wave(x, pos), sl = amp * (wave(x + e, pos) - wave(x - e, pos)) / (2.0 * e) * 2.0 * PI / w;
  vec2 p = P - vec2(0.0, 0.16);
  float d = (abs(p.y - 0.5 * h) - 0.5 * abs(h)) / sqrt(1.0 + 0.25 * sl * sl);
  float inside = step(abs(P.x), w);
  float c = max(fill(d) * hatch(1.0), stroke((p.y - h) / sqrt(1.0 + sl * sl), 3.0 * S)) * inside;
  float dim = stroke(p.y, 2.0 * S) * inside;
  // the bank: eight frames
  float cw = 2.0 * w / 8.0;
  float n = floor((P.x + w) / cw);
  if (n >= 0.0 && n <= 7.0) {
    vec2 q = P - vec2(-w + (n + 0.5) * cw, -0.33);
    float cell = box(q, vec2(0.5 * cw - 0.02, 0.1));
    float fx = q.x / (0.5 * cw - 0.04) * PI;
    float fh = 0.07 * frame(fx, n);
    float line = stroke(q.y - fh, 2.5 * S) * step(abs(q.x), 0.5 * cw - 0.04);
    float lit = 1.0 - step(0.5, abs(n - floor(pos + 0.5)));
    c = max(c, max(stroke(cell, 2.0 * S) * lit, line * max(lit, 0.0)));
    dim = max(dim, max(line, stroke(cell, 2.0 * S)) * (1.0 - lit));
  }
  color = paint(c, dim * (1.0 - c));
}
"""


# FM as a flower: the carrier's circle bent by the modulator, Ratio petals, Index deep; the modulator orbits.
PICTURES['S4T_FM'] = """
void main() {
  setup();
  float ratios[9] = float[9](0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0);
  float ratio = ratios[int(pick(k1, 9.0))] + k4;
  float n = floor(2.0 + 2.0 * ratio + 0.5);
  float r = length(P), a = atan(P.y, P.x);
  float depth = 0.08 + 0.32 * k2 + 0.12 * k3 * level();
  float R = 0.3 * (0.95 + 0.1 * level());
  float rr = R * (1.0 + depth * sin(n * a + time * 0.5));
  float d = (r - rr) / sqrt(1.0 + pow(R * depth * n / max(r, 0.05), 2.0));
  float orbit = stroke(circle(P, 0.43), 2.0 * S);
  float b = time * 0.5 * ratio;
  float moon = solid(circle(P - 0.43 * vec2(cos(b), sin(b)), 0.035));
  color = paint(max(max(shape(d), solid(circle(P, 0.03))), moon), orbit);
}
"""

# A kit from the front: kick in the middle, snare and tom beside it, the hats above; they swell with the sound.
PICTURES['S4T_DRUM'] = """
void main() {
  setup();
  float l = level();
  float kick = circle(P - vec2(0.0, -0.04), 0.36 * (0.96 + 0.06 * l));
  float snare = box(P - vec2(-0.72, -0.16), vec2(0.2, 0.13) * (0.96 + 0.05 * l)) - 0.02;
  float tom = circle(P - vec2(0.72, -0.06), 0.2 * (0.96 + 0.05 * l));
  float hats = min(box(P - vec2(-1.12, 0.3), vec2(0.2, 0.012)), box(P - vec2(1.12, 0.3), vec2(0.2, 0.012)));
  float stands = min(box(P - vec2(-1.12, -0.05), vec2(0.008, 0.35)), box(P - vec2(1.12, -0.05), vec2(0.008, 0.35)));
  float c = max(max(shape(kick), shape(snare)), shape(tom));
  c = max(c, solid(hats - 0.004 * l));
  c = max(c, solid(circle(P - vec2(0.0, -0.04), 0.05)));
  float ripple = stroke(circle(P - vec2(0.0, -0.04), 0.36 + fract(time * 1.5) * 0.12), 2.0 * S) * (1.0 - fract(time * 1.5));
  color = paint(c, max(solid(stands), ripple * l * 2.0) * (1.0 - fill(kick)));
}
"""

# The S4T IR reverbs' impulse response, left to right: the dry sound as a solid bar (as tall as Mix leaves it), a gap
# for Pre, then the reverb: Early solid spikes spread over Size, and the tail, as long as Decay on a log scale and as
# tall as Mix and Level make it, swelling in over Attack, its edge toothed while it's bright (Bright at its start, Dark
# at its end, no brighter than HiCut). Reverse turns it round into a swell that stops; Width parts it into its two
# sides. A pulse runs through it, and it moves with the sound.
IR_PICTURE = """
float X0, L, LS, HW, ATT, REV, NE, G, W1, LB, LD, LH;
float vnoise(float x) {
  float i = floor(x), f = fract(x);
  return mix(hash(i), hash(i + 1.0), f * f * (3.0 - 2.0 * f)) * 2.0 - 1.0;
}
// teeth: straight lines between random heights, up and down in turn
float teeth(float x) {
  float i = floor(x);
  float a = hash(i) * (mod(i, 2.0) < 0.5 ? 1.0 : -1.0), b = -hash(i + 1.0) * (mod(i, 2.0) < 0.5 ? 1.0 : -1.0);
  return mix(a, b, fract(x));
}
// the tail's height on one side (0 the top, 1 the bottom) at x from the reverb's start
float tail(float x, float side) {
  float u = clamp(x / L, 0.0, 1.0);
  u = REV > 0.5 ? 1.0 - u : u;
  float rise = u < ATT ? 0.5 - 0.5 * cos(PI * u / ATT) : 1.0;
  float v = clamp((u - ATT) / max(1.0 - ATT, 0.001), 0.0, 1.0);
  float fall = (exp(-2.6 * v) - exp(-2.6)) / (1.0 - exp(-2.6));
  float b = clamp((min(mix(LB, LD, u), LH) - 5.0) / 4.9, 0.0, 1.0);
  float s = side * W1 * 31.0;
  float n = 0.04 * (1.0 - b) * vnoise(x * 5.0 + s) + 0.16 * b * teeth(x * 24.0 + 17.0 + s);
  return HW * rise * fall * (1.0 + n);
}
// the early reflections on one side: the distance to the nearest spike, y up from the side's inner edge
float spikes(float x, float y, float side) {
  if (NE < 0.5 || LS <= 0.0) return 1.0;
  float f = (REV > 0.5 ? L - x : x) / LS;
  if (f < -0.05 || f > 1.05) return 1.0;
  float cw = 0.95 / NE;
  float i0 = floor((f - 0.05) / cw);
  float w = clamp(0.3 * cw * LS, 1.2 * S, 4.0 * S);
  float d = 1.0;
  for (int k = -1; k <= 1; k++) {
    float i = i0 + float(k);
    if (i < 0.0 || i >= NE) continue;
    float fi = 0.05 + (i + 0.5 + 0.8 * (mix(hash(i + 3.1), hash(i + 71.7), side * W1) - 0.5)) * cw;
    float h = min(HW * (1.65 - 0.5 * fi) * (0.8 + 0.2 * mix(hash(i + 11.3), hash(i + 43.9), side * W1)), 0.47 - G);
    d = min(d, max(abs(f - fi) * LS - w, y - h * (0.9 + 0.1 * level())));
  }
  return d;
}
void main() {
  setup();
  float dec = max(param2, 0.05), att = clamp(param11, 0.0, 2.0), T = dec + att;
  float lt = clamp(log(T / 0.1) / log(140.0), 0.0, 1.0);
  REV = pick(k13, 2.0);
  ATT = att / T;
  NE = floor(clamp(param12, 0.0, 64.0) + 0.5);
  W1 = clamp(param9, 0.0, 1.0);
  G = 0.028 * clamp(param9, 0.0, 2.0);
  LB = log(clamp(param5, 100.0, 20000.0));
  LD = log(clamp(param6, 100.0, 20000.0));
  LH = log(clamp(param8, 1000.0, 20000.0));
  // how loud: the dry bar by Mix, the reverb by Mix and Level (half height at the least)
  float mx = clamp(param1, 0.0, 1.0);
  float wet = min(1.0, 2.0 * mx) * pow(10.0, clamp(param10, -24.0, 12.0) / 20.0);
  float wdb = 20.0 * log(max(wet, 0.001)) / log(10.0);
  HW = 0.34 * mix(0.5, 1.0, clamp((wdb + 24.0) / 30.0, 0.0, 1.0)) * (0.9 + 0.1 * clamp(energy * 3.0, 0.0, 1.0));
  float dry = min(1.0, 2.0 - 2.0 * mx);
  // the layout, centred: the dry bar, the gap for Pre, the reverb
  float bw = 0.022, gap = 0.06 + 0.34 * sqrt(k3);
  L = (A - 0.34 - 2.0 * bw - gap) * mix(0.34, 1.0, lt);
  LS = min(0.9 * sqrt(k4), 0.9 * L);
  float total = 2.0 * bw + gap + L;
  float xd = -0.5 * total + bw;
  X0 = -0.5 * total + 2.0 * bw + gap;
  // the reverb, on the side this pixel is on
  float side = P.y >= 0.0 ? 0.0 : 1.0;
  float x = P.x - X0, y = abs(P.y) - G;
  float dt = max(-x, x - L);
  if (dt < 0.1) {
    float e = 0.002, h = tail(x, side), sl = (tail(x + e, side) - tail(x - e, side)) / (2.0 * e);
    dt = max((y - h) / sqrt(1.0 + sl * sl), dt);
  }
  float own = G > 0.0 ? fill(-y) : 1.0;
  float inner = stroke(y, 3.0 * S) * fill(dt) * smoothstep(0.0, 0.25, param9);
  float c = max(fill(dt) * own * hatch(1.0), max(stroke(dt, 3.0 * S) * own, inner));
  c = max(c, solid(spikes(x, y, side)) * own);
  // a pulse running from the dry bar through the reverb
  float front = xd + fract(time / mix(1.4, 6.0, lt)) * 1.3 * (X0 + L - xd);
  float lit = step(P.x, front) * (1.0 - smoothstep(0.0, 0.35, front - P.x));
  c = max(c, fill(dt) * own * lit * (0.35 + 0.65 * level()));
  // the dry sound
  float bar = box(P - vec2(xd, 0.0), vec2(bw, 0.4));
  c = max(c, solid(box(P - vec2(xd, 0.0), vec2(bw, 0.4 * dry * (1.0 + 0.12 * level())))));
  color = paint(c, max(stroke(P.y, 2.0 * S), solid(bar)));
}
"""
PICTURES['S4T_IRROOM'] = PICTURES['S4T_IRHALL'] = PICTURES['S4T_IRPLATE'] = PICTURES['S4T_IRVAST'] = IR_PICTURE
# SWELL starts reversed, and its Reverse knob runs ON to OFF (reverbs.py), so a fresh pick's knob at its minimum reads ON
PICTURES['S4T_IRSWELL'] = IR_PICTURE.replace('REV = pick(k13, 2.0);', 'REV = 1.0 - pick(k13, 2.0);  // SWELL: Reverse runs ON, OFF')
assert PICTURES['S4T_IRSWELL'] != IR_PICTURE


def knobs(controls):
    """GLSL setting k1-k16, each knob 0 to 1 over its range, from a plugin's declared controls ((kind, label, fields)
    as pdpatch.Patch.controls has them). A knob the plugin doesn't declare is 0."""
    have = {}
    for kind, label, f in controls:
        if kind == 'param' and 'index' in f:
            lo, hi = (0, len(f['states']) - 1) if 'states' in f else (f.get('min', 0), f.get('max', 1))
            have[f['index'] + 1] = (label, float(lo), float(hi - lo or 1))
    out = ["\n// the knobs, 0 to 1 over each one's range (the S-4 gives each in its own units)",
           'float ' + ', '.join(f'k{i}' for i in range(1, 17)) + ';', 'void knobs() {']
    for i in range(1, 17):
        if i in have:
            label, lo, span = have[i]
            out.append(f'  k{i} = clamp((param{i} - ({lo!r})) / {span!r}, 0.0, 1.0);  // {label}')
        else:
            out.append(f'  k{i} = 0.0;')
    return '\n'.join(out) + '\n}\n'


def glsl(name, controls):
    """The whole shader for a plugin: the uniforms, its knobs, the shared parts and its picture."""
    return GLSL_HEAD + knobs(controls) + LIB + PICTURES[name]


if __name__ == '__main__':
    out = sys.argv[1]
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'plugins', 'pack.json')) as f:
        pack = json.load(f)
    for p in pack['plugins']:
        if p['id'] in PICTURES:
            with open(os.path.join(out, f"{p['id']}.glsl"), 'w', encoding='utf-8', newline='\n') as f:
                f.write(glsl(p['id'], [('param', c['label'], c) for c in p['params']]))
    print(len(PICTURES), 'pictures in', out)
