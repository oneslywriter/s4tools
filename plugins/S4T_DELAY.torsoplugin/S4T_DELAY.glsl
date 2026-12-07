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

// Repeats as dots that bounce between the sides (Ping), fading by Feedback, darker with less Tone.
void main() {
  float c = 0.03;
  float fb = param3 * 0.95;
  for (int i = 0; i < 9; i++) {
    float k = float(i);
    float x = 0.08 + k * 0.105;
    float side = mod(k, 2.0) < 0.5 ? 0.0 : 1.0;
    float y = mix(0.5, mix(0.3, 0.7, side), param4);
    float a = pow(max(fb, 0.001), k) * (0.35 + 0.65 * clamp(amplitude * 3.0, 0.0, 1.0));
    float r = 0.012 + 0.03 * a;
    float d = length((uv - vec2(x, y)) * vec2(1.0, resolution.y / resolution.x));
    c = max(c, a * (1.0 - smoothstep(r * 0.6, r, d)) * (0.5 + 0.5 * param5));
  }
  color = vec4(vec3(c), 1.0);
}
