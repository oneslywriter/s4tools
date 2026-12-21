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
  k1 = clamp((param1 - (0.0)) / 1.0, 0.0, 1.0);  // Wow
  k2 = clamp((param2 - (0.0)) / 1.0, 0.0, 1.0);  // Flutter
  k3 = clamp((param3 - (0.0)) / 1.0, 0.0, 1.0);  // Drive
  k4 = clamp((param4 - (0.0)) / 1.0, 0.0, 1.0);  // Tone
  k5 = clamp((param5 - (0.0)) / 1.0, 0.0, 1.0);  // Mix
  k6 = 0.0;
  k7 = 0.0;
  k8 = 0.0;
  k9 = 0.0;
  k10 = 0.0;
  k11 = 0.0;
  k12 = 0.0;
  k13 = 0.0;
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
