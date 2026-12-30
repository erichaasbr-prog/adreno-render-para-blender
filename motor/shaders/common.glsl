// SPDX-License-Identifier: GPL-3.0-or-later
// Shared by the seven stages of the path tracer. Path rules (bounces, roulette, clamp, filter glossy) follow Cycles (Apache-2.0). Sources of the methods: CREDITS.md
#extension GL_EXT_ray_query : require
#extension GL_EXT_control_flow_attributes : require
layout(local_size_x = 16, local_size_y = 8) in;
layout(push_constant) uniform PC { uint sampleIdx, wh, ms, y0, N, flag; };      // flag: list to go through, or whether this is the last segment of the submission
#define W (wh & 0xFFFFu)
#define H (wh >> 16)
#define FILM_ALPHA ((ms & 1u) != 0u)
layout(binding = 0) uniform accelerationStructureEXT world;
// P0 camera, 1/tan half width | P1 right, clip start | P2 up, lens radius | P3 forward, focus distance | P4 opaque tris, tris, lights, lamps
// P5 sky, 3 x indirect clamp | P6 blur glossy, pixel filter sigma, first tri without shadow, 1/light threshold | P7 bounces (max, diffuse, glossy, transmission) | P8 3 x direct clamp, orthographic
layout(std140, binding = 1) uniform B1 { vec4 P[12]; };
layout(std430, binding = 2) readonly buffer B2 { vec4 V[]; };   // 3 per triangle: corner + (material, light, area)
layout(std430, binding = 3) readonly buffer B3 { vec4 A[]; };   // 3 per triangle: texture coordinates, 9 numbers
layout(std430, binding = 14) readonly buffer B14 { uint Nv[]; };  // 3 per triangle: normals at the corners, packed
// Uniform tables have the size the scene needs: the driver keeps up to about 7 KB of them, all summed, in fast memory; larger tables are storage buffers so as not to push the small ones out
#if STAGE >= 6      // except here, where that made the tracing 15% slower
const uint NM = 4096u, NL = 1024u;     // materials, vec4 of lights
#else
layout(constant_id = 0) const uint NM = 4096u;
layout(constant_id = 1) const uint NL = 1024u;
#endif
// material, 10 vec4: 0 base, roughness | 1 metallic, transmission, type, texture kind | 2 tint, image | 3 mapping scale, bump strength | 4 emission, bump distance
// 5, 6, 7 brick: colour 2 + mortar size, mortar + smooth, size; curtain/leaf: 5 translucent colour, 6 weight; programs: 7 colour, height, image scale | 8 opacity | 9 opacity scale, ior or specular scale
// type 0 principled, 1 emission, 2 curtain, 3 leaf. texture kind 0 none, 1 image box, 2 image flat, 3 brick, 4 vertex colour, 5 node program
layout(std430, binding = 4) readonly buffer B4 { vec4 M[]; };
layout(std140, binding = 15) uniform B15 { vec4 K[NM]; };  // what every hit needs, one vec4 per material: roughness, metallic, kind + 4 leaf + 8 gives light + 16 with a texture, ior or specular scale
// light, 6 vec4: 0 position, type | 1 radiance, radius | 2 axis, cos half spot or tan half spread | 3 spot smooth or spread gain (0: none), intensity, first, count | 4 edge 1, area | 5 edge 2, visibility bits (1 glossy, 2 camera)
layout(std140, binding = 5) uniform B5 { vec4 L[NL]; };
layout(std430, binding = 6) readonly buffer B6 { uvec2 E[]; };
layout(std430, binding = 7) readonly buffer B7 { vec4 X[]; };       // node programs
layout(binding = 8) uniform sampler2DArray tex;
layout(std430, binding = 9) readonly buffer B9 { vec4 Gq[]; };
vec2 Gf(uint i) { vec4 q = Gq[i >> 1u]; return (i & 1u) == 0u ? q.xy : q.zw; }
layout(std430, binding = 10) buffer B10 { vec4 acc[]; };
layout(std430, binding = 11) buffer B11 { vec4 Q[]; };
layout(std430, binding = 11) buffer B11u { uvec4 Qu[]; };
layout(std430, binding = 12) buffer B12 { uint cnt[]; };       // 0 still working | per list, 4 each from 1 on: slots listed, dispatch size | from 64 on: the lists
layout(std430, binding = 13) buffer B13 { vec4 aux[]; };        // denoiser guides: albedo | normal, coverage

