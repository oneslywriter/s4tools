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

// Four pads that flash with the sound: kick, snare, hats, toms; the whole grid pulses with amplitude.
void main() {
  vec2 cell = floor(uv * vec2(4.0, 1.0));
  vec2 f = fract(uv * vec2(4.0, 1.0)) - 0.5;
  float k = cell.x;
  float tune = (k == 0.0 ? param1 : k == 1.0 ? param5 : k == 2.0 ? param8 : param12);
  float pulse = clamp(amplitude * (3.0 + k), 0.0, 1.0);
  float box = 1.0 - smoothstep(0.30, 0.34, max(abs(f.x), abs(f.y) * resolution.y / resolution.x * 0.25));
  float ring = 1.0 - smoothstep(0.0, 0.02, abs(length(f * vec2(1.0, 0.3)) - 0.1 - 0.15 * tune));
  color = vec4(vec3(0.04 + box * (0.12 + 0.5 * pulse) + ring * 0.6), 1.0);
}
