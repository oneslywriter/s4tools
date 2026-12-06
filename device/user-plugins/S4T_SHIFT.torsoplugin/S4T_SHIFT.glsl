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

// Two waves: the input's and the shifted one, its cycles squeezed or stretched by Pitch.
void main() {
  float st = param1 * 48.0 - 24.0;
  float r = exp2(st / 12.0);
  float a = 0.5 + 0.18 * sin(6.2831853 * (uv.x * 2.0 - time * 0.2));
  float b = 0.5 + 0.18 * sin(6.2831853 * (uv.x * 2.0 * r - time * 0.2 * r));
  float g = 0.4 + 0.6 * clamp(amplitude * 3.0, 0.0, 1.0);
  float la = 1.0 - smoothstep(0.0, 0.01, abs(uv.y - a));
  float lb = 1.0 - smoothstep(0.0, 0.014, abs(uv.y - b));
  color = vec4(vec3(max(la * 0.35, lb * g) + 0.04), 1.0);
}
