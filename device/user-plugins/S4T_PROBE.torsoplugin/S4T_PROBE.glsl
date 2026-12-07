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

// S4T PROBE: one bar per knob (param1-16), a line that moves with time, the background lit by amplitude.
void main() {
  float ps[16] = float[16](param1, param2, param3, param4, param5, param6, param7, param8,
                           param9, param10, param11, param12, param13, param14, param15, param16);
  int i = int(clamp(floor(uv.x * 16.0), 0.0, 15.0));
  float fx = fract(uv.x * 16.0);
  float y = 1.0 - uv.y;
  float bar = step(0.15, fx) * step(fx, 0.85) * step(y, clamp(ps[i], 0.02, 1.0));
  float scan = step(0.985, fract(y * 4.0 - time * 0.5));
  vec3 c = vec3(0.08 + 0.35 * clamp(amplitude, 0.0, 1.0));
  c = mix(c, vec3(1.0), bar);
  c = mix(c, vec3(0.6), scan * (1.0 - bar));
  color = vec4(c, 1.0);
}
