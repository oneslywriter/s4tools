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
  return k3 < 0.25 ? s : k3 < 0.75 ? t : q;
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
  w = k3 < 0.5 ? w : clamp(w * 6.0, -1.0, 1.0);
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
  float div = divs[int(clamp(floor(k2 * 5.0 + 0.5), 0.0, 5.0))];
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
  float ratio = ratios[int(clamp(floor(k1 * 8.0 + 0.5), 0.0, 8.0))] + k4;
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