const float PI = 3.14159265;
const uint MS = 10u;
uint rng;
uint pcg(uint v) { uint s = v * 747796405u + 2891336453u, w = ((s >> ((s >> 28u) + 4u)) ^ s) * 277803737u; return (w >> 22u) ^ w; }
float rnd() { rng = rng * 747796405u + 2891336453u; uint w = ((rng >> ((rng >> 28u) + 4u)) ^ rng) * 277803737u; w = (w >> 22u) ^ w; return float(w >> 8u) / 16777216.0; }
// Samples come from the first two Sobol dimensions, shuffled and scrambled per pixel and per use (Burley 2020, "Practical Hash-based Owen Scrambling", with the hash constants of N. Vegdahl): evenly spread, they leave less noise than random numbers
uint gPix, gIdx;     // hash of the pixel, number of the sample
#define SEQUENCE(si) gIdx = (sampleIdx & 0xFFFFFu) + (si); gPix = pcg((sl + y0 * W) ^ pcg(sampleIdx >> 20));
uint lk(uint x, uint s) { x ^= x * 0x3d20adeau; x += s; x *= (s >> 16) | 1u; x ^= x * 0x05526c56u; x ^= x * 0x53a22864u; return x; }
vec2 sobol(uint d) {
  uint h = pcg(gPix + d * 0x9e3779b9u), i = bitfieldReverse(lk(bitfieldReverse(gIdx), h)), y = i ^ (i >> 16);
  y ^= (y & 0xff00ff00u) >> 8; y ^= (y & 0xf0f0f0f0u) >> 4; y ^= (y & 0xccccccccu) >> 2; y ^= (y & 0xaaaaaaaau) >> 1;      // second dimension: Pascal's triangle modulo 2
  h = pcg(h); return vec2(bitfieldReverse(lk(i, h)) >> 8, bitfieldReverse(lk(y, pcg(h))) >> 8) / 16777216.0;
}
float lum(vec3 c) { return dot(c, vec3(0.2126, 0.7152, 0.0722)); }
float max3(vec3 c) { return max(c.r, max(c.g, c.b)); }
float sq(float x) { return x * x; }
// basis around a vector (Duff et al. 2017)
void frame(vec3 n, out vec3 t, out vec3 b) {
  float s = n.z >= 0.0 ? 1.0 : -1.0, a = -1.0 / (s + n.z), c = n.x * n.y * a;
  t = vec3(1.0 + s * n.x * n.x * a, s * c, -s * n.x); b = vec3(c, s + n.y * n.y * a, -n.y);
}
vec3 vtx(uint t, uint k) { return V[t * 3u + k].xyz; }
uint matOf(uint t) { return uint(V[t * 3u].w) * MS; }
vec3 tcAt(uint t, vec2 bc) { vec4 a = A[t * 3u], b = A[t * 3u + 1u]; return a.xyz * (1.0 - bc.x - bc.y) + vec3(a.w, b.xy) * bc.x + vec3(b.zw, A[t * 3u + 2u].x) * bc.y; }
// unit vector in 32 bits (octahedral, error below 5e-5)
uint pack(vec3 n) { n /= abs(n.x) + abs(n.y) + abs(n.z); return packSnorm2x16(n.z >= 0.0 ? n.xy : (1.0 - abs(n.yx)) * vec2(n.x >= 0.0 ? 1.0 : -1.0, n.y >= 0.0 ? 1.0 : -1.0)); }
vec3 unpack(uint u) { vec2 e = unpackSnorm2x16(u); float z = 1.0 - abs(e.x) - abs(e.y), t = max(-z, 0.0); return normalize(vec3(e.x + (e.x >= 0.0 ? -t : t), e.y + (e.y >= 0.0 ? -t : t), z)); }
float shift(vec3 p) { return 1e-4 + 2e-6 * max3(abs(p)); }      // how far a new ray starts from the surface
vec3 leave(vec3 p, vec3 ng, vec3 d) { float e = shift(p); return p + ng * (dot(ng, d) > 0.0 ? e : -e); }

