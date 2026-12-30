// SPDX-License-Identifier: GPL-3.0-or-later
// Seven small programs run one after another for every path segment; one big program does not fit the Adreno's registers and is 4x slower.
// Path state lives in Q (structure of arrays, 7 vec4 per slot). Memory traffic is what limits the speed, so it is packed and nothing that can be derived is stored:
// 0 point where the ray starts, unused | 1 direction, flags | 2 throughput (3 halves) + samples started (16 bits), pdf, min pdf | 3 hit: t, triangle, barycentrics
// 4 normal, geometric normal, base (3 halves), alpha (half) | 5 material * 16 + leaf 8 + kind 2 + side 1, light sum, light distance, light direction | 6 light radiance then contribution, light pdf
#define PRE uvec2 g_ = gl_GlobalInvocationID.xy, px = g_ + uvec2(0u, y0); if (px.x >= W || px.y >= H) return; uint sl = g_.y * W + g_.x, id = px.y * W + px.x; uint fl = FU(1).w;
#define F(k) Q[(k) * N + sl]
#define FU(k) Qu[(k) * N + sl]   // same memory as integers: bit patterns that look like NaN or denormals must not pass through float registers
// Lists of slots: 0 to be shaded, 1 with node programs, 2 with a shadow ray, 3 with node programs and bump. Without them a third of every group would sit idle in each stage.
uint place(uint k, uint i) { return 64u + (k == 3u ? 2u * N - 1u - i : k * N + i); }      // 1 and 3 share their room: one grows from the start, the other from the end
#define LISTED(k) uint li_ = gl_WorkGroupID.x * 128u + gl_LocalInvocationIndex; if (li_ >= cnt[(k) * 4u + 1u]) return; uint sl = cnt[place(k, li_)], fl = FU(1).w;
void list(uint k, bool want, uint sl) {      // a plain atomic: the subgroup operations that would replace most of them cost this driver 600 instructions
  if (want) { uint o = atomicAdd(cnt[k * 4u + 1u], 1u); if ((o & 127u) == 0u) atomicAdd(cnt[k * 4u + 2u], 1u); cnt[place(k, o)] = sl; }
}
const uint ALIVE = 1u, SHADE = 2u, PTWO = 4u, PDELTA = 8u, PGLOSSY = 16u, LAST = 32u, PEND = 64u, FEAT = 128u;
void add(uint sl, vec3 c, float lim) { float s = c.r + c.g + c.b; if (!(s < 1e30)) return; acc[sl].rgb += s > lim ? c * (lim / s) : c; }
int kindOf(uint m) { vec4 k = M[m + 1u]; return k.z == 2.0 ? 2 : k.y > 0.5 ? 3 : 0; }
// rounded to what a half can hold: left to itself the driver truncates, and every bounce would lose 0.05% of the light
vec3 half3(vec3 v) { return uintBitsToFloat((floatBitsToUint(min(v, 6e4)) + 0x1000u) & 0xFFFFE000u); }
uvec2 packThr(vec3 t, uint n) { t = half3(t); return uvec2(packHalf2x16(t.rg), packHalf2x16(vec2(t.b, 0.0)) | n << 16); }
vec3 unpackThr(uvec2 u) { return vec3(unpackHalf2x16(u.x), unpackHalf2x16(u.y & 0xFFFFu).x); }

