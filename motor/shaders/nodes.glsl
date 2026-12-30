// SPDX-License-Identifier: GPL-3.0-or-later
// The nodes repeat the formulas of Blender and Cycles, so that colours match; the lattice hash is Bob Jenkins' lookup3 (public domain).
// Small interpreter for shader-node trees (stage 3 only). One instruction = 2 vec4 in X: (code, 7 numbers); some are followed by extra vec4.
// code = op | dst << 5 | a << 8 | b << 11 | c << 14 | mode << 17, stored as a plain number. Register 0 = texture coordinate; .w of a coordinate = pixel size in its units.
uint rot(uint x, uint k) { return (x << k) | (x >> (32u - k)); }
uint hash3(uint x, uint y, uint z) {
  uint a = 0xdeadbeefu + 25u, b = a + y, c = a + z; a += x;
  c ^= b; c -= rot(b, 14u); a ^= c; a -= rot(c, 11u); b ^= a; b -= rot(a, 25u); c ^= b; c -= rot(b, 16u); a ^= c; a -= rot(c, 4u); b ^= a; b -= rot(a, 14u); c ^= b; c -= rot(b, 24u);
  return c;
}
float grad(uint h, vec3 p) { h &= 15u; float u = h < 8u ? p.x : p.y, vt = (h == 12u || h == 14u) ? p.x : p.z, v = h < 4u ? p.y : vt; return ((h & 1u) != 0u ? -u : u) + ((h & 2u) != 0u ? -v : v); }
float snoise(vec3 p) {
  vec3 i = floor(p), f = p - i, u = f * f * f * (f * (f * 6.0 - 15.0) + 10.0); uvec3 q = uvec3(ivec3(i)); float s = 0.0;
  for (uint k = 0u; k < 8u; k++) { uvec3 o = uvec3(k & 1u, (k >> 1u) & 1u, k >> 2u); vec3 w = mix(1.0 - u, u, vec3(o)); s += w.x * w.y * w.z * grad(hash3(q.x + o.x, q.y + o.y, q.z + o.z), f - vec3(o)); }
  return 0.982 * s;
}
// octaves finer than a pixel (foot) average out and are skipped
float fbm(vec3 p, float detail, float rough, float lac, bool norm, float foot) {
  float a = 1.0, m = 0.0, s = 0.0, d = clamp(detail, 0.0, 15.0), rest = d - floor(d); int n = int(d); float full = 0.0;
  [[dont_unroll]] for (int i = 0; i <= n + (rest > 0.0 ? 1 : 0); i++) {
    if (i == n + 1) full = norm ? s / m : s;
    if (foot < 0.7 || i == 0) s += snoise(p) * a;
    m += a; a *= rough; p *= lac; foot *= lac;
  }
  float v = norm ? s / m : s; if (rest > 0.0) v = mix(full, v, rest);
  return norm ? 0.5 * v + 0.5 : v;
}
vec3 rgb2hsv(vec3 c) {
  float mx = max3(c), mn = min(c.r, min(c.g, c.b)), d = mx - mn, h = 0.0; if (d > 0.0) { vec3 k = (mx - c) / d; h = c.r == mx ? k.b - k.g : c.g == mx ? 2.0 + k.r - k.b : 4.0 + k.g - k.r; h /= 6.0; if (h < 0.0) h += 1.0; }
  return vec3(h, mx > 0.0 ? d / mx : 0.0, mx);
}
vec3 hsv2rgb(vec3 c) { vec3 k = clamp(abs(fract(c.x + vec3(0.0, 2.0 / 3.0, 1.0 / 3.0)) * 6.0 - 3.0) - 1.0, 0.0, 1.0); return c.z * mix(vec3(1.0), k, c.y); }
vec3 blend(uint b, float t, vec3 a, vec3 c) {
  float u = 1.0 - t;
  switch (b) {
    case 0u: return mix(a, c, t);
    case 1u: return a * mix(vec3(1.0), c, t);
    case 2u: return a + c * t;
    case 3u: return a - c * t;
    case 4u: return 1.0 - (u + t * (1.0 - c)) * (1.0 - a);
    case 5u: return mix((1.0 - (u + 2.0 * t * (1.0 - c)) * (1.0 - a)), a * (u + 2.0 * t * c), lessThan(a, vec3(0.5)));
    case 6u: return mix(a, min(a, c), t);
    case 7u: return mix(a, max(a, c), t);
    case 8u: return mix(a, abs(a - c), t);
    case 9u: return mix(a, u * a + t * a / c, notEqual(c, vec3(0.0)));
    case 10u: { vec3 s = 1.0 - (1.0 - c) * (1.0 - a); return u * a + t * ((1.0 - a) * c * a + a * s); }
    default: return a + t * (2.0 * (c - 0.5));
  }
}
float math(uint k, float a, float b, float c) {
  switch (k) {
    case 0u: return a + b; case 1u: return a - b; case 2u: return a * b; case 3u: return b != 0.0 ? a / b : 0.0; case 4u: return a * b + c;
    case 5u: return a >= 0.0 ? pow(a, b) : (fract(b) == 0.0 ? (mod(b, 2.0) == 0.0 ? 1.0 : -1.0) * pow(-a, b) : 0.0); case 6u: return min(a, b); case 7u: return max(a, b);
    case 8u: return abs(a); case 9u: return a > 0.0 ? sqrt(a) : 0.0; case 10u: return a < b ? 1.0 : 0.0; case 11u: return a > b ? 1.0 : 0.0;
    case 12u: return floor(a); case 13u: return a - floor(a); case 14u: return b != 0.0 ? a - b * trunc(a / b) : 0.0; case 15u: return sin(a); case 16u: return cos(a); default: return floor(a + 0.5);
  }
}
vec3 vmath(uint k, vec3 a, vec3 b, float s) {
  switch (k) {
    case 0u: return a + b; case 1u: return a - b; case 2u: return a * b; case 3u: return mix(a / b, vec3(0.0), equal(b, vec3(0.0))); case 4u: return a * s; case 5u: return vec3(dot(a, b)); case 6u: return vec3(length(a));
    case 7u: { float l = length(a); return l > 0.0 ? a / l : vec3(0.0); } case 8u: return cross(a, b); case 9u: return min(a, b); case 10u: return max(a, b); case 11u: return abs(a); case 12u: return a - floor(a); default: return floor(a);
  }
}
vec3 gNo; float gMinLod = 0.0;      // normal in texture space (box projection), lowest mip allowed
vec4 R[8];
vec3 run(uint pc) {
  [[dont_unroll]] for (int guard = 0; guard < 96; guard++) {
    vec4 a = X[pc], b = X[pc + 1u]; uint h = uint(a.x), op = h & 31u, md = h >> 17; pc += 2u;
    vec4 A_ = R[(h >> 8) & 7u], B_ = R[(h >> 11) & 7u], C_ = R[(h >> 14) & 7u], r = vec4(0.0, 0.0, 0.0, A_.w);
    if (op == 0u) return A_.xyz;
    else if (op == 1u) { r.xyz = A_.xyz * a.yzw + b.xyz; r.w = A_.w * max3(abs(a.yzw)); }                                        // scale + offset
    else if (op == 2u) { r.xyz = vec3(dot(A_.xyz, a.yzw), dot(A_.xyz, b.xyz), dot(A_.xyz, X[pc].xyz)); pc++; }                       // rotation
    else if (op == 3u) r = vec4(a.yzw, 0.0);
    else if (op == 4u) {                                                                                                         // image: mode 1 box, 2.. extension (0 repeat, 1 extend, 2 clip, 3 mirror)
      vec2 q = (md & 1u) != 0u ? boxUV(A_.xyz, gNo) : A_.xy; uint e = md >> 1; gLod = max(log2(max(A_.w * 2048.0, 1.0)) - 1.0, gMinLod); bool clip = e == 2u && (any(lessThan(q, vec2(0.0))) || any(greaterThan(q, vec2(1.0))));
      if (e == 3u) q = 1.0 - abs(fract(q * 0.5) * 2.0 - 1.0); if (e == 1u && clamp(q, 0.0, 1.0) != q) gLod = 0.0; if (e != 0u) { float k = exp2(ceil(gLod)) / 4096.0; q = clamp(q, vec2(k), vec2(1.0 - k)); }      // half a texel of the mip in use, or the far edge bleeds in
      r = clip ? vec4(0.0) : image(uint(a.y), q);
    } else if (op == 5u || op == 6u) {
      // noise: scale, detail, roughness | lacunarity, distortion ; mode 1 normalize, 2 colour
      // wave: scale, distortion, detail | detail scale, detail roughness, phase ; mode direction | rings << 2 | profile << 3
      bool wave = op == 6u, nz = wave || (md & 1u) != 0u; vec3 p = A_.xyz * a.y, w; uint cnt = 1u; float ft = A_.w * a.y, n = 0.0, det = a.z, rg = a.w, lc = b.x;
      if (wave) {
        p = (p + 0.000001) * 0.999999; uint d = md & 3u; det = a.w; rg = b.y; lc = 2.0;
        if ((md & 4u) == 0u) n = d == 3u ? (p.x + p.y + p.z) * 10.0 : p[d] * 20.0; else { vec3 q = p; if (d < 3u) q[d] = 0.0; n = length(q) * 20.0; }
        n += b.z; p *= b.x; ft *= b.x; if (a.z == 0.0) cnt = 0u;
      } else {
        w = p; if (b.y != 0.0) [[dont_unroll]] for (uint j = 0u; j < 3u; j++) p[j] += b.y * snoise(w + X[j].xyz);
        if ((md & 2u) != 0u) cnt = 3u;
      }
      w = vec3(0.0); [[dont_unroll]] for (uint j = 0u; j < cnt; j++) w[j] = fbm(j == 0u ? p : p + X[2u + j].xyz, det, rg, lc, nz, ft);
      if (wave) { uint pr = md >> 3; n += a.z * (cnt == 0u ? 0.0 : w.x * 2.0 - 1.0); w = vec3(pr == 0u ? 0.5 + 0.5 * sin(n - 0.5 * PI) : pr == 1u ? fract(n / (2.0 * PI)) : abs(n / (2.0 * PI) - floor(n / (2.0 * PI) + 0.5)) * 2.0); }
      else if (cnt == 1u) w = w.xxx;
      r.xyz = w;
    } else if (op == 7u) { r = brick(A_.xy, a.yzw, vec2(b.w, float(md)), b.xyz, X[pc].rgb, X[pc + 1u].rgb, X[pc + 2u].rgb); pc += 3u; }
    else if (op == 8u) {                                                                                                         // colour ramp: mode stops, a.y interpolation (0 linear, 1 constant, 2 ease)
      float x = A_.x; vec4 p0 = X[pc]; vec3 c = p0.yzw;
      [[dont_unroll]] for (uint i = 1u; i < md; i++) { vec4 p1 = X[pc + i]; if (x >= p0.x) { float t = clamp((x - p0.x) / max(p1.x - p0.x, 1e-9), 0.0, 1.0); if (a.y == 1.0) t = t < 1.0 ? 0.0 : 1.0; else if (a.y == 2.0) t = t * t * (3.0 - 2.0 * t); c = mix(p0.yzw, p1.yzw, t); } p0 = p1; }
      r.xyz = c; pc += md;
    } else if (op == 9u) { float t = clamp((md & 16u) != 0u ? C_.x : a.y, 0.0, 1.0); r.xyz = blend(md & 15u, t, A_.xyz, B_.xyz); if ((md & 32u) != 0u) r.xyz = clamp(r.xyz, 0.0, 1.0); r.w = max(A_.w, B_.w); }
    else if (op == 10u) { float v = math(md & 31u, A_.x, B_.x, C_.x); if ((md & 32u) != 0u) v = clamp(v, 0.0, 1.0); r = vec4(v, v, v, max(A_.w, B_.w)); }
    else if (op == 11u) r = vec4(vmath(md, A_.xyz, B_.xyz, C_.x), max(A_.w, B_.w));
    else if (op == 12u) r = vec4(A_.x, B_.x, C_.x, max(A_.w, max(B_.w, C_.w)));
    else if (op == 13u) { r.xyz = vec3(A_[md & 3u]); if (md == 3u) r.w = 0.0; }
    else if (op == 14u) r.xyz = vec3(md == 0u ? lum(A_.xyz) : (A_.x + A_.y + A_.z) / 3.0);
    else if (op == 15u) r.xyz = mix(A_.xyz, 1.0 - A_.xyz, a.y);
    else if (op == 16u) r.xyz = pow(max(A_.xyz, 0.0), vec3(a.y));
    else if (op == 17u) r.xyz = max((1.0 + a.z) * A_.xyz + a.y - 0.5 * a.z, 0.0);                                                // brightness, contrast
    else if (op == 18u) { vec3 q = rgb2hsv(A_.xyz); q.x = fract(q.x + a.y + 0.5); q.y = clamp(q.y * a.z, 0.0, 1.0); q.z *= a.w; r.xyz = max(mix(A_.xyz, hsv2rgb(q), b.x), 0.0); }
    else if (op == 19u) { float t = a.z != a.y ? (A_.x - a.y) / (a.z - a.y) : 0.0; if (md == 1u) t = clamp(t, 0.0, 1.0); r.xyz = vec3(a.w + t * (b.x - a.w)); }
    else if (op == 20u) r.xyz = clamp(A_.xyz, a.y, a.z);
    else if (op == 21u) { float x = A_.x, d = max(0.0, 0.999999 - length(A_.xyz)); r.xyz = vec3(clamp(md == 0u ? x : md == 1u ? sq(max(x, 0.0)) : md == 2u ? smoothstep(0.0, 1.0, x) : md == 3u ? (x + A_.y) * 0.5 : md == 4u ? d : d * d, 0.0, 1.0)); }
    else { vec3 q = floor((A_.xyz * a.y + 0.000001) * 0.999999); r.xyz = vec3(mod(abs(q.x) + abs(q.y) + abs(q.z), 2.0) == 1.0 ? 1.0 : 0.0); }   // checker factor
    R[(h >> 5) & 7u] = r;
  }
  return vec3(1.0, 0.0, 1.0);
}
