uniform vec2 resolution;
uniform float amplitude;
uniform float energy;
uniform float time;

uniform float param1;
uniform float param2;
uniform float param3;
uniform float param4;
uniform float param5;
uniform float param6;
uniform float param7;
uniform float param8;
uniform float param9;
uniform float param10;
uniform float param11;
uniform float param12;
uniform float param13;
uniform float param14;
uniform float param15;
uniform float param16;

in vec2 uv;
out vec4 color;

// uv: x 0 left to 1 right, y 0 bottom to 1 top. param1-16 are the knobs, each in its own units.

// the knobs, 0 to 1 over each one's range (the S-4 gives each in its own units)
float k1, k2, k3, k4, k5, k6, k7, k8, k9, k10, k11, k12, k13, k14, k15, k16;
void knobs() {
  k1 = clamp((param1 - (0.0)) / 1.0, 0.0, 1.0);  // Mix
  k2 = clamp((param2 - (0.1)) / 3.9, 0.0, 1.0);  // Decay
  k3 = clamp((param3 - (0.0)) / 250.0, 0.0, 1.0);  // Pre
  k4 = clamp((param4 - (0.0)) / 200.0, 0.0, 1.0);  // Size
  k5 = clamp((param5 - (200.0)) / 19800.0, 0.0, 1.0);  // Bright
  k6 = clamp((param6 - (100.0)) / 19900.0, 0.0, 1.0);  // Dark
  k7 = clamp((param7 - (20.0)) / 980.0, 0.0, 1.0);  // LoCut
  k8 = clamp((param8 - (1000.0)) / 19000.0, 0.0, 1.0);  // HiCut
  k9 = clamp((param9 - (0.0)) / 2.0, 0.0, 1.0);  // Width
  k10 = clamp((param10 - (-24.0)) / 36.0, 0.0, 1.0);  // Level
  k11 = clamp((param11 - (0.0)) / 2.0, 0.0, 1.0);  // Attack
  k12 = clamp((param12 - (0.0)) / 64.0, 0.0, 1.0);  // Early
  k13 = clamp((param13 - (0.0)) / 1.0, 0.0, 1.0);  // Reverse
  k14 = 0.0;
  k15 = 0.0;
  k16 = 0.0;
}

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
  REV = 1.0 - pick(k13, 2.0);  // SWELL: Reverse runs ON, OFF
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
