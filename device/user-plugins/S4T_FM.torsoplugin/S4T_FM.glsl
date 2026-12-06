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

// A carrier whose cycles are bent by a modulator: more Index, more bends; Ratio sets how many.
void main() {
  float ratios[8] = float[8](0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 5.0, 7.0);
  float r = ratios[int(clamp(param1 * 7.0 + 0.5, 0.0, 7.0))] + param4;
  float idx = (param2 + param3 * clamp(amplitude * 4.0, 0.0, 1.0)) * 7.5;
  float t = uv.x * 2.0 + time * 0.05;
  float w = cos(6.2831853 * t + idx * sin(6.2831853 * t * r));
  float y = 0.5 + 0.3 * w * (0.35 + 0.65 * clamp(amplitude * 3.0, 0.0, 1.0));
  float d = abs(uv.y - y);
  color = vec4(vec3((1.0 - smoothstep(0.0, 0.012, d)) * 0.95 + 0.25 * exp(-d * 30.0) * energy), 1.0);
}
