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
  float levels = exp2(1.0 + param1 * 5.0);
  float cols = 96.0 / (1.0 + param2 * 31.0);
  float x = floor(uv.x * cols) / cols;
  float s = sin(6.2831853 * (x * 2.0 - time * 0.2));
  s = floor(s * levels * 0.5 + 0.5) / (levels * 0.5);
  float line = 1.0 - smoothstep(0.0, 0.025, abs(uv.y - (0.5 + 0.4 * s)));
  color = vec4(vec3(line * 0.9 + 0.12 * clamp(amplitude, 0.0, 1.0)), 1.0);
}
