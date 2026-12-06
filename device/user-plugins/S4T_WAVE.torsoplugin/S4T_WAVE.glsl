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

// uv: x 0 left to 1 right, y 0 bottom to 1 top. param1-16 are the knobs, 0 to 1.

// Eight frames stacked in depth; the one at Position (knob 2) is lit. Each bank (knob 1) draws its own family.
float frame(float x, float k, float bank) {
  float ph = 6.2831853 * x;
  float t = k / 7.0;
  if (bank < 0.17) return mix(sin(ph), sign(sin(ph)) * 0.9, t);
  if (bank < 0.5) return sin(ph) * 0.6 + 0.4 * sin(ph * (2.0 + 6.0 * t)) * (1.0 - 0.5 * t);
  if (bank < 0.84) return (sin(ph) + t * sin(2.0 * ph) + t * t * sin(3.0 * ph)) / (1.0 + t + t * t);
  return fract(x * (1.0 + 4.0 * t)) * 2.0 - 1.0;
}
void main() {
  float lit = param2 * 7.0;
  float c = 0.03;
  for (int i = 7; i >= 0; i--) {
    float k = float(i);
    float x = (uv.x - 0.08 - k * 0.025) / 0.8;
    if (x < 0.0 || x > 1.0) continue;
    float y = 0.3 + k * 0.06 + 0.07 * frame(x, k, param1) * (k == floor(lit + 0.5) ? 1.0 + clamp(amplitude * 3.0, 0.0, 1.0) : 1.0);
    float on = 1.0 - smoothstep(0.0, 0.007, abs(uv.y - y));
    float b = 0.25 + 0.75 * (1.0 - clamp(abs(k - lit), 0.0, 1.0));
    c = max(c, on * b);
  }
  color = vec4(vec3(c), 1.0);
}
