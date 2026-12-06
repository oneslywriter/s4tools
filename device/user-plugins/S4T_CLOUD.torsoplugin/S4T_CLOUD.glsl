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

// Grains as soft dots that swell and fade as they drift: more with Density, bigger with Size, wider with Width.
float hash(float n) { return fract(sin(n) * 43758.5453); }
void main() {
  float c = 0.03;
  float n = 6.0 + param3 * 18.0;
  for (int i = 0; i < 24; i++) {
    float k = float(i);
    if (k >= n) break;
    float life = fract(time * 0.25 + hash(k * 7.1));
    float x = fract(hash(k * 3.3) + time * 0.03 * (hash(k) - 0.5));
    float y = 0.5 + (hash(k * 5.7) - 0.5) * (0.2 + 0.6 * param7);
    float r = 0.015 + 0.05 * param2 * sin(3.14159 * life);
    float d = length((uv - vec2(x, y)) * vec2(1.0, resolution.y / resolution.x));
    float a = sin(3.14159 * life) * (0.4 + 0.6 * clamp(amplitude * 3.0, 0.0, 1.0));
    c = max(c, a * (1.0 - smoothstep(r * 0.3, r, d)));
  }
  color = vec4(vec3(c), 1.0);
}