// ---- textures
float gLod = 0.0;
vec4 image(uint id, vec2 uv) { return textureLod(tex, vec3(uv, float(id)), gLod); }
vec2 boxUV(vec3 p, vec3 n) {
  vec3 a = abs(n);
  if (a.y > a.x && a.y > a.z) return vec2(n.y > 0.0 ? 1.0 - p.x : p.x, p.z);
  if (a.z > a.x && a.z > a.y) return vec2(n.z > 0.0 ? 1.0 - p.y : p.y, p.x);
  return vec2(n.x < 0.0 ? 1.0 - p.y : p.y, p.z);
}
// Brick Texture, same formulas as Cycles. g = width, row height, scale; o = offset, frequency; k = mortar size, smooth, bias
vec4 brick(vec2 p, vec3 g, vec2 o, vec3 k, vec3 c1, vec3 c2, vec3 mo) {
  p *= g.z; int row = int(floor(p.y / g.y)); float off = (row % max(int(o.y), 1)) != 0 ? 0.0 : g.x * o.x;
  int col = int(floor((p.x + off) / g.x)); float x = p.x + off - g.x * float(col), y = p.y - g.y * float(row);
  uint n = ((uint(row) << 16u) + (uint(col) & 0xFFFFu) + 1013u) & 0x7fffffffu; n = (n >> 13u) ^ n;
  float tint = clamp(0.5 * float((n * (n * n * 60493u + 19990303u) + 1376312589u) & 0x7fffffffu) / 1073741824.0 + k.z, 0.0, 1.0);
  float d = min(min(x, y), min(g.x - x, g.y - y)), f = d >= k.x ? 0.0 : smoothstep(0.0, 1.0, (1.0 - d / k.x) / max(k.y, 1e-6));
  return vec4(mix(mix(c1, c2, tint), mo, f), f);
}
vec3 brickM(uint m, vec3 tc) { vec4 g = M[m + 7u], a = M[m + 5u], b = M[m + 6u]; return brick(g.w > 0.5 ? tc.yz : tc.xy, g.xyz, M[m + 3u].xy, vec3(a.w, b.w, 0.0), M[m].rgb, a.rgb, b.rgb).rgb; }
float opacity(uint t, vec2 bc) {
  uint m = matOf(t); vec4 o = M[m + 8u]; if (o.x < 1.5) return o.y;
  return o.y * image(uint(o.z), (tcAt(t, bc) * M[m + 9u].xyz).xy).a;
}
vec3 emission(uint m, uint t, vec2 bc) {
  vec4 k = M[m + 1u]; vec3 e = M[m + 4u].rgb; if (k.z != 1.0) return e;
  int tk = int(k.w); if (tk == 0) return M[m].rgb * e;
  vec3 tc = tcAt(t, bc); return e * (tk == 3 ? brickM(m, tc) : image(uint(M[m + 2u].w), (tc * M[m + 3u].xyz).xy).rgb * M[m + 2u].rgb);
}

