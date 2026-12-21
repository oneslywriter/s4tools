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
  k1 = clamp((param1 - (0.0)) / 3.0, 0.0, 1.0);  // Table
  k2 = clamp((param2 - (0.0)) / 1.0, 0.0, 1.0);  // Position
  k3 = clamp((param3 - (-1.0)) / 2.0, 0.0, 1.0);  // Sweep
  k4 = clamp((param4 - (0.0)) / 1.0, 0.0, 1.0);  // Detune
  k5 = clamp((param5 - (0.0)) / 1.0, 0.0, 1.0);  // Cutoff
  k6 = clamp((param6 - (0.0)) / 1.0, 0.0, 1.0);  // Reso
  k7 = clamp((param7 - (0.0)) / 1.0, 0.0, 1.0);  // Env
  k8 = clamp((param8 - (0.0)) / 1.0, 0.0, 1.0);  // Attack
  k9 = clamp((param9 - (0.0)) / 1.0, 0.0, 1.0);  // Decay
  k10 = clamp((param10 - (0.0)) / 1.0, 0.0, 1.0);  // Sustain
  k11 = clamp((param11 - (0.0)) / 1.0, 0.0, 1.0);  // Release
  k12 = clamp((param12 - (0.0)) / 1.0, 0.0, 1.0);  // Glide
  k13 = clamp((param13 - (0.0)) / 1.0, 0.0, 1.0);  // Spread
  k14 = clamp((param14 - (0.0)) / 1.0, 0.0, 1.0);  // Level
  k15 = clamp((param15 - (-2.0)) / 4.0, 0.0, 1.0);  // Octave
  k16 = clamp((param16 - (0.0)) / 1.0, 0.0, 1.0);  // Velocity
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
