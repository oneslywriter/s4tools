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

// Rings that spread from the middle and fade: bigger and slower with Size, softer edges with Damp.
void main() {
  vec2 p = (uv - 0.5) * vec2(resolution.x / resolution.y, 1.0);
  float r = length(p);
  float speed = 0.15 + 0.35 * (1.0 - param1);
  float w = 0.004 + 0.02 * param2;
  float c = 0.0;
  for (int i = 0; i < 6; i++) {
    float t = fract(time * speed + float(i) / 6.0);
    float ring = 1.0 - smoothstep(0.0, w, abs(r - t * (0.3 + 0.5 * param1)));
    c += ring * (1.0 - t) * (0.5 + 0.5 * clamp(amplitude * 3.0, 0.0, 1.0));
  }
  color = vec4(vec3(min(c, 1.0) + 0.04), 1.0);
}
