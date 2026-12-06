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

// One wave that morphs from saw to square (Wave), rounder as the filter closes (Cutoff), taller with the sound.
void main() {
  float ph = fract(uv.x * 2.0 + time * 0.05);
  float saw = ph * 2.0 - 1.0;
  float sq = ph < 0.5 ? 1.0 : -1.0;
  float w = mix(saw, sq, param1);
  w = mix(w, sin(6.2831853 * ph), clamp(1.0 - param3 * 1.4, 0.0, 1.0) * 0.85);
  float y = 0.5 + 0.3 * w * (0.35 + 0.65 * clamp(amplitude * 3.0, 0.0, 1.0));
  float d = abs(uv.y - y);
  float line = 1.0 - smoothstep(0.0, 0.014, d);
  float glow = 0.3 * exp(-d * 25.0) * clamp(energy, 0.0, 1.0);
  color = vec4(vec3(line * 0.95 + glow), 1.0);
}