// ---- lights: 0 point, 1 spot, 2 sun, 3 area, 4 emissive mesh, 5 round area
// uniform over the solid angle of a rectangle (Urena, Fajardo, King 2013)
float sphRect(vec3 o, vec3 c, vec3 e1, vec3 e2, vec2 u, out vec3 dir, out float dist) {
  float lx = length(e1), ly = length(e2); vec3 x = e1 / lx, y = e2 / ly, z = cross(x, y), d = c - 0.5 * (e1 + e2) - o; float z0 = dot(d, z);
  if (z0 > 0.0) { z = -z; z0 = -z0; }
  float x0 = dot(d, x), y0 = dot(d, y), x1 = x0 + lx, y1 = y0 + ly;
  vec3 n0 = normalize(cross(vec3(x0, y0, z0), vec3(x1, y0, z0))), n1 = normalize(cross(vec3(x1, y0, z0), vec3(x1, y1, z0)));
  vec3 n2 = normalize(cross(vec3(x1, y1, z0), vec3(x0, y1, z0))), n3 = normalize(cross(vec3(x0, y1, z0), vec3(x0, y0, z0)));
  float g0 = acos(clamp(-dot(n0, n1), -1.0, 1.0)), g1 = acos(clamp(-dot(n1, n2), -1.0, 1.0)), g2 = acos(clamp(-dot(n2, n3), -1.0, 1.0)), g3 = acos(clamp(-dot(n3, n0), -1.0, 1.0));
  float k = 2.0 * PI - g2 - g3, S = g0 + g1 - k, au = u.x * S + k, fu = (cos(au) * n0.z - n2.z) / sin(au);
  float cu = clamp((fu > 0.0 ? 1.0 : -1.0) / sqrt(fu * fu + n0.z * n0.z), -0.999999, 0.999999), xu = clamp(-(cu * z0) / sqrt(1.0 - cu * cu), x0, x1), dd = sqrt(xu * xu + z0 * z0);
  float h0 = y0 / sqrt(dd * dd + y0 * y0), h1 = y1 / sqrt(dd * dd + y1 * y1), hv = mix(h0, h1, u.y), yv = hv * hv < 0.999999 ? hv * dd / sqrt(1.0 - hv * hv) : y1;
  vec3 v = xu * x + yv * y + z0 * z; dist = length(v); dir = v / dist; return S;
}
float triOmega(vec3 a, vec3 b, vec3 c) { return 2.0 * atan(abs(dot(a, cross(b, c))), 1.0 + dot(a, b) + dot(b, c) + dot(a, c)); }
bool bigTri(vec3 o, vec3 a, vec3 b, vec3 c, vec3 n) { return max(dot(b - a, b - a), max(dot(c - a, c - a), dot(c - b, c - b))) > sq(dot(n, a - o)); }
float triPdf(vec3 o, uint t, vec3 d, float dist) {   // solid-angle density once this triangle is chosen
  vec3 a = vtx(t, 0u), b = vtx(t, 1u), c = vtx(t, 2u), k = cross(b - a, c - a); float ar = length(k); vec3 n = k / ar;
  if (bigTri(o, a, b, c, n)) { float S = triOmega(normalize(a - o), normalize(b - o), normalize(c - o)); return S > 1e-7 ? 1.0 / S : 0.0; }
  return dist * dist / max(abs(dot(n, d)) * 0.5 * ar, 1e-12);
}
float imp(uint i, vec3 p, vec3 n, bool two) {        // rough irradiance estimate, never zero where the light can contribute
  vec4 a = L[i * 6u]; int ty = int(a.w); float I = L[i * 6u + 3u].y; vec3 ax = L[i * 6u + 2u].xyz;
  if (ty == 2) { float c = dot(n, ax); c = two ? abs(c) : c; return c > -0.01 ? I * max(c, 0.02) : 0.0; }
  vec3 v = a.xyz - p; float d2 = dot(v, v), d = sqrt(d2);
  if (ty == 3 || ty == 5) {
    float z = -dot(ax, v), A = L[i * 6u + 4u].w / PI, k = L[i * 6u + 3u].x; if (z <= 1e-4) return 0.0; if (k == 0.0) return I / max(d2, A);
    float o = max(length(v + z * ax) - 0.5 * length(vec2(length(L[i * 6u + 4u].xyz), length(L[i * 6u + 5u].xyz))), 0.0) / z, T = L[i * 6u + 2u].w; // smallest angle any point of the lamp is seen at
    return o < T ? I * min(max((T - o) * k, 0.05) / max(d2, A), 1.0 / A) : 0.0;
  }
  float R = L[i * 6u + 1u].w, c = dot(n, v) / d; c = min(1.0, (two ? abs(c) : c) + R / d);
  if (c <= 0.0) return 0.0;
  if (ty == 1) { float s = clamp((dot(-v, ax) / d + R / d - L[i * 6u + 2u].w) * L[i * 6u + 3u].x, 0.0, 1.0); if (s <= 0.0) return 0.0; I *= max(s, 0.05); }
  return I * c / max(d2, R * R);
}
float spotAtt(uint i, vec3 d) { float s = clamp((dot(-d, L[i * 6u + 2u].xyz) - L[i * 6u + 2u].w) * L[i * 6u + 3u].x, 0.0, 1.0); return s * s * (3.0 - 2.0 * s); }
// spread of an area lamp: a grid of slats in front of it hides more the further from the axis, with the same total light
float spreadAtt(uint i, vec3 d) { float k = L[i * 6u + 3u].x, c = -dot(d, L[i * 6u + 2u].xyz); return k == 0.0 ? 1.0 : c <= 0.0 ? 0.0 : max((L[i * 6u + 2u].w - sqrt(max(1.0 - c * c, 0.0)) / c) * k, 0.0); }
bool spreadClip(uint i, vec3 p, inout vec3 c, inout vec3 e1, inout vec3 e2) { // keep the part of the lamp whose light can reach p
  if (L[i * 6u + 3u].x == 0.0) return true; vec3 v = p - c; vec2 h = 0.5 * vec2(length(e1), length(e2)); vec3 x = 0.5 * e1 / h.x, y = 0.5 * e2 / h.y;
  float r = dot(v, L[i * 6u + 2u].xyz) * L[i * 6u + 2u].w; vec2 q = vec2(dot(v, x), dot(v, y)), lo = max(-h, q - r), hi = min(h, q + r); if (any(lessThanEqual(hi, lo))) return false;
  c += 0.5 * ((lo.x + hi.x) * x + (lo.y + hi.y) * y); e1 = (hi.x - lo.x) * x; e2 = (hi.y - lo.y) * y; return true;
}
bool sampleLight(uint i, vec3 p, vec2 u, float x, out vec3 l, out float dist, out vec3 Le, out float pdf) {
  vec4 a = L[i * 6u], b = L[i * 6u + 1u]; int ty = int(a.w); Le = b.rgb; pdf = 0.0;
  if (ty == 3 || (ty == 5 && L[i * 6u + 3u].x > 0.0)) {
    vec3 c = a.xyz, e1 = L[i * 6u + 4u].xyz, e2 = L[i * 6u + 5u].xyz, f1 = e1, f2 = e2; if (!spreadClip(i, p, c, f1, f2)) return false;
    float S = sphRect(p, c, f1, f2, u, l, dist); if (S <= 0.0) return false; pdf = 1.0 / S; Le *= spreadAtt(i, l);
    if (ty == 5) { vec3 w = p + l * dist - a.xyz; vec2 q = 2.0 * vec2(dot(w, e1) / dot(e1, e1), dot(w, e2) / dot(e2, e2)); if (dot(q, q) > 1.0) return false; }
    return max3(Le) > 0.0;
  }
  float ph = 2.0 * PI * u.y, r = sqrt(u.x);
  if (ty == 5) {
    l = a.xyz + 0.5 * r * (cos(ph) * L[i * 6u + 4u].xyz + sin(ph) * L[i * 6u + 5u].xyz) - p; dist = length(l); l /= dist; float c = -dot(l, L[i * 6u + 2u].xyz);
    pdf = dist * dist / max(c * L[i * 6u + 4u].w, 1e-9); return c > 1e-6;
  }
  if (ty == 2) { vec3 ax = L[i * 6u + 2u].xyz, t, s; frame(ax, t, s); r *= tan(b.w); l = normalize(ax + r * (cos(ph) * t + sin(ph) * s)); dist = 1e4; pdf = 1.0 / (PI * sq(tan(b.w))); return true; }
  if (ty < 2) {
    vec3 v = a.xyz - p, t, s; float d = length(v); if (d < b.w) return false;
    r *= b.w; v /= d; frame(v, t, s); l = a.xyz + r * (cos(ph) * t + sin(ph) * s) - p; dist = length(l); l /= dist;
    pdf = dist * dist / (PI * b.w * b.w * dot(l, v)); if (ty == 1) Le *= spotAtt(i, l); return max3(Le) > 0.0;
  }
  uint lo = uint(L[i * 6u + 3u].z), hi = lo + uint(L[i * 6u + 3u].w) - 1u;
  while (lo < hi) { uint m = (lo + hi) / 2u; if (uintBitsToFloat(E[m].y) > x) hi = m; else lo = m + 1u; }
  uint t = E[lo].x; vec3 A0 = vtx(t, 0u), B0 = vtx(t, 1u), C0 = vtx(t, 2u), k = cross(B0 - A0, C0 - A0); float ar = 0.5 * length(k); vec3 n = k / (2.0 * ar);
  if (bigTri(p, A0, B0, C0, n)) {                    // uniform over the spherical triangle (Arvo)
    vec3 a_ = normalize(A0 - p), b_ = normalize(B0 - p), c_ = normalize(C0 - p); float S = triOmega(a_, b_, c_); if (S < 1e-7) return false;
    float cb = dot(a_, c_), cc = dot(a_, b_), ca = dot(b_, c_), cal = clamp((ca - cb * cc) / sqrt(max((1.0 - cb * cb) * (1.0 - cc * cc), 1e-20)), -1.0, 1.0), al = acos(cal), sal = sin(al);
    float f = u.x * S - al, sp = sin(f), cp = cos(f), uu = cp - cal, vv = sp + sal * cc, q = clamp(((vv * cp - uu * sp) * cal - vv) / ((vv * sp + uu * cp) * sal), -1.0, 1.0);
    vec3 cn = q * a_ + sqrt(1.0 - q * q) * normalize(c_ - cb * a_); float z = 1.0 - u.y * (1.0 - dot(cn, b_));
    l = normalize(z * b_ + sqrt(max(0.0, 1.0 - z * z)) * normalize(cn - dot(cn, b_) * b_));
    float dn = dot(l, n); if (abs(dn) < 1e-7) return false; dist = dot(A0 - p, n) / dn; pdf = 1.0 / S; if (dist <= 0.0) return false;
  } else { vec3 q = A0 * (1.0 - r) + B0 * (r * (1.0 - u.y)) + C0 * (r * u.y); l = q - p; dist = length(l); l /= dist; pdf = dist * dist / max(abs(dot(l, n)) * ar, 1e-12); }
  pdf *= ar / L[i * 6u + 4u].w; uint m = matOf(t);
  if (int(K[m / MS].z) >= 16) {     // textured emitter: colour at the sampled point
    vec3 q = p + l * dist - A0, e1 = B0 - A0, e2 = C0 - A0; Le = emission(m, t, vec2(dot(cross(q, e2), k), dot(cross(e1, q), k)) / dot(k, k));
  }
  return true;
}

