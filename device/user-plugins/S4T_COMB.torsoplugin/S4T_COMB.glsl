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

void main() {
  vec2 p = (uv - 0.5) * vec2(resolution.x / resolution.y, 1.0);
  float r = length(p);
  float ring = 0.5 + 0.5 * cos(6.2831853 * (r * (6.0 + param1 * 30.0) - time * 0.5));
  float v = pow(ring, 8.0) * exp(-r * (6.0 - param2 * 5.0));
  color = vec4(vec3(v + 0.1 * clamp(amplitude, 0.0, 1.0)), 1.0);
}
