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

// Two waves multiplied: the carrier's frequency (Note) sets how many beats fit across.
void main() {
  float f = 2.0 + param1 * 14.0;
  float car = sin(6.2831853 * (uv.x * f + time * 0.3));
  float sig = sin(6.2831853 * (uv.x * 1.5 - time * 0.1));
  float y = 0.5 + 0.35 * car * sig * (0.4 + 0.6 * clamp(amplitude * 3.0, 0.0, 1.0));
  float line = 1.0 - smoothstep(0.0, 0.012, abs(uv.y - y));
  float env = 1.0 - smoothstep(0.0, 0.006, abs(abs(uv.y - 0.5) - 0.35 * abs(sig)));
  color = vec4(vec3(line * 0.95 + env * 0.25), 1.0);
}