#if STAGE == 1        // finish the last ray: lamps, sky, emitters, roulette; free slots start the next sample
void main() {
  PRE; uint S = ms >> 8; uvec4 u2 = FU(2); uint si = u2.y >> 16; bool alive = (fl & ALIVE) != 0u, shade = false; if (!alive && si == S) return;
  if (alive) {
    alive = false; int bounce = int((fl >> 8) & 15u); uvec4 h = FU(3), u4 = FU(4); vec3 rd = F(1).xyz, pp = F(0).xyz, ro = bounce > 0 ? leave(pp, unpack(u4.y), rd) : pp, pn = unpack(u4.x), thr = unpackThr(u2.xy); float pPdf = uintBitsToFloat(u2.z), pSum = F(5).y, t = uintBitsToFloat(h.x);
    uint tr = h.y; bool hit = tr != 0xFFFFFFFFu, pTwo = (fl & PTWO) != 0u, pDelta = (fl & PDELTA) != 0u; float lim = bounce > 1 ? P[5].w : P[8].x; vec2 bc = uintBitsToFloat(h.zw);
    uint nlamp = uint(P[4].w);
    for (uint i = 0u; i < nlamp; i++) {
      uint vis = uint(L[i * 6u + 5u].w); if (bounce == 0 ? (vis & 2u) == 0u : ((fl & PGLOSSY) != 0u && (vis & 1u) == 0u)) continue;
      vec4 a = L[i * 6u], b = L[i * 6u + 1u]; int ty = int(a.w); float pl = 0.0; vec3 Le = b.rgb;
      if (ty == 2) { if (hit || dot(rd, L[i * 6u + 2u].xyz) < cos(b.w)) continue; pl = 1.0 / (PI * sq(tan(b.w))); }
      else if (ty == 3 || ty == 5) {
        vec3 ax = L[i * 6u + 2u].xyz, e1 = L[i * 6u + 4u].xyz, e2 = L[i * 6u + 5u].xyz; float dn = dot(rd, ax); if (dn >= -1e-6) continue;
        float tl = dot(a.xyz - ro, ax) / dn; if (tl <= 0.0 || tl >= t) continue; vec3 w = ro + rd * tl - a.xyz; vec2 q = 2.0 * vec2(dot(w, e1) / dot(e1, e1), dot(w, e2) / dot(e2, e2));
        bool cone = L[i * 6u + 3u].x > 0.0; if (ty == 5 ? dot(q, q) > 1.0 : (abs(q.x) > 1.0 || abs(q.y) > 1.0)) continue;
        if (cone) { Le *= spreadAtt(i, rd); if (max3(Le) <= 0.0) continue; }
        if (ty == 5 && !cone) pl = tl * tl / (-dn * L[i * 6u + 4u].w);
        else if (!pDelta) { vec3 d_, c = a.xyz; float r_; if (spreadClip(i, pp, c, e1, e2)) pl = 1.0 / max(sphRect(pp, c, e1, e2, vec2(0.5), d_, r_), 1e-9); }
      } else {
        vec3 v = a.xyz - (bounce == 0 ? ro : pp); float d = length(v); v /= d; float dn = dot(rd, v); if (dn <= 0.0) continue; float tl = dot(a.xyz - ro, v) / dn; if (tl <= 0.0 || tl >= t) continue;
        vec3 w = ro + rd * tl - a.xyz; if (dot(w, w) > b.w * b.w) continue; pl = tl * tl / (PI * b.w * b.w * dn); if (ty == 1) Le *= spotAtt(i, rd);
      }
      float wm = 1.0; if (!pDelta) { pl *= imp(i, pp, pn, pTwo) / pSum; wm = pPdf * pPdf / (pPdf * pPdf + pl * pl); }
      add(sl, thr * Le * wm, lim);
    }
    do {
      if (!hit) { if (bounce > 0 || !FILM_ALPHA) add(sl, thr * P[5].rgb, bounce > 0 ? lim : 1e30); break; }
      if (bounce == 0 && FILM_ALPHA) aux[sl * 2u + 1u].w += 1.0;
      uint mi = uint(V[tr * 3u].w), m = mi * MS; vec3 Le = vec3(0.0); if (int(K[mi].z) >= 8) Le = emission(m, tr, bc);
      if (max3(Le) > 0.0) {
        int li = int(V[tr * 3u + 1u].w); float wm = 1.0;
        if (!pDelta && li >= 0) { float pl = imp(uint(li), pp, pn, pTwo) / pSum * triPdf(pp, tr, rd, t) * V[tr * 3u + 2u].w / L[li * 6 + 4].w; wm = pPdf * pPdf / (pPdf * pPdf + pl * pl); }
        add(sl, thr * Le * wm, lim);
      }
      if (int(K[mi].z) >= 8 && M[m + 1u].z == 1.0) { if ((fl & FEAT) == 0u) aux[sl * 2u].rgb += min(Le, 1.0); break; }
      if ((fl & LAST) != 0u) break;
      if (bounce >= 2) { float k = min(1.0, sqrt(max3(thr))); SEQUENCE(si - 1u) rng = gPix ^ pcg(gIdx * 16u + uint(bounce) + 0x51ed270bu); if (rnd() >= k) break; FU(2).xy = packThr(thr / k, si); }
      FU(1).w = fl | SHADE; alive = shade = true;
    } while (false);
  }
  if (!alive && si < S) {
    SEQUENCE(si) alive = true; vec2 u = sobol(60u);
    float gr = P[6].y * sqrt(-2.0 * log(1.0 - u.x * 0.9999)), ga = 2.0 * PI * u.y; vec2 f = (vec2(px) + 0.5 + gr * vec2(cos(ga), sin(ga))) / vec2(W, H) * 2.0 - 1.0;
    vec3 ro = P[0].xyz, rd = P[3].xyz, s = P[1].xyz * f.x + P[2].xyz * f.y; if (P[8].y > 0.5) ro += s; else rd += s;      // rd reaches the plane one unit ahead
    if (P[2].w > 0.0) { u = sobol(61u); float r = P[2].w * sqrt(u.x), a = 2.0 * PI * u.y; vec3 o = r * (normalize(P[1].xyz) * cos(a) + normalize(P[2].xyz) * sin(a)); rd -= o / P[3].w; ro += o; }
    F(0).xyz = ro + rd * P[1].w; FU(1) = uvec4(floatBitsToUint(normalize(rd)), ALIVE | PDELTA); FU(2) = uvec4(packThr(vec3(1.0), si + 1u), 0u, floatBitsToUint(1e30));
  } else if (!alive) FU(1).w = 0u;
  list(0u, shade, sl); if (flag != 0u && alive) cnt[0] = 1u;
}
#endif