// ---- materials
struct Surf { vec3 ng, n, wo, base, cd; float metal, a, ps, eta, kd, kx, km, tl; int kind; uint m; };   // kind 0 opaque (tl: leaf's translucent share), 2 curtain, 3 glass
vec2 table(float mu, float rough) { float x = clamp(mu, 0.0, 1.0) * 31.0, y = clamp(rough, 0.0, 1.0) * 31.0; uint i = min(uint(x), 30u), j = min(uint(y), 30u); x -= float(i); y -= float(j); j *= 32u; return mix(mix(Gf(j + i), Gf(j + i + 1u), x), mix(Gf(j + i + 32u), Gf(j + i + 33u), x), y); }
vec2 tableAvg(float rough) { float y = clamp(rough, 0.0, 1.0) * 31.0; uint j = min(uint(y), 30u); return mix(Gf(1024u + j), Gf(1025u + j), y - float(j)); }
float fresnel(float c, float eta) { float g = eta * eta - 1.0 + c * c; if (g <= 0.0) return 1.0; g = sqrt(g); float A_ = (g - c) / (g + c), B_ = (c * (g + c) - 1.0) / (c * (g - c) + 1.0); return 0.5 * A_ * A_ * (1.0 + B_ * B_); }
float ggxD(vec3 n, vec3 h, float a) { float c = dot(n, h); vec3 x = cross(n, h); float s2 = dot(x, x), a2 = a * a; return c <= 0.0 ? 0.0 : 1.0 / (PI * a2 * sq(c * c + s2 / a2)); }
float lam(float c, float a) { c = abs(c); return 0.5 * (sqrt(1.0 + a * a * (1.0 - c * c) / max(c * c, 1e-12)) - 1.0); }
// visible normals of GGX (Heitz 2018)
vec3 vndf(vec3 n, vec3 wo, float a, vec2 u) {
  vec3 t, b; frame(n, t, b); vec3 v = normalize(vec3(a * dot(wo, t), a * dot(wo, b), dot(wo, n)));
  float l = v.x * v.x + v.y * v.y; vec3 t1 = l > 0.0 ? vec3(-v.y, v.x, 0.0) / sqrt(l) : vec3(1.0, 0.0, 0.0), t2 = cross(v, t1);
  float r = sqrt(u.x), ph = 2.0 * PI * u.y, x = r * cos(ph), y = r * sin(ph), s = 0.5 * (1.0 + v.z); y = (1.0 - s) * sqrt(max(0.0, 1.0 - x * x)) + s * y;
  vec3 h = x * t1 + y * t2 + sqrt(max(0.0, 1.0 - x * x - y * y)) * v; h = normalize(vec3(a * h.x, a * h.y, max(1e-6, h.z)));
  return h.x * t + h.y * b + h.z * n;
}
vec3 specF(in Surf s, float c) { return s.metal * s.km * (s.base + (1.0 - s.base) * pow(clamp(1.0 - c, 0.0, 1.0), 5.0)) + (1.0 - s.metal) * mix(s.kx, s.kd, fresnel(c, 1.5)); }      // kx: a stronger reflection than ior 1.5 still ends at 1 when grazing
// f * |cos|, glossy reflection kept apart (a lamp may be hidden from it)
vec3 backCol(in Surf s) { vec4 b = M[s.m + 5u]; return s.tl * (b.w > 0.5 ? b.rgb * s.base : b.rgb); }
void evalB(in Surf s, vec3 l, out vec3 fd, out vec3 fs, out float pdf) {
  fd = fs = vec3(0.0); pdf = 0.0; float nl = dot(s.n, l), nv = max(dot(s.n, s.wo), 1e-4);
  if (s.kind == 2) { fd = (nl > 0.0 ? s.base * (1.0 - s.tl) : backCol(s)) * abs(nl) / PI; pdf = (nl > 0.0 ? 1.0 - s.tl : s.tl) * abs(nl) / PI; return; }
  if (s.kind == 3) {
    if (nl > 0.0) { vec3 h = normalize(s.wo + l); float F = fresnel(dot(s.wo, h), s.eta), D = ggxD(s.n, h, s.a) / (4.0 * nv), lv = lam(nv, s.a); fs = vec3(F * D / (1.0 + lv + lam(nl, s.a))); pdf = F * D / (1.0 + lv); }
    else {
      vec3 h = -normalize(s.wo + s.eta * l); if (dot(h, s.n) < 0.0) h = -h; float vh = dot(s.wo, h), lh = dot(l, h); if (vh <= 0.0 || lh >= 0.0) return;
      float F = fresnel(vh, s.eta), J = s.eta * s.eta * abs(lh) / sq(vh + s.eta * lh), D = ggxD(s.n, h, s.a) * vh / nv * J * (1.0 - F), lv = lam(nv, s.a);
      fd = s.base * D / (1.0 + lv + lam(nl, s.a)); pdf = D / (1.0 + lv);
    }
    return;
  }
  if (nl <= 0.0 || dot(s.ng, l) <= 0.0) { if (s.tl > 0.0 && nl < 0.0) { fd = backCol(s) * -nl / PI; pdf = s.tl * -nl / PI; } return; }
  vec3 h = normalize(s.wo + l); float D = ggxD(s.n, h, s.a) / (4.0 * nv), lv = lam(nv, s.a), k = 1.0 - s.tl;
  fd = s.cd * nl / PI; fs = specF(s, dot(s.wo, h)) * (k * D / (1.0 + lv + lam(nl, s.a))); pdf = k * (s.ps * D / (1.0 + lv) + (1.0 - s.ps) * nl / PI);
}
vec3 cosDir(vec3 n, vec2 u) { float z = 1.0 - 2.0 * u.x, ph = 2.0 * PI * u.y, r = sqrt(max(0.0, 1.0 - z * z)); return normalize(n * 1.00001 + vec3(r * cos(ph), r * sin(ph), z)); }
