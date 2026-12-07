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

float reel(vec2 p, vec2 c, float t) {
  vec2 q = p - c;
  float r = length(q);
  float rim = 1.0 - smoothstep(0.0, 0.012, abs(r - 0.18));
  float spokes = step(0.9, cos(3.0 * (atan(q.y, q.x) - t))) * step(r, 0.17) * step(0.04, r);
  return max(rim, spokes);
}

void main() {
  vec2 p = (uv - 0.5) * vec2(resolution.x / resolution.y, 1.0);
  float t = time * 1.5 + param1 * 0.3 * sin(time * 3.1) + param2 * 0.05 * sin(time * 41.0);
  float v = max(reel(p, vec2(-0.3, 0.05), t), reel(p, vec2(0.3, 0.05), t));
  float band = (1.0 - smoothstep(0.0, 0.008, abs(p.y + 0.13))) * step(abs(p.x), 0.3);
  color = vec4(vec3(max(v, band * 0.7) + 0.08 * clamp(amplitude, 0.0, 1.0)), 1.0);
}