#if STAGE == 2 || STAGE == 3        // surface under the hit: normal, colour, bump (2: plain, image, brick, vertex colour; 3: node programs)
void main() {
#if STAGE == 2
  LISTED(0u)
#else
  LISTED(flag)
#endif
  uvec4 h = FU(3); float t = uintBitsToFloat(h.x); uint tr = h.y; vec2 bc = uintBitsToFloat(h.zw); vec3 base, slope = vec3(0.0), rd = F(1).xyz; bool bump = false;      // slope: height here and a step along two tangents, turned into differences
  {                 // colour and heights first, with as little as possible kept alive while the node programs run
    int bd = int((fl >> 12) & 15u); vec4 g0 = V[tr * 3u]; uint m = uint(g0.w) * MS; int tk = int(M[m + 1u].w);
#if STAGE == 2
    if (tk == 5) { list(M[m + 3u].w > 0.0 && bd == 0 ? 3u : 1u, true, sl); return; }
#endif
    base = M[m].rgb;
    if (tk != 0) {
      vec4 r0 = A[tr * 3u], r1 = A[tr * 3u + 1u], mp = M[m + 3u]; vec3 e1 = V[tr * 3u + 1u].xyz - g0.xyz, e2 = V[tr * 3u + 2u].xyz - g0.xyz, t0 = r0.xyz, t1 = vec3(r0.w, r1.xy) - t0, t2 = vec3(r1.zw, A[tr * 3u + 2u].x) - t0, tc = t0 + t1 * bc.x + t2 * bc.y;
      vec3 k = cross(e1, e2), no = cross(t1, t2) * (dot(k, rd) > 0.0 ? -1.0 : 1.0);
      bump = mp.w > 0.0 && bd == 0 && tk != 3 && tk != 4; float tcm = max(length(t1) / length(e1), length(t2) / length(e2)), foot = P[8].y > 0.5 ? 2.0 / (P[0].w * float(W)) : t * 2.0 / (P[0].w * float(W)), eps = 2e-4;   // texture units per metre, pixel size
#if STAGE == 2
      if (tk == 3) base = brickM(m, tc); else if (tk == 4) base = tc * M[m + 2u].rgb;
      else {
        float tpm = max3(abs(mp.xyz)) * 2048.0 * tcm; gLod = max(log2(max(foot * tpm, 1.0)) - 1.0, bd > 0 ? 5.0 : 0.0); eps = exp2(gLod) / max(tpm, 1e-6);   // mip chosen from the pixel size, one level sharper
        uint im = uint(M[m + 2u].w);
#define COLOUR(q) image(im, tk == 1 ? boxUV((q) * mp.xyz, no) : ((q) * mp.xyz).xy).rgb
#else
      {
        vec4 pr = M[m + 7u]; gNo = no; gMinLod = bd > 0 ? 5.0 : 0.0; foot *= tcm; if (pr.z > 0.0) eps = exp2(max(log2(max(foot * pr.z * 2048.0, 1.0)) - 1.0, 0.0)) / max(pr.z * 2048.0 * tcm, 1e-6);
        if (bd > 0) foot *= 32.0;
#endif
        vec3 a1 = normalize(e1) * eps, a2 = cross(normalize(k), a1) * (dot(k, rd) > 0.0 ? -1.0 : 1.0); float iv = 1.0 / dot(k, k);
        vec3 q1 = t1 * (dot(cross(a1, e2), k) * iv) + t2 * (dot(cross(e1, a1), k) * iv), q2 = t1 * (dot(cross(a2, e2), k) * iv) + t2 * (dot(cross(e1, a2), k) * iv);
        [[dont_unroll]] for (int j = 0; j < (bump ? 4 : 1); j++) {      // colour, height, height at the two steps
          vec3 q = j < 2 ? tc : j == 2 ? tc + q1 : tc + q2, c;
#if STAGE == 2
          if (j == 1) continue; c = COLOUR(q); if (j == 0) { base = c * M[m + 2u].rgb; slope.x = lum(c); continue; } float hv = lum(c);
#else
          float pc = j == 0 ? pr.x : pr.y; if (pc == 0.0) continue; R[0] = vec4(q, foot); c = run(uint(pc)); if (j == 0) { base = max(c, 0.0); continue; } float hv = c.x; if (j == 1) slope.x = hv;
#endif
          if (j == 2) slope.y = hv; if (j == 3) slope.z = hv;
        }
        slope = vec3(eps, (slope.yz - slope.x) / eps);
      }
    }
  }
#if STAGE == 3
  memoryBarrierBuffer(); h = FU(3); tr = h.y; bc = uintBitsToFloat(h.zw); rd = F(1).xyz;        // read again: the driver would otherwise keep it all in registers while the programs run
#endif
  vec4 g0 = V[tr * 3u]; uint mi = uint(g0.w), m = mi * MS;
  vec3 v0 = g0.xyz, e1 = V[tr * 3u + 1u].xyz - v0, e2 = V[tr * 3u + 2u].xyz - v0, ng = normalize(cross(e1, e2)); float side = dot(ng, rd) > 0.0 ? -1.0 : 1.0;
  vec3 n = normalize(unpack(Nv[tr * 3u]) * (1.0 - bc.x - bc.y) + unpack(Nv[tr * 3u + 1u]) * bc.x + unpack(Nv[tr * 3u + 2u]) * bc.y); if (dot(n, ng) < 0.0) n = -n; ng *= side; n *= side; if (dot(n, rd) >= 0.0) n = ng;
  if (bump) { vec3 a1 = normalize(e1), nb = normalize(mix(n, normalize(n - M[m + 4u].w * (a1 * slope.y + cross(ng, a1) * slope.z)), M[m + 3u].w)); if (dot(nb, rd) < 0.0) n = nb; }
  uvec4 u2 = FU(2); float rough = M[m].w, a = max(rough * rough, 1e-4), bp = P[6].x > 0.0 ? uintBitsToFloat(u2.w) / P[6].x : 2.0; int kind = kindOf(m);
  if ((fl & FEAT) == 0u && !(kind == 3 ? rough < 0.07 : kind == 0 && M[m + 1u].x > 0.9 && rough < 0.07)) {     // the denoiser's guides look through mirrors and clear glass
    aux[sl * 2u].rgb += base * min(unpackThr(u2.xy), 1.0); aux[sl * 2u + 1u].xyz += n; FU(1).w = fl | FEAT;
  }
  if (bp < 1.0) a = max(a, 0.5 * sqrt(1.0 - bp));
  base = half3(base); F(0).xyz = v0 + e1 * bc.x + e2 * bc.y; FU(4) = uvec4(pack(n), pack(ng), packHalf2x16(base.rg), packHalf2x16(vec2(base.b, a))); FU(5).x = mi << 4 | uint(int(K[mi].z) & 7) << 1 | (side < 0.0 ? 1u : 0u);   // side in the low bit: with it in bit 31 the driver mis-indexed the material table
}
#endif

#if STAGE == 4        // choose one light and a point on it
void main() {
  LISTED(0u)
  uint mu = FU(5).x; int kind = int(mu >> 1) & 3; float sum = 0.0, dist = 0.0; vec4 r6 = vec4(0.0); vec3 l = vec3(0.0, 0.0, 1.0); uvec4 u4 = FU(4);
  if (!(kind == 3 && unpackHalf2x16(u4.w).y < 0.005)) {
    vec3 p = F(0).xyz, n = unpack(u4.x); SEQUENCE((FU(2).y >> 16) - 1u) uint d = ((fl >> 8) & 15u) * 4u; bool two = kind >= 2 || (mu & 8u) != 0u; uint nl = uint(P[4].z), pick = nl; float x = sobol(d).x, w = 0.0;
    for (uint i = 0u; i < nl; i++) { float wi = imp(i, p, n, two); if (wi > 0.0) { sum += wi; float pr = wi / sum; if (x < pr) { x /= pr; pick = i; w = wi; } else x = (x - pr) / (1.0 - pr); } }
    if (pick < nl) { vec3 l_, Le; float pl; if (sampleLight(pick, p, sobol(d + 1u), x, l_, dist, Le, pl)) { pl *= w / sum; l = l_; r6 = vec4(Le, (uint(L[pick * 6u + 5u].w) & 1u) == 0u ? -pl : pl); } }
  }
  FU(5) = uvec4(mu, floatBitsToUint(sum), floatBitsToUint(dist), pack(l)); F(6) = r6;
}
#endif

#if STAGE == 5        // light the point and pick the next direction (one shared evaluation of the material)
void main() {
  LISTED(0u)
  uvec4 u2 = FU(2), u4 = FU(4), u5 = FU(5); vec4 q6 = F(6); vec3 rd = F(1).xyz, thr = unpackThr(u2.xy); SEQUENCE((u2.y >> 16) - 1u) vec2 pickU = sobol(((fl >> 8) & 15u) * 4u + 2u), u = sobol(((fl >> 8) & 15u) * 4u + 3u); uint mu = u5.x, m = (mu >> 4) * MS; vec4 mk = K[mu >> 4]; float side = (mu & 1u) != 0u ? -1.0 : 1.0, sp = mk.w;
  Surf s; s.wo = -rd; s.n = unpack(u4.x); s.ng = unpack(u4.y); vec2 ba = unpackHalf2x16(u4.w); s.a = ba.y; s.base = vec3(unpackHalf2x16(u4.z), ba.x); s.metal = mk.y; s.kind = int(mu >> 1) & 3; s.eta = side > 0.0 ? sp : 1.0 / sp;
  s.cd = vec3(0.0); s.m = m; s.ps = s.kd = s.km = 1.0; s.kx = s.tl = 0.0; float nv = dot(s.n, s.wo), minPdf = uintBitsToFloat(u2.w), pPdf = 1e9; bool leaf = (mu & 8u) != 0u;
  if (s.kind == 2 || leaf) s.tl = M[m + 6u].x;
  if (s.kind == 0) {
    float rough = mk.x; vec2 e = table(nv, rough), av = tableAvg(rough); float miss = (1.0 - e.x) / max(e.x, 1e-3), Fs = lum(s.base) + (1.0 - lum(s.base)) / 21.0;
    s.km = 1.0 + miss * Fs * av.x / (1.0 - Fs * (1.0 - av.x)); s.kd = 1.0 + miss * 0.0918 * av.x / (1.0 - 0.0918 * (1.0 - av.x)); s.kx = s.kd * max(sp - 1.0, 0.0) * 0.0416667; s.kd *= min(sp, 1.0);
    float Es = min(e.y * s.kd + (e.x - e.y) * s.kx, 1.0); s.cd = s.base * ((1.0 - s.tl) * (1.0 - s.metal) * (1.0 - Es)); float ws = (1.0 - s.tl) * (s.metal * lum(s.base) + (1.0 - s.metal) * Es), wd = lum(s.cd); s.ps = wd > 0.0 ? (ws > 0.0 ? clamp(ws / (ws + wd), 0.02, 1.0) : 0.0) : 1.0;
  }
  if (s.kind == 3) s.base = sqrt(s.base);
  bool delta = s.kind == 3 && s.a < 0.005, glossy = false, diffuse = false, ok = true, pend = false; vec3 l = unpack(u5.w); uint nf = fl & FEAT; int bounce = int((fl >> 8) & 15u);
  if (delta) {
    if (pickU.x < fresnel(nv, s.eta)) { l = reflect(rd, s.n); glossy = true; } else { l = refract(rd, s.n, 1.0 / s.eta); thr *= s.base; }
  } else [[dont_unroll]] for (int j = q6.w != 0.0 ? 0 : 1; j < 2; j++) {
    if (j == 1) {
      float x = s.tl > 0.0 ? (pickU.x - s.tl) / (1.0 - s.tl) : pickU.x; if (x < 0.0) l = cosDir(-s.n, u);                 // through the leaf or curtain: Cycles counts it as a transmission bounce
      else if (s.kind == 2 || (s.kind == 0 && x >= s.ps)) { l = cosDir(s.n, u); diffuse = true; }
      else { vec3 h = vndf(s.n, s.wo, s.a, u); if (s.kind == 0 || x < fresnel(dot(s.wo, h), s.eta)) { l = reflect(rd, h); glossy = true; } else l = refract(rd, h, 1.0 / s.eta); if (s.kind == 3 && glossy != (dot(s.n, l) > 0.0)) { ok = false; break; } }
    }
    vec3 fd, fs; float pb; evalB(s, l, fd, fs, pb);
    if (j == 1) { if (!(pb > 0.0)) { ok = false; break; } thr *= (fd + fs) / pb; pPdf = pb; minPdf = min(minPdf, pb); break; }
    float pl = abs(q6.w); if (q6.w < 0.0 && s.kind == 0) fs = vec3(0.0); vec3 c = (fd + fs) * q6.rgb * (pl / (pl * pl + pb * pb)); float pr = max3(c) * P[6].w;
    if (pr > 0.0 && (pr >= 1.0 || pickU.y < pr)) {
      if (pr < 1.0) c /= pr; c *= thr; float sm = c.r + c.g + c.b, lm = bounce > 0 ? P[5].w : P[8].x;
      if (sm < 1e30) { pend = true; F(6).rgb = sm > lm ? c * (lm / sm) : c; }
    }
  }
  if (ok && max3(thr) > 0.0) {
    uint b = uint(bounce) + 1u, bd = ((fl >> 12) & 15u) + (diffuse ? 1u : 0u), bg = ((fl >> 16) & 15u) + (glossy ? 1u : 0u), bt = ((fl >> 20) & 15u) + (diffuse || glossy ? 0u : 1u);
    nf |= ALIVE | (s.kind >= 2 || leaf ? PTWO : 0u) | (delta || uintBitsToFloat(u5.y) <= 0.0 ? PDELTA : 0u) | (glossy ? PGLOSSY : 0u) | (b << 8) | (bd << 12) | (bg << 16) | (bt << 20);
    if (float(b) > P[7].x || float(bd) > P[7].y || float(bg) > P[7].z || float(bt) > P[7].w) nf |= LAST;
    FU(1) = uvec4(floatBitsToUint(normalize(l)), nf); FU(2) = uvec4(packThr(thr, u2.y >> 16), floatBitsToUint(pPdf), floatBitsToUint(minPdf));
  } else FU(1).w = nf;
  list(2u, pend, sl);
}
#endif

#if STAGE >= 6
layout(constant_id = 2) const bool OPAQUE = false;       // nothing see-through and nothing without shadow: the hardware needs no help
#define TRIANGLE(done) (uint(rayQueryGetIntersectionPrimitiveIndexEXT(q, done)) + uint[3](0u, uint(P[4].x), uint(P[6].z))[rayQueryGetIntersectionGeometryIndexEXT(q, done)])
#endif

#if STAGE == 6        // trace the shadow rays
void main() {
  LISTED(2u)
  rayQueryEXT q; gLod = ((fl >> 12) & 15u) != 0u ? 4.0 : 0.0; float tr = 1.0; vec3 p = F(0).xyz, l = unpack(FU(5).w);
  rayQueryInitializeEXT(q, world, gl_RayFlagsTerminateOnFirstHitEXT | (OPAQUE ? gl_RayFlagsOpaqueEXT : 0u), 1, leave(p, unpack(FU(4).y), l), 0.0, l, max(F(5).z * 0.9999 - shift(p), 0.0));
  if (OPAQUE) rayQueryProceedEXT(q); else while (rayQueryProceedEXT(q)) {
    tr *= 1.0 - opacity(TRIANGLE(false), rayQueryGetIntersectionBarycentricsEXT(q, false)); if (tr < 1e-3) rayQueryConfirmIntersectionEXT(q);
  }
  if (rayQueryGetIntersectionTypeEXT(q, true) == gl_RayQueryCommittedIntersectionNoneEXT) acc[sl].rgb += F(6).rgb * tr;
}
#endif

#if STAGE == 7        // trace the path rays
void main() {
  PRE; bool alive = (fl & ALIVE) != 0u; if (!alive) return;
  rayQueryEXT q; SEQUENCE((FU(2).y >> 16) - 1u) rng = gPix ^ pcg(gIdx * 16u + ((fl >> 8) & 15u)); gLod = ((fl >> 12) & 15u) != 0u ? 4.0 : 0.0; vec3 p = F(0).xyz, d = F(1).xyz; if (((fl >> 8) & 15u) != 0u) p = leave(p, unpack(FU(4).y), d);
  rayQueryInitializeEXT(q, world, OPAQUE ? gl_RayFlagsOpaqueEXT : gl_RayFlagsNoneEXT, 2, p, 0.0, d, 1e4);
  if (OPAQUE) rayQueryProceedEXT(q); else while (rayQueryProceedEXT(q)) {
    if (rnd() < opacity(TRIANGLE(false), rayQueryGetIntersectionBarycentricsEXT(q, false))) rayQueryConfirmIntersectionEXT(q);
  }
  bool hit = rayQueryGetIntersectionTypeEXT(q, true) != gl_RayQueryCommittedIntersectionNoneEXT;
  FU(3) = hit ? uvec4(floatBitsToUint(rayQueryGetIntersectionTEXT(q, true)), TRIANGLE(true), floatBitsToUint(rayQueryGetIntersectionBarycentricsEXT(q, true))) : uvec4(floatBitsToUint(1e4), 0xFFFFFFFFu, 0u, 0u);
}
#endif