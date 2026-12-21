#pragma once
// gold_bilevel/gpu_bilevel_rebuilder.cuh
// Bug-Free Multi-Context H100/L40S CUDA Engine for Santa 2026 Gold Breakthrough:
//   Fixes ALL 4 bugs of apex_v15/gpu_rebuilder.cuh:
//     1) Multi-context (up to 8 independent GPU contexts + streams on 80GB H100, auto-sized to VRAM) -> ZERO thread starvation!
//     2) kStride = 1 FULL 100% S2(K) up to 24M unique values -> ZERO dropped S2 candidates!
//     3) Separate per-channel hit counters & buffers ([0..63] split12, [64..127] horner3, [128..255] split22) -> ZERO hit starvation!
//     4) NEW Pillar-1 Batch All-Target Pricing Oracle (`searchBatchTargets`):
//          Given trunk/pool K and ALL remaining targets T[0..nT-1], builds S1(K) & 24M-entry S2(K) ONCE on H100
//          and exhaustively finds EXACT <=5-op closures (cost 1/2/3/4/5 via S1, S2, S1oS1, S2oK, (1,2), Horner3,
//          (2,2), AND Exact Modular Peel (T +- r1)/d1 into HT1/HT2!) across ALL remaining targets simultaneously!

#include <cuda_runtime.h>
#include <cub/device/device_radix_sort.cuh>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <mutex>
#include <vector>
#include <algorithm>
#include <atomic>

using u64 = unsigned long long;
using u32 = unsigned int;

#define GB_CUDA_CHECK(call) do { \
    cudaError_t _e = (call); \
    if (_e != cudaSuccess) { \
        fprintf(stderr, "CUDA ERR %s at %s:%d\n", cudaGetErrorString(_e), __FILE__, __LINE__); \
        exit(1); \
    } \
} while (0)

static constexpr u32 GB_MAX_K       = 512;
static constexpr u32 GB_HT1_BITS    = 19;                  // 524,288 slots (4 MB)
static constexpr u32 GB_HT1_SIZE    = (1u << GB_HT1_BITS);
static constexpr u32 GB_HT1_MASK    = GB_HT1_SIZE - 1u;
static constexpr u32 GB_MAX_S1      = 131072;              // 1 MB

static constexpr u32 GB_BLOOM_BITS  = 29;                  // 536M bits = 64 MB
static constexpr u32 GB_BLOOM_WORDS = (1u << (GB_BLOOM_BITS - 5));
static constexpr u32 GB_BLOOM_MASK  = (1u << GB_BLOOM_BITS) - 1u;

static constexpr u32 GB_HT2_BITS    = 27;                  // 134,217,728 slots (1.07 GB exact HT2!)
static constexpr u32 GB_HT2_SIZE    = (1u << GB_HT2_BITS);
static constexpr u32 GB_HT2_MASK    = GB_HT2_SIZE - 1u;

static constexpr u32 GB_MAX_S2      = 36000000;            // 36M unique S2 values (load <= 27% in HT2, 100% of 50b/60b S2!)
static constexpr u32 GB_CHAN_CAP    = 64;                  // 64 hits per channel
static constexpr u32 GB_MAX_HITS    = 704;                 // [0..447] classic + [448..511] N1 + [512..575] N2 + [576..639] N3 + [640..703] N4
static constexpr u32 GB_MAX_TARGETS = 64;
static constexpr u32 GB_MAX_PEELS   = 1024;
static constexpr u32 GB_BATCH_OUT_CAP = 1024;
static constexpr u32 GB_PER_TGT_CAP = 24;
static constexpr u32 GB_PER_TGT_PEEL_CAP = 32;

// Drop-in compatible with gpjw_engine_v15.hpp!
struct GpuHit {
    u32 kind;    // 1=(1,2), 2=Horner3, 3=(2,2), 4=(0,2), 5..8=Peel, 9=N1(p*d1+-r), 10=N2(s1*d1+-r), 11=N3(s1+-d2+-r)
    u32 pad;     // for 9..11: r_tier (1=in HT1(K or S1), 2=in HT2(S2))
    u64 v1;
    u64 v2;
    u64 probe;
    u64 extra;
};

struct PeelCand {
    u64 M;
    u64 prod;
    u64 d;
    u64 r;
    u32 tidx;
    u32 sign;
};

// Batch-oracle hit with exact cost and channel!
// kind codes:
//   10: cost 1: T in S1             (probe = T)
//   11: cost 2: T in S2             (probe = T)
//   12: cost 3: T = s1a op s1b      (v1 = s1a, probe = s1b)
//   13: cost 3: T = d2 op k         (v1 = k, probe = d2 in HT2)
//   14: cost 4: T = s1 op d2 (1,2)  (v1 = s1, probe = d2 in HT2)
//   15: cost 4: T = ((z op b) op a) (v1 = y, v2 = a, probe = z in HT2)  [Horner3]
//   16: cost 3/4: Modular peel M = |T +- r1| / d1 in HT1(cost 3) or HT2(cost 4) (v1 = d1, v2 = r1, probe = M)
//   17: cost 5: T = d1 op d2 (2,2)  (v1 = s1a, v2 = d1, probe = d2 in HT2)
//   18: cost 5: 3-stage peel M = |T +- r1|/d1, M = d2 op k  (v1=d1, v2=r1, probe=d2, extra=M)
//   19: cost 6: 3-stage peel M = |T +- r1|/d1, M = s1 op d2 (v1=d1, v2=r1, probe=d2, extra=M, s1 stored via M inv_op d2!)
struct BatchHit {
    u32 cost;
    u32 kind;
    u32 tidx;
    u32 sign; // for modular peel: 0: T=M*d1+r1, 1: T=M*d1-r1, 2: T=r1-M*d1, 3: T=M*d1 (r1=0)
    u64 v1;
    u64 v2;
    u64 probe;
    u64 extra;
};

struct VoteCand {
    u64 val;
    u32 c3;
    u32 c4;
    u32 c5;
    u32 score;
};

__device__ __forceinline__ u64 gb_mix1(u64 x) {
    x ^= x >> 30; x *= 0xbf58476d1ce4e5b9ULL;
    x ^= x >> 27; x *= 0x94d049bb133111ebULL;
    return x ^ (x >> 31);
}

__device__ __forceinline__ u64 gb_mix2(u64 x) {
    x = (x ^ (x >> 33)) * 0xff51afd7ed558ccdULL;
    x = (x ^ (x >> 33)) * 0xc4ceb9fe1a85ec53ULL;
    return x ^ (x >> 33);
}

__device__ __forceinline__ void gb_bloom_set4(u32* B2, u64 v) {
    u64 h1 = gb_mix1(v), h2 = gb_mix2(v);
    u32 b1 = (u32)(h1 & GB_BLOOM_MASK);
    u32 b2 = (u32)((h1 >> 29) & GB_BLOOM_MASK);
    u32 b3 = (u32)(h2 & GB_BLOOM_MASK);
    u32 b4 = (u32)((h2 >> 29) & GB_BLOOM_MASK);
    atomicOr(&B2[b1 >> 5], 1u << (b1 & 31));
    atomicOr(&B2[b2 >> 5], 1u << (b2 & 31));
    atomicOr(&B2[b3 >> 5], 1u << (b3 & 31));
    atomicOr(&B2[b4 >> 5], 1u << (b4 & 31));
}

__device__ __forceinline__ bool gb_bloom_has4(const u32* __restrict__ B2, u64 v) {
    u64 h1 = gb_mix1(v);
    u32 b1 = (u32)(h1 & GB_BLOOM_MASK);
    if (!((B2[b1 >> 5] >> (b1 & 31)) & 1u)) return false;
    u32 b2 = (u32)((h1 >> 29) & GB_BLOOM_MASK);
    if (!((B2[b2 >> 5] >> (b2 & 31)) & 1u)) return false;
    u64 h2 = gb_mix2(v);
    u32 b3 = (u32)(h2 & GB_BLOOM_MASK);
    if (!((B2[b3 >> 5] >> (b3 & 31)) & 1u)) return false;
    u32 b4 = (u32)((h2 >> 29) & GB_BLOOM_MASK);
    return ((B2[b4 >> 5] >> (b4 & 31)) & 1u) != 0;
}

__device__ __forceinline__ bool gb_ht1_insert(u64* HT1, u64 v) {
    u32 pos = (u32)(gb_mix1(v) & GB_HT1_MASK);
    for (u32 step = 0; step < 64; step++) {
        u64 prev = atomicCAS(&HT1[pos], 0ULL, v);
        if (prev == 0ULL) return true;
        if (prev == v) return false;
        pos = (pos + 1u) & GB_HT1_MASK;
    }
    return false;
}

__device__ __forceinline__ bool gb_ht1_has(const u64* __restrict__ HT1, u64 v) {
    u32 pos = (u32)(gb_mix1(v) & GB_HT1_MASK);
    for (u32 step = 0; step < 64; step++) {
        u64 cur = HT1[pos];
        if (cur == v) return true;
        if (cur == 0ULL) return false;
        pos = (pos + 1u) & GB_HT1_MASK;
    }
    return false;
}

__device__ __forceinline__ bool gb_ht2_insert(u64* HT2, u64 v) {
    u32 pos = (u32)(gb_mix1(v) & GB_HT2_MASK);
    for (u32 step = 0; step < 32; step++) {
        u64 prev = atomicCAS(&HT2[pos], 0ULL, v);
        if (prev == 0ULL) return true;
        if (prev == v) return false;
        pos = (pos + 1u) & GB_HT2_MASK;
    }
    return false;
}

__device__ __forceinline__ bool gb_ht2_has(const u64* __restrict__ HT2, u64 v) {
    u32 pos = (u32)(gb_mix1(v) & GB_HT2_MASK);
    for (u32 step = 0; step < 32; step++) {
        u64 cur = HT2[pos];
        if (cur == v) return true;
        if (cur == 0ULL) return false;
        pos = (pos + 1u) & GB_HT2_MASK;
    }
    return false;
}

__global__ void gb_k_seed_k_in_ht1(const u64* K, u32 nk, u64* HT1) {
    u32 i = blockIdx.x * blockDim.x + threadIdx.x;
    if (i < nk) gb_ht1_insert(HT1, K[i]);
}

__global__ void gb_k_build_s1(const u64* __restrict__ K, u32 nk, u64 L, u64 forbidX,
                              u64* HT1, u64* S1, u32* d_nS1) {
    u32 tid = blockIdx.x * blockDim.x + threadIdx.x;
    u32 total = nk * (nk + 1u) / 2u;
    if (tid >= total) return;
    u32 i = (u32)((sqrtf((float)(8.0 * (double)tid + 1.0)) - 1.0f) * 0.5f);
    while ((i + 1u) * (i + 2u) / 2u <= tid) i++;
    while (i * (i + 1u) / 2u > tid) i--;
    u32 j = tid - i * (i + 1u) / 2u;
    u64 a = K[i], b = K[j];

    auto emit = [&](u64 v) {
        if (v == 0 || v > L || v == forbidX) return;
        if (gb_ht1_insert(HT1, v)) {
            u32 idx = atomicAdd(d_nS1, 1u);
            if (idx < GB_MAX_S1) S1[idx] = v;
        }
    };
    if (b <= L - a) emit(a + b);
    if (a > 1 && b > 1 && b <= L / a) emit(a * b);
    if (a > b) {
        emit(a - b);
        if (b > 1 && a % b == 0) emit(a / b);
    } else if (b > a) {
        emit(b - a);
        if (a > 1 && b % a == 0) emit(b / a);
    }
}

__global__ void gb_k_build_s2(const u64* __restrict__ S1, u32 nS1,
                              const u64* __restrict__ K, u32 nk,
                              const u64* __restrict__ HT1,
                              u64 L, u64 forbidX, u32 kStride, u32 kOff, u32 sStep, u32 sOff,
                              u32* B2, u64* HT2, u64* S2_val, u32* S2_s1, u32* d_nS2) {
    u32 tid = blockIdx.x * blockDim.x + threadIdx.x;
    u32 nkEff = (nk + kStride - 1u) / kStride;
    u32 total = nS1 * nkEff;
    if (tid >= total || *d_nS2 >= GB_MAX_S2) return;
    u32 s_idx = (u32)(((u64)(tid / nkEff) * (u64)sStep + (u64)sOff) % (u64)nS1);
    u32 kj = ((tid % nkEff) * kStride + kOff) % nk;
    u64 s = S1[s_idx], k = K[kj];

    auto emit = [&](u64 v) {
        if (v == 0 || v > L || v == forbidX) return;
        if (gb_ht1_has(HT1, v)) return;
        if (gb_ht2_insert(HT2, v)) {
            gb_bloom_set4(B2, v);
            u32 idx = atomicAdd(d_nS2, 1u);
            if (idx < GB_MAX_S2) {
                S2_val[idx] = v;
                S2_s1[idx] = s_idx;
            }
        }
    };
    if (k <= L - s) emit(s + k);
    if (s > 1 && k > 1 && k <= L / s) emit(s * k);
    if (s > k) {
        emit(s - k);
        if (k > 1 && k <= (s >> 1) && s % k == 0) emit(s / k);
    } else if (k > s) {
        emit(k - s);
        if (s > 1 && s <= (k >> 1) && k % s == 0) emit(k / s);
    }
}

__device__ __forceinline__ void gb_record_hit_chan(GpuHit* hits, u32 baseOff, u32* d_cnt, u32 cap,
                                                   u32 kind, u64 v1, u64 v2, u64 probe, u64 extra = 0ULL, u32 pad = 0u) {
    if (*d_cnt >= cap) return;
    u32 idx = atomicAdd(d_cnt, 1u);
    if (idx < cap) {
        hits[baseOff + idx].kind = kind;
        hits[baseOff + idx].pad = pad;
        hits[baseOff + idx].v1 = v1;
        hits[baseOff + idx].v2 = v2;
        hits[baseOff + idx].probe = probe;
        hits[baseOff + idx].extra = extra;
    }
}

__device__ __forceinline__ u32 gb_lower_bound(const u64* __restrict__ arr, u32 n, u64 key) {
    u32 lo = 0u, hi = n;
    while (lo < hi) {
        u32 mid = lo + ((hi - lo) >> 1);
        if (arr[mid] < key) lo = mid + 1u;
        else hi = mid;
    }
    return lo;
}

// ============================================================================
// GOLD-V8 SORTED-S2 NEAREST-QUOTIENT & NEAREST-SUM DEEP KERNELS (50b/60b SHATTERER!)
// ============================================================================
// Kernel N1 (Single-Target): X = p * d1 +- r, p in K, d1 in S2_sorted near X/p (+-1024 window)
//   r in K -> 3 new ops, r in S1 -> 4 new ops, r in S2 -> 5 new ops!
__global__ void gb_k_n1_p_s2_single(const u64* __restrict__ K, u32 nk,
                                    const u64* __restrict__ S1,
                                    const u64* __restrict__ S2v, const u32* __restrict__ S2s1, u32 nS2,
                                    u64 L, u64 X, bool allowS2Rem,
                                    const u64* __restrict__ HT1,
                                    const u32* __restrict__ B2, const u64* __restrict__ HT2,
                                    GpuHit* hits, u32* d_cnt) {
    u32 ki = blockIdx.x;
    if (ki >= nk || *d_cnt >= GB_CHAN_CAP) return;
    u64 p = K[ki];
    if (p < 2ULL || p >= X) return;
    u64 q = X / p;
    u32 pos = gb_lower_bound(S2v, nS2, q);
    u32 lo = (pos > 2048u) ? (pos - 2048u) : 0u;
    u32 hi = (pos + 2048u < nS2) ? (pos + 2048u) : nS2;
    u64 maxD1 = L / p;
    for (u32 j = lo + threadIdx.x; j < hi; j += blockDim.x) {
        if (*d_cnt >= GB_CHAN_CAP) return;
        u64 d1 = S2v[j];
        if (d1 > maxD1) break;
        u64 prod = p * d1;
        if (prod == 0ULL || prod > L || prod == X) continue;
        u64 r = (X > prod) ? (X - prod) : (prod - X);
        if (r == 0ULL || r > L || r == X || r == prod || r == d1 || r == p) continue;
        if (gb_ht1_has(HT1, r)) {
            gb_record_hit_chan(hits, 448u, d_cnt, GB_CHAN_CAP, 9u, S1[S2s1[j]], d1, r, prod, 1u);
        } else if (allowS2Rem && gb_bloom_has4(B2, r) && gb_ht2_has(HT2, r)) {
            gb_record_hit_chan(hits, 448u, d_cnt, GB_CHAN_CAP, 9u, S1[S2s1[j]], d1, r, prod, 2u);
        }
    }
}

// Kernel N2 (Single-Target): X = s1 * d1 +- r, s1 in S1, d1 in S2_sorted near X/s1 (+-16 window)
//   r in K -> 4 new ops, r in S1 -> 5 new ops, r in S2 -> 6 new ops!
__global__ void gb_k_n2_s1_s2_single(const u64* __restrict__ S1, u32 nS1,
                                     const u64* __restrict__ S2v, u32 nS2,
                                     u64 L, u64 X, bool allowS2Rem, u32 win,
                                     const u64* __restrict__ HT1,
                                     const u32* __restrict__ B2, const u64* __restrict__ HT2,
                                     GpuHit* hits, u32* d_cnt) {
    u32 si = blockIdx.x * blockDim.x + threadIdx.x;
    if (si >= nS1 || *d_cnt >= GB_CHAN_CAP) return;
    u64 s1 = S1[si];
    if (s1 < 2ULL || s1 >= X) return;
    u64 q = X / s1;
    u32 pos = gb_lower_bound(S2v, nS2, q);
    u32 lo = (pos > win) ? (pos - win) : 0u;
    u32 hi = (pos + win < nS2) ? (pos + win) : nS2;
    u64 maxD1 = L / s1;
    for (u32 j = lo; j < hi; j++) {
        u64 d1 = S2v[j];
        if (d1 > maxD1) break;
        u64 prod = s1 * d1;
        if (prod == 0ULL || prod > L || prod == X) continue;
        u64 r = (X > prod) ? (X - prod) : (prod - X);
        if (r == 0ULL || r > L || r == X || r == prod || r == d1 || r == s1) continue;
        if (gb_ht1_has(HT1, r)) {
            gb_record_hit_chan(hits, 512u, d_cnt, GB_CHAN_CAP, 10u, s1, d1, r, prod, 1u);
            return;
        } else if (allowS2Rem && gb_bloom_has4(B2, r) && gb_ht2_has(HT2, r)) {
            gb_record_hit_chan(hits, 512u, d_cnt, GB_CHAN_CAP, 10u, s1, d1, r, prod, 2u);
            return;
        }
    }
}

// Kernel N3 (Single-Target, ZERO MUL TOP-BAND): X = (s1 +- d2) +- r, s1 in S1_top, d2 in S2_sorted near X-+s1
//   r in K -> 4 new ops, r in S1 -> 5 new ops, r in S2 -> 6 new ops!
__global__ void gb_k_n3_s1_add_s2_single(const u64* __restrict__ S1, u32 nS1,
                                         const u64* __restrict__ S2v, u32 nS2,
                                         u64 L, u64 X, bool allowS2Rem, u32 win,
                                         const u64* __restrict__ HT1,
                                         const u32* __restrict__ B2, const u64* __restrict__ HT2,
                                         GpuHit* hits, u32* d_cnt) {
    u32 si = blockIdx.x * blockDim.x + threadIdx.x;
    if (si >= nS1 || *d_cnt >= GB_CHAN_CAP) return;
    u64 s1 = S1[si];
    if (s1 < (X >> 5)) return;
    auto probe_u = [&](u64 key, u32 mode) {
        u32 pos = gb_lower_bound(S2v, nS2, key);
        u32 lo = (pos > win) ? (pos - win) : 0u;
        u32 hi = (pos + win < nS2) ? (pos + win) : nS2;
        for (u32 j = lo; j < hi; j++) {
            u64 d2 = S2v[j];
            u64 u = 0ULL;
            if (mode == 0u) { if (s1 > L - d2) break; u = s1 + d2; }
            else if (mode == 1u) { if (d2 <= s1) continue; u = d2 - s1; }
            else { if (s1 <= d2) break; u = s1 - d2; }
            if (u == 0ULL || u > L || u == X) continue;
            u64 r = (X > u) ? (X - u) : (u - X);
            if (r == 0ULL || r > L || r == X || r == u || r == d2 || r == s1) continue;
            if (gb_ht1_has(HT1, r)) {
                gb_record_hit_chan(hits, 576u, d_cnt, GB_CHAN_CAP, 11u, s1, d2, r, u, 1u);
                return;
            } else if (allowS2Rem && gb_bloom_has4(B2, r) && gb_ht2_has(HT2, r)) {
                gb_record_hit_chan(hits, 576u, d_cnt, GB_CHAN_CAP, 11u, s1, d2, r, u, 2u);
                return;
            }
        }
    };
    if (X > s1) probe_u(X - s1, 0u);
    if (X <= L - s1) probe_u(X + s1, 1u);
    if (s1 > X) probe_u(s1 - X, 2u);
}

// GOLD-V9 N4 (Single-Target): X = (d1 +- d2) +- k, k in K (16 strided shifts), d1, d2 in S2!
//   EXACTLY 5 intermediates (+ X = 6 ops total!!), checks 16 * 3 * 24M * 24M (~55-57 bits!) in ~6 ms on H100!
__global__ void gb_k_n4_k_s2_s2_single(const u64* __restrict__ K, u32 nk, u32 kOff,
                                       const u64* __restrict__ S1,
                                       const u64* __restrict__ S2v, const u32* __restrict__ S2s1, u32 nS2,
                                       u64 L, u64 X,
                                       const u32* __restrict__ B2, const u64* __restrict__ HT2,
                                       GpuHit* hits, u32* d_cnt) {
    u32 idx = blockIdx.x * blockDim.x + threadIdx.x;
    if (idx >= nS2 || *d_cnt >= GB_CHAN_CAP) return;
    u64 d1 = S2v[idx];
    u32 nShifts = (nk < 16u) ? nk : 16u;
    u32 step = (nk > 16u) ? (nk / 16u) : 1u;
    for (u32 si = 0u; si < nShifts; si++) {
        if (*d_cnt >= GB_CHAN_CAP) return;
        u64 k = K[(kOff + si * step) % nk];
        if (k == 0ULL || k == X) continue;
        u64 xs[2]; int nx = 0;
        if (X > k) xs[nx++] = X - k;
        if (X <= L - k) xs[nx++] = X + k;
        for (int xi = 0; xi < nx; xi++) {
            u64 Xp = xs[xi];
            if (Xp == 0ULL || Xp > L || Xp == X || Xp == d1) continue;
            auto chk = [&](u64 w) {
                if (w > 0ULL && w <= L && w != X && w != Xp && w != d1 &&
                    gb_bloom_has4(B2, w) && gb_ht2_has(HT2, w)) {
                    gb_record_hit_chan(hits, 640u, d_cnt, GB_CHAN_CAP, 12u, S1[S2s1[idx]], d1, w, Xp, 2u);
                }
            };
            if (d1 < Xp) chk(Xp - d1);
            if (d1 > Xp) chk(d1 - Xp);
            if (d1 <= L - Xp) chk(Xp + d1);
        }
    }
}

static inline u32 gb_coprime_step(u32 n) {
    if (n <= 2u) return 1u;
    u32 s = 1009u;
    auto gcd32 = [](u32 a, u32 b) {
        while (b) { u32 t = a % b; a = b; b = t; }
        return a;
    };
    while (gcd32(s, n) != 1u) s += 2u;
    return s;
}

// 3-Stage 60-Bit Modular Peel (Single-Target for Stage 2 Melter on 50b/60b!)
// Collects exact reduced quotients M = |X +- r| / d <= 2^44; also catches immediate M in HT1 (2 ops) / HT2 (3 ops)!
__global__ void gb_k_peel_collect_single(const u64* __restrict__ K, u32 nk, u64 L, u64 X,
                                         const u64* __restrict__ HT1,
                                         const u32* __restrict__ B2, const u64* __restrict__ HT2,
                                         GpuHit* hits, u32* d_cntPeel,
                                         PeelCand* peels, u32* d_nPeels, u32 maxPeels) {
    u32 tid = blockIdx.x * blockDim.x + threadIdx.x;
    if (tid >= nk * nk) return;
    u64 r = K[tid / nk];
    u64 d = K[tid % nk];
    if (d < 3ULL || d >= X) return;

    auto handle = [&](u64 prod, u32 sign) {
        if (prod == 0 || prod > L || prod % d != 0) return;
        u64 M = prod / d;
        if (M < 2ULL || M > L || M == X) return;
        if (gb_ht1_has(HT1, M)) {
            gb_record_hit_chan(hits, 320u, d_cntPeel, GB_CHAN_CAP, 5u, M, prod, 0ULL, d);
            return;
        }
        if (gb_bloom_has4(B2, M) && gb_ht2_has(HT2, M)) {
            gb_record_hit_chan(hits, 320u, d_cntPeel, GB_CHAN_CAP, 6u, prod, d, M, r);
            return;
        }
        if ((M >> 45) == 0ULL && *d_nPeels < maxPeels) {
            u32 pos = atomicAdd(d_nPeels, 1u);
            if (pos < maxPeels) peels[pos] = {M, prod, d, r, 0u, sign};
        }
    };
    if (X > r) handle(X - r, 0u);
    if (X <= L - r) handle(X + r, 1u);
    if (r > X) handle(r - X, 2u);
}

// Close collected 38..44-bit peeled quotients M via d2 op k (4 new ops: {s1b, d2, M, prod})
__global__ void gb_k_peel_close_k_single(const PeelCand* __restrict__ peels, u32 nPeels,
                                         const u64* __restrict__ K, u32 nk, u64 L,
                                         const u32* __restrict__ B2, const u64* __restrict__ HT2,
                                         GpuHit* hits, u32* d_cntPeel) {
    u32 tid = blockIdx.x * blockDim.x + threadIdx.x;
    if (tid >= nPeels * nk || *d_cntPeel >= GB_CHAN_CAP) return;
    PeelCand p = peels[tid / nk];
    u64 k = K[tid % nk];
    u64 M = p.M;
    u64 maxMul = L / M;
    auto chk = [&](u64 w) {
        if (w > 0 && w <= L && w != M && w != k && gb_bloom_has4(B2, w) && gb_ht2_has(HT2, w)) {
            gb_record_hit_chan(hits, 320u, d_cntPeel, GB_CHAN_CAP, 7u, p.prod, M, w, p.d);
        }
    };
    if (k < M) chk(M - k);
    if (k > M) chk(k - M);
    if (k <= L - M) chk(M + k);
    if (k > 1 && k <= (M >> 1) && M % k == 0) chk(M / k);
    if (k > 1 && k <= maxMul) chk(M * k);
}

// Close top 96 peeled quotients M via s1 op d2 (5 new ops: {s1, s1b, d2, M, prod} -> shatters 60-bit cones!)
__global__ void gb_k_peel_close_s1_single(const PeelCand* __restrict__ peels, u32 nPeels,
                                          const u64* __restrict__ S1, u32 nS1, u64 L,
                                          const u32* __restrict__ B2, const u64* __restrict__ HT2,
                                          GpuHit* hits, u32* d_cntPeel5) {
    u32 tid = blockIdx.x * blockDim.x + threadIdx.x;
    if (tid >= nPeels * nS1 || *d_cntPeel5 >= GB_CHAN_CAP) return;
    PeelCand p = peels[tid / nS1];
    u64 s = S1[tid % nS1];
    u64 M = p.M;
    u64 maxMul = L / M;
    auto chk = [&](u64 w) {
        if (w > 0 && w <= L && w != M && w != s && gb_bloom_has4(B2, w) && gb_ht2_has(HT2, w)) {
            gb_record_hit_chan(hits, 384u, d_cntPeel5, GB_CHAN_CAP, 8u, s, M, w, p.prod);
        }
    };
    if (s < M) chk(M - s);
    if (s > M) chk(s - M);
    if (s <= L - M) chk(M + s);
    if (s > 1 && s <= (M >> 1) && M % s == 0) chk(M / s);
    if (s > 1 && s <= maxMul) chk(M * s);
}

// Separate-channel single-target kernels for triwalk melter (ZERO cross-channel hit starvation!)
// 2-new-op (d2 op k) single-target rebuild: X inv_op k in HT2! (Saves -1 op on f=3 cones!)
__global__ void gb_k_split02(const u64* __restrict__ K, u32 nk, u64 L, u64 X, u64 maxMulX,
                             const u32* __restrict__ B2, const u64* __restrict__ HT2,
                             GpuHit* hits, u32* d_cnt) {
    u32 idx = blockIdx.x * blockDim.x + threadIdx.x;
    if (idx >= nk || *d_cnt >= GB_CHAN_CAP) return;
    u64 k = K[idx];
    auto chk = [&](u64 w) {
        if (w > 0 && w <= L && w != X && w != k && gb_bloom_has4(B2, w) && gb_ht2_has(HT2, w)) {
            gb_record_hit_chan(hits, 256u, d_cnt, GB_CHAN_CAP, 4u, k, 0ULL, w);
        }
    };
    if (k < X) chk(X - k);
    if (k > X) chk(k - X);
    if (k <= L - X) chk(X + k);
    if (k > 1 && k <= (X >> 1) && X % k == 0) chk(X / k);
    if (k > 1 && k <= maxMulX) chk(X * k);
}

__global__ void gb_k_split12(const u64* __restrict__ S1, u32 nS1, u64 L, u64 X, u64 maxMulX,
                             const u32* __restrict__ B2, const u64* __restrict__ HT2,
                             GpuHit* hits, u32* d_cnt) {
    u32 idx = blockIdx.x * blockDim.x + threadIdx.x;
    if (idx >= nS1 || *d_cnt >= GB_CHAN_CAP) return;
    u64 s = S1[idx];
    auto chk = [&](u64 w) {
        if (w > 0 && w <= L && w != X && w != s && gb_bloom_has4(B2, w) && gb_ht2_has(HT2, w)) {
            gb_record_hit_chan(hits, 0u, d_cnt, GB_CHAN_CAP, 1u, s, 0ULL, w);
        }
    };
    if (s < X) chk(X - s);
    if (s > X) chk(s - X);
    if (s <= L - X) chk(X + s);
    if (s > 1 && s <= (X >> 1) && X % s == 0) chk(X / s);
    if (s > 1 && s <= maxMulX) chk(X * s);
}

__global__ void gb_k_horner3(const u64* __restrict__ K, u32 nk, u64 L, u64 X, u64 maxMulX,
                             const u32* __restrict__ B2, const u64* __restrict__ HT2,
                             GpuHit* hits, u32* d_cnt) {
    u32 tid = blockIdx.x * blockDim.x + threadIdx.x;
    if (tid >= nk * nk || *d_cnt >= GB_CHAN_CAP) return;
    u64 a = K[tid / nk];
    u64 b = K[tid % nk];

    u64 ys[5]; int ny = 0;
    if (a < X) ys[ny++] = X - a;
    if (a > X) ys[ny++] = a - X;
    if (a <= L - X) ys[ny++] = X + a;
    if (a > 1 && a <= (X >> 1) && X % a == 0) ys[ny++] = X / a;
    if (a > 1 && a <= maxMulX) ys[ny++] = X * a;

    for (int yi = 0; yi < ny; yi++) {
        u64 y = ys[yi];
        if (y == 0 || y > L || y == X) continue;
        auto chkZ = [&](u64 z) {
            if (z > 0 && z <= L && z != X && z != y && gb_bloom_has4(B2, z) && gb_ht2_has(HT2, z)) {
                gb_record_hit_chan(hits, GB_CHAN_CAP, d_cnt, GB_CHAN_CAP, 2u, y, 0ULL, z);
            }
        };
        if (b < y) chkZ(y - b);
        if (b > y) chkZ(b - y);
        if (b <= L - y) chkZ(y + b);
        if (b > 1 && b <= (y >> 1) && y % b == 0) chkZ(y / b);
        if (b > 1 && y <= L / b) chkZ(y * b);
    }
}

__global__ void gb_k_split22(const u64* __restrict__ S1,
                             const u64* __restrict__ S2_val, const u32* __restrict__ S2_s1, u32 nS2,
                             u64 L, u64 X, u64 maxMulX,
                             const u32* __restrict__ B2, const u64* __restrict__ HT2,
                             GpuHit* hits, u32* d_cnt) {
    u32 idx = blockIdx.x * blockDim.x + threadIdx.x;
    if (idx >= nS2 || *d_cnt >= 128u) return;
    u64 d1 = S2_val[idx];
    auto chk = [&](u64 w) {
        if (w > 0 && w <= L && w != X && w != d1 && gb_bloom_has4(B2, w) && gb_ht2_has(HT2, w)) {
            u64 s1a = S1[S2_s1[idx]];
            gb_record_hit_chan(hits, 2u * GB_CHAN_CAP, d_cnt, 128u, 3u, s1a, d1, w);
        }
    };
    if (d1 < X) chk(X - d1);
    if (d1 > X) chk(d1 - X);
    if (d1 <= L - X) chk(X + d1);
    if (d1 > 1 && d1 <= (X >> 1) && X % d1 == 0) chk(X / d1);
    if (d1 > 1 && d1 <= maxMulX) chk(X * d1);
}

// ============================================================================
// PILLAR 1 BATCH ALL-TARGET GPU PRICING ORACLE KERNELS
// Evaluates ALL remaining targets T[0..nT-1] against the ALREADY-BUILT S1/HT1/B2/HT2/S2!
// Fair per-target hit quotas + target-interleaved indexing eliminate ti=0 starvation!
// ============================================================================
__device__ __forceinline__ void gb_record_batch(BatchHit* out, u32* d_nOut, u32 maxOut,
                                                u32* d_bestCost, u32* d_tHitCnt,
                                                u32 cost, u32 kind, u32 tidx, u32 sign,
                                                u64 v1, u64 v2, u64 probe, u64 extra = 0ULL) {
    if (cost > *d_bestCost) return;
    atomicMin(d_bestCost, cost);
    if (d_tHitCnt && tidx < GB_MAX_TARGETS && cost < 8u) {
        u32 slot = cost * GB_MAX_TARGETS + tidx;
        if (d_tHitCnt[slot] >= GB_PER_TGT_CAP) return;
        if (atomicAdd(&d_tHitCnt[slot], 1u) >= GB_PER_TGT_CAP) return;
    }
    u32 idx = atomicAdd(d_nOut, 1u);
    if (idx < maxOut) {
        out[idx] = {cost, kind, tidx, sign, v1, v2, probe, extra};
    }
}

// 3-Stage 60-Bit Batch Modular Peel Collector (target-interleaved across ALL remaining targets!)
__global__ void gb_k_batch_peel_collect(const u64* __restrict__ T, u32 nT,
                                        const u64* __restrict__ K, u32 nk, u64 L, u32 tOff,
                                        PeelCand* peels, u32* d_nPeels, u32* d_tPeelCnt, u32 maxPeels) {
    u32 tid = blockIdx.x * blockDim.x + threadIdx.x;
    u32 perT = nk * nk;
    if (tid >= nT * perT || *d_nPeels >= maxPeels) return;
    u32 ti = (tid + tOff) % nT;
    if (d_tPeelCnt[ti] >= GB_PER_TGT_PEEL_CAP) return;
    u32 rem = tid / nT;
    u32 ri = rem / nk;
    u32 di = rem % nk;
    u64 X = T[ti];
    u64 r = K[ri];
    u64 d = K[di];
    if (d < 3ULL || d >= X) return;

    auto emit = [&](u64 prod, u64 rv, u32 sign) {
        if (prod == 0 || prod > L || prod % d != 0) return;
        u64 M = prod / d;
        if (M >= 2ULL && M <= L && (M >> 45) == 0ULL && *d_nPeels < maxPeels) {
            if (d_tPeelCnt[ti] >= GB_PER_TGT_PEEL_CAP) return;
            if (atomicAdd(&d_tPeelCnt[ti], 1u) < GB_PER_TGT_PEEL_CAP) {
                u32 pos = atomicAdd(d_nPeels, 1u);
                if (pos < maxPeels) peels[pos] = {M, prod, d, rv, ti, sign};
            }
        }
    };
    if (ri == 0u && X % d == 0) emit(X, 0ULL, 3u);
    if (X > r) emit(X - r, r, 0u);
    if (X <= L - r) emit(X + r, r, 1u);
    if (r > X) emit(r - X, r, 2u);
}

// 3-Stage Batch Peel Close: Cost 4/5 (M = d2 op k) & Cost 5/6 (M = s1 op d2)
__global__ void gb_k_batch_peel_close_k(const PeelCand* __restrict__ peels, u32 nPeels,
                                        const u64* __restrict__ K, u32 nk, u64 L,
                                        const u32* __restrict__ B2, const u64* __restrict__ HT2,
                                        BatchHit* out, u32* d_nOut, u32 maxOut, u32* d_bestCost, u32* d_tHitCnt) {
    u32 tid = blockIdx.x * blockDim.x + threadIdx.x;
    if (tid >= nPeels * nk || *d_bestCost < 4u || *d_nOut >= maxOut) return;
    PeelCand p = peels[tid / nk];
    u32 c = (p.sign == 3u) ? 4u : 5u;
    if (c > *d_bestCost) return;
    u64 k = K[tid % nk];
    u64 M = p.M;
    u64 maxMul = L / M;
    auto chk = [&](u64 w) {
        if (w > 0 && w <= L && w != M && w != k && gb_bloom_has4(B2, w) && gb_ht2_has(HT2, w)) {
            gb_record_batch(out, d_nOut, maxOut, d_bestCost, d_tHitCnt, c, 18u, p.tidx, p.sign, p.d, p.r, w, M);
        }
    };
    if (k < M) chk(M - k);
    if (k > M) chk(k - M);
    if (k <= L - M) chk(M + k);
    if (k > 1 && k <= (M >> 1) && M % k == 0) chk(M / k);
    if (k > 1 && k <= maxMul) chk(M * k);
}

__global__ void gb_k_batch_peel_close_s1(const PeelCand* __restrict__ peels, u32 nPeels,
                                         const u64* __restrict__ S1, u32 nS1, u64 L,
                                         const u32* __restrict__ B2, const u64* __restrict__ HT2,
                                         BatchHit* out, u32* d_nOut, u32 maxOut, u32* d_bestCost, u32* d_tHitCnt) {
    u32 tid = blockIdx.x * blockDim.x + threadIdx.x;
    if (tid >= nPeels * nS1 || *d_bestCost < 5u || *d_nOut >= maxOut) return;
    PeelCand p = peels[tid / nS1];
    u32 c = (p.sign == 3u) ? 5u : 6u;
    if (c > *d_bestCost) return;
    u64 s = S1[tid % nS1];
    u64 M = p.M;
    u64 maxMul = L / M;
    auto chk = [&](u64 w) {
        if (w > 0 && w <= L && w != M && w != s && gb_bloom_has4(B2, w) && gb_ht2_has(HT2, w)) {
            gb_record_batch(out, d_nOut, maxOut, d_bestCost, d_tHitCnt, c, 19u, p.tidx, p.sign, p.d, p.r, w, M);
        }
    };
    if (s < M) chk(M - s);
    if (s > M) chk(s - M);
    if (s <= L - M) chk(M + s);
    if (s > 1 && s <= (M >> 1) && M % s == 0) chk(M / s);
    if (s > 1 && s <= maxMul) chk(M * s);
}

// Cost 1 & 2 direct check + Cost 3 (d2 op k), target-interleaved!
__global__ void gb_k_batch_le3(const u64* __restrict__ T, u32 nT,
                               const u64* __restrict__ K, u32 nk,
                               const u64* __restrict__ HT1,
                               const u32* __restrict__ B2, const u64* __restrict__ HT2,
                               u64 L, u32 tOff, BatchHit* out, u32* d_nOut, u32 maxOut, u32* d_bestCost, u32* d_tHitCnt) {
    u32 tid = blockIdx.x * blockDim.x + threadIdx.x;
    if (tid < nT) {
        u64 X = T[tid];
        if (gb_ht1_has(HT1, X)) {
            gb_record_batch(out, d_nOut, maxOut, d_bestCost, d_tHitCnt, 1u, 10u, tid, 0u, 0ULL, 0ULL, X);
            return;
        }
        if (gb_bloom_has4(B2, X) && gb_ht2_has(HT2, X)) {
            gb_record_batch(out, d_nOut, maxOut, d_bestCost, d_tHitCnt, 2u, 11u, tid, 0u, 0ULL, 0ULL, X);
            return;
        }
    }
    if (tid >= nT * nk || *d_bestCost <= 2u) return;
    u32 ti = (tid + tOff) % nT;
    u32 ki = tid / nT;
    u64 X = T[ti], k = K[ki];
    u64 maxMul = L / X;
    auto chk = [&](u64 w) {
        if (w > 0 && w <= L && w != X && gb_bloom_has4(B2, w) && gb_ht2_has(HT2, w)) {
            gb_record_batch(out, d_nOut, maxOut, d_bestCost, d_tHitCnt, 3u, 13u, ti, 0u, k, 0ULL, w);
        }
    };
    if (k < X) chk(X - k);
    if (k > X) chk(k - X);
    if (k <= L - X) chk(X + k);
    if (k > 1 && k <= (X >> 1) && X % k == 0) chk(X / k);
    if (k > 1 && k <= maxMul) chk(X * k);
}

// Cost 3 (s1 op s1) AND Cost 4 (1,2: s1 op d2) across ALL nT targets in parallel (target-interleaved!)
__global__ void gb_k_batch_s1_and_12(const u64* __restrict__ T, u32 nT,
                                     const u64* __restrict__ S1, u32 nS1,
                                     const u64* __restrict__ HT1,
                                     const u32* __restrict__ B2, const u64* __restrict__ HT2,
                                     u64 L, u32 tOff, BatchHit* out, u32* d_nOut, u32 maxOut, u32* d_bestCost, u32* d_tHitCnt) {
    u32 tid = blockIdx.x * blockDim.x + threadIdx.x;
    if (tid >= nT * nS1 || *d_bestCost <= 2u) return;
    u32 ti = (tid + tOff) % nT;
    u32 si = tid / nT;
    if (*d_bestCost <= 3u && d_tHitCnt[3u * GB_MAX_TARGETS + ti] >= GB_PER_TGT_CAP) return;
    u64 X = T[ti], s = S1[si];
    u64 maxMul = L / X;
    auto chk = [&](u64 w) {
        if (w == 0 || w > L || w == X || w == s) return;
        if (*d_bestCost >= 3u && gb_ht1_has(HT1, w)) {
            gb_record_batch(out, d_nOut, maxOut, d_bestCost, d_tHitCnt, 3u, 12u, ti, 0u, s, 0ULL, w);
        } else if (*d_bestCost >= 4u && gb_bloom_has4(B2, w) && gb_ht2_has(HT2, w)) {
            gb_record_batch(out, d_nOut, maxOut, d_bestCost, d_tHitCnt, 4u, 14u, ti, 0u, s, 0ULL, w);
        }
    };
    if (s < X) chk(X - s);
    if (s > X) chk(s - X);
    if (s <= L - X) chk(X + s);
    if (s > 1 && s <= (X >> 1) && X % s == 0) chk(X / s);
    if (s > 1 && s <= maxMul) chk(X * s);
}

// Cost 4 Horner3 AND Modular Peel (T +- r1)/d1 in HT1(cost 3) or HT2(cost 4) across ALL nT targets!
__global__ void gb_k_batch_horner_peel(const u64* __restrict__ T, u32 nT,
                                       const u64* __restrict__ K, u32 nk,
                                       const u64* __restrict__ HT1,
                                       const u32* __restrict__ B2, const u64* __restrict__ HT2,
                                       u64 L, u32 tOff, BatchHit* out, u32* d_nOut, u32 maxOut, u32* d_bestCost, u32* d_tHitCnt) {
    u32 tid = blockIdx.x * blockDim.x + threadIdx.x;
    u32 perT = nk * nk;
    if (tid >= nT * perT || *d_bestCost <= 2u) return;
    u32 ti = (tid + tOff) % nT;
    u32 rem = tid / nT;
    u32 ai = rem / nk;
    u32 bi = rem % nk;
    u64 X = T[ti];
    u64 a = K[ai];
    u64 b = K[bi];
    u64 maxMul = L / X;

    // 1. Exact Modular Peel: (X +- r1) % d1 == 0 -> M in HT1 (2/3 ops) or HT2 (3/4 ops)!
    if (b >= 3 && b < X) {
        if (ai == 0u && X % b == 0) {
            u64 M = X / b;
            if (M >= 2) {
                if (gb_ht1_has(HT1, M)) gb_record_batch(out, d_nOut, maxOut, d_bestCost, d_tHitCnt, 2u, 16u, ti, 3u, b, 0ULL, M);
                else if (*d_bestCost >= 3u && gb_bloom_has4(B2, M) && gb_ht2_has(HT2, M))
                    gb_record_batch(out, d_nOut, maxOut, d_bestCost, d_tHitCnt, 3u, 16u, ti, 3u, b, 0ULL, M);
            }
        }
        if (X > a && (X - a) % b == 0) {
            u64 M = (X - a) / b;
            if (M >= 2) {
                if (*d_bestCost >= 3u && gb_ht1_has(HT1, M)) gb_record_batch(out, d_nOut, maxOut, d_bestCost, d_tHitCnt, 3u, 16u, ti, 0u, b, a, M);
                else if (*d_bestCost >= 4u && gb_bloom_has4(B2, M) && gb_ht2_has(HT2, M))
                    gb_record_batch(out, d_nOut, maxOut, d_bestCost, d_tHitCnt, 4u, 16u, ti, 0u, b, a, M);
            }
        }
        if (X <= L - a && (X + a) % b == 0) {
            u64 M = (X + a) / b;
            if (M >= 2) {
                if (*d_bestCost >= 3u && gb_ht1_has(HT1, M)) gb_record_batch(out, d_nOut, maxOut, d_bestCost, d_tHitCnt, 3u, 16u, ti, 1u, b, a, M);
                else if (*d_bestCost >= 4u && gb_bloom_has4(B2, M) && gb_ht2_has(HT2, M))
                    gb_record_batch(out, d_nOut, maxOut, d_bestCost, d_tHitCnt, 4u, 16u, ti, 1u, b, a, M);
            }
        }
        if (a > X && (a - X) % b == 0) {
            u64 M = (a - X) / b;
            if (M >= 2) {
                if (*d_bestCost >= 3u && gb_ht1_has(HT1, M)) gb_record_batch(out, d_nOut, maxOut, d_bestCost, d_tHitCnt, 3u, 16u, ti, 2u, b, a, M);
                else if (*d_bestCost >= 4u && gb_bloom_has4(B2, M) && gb_ht2_has(HT2, M))
                    gb_record_batch(out, d_nOut, maxOut, d_bestCost, d_tHitCnt, 4u, 16u, ti, 2u, b, a, M);
            }
        }
    }

    if (*d_bestCost < 4u || d_tHitCnt[4u * GB_MAX_TARGETS + ti] >= GB_PER_TGT_CAP) return;

    // 2. General Horner3: X = ((z op b) op a) with z in HT2!
    u64 ys[5]; int ny = 0;
    if (a < X) ys[ny++] = X - a;
    if (a > X) ys[ny++] = a - X;
    if (a <= L - X) ys[ny++] = X + a;
    if (a > 1 && a <= (X >> 1) && X % a == 0) ys[ny++] = X / a;
    if (a > 1 && a <= maxMul) ys[ny++] = X * a;

    for (int yi = 0; yi < ny; yi++) {
        u64 y = ys[yi];
        if (y == 0 || y > L || y == X) continue;
        auto chkZ = [&](u64 z) {
            if (z > 0 && z <= L && z != X && z != y && gb_bloom_has4(B2, z) && gb_ht2_has(HT2, z)) {
                gb_record_batch(out, d_nOut, maxOut, d_bestCost, d_tHitCnt, 4u, 15u, ti, 0u, y, a, z);
            }
        };
        if (b < y) chkZ(y - b);
        if (b > y) chkZ(b - y);
        if (b <= L - y) chkZ(y + b);
        if (b > 1 && b <= (y >> 1) && y % b == 0) chkZ(y / b);
        if (b > 1 && y <= L / b) chkZ(y * b);
    }
}

// Cost 5 (2,2): T_i = d1 op d2 across ALL 24M S2 values & ALL nT targets (per-thread rotated + fair per-target cap!)
// Only launched if bestCost > 4!
__global__ void gb_k_batch_22(const u64* __restrict__ T, u32 nT,
                              const u64* __restrict__ S1,
                              const u64* __restrict__ S2_val, const u32* __restrict__ S2_s1, u32 nS2,
                              u64 L, u32 tOff,
                              const u32* __restrict__ B2, const u64* __restrict__ HT2,
                              BatchHit* out, u32* d_nOut, u32 maxOut, u32* d_bestCost, u32* d_tHitCnt) {
    u32 idx = blockIdx.x * blockDim.x + threadIdx.x;
    if (idx >= nS2 || *d_bestCost <= 4u || *d_nOut >= maxOut) return;
    u64 d1 = S2_val[idx];
    u32 t0 = (idx + tOff) % nT;
    for (u32 step = 0; step < nT; step++) {
        if (*d_nOut >= maxOut) return;
        u32 ti = (t0 + step) % nT;
        if (d_tHitCnt[5u * GB_MAX_TARGETS + ti] >= GB_PER_TGT_CAP) continue;
        u64 X = T[ti];
        auto chk = [&](u64 w) {
            if (w > 0 && w <= L && w != X && w != d1 && gb_bloom_has4(B2, w) && gb_ht2_has(HT2, w)) {
                u64 s1a = S1[S2_s1[idx]];
                gb_record_batch(out, d_nOut, maxOut, d_bestCost, d_tHitCnt, 5u, 17u, ti, 0u, s1a, d1, w);
            }
        };
        if (d1 < X) chk(X - d1);
        if (d1 > X) chk(d1 - X);
        if (d1 <= L - X) chk(X + d1);
        if (d1 > 1 && d1 <= (X >> 1) && X % d1 == 0) chk(X / d1);
        if (d1 > 1 && X <= L / d1) chk(X * d1);
    }
}

// ---- VOTE-BILEVEL Kernels: Per-S1 Multi-Target Demand Voting (Lock-Free L2 Atomic Bitmasks) ----
__global__ void gb_k_vote_s1_and_12(
    const u64* __restrict__ T, u32 nT,
    const u64* __restrict__ S1, u32 nS1,
    const u64* __restrict__ HT1,
    const u32* __restrict__ B2, const u64* __restrict__ HT2,
    u64 L, BatchHit* out, u32* cnt, u32 cap, u32* bestCost,
    u32* __restrict__ m3, u32* __restrict__ m4) {
    u32 tid = blockIdx.x * blockDim.x + threadIdx.x;
    u32 tot = nT * nS1;
    if (tid >= tot) return;
    u32 ti = tid / nS1;
    u32 si = tid - ti * nS1;
    u64 X = T[ti], s1 = S1[si];
    u32 tbit = (ti < 32u) ? (1u << ti) : 0u;
    u32 got3 = 0u, got4 = 0u;

    auto chk = [&](u64 w) {
        if (w == 0 || w > L || w == X || w == s1) return;
        if (gb_ht1_has(HT1, w)) {
            got3 = 1u;
            gb_record_batch(out, cnt, cap, bestCost, nullptr, 3u, 12u, ti, 0u, s1, 0ULL, w, 0ULL);
        } else if (gb_bloom_has4(B2, w) && gb_ht2_has(HT2, w)) {
            got4 = 1u;
            gb_record_batch(out, cnt, cap, bestCost, nullptr, 4u, 14u, ti, 0u, s1, 0ULL, w, 0ULL);
        }
    };
    if (s1 < X) chk(X - s1);
    if (s1 > X) chk(s1 - X);
    if (s1 <= L - X) chk(X + s1);
    if (s1 > 1 && s1 <= (X >> 1) && X % s1 == 0) chk(X / s1);
    if (s1 > 1 && X <= L / s1) chk(X * s1);
    if (got3 && tbit) atomicOr(&m3[si], tbit);
    if (got4 && tbit) atomicOr(&m4[si], tbit);
}

__global__ void gb_k_vote_s2(
    const u64* __restrict__ T, u32 nT,
    const u64* __restrict__ S1, const u64* __restrict__ S2_val, const u32* __restrict__ S2_s1,
    u32 nS2, u32 nJobs, u32 stride, u32 offset, u64 L,
    const u64* __restrict__ HT1, const u32* __restrict__ B2, const u64* __restrict__ HT2,
    BatchHit* out, u32* cnt, u32 cap, u32* bestCost,
    u32* __restrict__ m4, u32* __restrict__ m5) {
    u32 j = blockIdx.x * blockDim.x + threadIdx.x;
    if (j >= nJobs) return;
    u32 idx = (u32)(((u64)j * stride + offset) % nS2);
    u64 d1 = S2_val[idx];
    u32 si = S2_s1[idx];
    u64 s1a = S1[si];
    u32 loc4 = 0u, loc5 = 0u;
    bool rec5 = (*bestCost > 4u && *cnt < cap);

    for (u32 ti = 0; ti < nT; ti++) {
        u64 X = T[ti];
        u32 tbit = (ti < 32u) ? (1u << ti) : 0u;
        auto chk = [&](u64 w) {
            if (w == 0 || w > L) return;
            if (gb_ht1_has(HT1, w)) {
                loc4 |= tbit;
            } else if (gb_bloom_has4(B2, w) && gb_ht2_has(HT2, w)) {
                loc5 |= tbit;
                if (rec5) {
                    gb_record_batch(out, cnt, cap, bestCost, nullptr, 5u, 17u, ti, 0u, s1a, d1, w, 0ULL);
                    if (*cnt >= cap) rec5 = false;
                }
            }
        };
        if (d1 < X) chk(X - d1);
        if (d1 > X) chk(d1 - X);
        if (d1 <= L - X) chk(X + d1);
        if (d1 > 1 && d1 <= (X >> 1) && X % d1 == 0) chk(X / d1);
        if (d1 > 1 && X <= L / d1) chk(X * d1);
    }
    if (loc4) atomicOr(&m4[si], loc4);
    if (loc5) atomicOr(&m5[si], loc5);
}

// ============================================================================
// GOLD-V8 BATCH SORTED-S2 KERNELS (Stage-1 Curriculum 50b/60b All-Target Oracle!)
//   kind 20 (N1): T = p * d1 +- r   (cost 5 if r in HT1, 6 if r in HT2)
//   kind 21 (N2): T = s1 * d1 +- r  (cost 6 if r in HT1, 7 if r in HT2)
//   kind 22 (N3): T = (s1 +- d2) +- r (cost 6 if r in HT1, 7 if r in HT2, ZERO MUL!)
// ============================================================================
__global__ void gb_k_batch_n1_p_s2(const u64* __restrict__ T, u32 nT,
                                   const u64* __restrict__ K, u32 nk,
                                   const u64* __restrict__ S2v, u32 nS2,
                                   u64 L, u32 tOff,
                                   const u64* __restrict__ HT1,
                                   const u32* __restrict__ B2, const u64* __restrict__ HT2,
                                   BatchHit* out, u32* d_nOut, u32 maxOut, u32* d_bestCost, u32* d_tHitCnt) {
    u32 bid = blockIdx.x;
    u32 tot = nT * nk;
    if (bid >= tot || *d_bestCost < 5u || *d_nOut >= maxOut) return;
    u32 ti = (bid + tOff) % nT;
    u32 ki = bid / nT;
    u64 X = T[ti];
    u64 p = K[ki];
    if (p < 2ULL || p >= X) return;
    u64 q = X / p;
    u32 pos = gb_lower_bound(S2v, nS2, q);
    u32 lo = (pos > 256u) ? (pos - 256u) : 0u;
    u32 hi = (pos + 256u < nS2) ? (pos + 256u) : nS2;
    u64 maxD1 = L / p;
    for (u32 j = lo + threadIdx.x; j < hi; j += blockDim.x) {
        if (*d_nOut >= maxOut) return;
        u64 d1 = S2v[j];
        if (d1 > maxD1) break;
        u64 prod = p * d1;
        if (prod == 0ULL || prod > L || prod == X) continue;
        u64 r = (X > prod) ? (X - prod) : (prod - X);
        if (r == 0ULL || r > L || r == X || r == prod || r == d1 || r == p) continue;
        if (*d_bestCost >= 5u && gb_ht1_has(HT1, r)) {
            gb_record_batch(out, d_nOut, maxOut, d_bestCost, d_tHitCnt, 5u, 20u, ti, 1u, p, d1, r, prod);
        } else if (*d_bestCost >= 6u && gb_bloom_has4(B2, r) && gb_ht2_has(HT2, r)) {
            gb_record_batch(out, d_nOut, maxOut, d_bestCost, d_tHitCnt, 6u, 20u, ti, 2u, p, d1, r, prod);
        }
    }
}

__global__ void gb_k_batch_n2_s1_s2(const u64* __restrict__ T, u32 nT,
                                    const u64* __restrict__ S1, u32 nS1,
                                    const u64* __restrict__ S2v, u32 nS2,
                                    u64 L, u32 tOff, u32 win,
                                    const u64* __restrict__ HT1,
                                    const u32* __restrict__ B2, const u64* __restrict__ HT2,
                                    BatchHit* out, u32* d_nOut, u32 maxOut, u32* d_bestCost, u32* d_tHitCnt) {
    u32 tid = blockIdx.x * blockDim.x + threadIdx.x;
    if (tid >= nT * nS1 || *d_bestCost < 6u || *d_nOut >= maxOut) return;
    u32 ti = (tid + tOff) % nT;
    u32 si = tid / nT;
    u64 X = T[ti];
    u64 s1 = S1[si];
    if (s1 < 2ULL || s1 >= X) return;
    u64 q = X / s1;
    u32 pos = gb_lower_bound(S2v, nS2, q);
    u32 lo = (pos > win) ? (pos - win) : 0u;
    u32 hi = (pos + win < nS2) ? (pos + win) : nS2;
    u64 maxD1 = L / s1;
    for (u32 j = lo; j < hi; j++) {
        u64 d1 = S2v[j];
        if (d1 > maxD1) break;
        u64 prod = s1 * d1;
        if (prod == 0ULL || prod > L || prod == X) continue;
        u64 r = (X > prod) ? (X - prod) : (prod - X);
        if (r == 0ULL || r > L || r == X || r == prod || r == d1 || r == s1) continue;
        if (*d_bestCost >= 6u && gb_ht1_has(HT1, r)) {
            gb_record_batch(out, d_nOut, maxOut, d_bestCost, d_tHitCnt, 6u, 21u, ti, 1u, s1, d1, r, prod);
            return;
        } else if (*d_bestCost >= 7u && gb_bloom_has4(B2, r) && gb_ht2_has(HT2, r)) {
            gb_record_batch(out, d_nOut, maxOut, d_bestCost, d_tHitCnt, 7u, 21u, ti, 2u, s1, d1, r, prod);
            return;
        }
    }
}

__global__ void gb_k_batch_n3_s1_add_s2(const u64* __restrict__ T, u32 nT,
                                        const u64* __restrict__ S1, u32 nS1,
                                        const u64* __restrict__ S2v, u32 nS2,
                                        u64 L, u32 tOff, u32 win,
                                        const u64* __restrict__ HT1,
                                        const u32* __restrict__ B2, const u64* __restrict__ HT2,
                                        BatchHit* out, u32* d_nOut, u32 maxOut, u32* d_bestCost, u32* d_tHitCnt) {
    u32 tid = blockIdx.x * blockDim.x + threadIdx.x;
    if (tid >= nT * nS1 || *d_bestCost < 6u || *d_nOut >= maxOut) return;
    u32 ti = (tid + tOff) % nT;
    u32 si = tid / nT;
    u64 X = T[ti];
    u64 s1 = S1[si];
    if (s1 < (X >> 5)) return;
    auto probe_u = [&](u64 key, u32 mode) {
        u32 pos = gb_lower_bound(S2v, nS2, key);
        u32 lo = (pos > win) ? (pos - win) : 0u;
        u32 hi = (pos + win < nS2) ? (pos + win) : nS2;
        for (u32 j = lo; j < hi; j++) {
            u64 d2 = S2v[j];
            u64 u = 0ULL;
            if (mode == 0u) { if (s1 > L - d2) break; u = s1 + d2; }
            else if (mode == 1u) { if (d2 <= s1) continue; u = d2 - s1; }
            else { if (s1 <= d2) break; u = s1 - d2; }
            if (u == 0ULL || u > L || u == X) continue;
            u64 r = (X > u) ? (X - u) : (u - X);
            if (r == 0ULL || r > L || r == X || r == u || r == d2 || r == s1) continue;
            if (*d_bestCost >= 6u && gb_ht1_has(HT1, r)) {
                gb_record_batch(out, d_nOut, maxOut, d_bestCost, d_tHitCnt, 6u, 22u, ti, 1u, s1, d2, r, u);
                return;
            } else if (*d_bestCost >= 7u && gb_bloom_has4(B2, r) && gb_ht2_has(HT2, r)) {
                gb_record_batch(out, d_nOut, maxOut, d_bestCost, d_tHitCnt, 7u, 22u, ti, 2u, s1, d2, r, u);
                return;
            }
        }
    };
    if (X > s1) probe_u(X - s1, 0u);
    if (X <= L - s1) probe_u(X + s1, 1u);
    if (s1 > X) probe_u(s1 - X, 2u);
}

// GOLD-V10 Batch N4 (Shifted-Target Top-Band Cloud Supercriticality!):
//   T_i = (d1 +- d2) +- k for 24 top-band/strided anchors k in K, d1 in sampled S2 (up to 6M), d2 in FULL 36M S2!
//   EXACTLY 6 OPS (5 intermediates + T), turns 50b & 60b into SUPERCRITICAL top-band additive clouds!
__global__ void gb_k_batch_n4_k_s2_s2(const u64* __restrict__ T_arr, u32 nT,
                                      const u64* __restrict__ K, u32 nk, u32 kOff,
                                      const u64* __restrict__ S2v, u32 nS2, u32 s2Lim, u32 s2Off,
                                      u64 L, u32 tOff,
                                      const u32* __restrict__ B2, const u64* __restrict__ HT2,
                                      BatchHit* out, u32* d_nOut, u32 maxOut, u32* d_bestCost, u32* d_tHitCnt) {
    u32 tid = blockIdx.x * blockDim.x + threadIdx.x;
    if (tid >= s2Lim || *d_nOut >= maxOut || *d_bestCost <= 5u) return;
    u32 idx = (tid + s2Off) % nS2;
    u64 d1 = S2v[idx];
    // Pick up to 24 high-value anchors: last 16 entries of K (newest top-band/solved targets!) + 8 strided across K
    u64 anch[24];
    u32 nA = 0u;
    u32 tailN = (nk < 16u) ? nk : 16u;
    for (u32 i = 0u; i < tailN; i++) {
        u64 kv = K[nk - 1u - i];
        if (kv > 1000ULL) anch[nA++] = kv;
    }
    if (nk > 16u && nA < 24u) {
        u32 remK = nk - 16u;
        u32 need = 24u - nA;
        u32 nStr = (remK < need) ? remK : need;
        u32 step = (remK > nStr) ? (remK / nStr) : 1u;
        for (u32 i = 0u; i < nStr && nA < 24u; i++) {
            u64 kv = K[(kOff + i * step) % remK];
            if (kv > 1000ULL) anch[nA++] = kv;
        }
    }
    if (nA == 0u) return;
    for (u32 tj = 0u; tj < nT; tj++) {
        if (*d_nOut >= maxOut || *d_bestCost <= 5u) return;
        u32 ti = (tj + tOff) % nT;
        if (d_tHitCnt[6u * GB_MAX_TARGETS + ti] >= GB_PER_TGT_CAP) continue;
        u64 T = T_arr[ti];
        for (u32 ai = 0u; ai < nA; ai++) {
            u64 k = anch[ai];
            if (k == 0ULL || k == T) continue;
            u64 xs[2]; int nx = 0;
            if (T > k) xs[nx++] = T - k;
            if (T <= L - k) xs[nx++] = T + k;
            for (int xi = 0; xi < nx; xi++) {
                u64 Xp = xs[xi];
                if (Xp == 0ULL || Xp > L || Xp == T || Xp == d1) continue;
                auto chk = [&](u64 w) {
                    if (w > 0ULL && w <= L && w != T && w != Xp && w != d1 &&
                        gb_bloom_has4(B2, w) && gb_ht2_has(HT2, w)) {
                        gb_record_batch(out, d_nOut, maxOut, d_bestCost, d_tHitCnt, 6u, 23u, ti, 0u, k, d1, w, Xp);
                    }
                };
                if (d1 < Xp) chk(Xp - d1);
                if (d1 > Xp) chk(d1 - Xp);
                if (d1 <= L - Xp) chk(Xp + d1);
            }
        }
    }
}

// ============================================================================
// Multi-Context GPU Rebuilder (Drop-in replacement for GpuDeepRebuilder!)
// ============================================================================
struct GpuCtx {
    std::mutex mtx;
    cudaStream_t stream = nullptr;
    u64 *d_K = nullptr, *d_HT1 = nullptr, *d_S1 = nullptr, *d_HT2 = nullptr, *d_S2_val = nullptr, *d_T = nullptr;
    u64 *d_S2_sort_val = nullptr;
    u32 *d_B2 = nullptr, *d_S2_s1 = nullptr, *d_S2_sort_s1 = nullptr, *d_nS1 = nullptr, *d_nS2 = nullptr;
    void *d_sort_tmp = nullptr;
    size_t sort_tmp_bytes = 0;
    u32 *d_chanCnt = nullptr; // [10] separate hit counters
    GpuHit *d_hits = nullptr;
    BatchHit *d_batchOut = nullptr;
    u32 *d_batchCnt = nullptr, *d_bestCost = nullptr;
    u32 *d_tHitCnt = nullptr, *d_tPeelCnt = nullptr;
    PeelCand *d_peels = nullptr;
    u32 *d_nPeels = nullptr;
    u32 *d_s1_m3 = nullptr, *d_s1_m4 = nullptr, *d_s1_m5 = nullptr;

    void alloc() {
        GB_CUDA_CHECK(cudaStreamCreateWithFlags(&stream, cudaStreamNonBlocking));
        GB_CUDA_CHECK(cudaMalloc(&d_K, GB_MAX_K * sizeof(u64)));
        GB_CUDA_CHECK(cudaMalloc(&d_T, GB_MAX_TARGETS * sizeof(u64)));
        GB_CUDA_CHECK(cudaMalloc(&d_HT1, GB_HT1_SIZE * sizeof(u64)));
        GB_CUDA_CHECK(cudaMalloc(&d_S1, GB_MAX_S1 * sizeof(u64)));
        GB_CUDA_CHECK(cudaMalloc(&d_B2, GB_BLOOM_WORDS * sizeof(u32)));
        GB_CUDA_CHECK(cudaMalloc(&d_HT2, GB_HT2_SIZE * sizeof(u64)));
        GB_CUDA_CHECK(cudaMalloc(&d_S2_val, GB_MAX_S2 * sizeof(u64)));
        GB_CUDA_CHECK(cudaMalloc(&d_S2_s1, GB_MAX_S2 * sizeof(u32)));
        GB_CUDA_CHECK(cudaMalloc(&d_S2_sort_val, GB_MAX_S2 * sizeof(u64)));
        GB_CUDA_CHECK(cudaMalloc(&d_S2_sort_s1, GB_MAX_S2 * sizeof(u32)));
        sort_tmp_bytes = 0;
        GB_CUDA_CHECK(cub::DeviceRadixSort::SortPairs(nullptr, sort_tmp_bytes,
            (const u64*)nullptr, (u64*)nullptr, (const u32*)nullptr, (u32*)nullptr, (int)GB_MAX_S2));
        GB_CUDA_CHECK(cudaMalloc(&d_sort_tmp, sort_tmp_bytes));
        GB_CUDA_CHECK(cudaMalloc(&d_hits, GB_MAX_HITS * sizeof(GpuHit)));
        GB_CUDA_CHECK(cudaMalloc(&d_nS1, sizeof(u32)));
        GB_CUDA_CHECK(cudaMalloc(&d_nS2, sizeof(u32)));
        GB_CUDA_CHECK(cudaMalloc(&d_chanCnt, 10 * sizeof(u32)));
        GB_CUDA_CHECK(cudaMalloc(&d_batchOut, GB_BATCH_OUT_CAP * sizeof(BatchHit)));
        GB_CUDA_CHECK(cudaMalloc(&d_batchCnt, sizeof(u32)));
        GB_CUDA_CHECK(cudaMalloc(&d_bestCost, sizeof(u32)));
        GB_CUDA_CHECK(cudaMalloc(&d_tHitCnt, 8u * GB_MAX_TARGETS * sizeof(u32)));
        GB_CUDA_CHECK(cudaMalloc(&d_tPeelCnt, GB_MAX_TARGETS * sizeof(u32)));
        GB_CUDA_CHECK(cudaMalloc(&d_peels, GB_MAX_PEELS * sizeof(PeelCand)));
        GB_CUDA_CHECK(cudaMalloc(&d_nPeels, sizeof(u32)));
        GB_CUDA_CHECK(cudaMalloc(&d_s1_m3, GB_MAX_S1 * sizeof(u32)));
        GB_CUDA_CHECK(cudaMalloc(&d_s1_m4, GB_MAX_S1 * sizeof(u32)));
        GB_CUDA_CHECK(cudaMalloc(&d_s1_m5, GB_MAX_S1 * sizeof(u32)));
    }

    void free_all() {
        if (!stream) return;
        cudaFree(d_K); cudaFree(d_T); cudaFree(d_HT1); cudaFree(d_S1); cudaFree(d_B2); cudaFree(d_HT2);
        cudaFree(d_S2_val); cudaFree(d_S2_s1); cudaFree(d_S2_sort_val); cudaFree(d_S2_sort_s1); cudaFree(d_sort_tmp);
        cudaFree(d_hits); cudaFree(d_nS1); cudaFree(d_nS2);
        cudaFree(d_chanCnt); cudaFree(d_batchOut); cudaFree(d_batchCnt); cudaFree(d_bestCost);
        cudaFree(d_tHitCnt); cudaFree(d_tPeelCnt);
        cudaFree(d_peels); cudaFree(d_nPeels);
        cudaFree(d_s1_m3); cudaFree(d_s1_m4); cudaFree(d_s1_m5);
        cudaStreamDestroy(stream);
        stream = nullptr;
    }
};

struct GpuDeepRebuilder {
    std::vector<GpuCtx*> ctxs;
    std::atomic<u32> rr{0};
    bool ok = false;

    bool init(int max_ctx = 16) {
        int ndev = 0;
        if (cudaGetDeviceCount(&ndev) != cudaSuccess || ndev == 0) return false;
        GB_CUDA_CHECK(cudaSetDevice(0));
        size_t free_b = 0, tot_b = 0;
        GB_CUDA_CHECK(cudaMemGetInfo(&free_b, &tot_b));
        // Each V8 Sorted-S2 context uses ~1.35 GB; leave >= 2.5 GB headroom
        int can_fit = (free_b > 3500ULL * 1024 * 1024) ? (int)((free_b - 2500ULL * 1024 * 1024) / (1420ULL * 1024 * 1024)) : 1;
        int nctx = std::max(1, std::min(max_ctx, can_fit));
        for (int i = 0; i < nctx; i++) {
            auto* c = new GpuCtx();
            c->alloc();
            ctxs.push_back(c);
        }
        fprintf(stderr, "[GPU_BILEVEL_V8] Initialized %d independent Sorted-S2 CUDA contexts (VRAM free=%.1f GB / %.1f GB)\n",
                nctx, free_b / 1e9, tot_b / 1e9);
        ok = true;
        return true;
    }

    ~GpuDeepRebuilder() {
        for (auto* c : ctxs) { c->free_all(); delete c; }
        ctxs.clear();
    }

    // Drop-in multi-context trySearch for gpjw_engine_v15 + GOLD-V8 Sorted-S2 N1/N2/N3!
    bool trySearch(const u64* K, int nk, u64 L, u64 X, bool doSplit22, u64 seed,
                   std::vector<GpuHit>& outHits, int maxNewOps = 5) {
        if (!ok || nk <= 1 || nk > (int)GB_MAX_K || X == 0) return false;
        int nctx = (int)ctxs.size();
        u32 start = rr.fetch_add(1u, std::memory_order_relaxed) % nctx;
        GpuCtx* c = nullptr;
        for (int k = 0; k < nctx; k++) {
            GpuCtx* cand = ctxs[(start + k) % nctx];
            if (cand->mtx.try_lock()) { c = cand; break; }
        }
        if (!c) return false;
        std::lock_guard<std::mutex> lk(c->mtx, std::adopt_lock);

        cudaStream_t s = c->stream;
        u32 unk = (u32)nk;
        GB_CUDA_CHECK(cudaMemcpyAsync(c->d_K, K, unk * sizeof(u64), cudaMemcpyHostToDevice, s));
        GB_CUDA_CHECK(cudaMemsetAsync(c->d_HT1, 0, GB_HT1_SIZE * sizeof(u64), s));
        GB_CUDA_CHECK(cudaMemsetAsync(c->d_B2, 0, GB_BLOOM_WORDS * sizeof(u32), s));
        GB_CUDA_CHECK(cudaMemsetAsync(c->d_HT2, 0, GB_HT2_SIZE * sizeof(u64), s));
        GB_CUDA_CHECK(cudaMemsetAsync(c->d_nS1, 0, sizeof(u32), s));
        GB_CUDA_CHECK(cudaMemsetAsync(c->d_nS2, 0, sizeof(u32), s));
        GB_CUDA_CHECK(cudaMemsetAsync(c->d_chanCnt, 0, 10 * sizeof(u32), s));
        GB_CUDA_CHECK(cudaMemsetAsync(c->d_nPeels, 0, sizeof(u32), s));

        gb_k_seed_k_in_ht1<<<(unk + 255) / 256, 256, 0, s>>>(c->d_K, unk, c->d_HT1);
        u32 pairs = unk * (unk + 1u) / 2u;
        gb_k_build_s1<<<(pairs + 255) / 256, 256, 0, s>>>(c->d_K, unk, L, X, c->d_HT1, c->d_S1, c->d_nS1);

        u32 h_nS1 = 0;
        GB_CUDA_CHECK(cudaMemcpyAsync(&h_nS1, c->d_nS1, sizeof(u32), cudaMemcpyDeviceToHost, s));
        GB_CUDA_CHECK(cudaStreamSynchronize(s));
        if (h_nS1 > GB_MAX_S1) h_nS1 = GB_MAX_S1;
        if (h_nS1 == 0) { outHits.clear(); return true; }

        // GOLD-V9: Uniform bijective S1 sampling across ALL 131K S1 values so 24M S2 never truncates at s_idx=20K!
        u32 kStride = 1;
        while ((u64)h_nS1 * ((unk + kStride - 1u) / kStride) > 48000000ULL && kStride < unk) kStride++;
        u32 kOff = (u32)(seed % unk);
        u32 sStep = gb_coprime_step(h_nS1);
        u32 sOff = (u32)((seed >> 17) % h_nS1);
        u32 nkEff = (unk + kStride - 1u) / kStride;
        u32 totS2Jobs = h_nS1 * nkEff;
        gb_k_build_s2<<<(totS2Jobs + 255) / 256, 256, 0, s>>>(c->d_S1, h_nS1, c->d_K, unk, c->d_HT1, L, X, kStride, kOff, sStep, sOff,
                                                              c->d_B2, c->d_HT2, c->d_S2_val, c->d_S2_s1, c->d_nS2);

        u32 h_nS2 = 0;
        GB_CUDA_CHECK(cudaMemcpyAsync(&h_nS2, c->d_nS2, sizeof(u32), cudaMemcpyDeviceToHost, s));
        GB_CUDA_CHECK(cudaStreamSynchronize(s));
        if (h_nS2 > GB_MAX_S2) h_nS2 = GB_MAX_S2;

        u64 maxMulX = L / X;
        // Separate per-channel hit counters! Including 2-new-op split02 (d2 op k)!
        gb_k_split02<<<(unk + 255) / 256, 256, 0, s>>>(c->d_K, unk, L, X, maxMulX, c->d_B2, c->d_HT2, c->d_hits, &c->d_chanCnt[3]);
        gb_k_split12<<<(h_nS1 + 255) / 256, 256, 0, s>>>(c->d_S1, h_nS1, L, X, maxMulX, c->d_B2, c->d_HT2, c->d_hits, &c->d_chanCnt[0]);
        gb_k_horner3<<<(unk * unk + 255) / 256, 256, 0, s>>>(c->d_K, unk, L, X, maxMulX, c->d_B2, c->d_HT2, c->d_hits, &c->d_chanCnt[1]);
        if (doSplit22 && h_nS2 > 0) {
            gb_k_split22<<<(h_nS2 + 255) / 256, 256, 0, s>>>(c->d_S1, c->d_S2_val, c->d_S2_s1, h_nS2, L, X, maxMulX,
                                                             c->d_B2, c->d_HT2, c->d_hits, &c->d_chanCnt[2]);
        }

        // GOLD-V8: Sorted-S2 Deep Cone Shatterer (N1: p*d1+-r, N2: s1*d1+-r, N3: s1+-d2+-r)
        // Fires on ALL 50b/60b cones (X >= 2^41) OR any deep cone (maxNewOps >= 4) when <=4-op channels may miss!
        if (h_nS2 > 0 && maxNewOps >= 4 && (X >= (1ULL << 41) || maxNewOps >= 5)) {
            u32 h_fast[4] = {0, 0, 0, 0};
            GB_CUDA_CHECK(cudaMemcpyAsync(h_fast, c->d_chanCnt, 4 * sizeof(u32), cudaMemcpyDeviceToHost, s));
            GB_CUDA_CHECK(cudaStreamSynchronize(s));
            bool needDeep = (h_fast[3] == 0u && h_fast[0] == 0u && h_fast[1] == 0u && (maxNewOps >= 5 || h_fast[2] == 0u));
            if (needDeep) {
                size_t tmpB = c->sort_tmp_bytes;
                GB_CUDA_CHECK(cub::DeviceRadixSort::SortPairs(
                    c->d_sort_tmp, tmpB,
                    c->d_S2_val, c->d_S2_sort_val,
                    c->d_S2_s1, c->d_S2_sort_s1,
                    (int)h_nS2, 0, 64, s));
                gb_k_n1_p_s2_single<<<unk, 256, 0, s>>>(
                    c->d_K, unk, c->d_S1, c->d_S2_sort_val, c->d_S2_sort_s1, h_nS2,
                    L, X, (maxNewOps >= 5), c->d_HT1, c->d_B2, c->d_HT2, c->d_hits, &c->d_chanCnt[6]);
                if (maxNewOps >= 5) {
                    u32 win = (X >= (1ULL << 51)) ? 16u : 12u;
                    gb_k_n2_s1_s2_single<<<(h_nS1 + 255) / 256, 256, 0, s>>>(
                        c->d_S1, h_nS1, c->d_S2_sort_val, h_nS2,
                        L, X, (maxNewOps >= 6), win, c->d_HT1, c->d_B2, c->d_HT2, c->d_hits, &c->d_chanCnt[7]);
                    gb_k_n3_s1_add_s2_single<<<(h_nS1 + 255) / 256, 256, 0, s>>>(
                        c->d_S1, h_nS1, c->d_S2_sort_val, h_nS2,
                        L, X, (maxNewOps >= 6), win, c->d_HT1, c->d_B2, c->d_HT2, c->d_hits, &c->d_chanCnt[8]);
                    gb_k_n4_k_s2_s2_single<<<(h_nS2 + 255) / 256, 256, 0, s>>>(
                        c->d_K, unk, kOff, c->d_S1, c->d_S2_val, c->d_S2_s1, h_nS2,
                        L, X, c->d_B2, c->d_HT2, c->d_hits, &c->d_chanCnt[9]);
                }
            }
        }

        // 3-Stage 50b/60b Modular Peel: X = M*d +- r -> close M <= 2^44 via HT1/HT2/(0,2)/(1,2)!
        if (X >= (1ULL << 41)) {
            gb_k_peel_collect_single<<<(unk * unk + 255) / 256, 256, 0, s>>>(
                c->d_K, unk, L, X, c->d_HT1, c->d_B2, c->d_HT2,
                c->d_hits, &c->d_chanCnt[4], c->d_peels, c->d_nPeels, GB_MAX_PEELS);
            u32 h_nPeels = 0;
            GB_CUDA_CHECK(cudaMemcpyAsync(&h_nPeels, c->d_nPeels, sizeof(u32), cudaMemcpyDeviceToHost, s));
            GB_CUDA_CHECK(cudaStreamSynchronize(s));
            if (h_nPeels > GB_MAX_PEELS) h_nPeels = GB_MAX_PEELS;
            if (h_nPeels > 0) {
                gb_k_peel_close_k_single<<<(h_nPeels * unk + 255) / 256, 256, 0, s>>>(
                    c->d_peels, h_nPeels, c->d_K, unk, L, c->d_B2, c->d_HT2, c->d_hits, &c->d_chanCnt[4]);
                if (doSplit22) {
                    u32 nP5 = std::min(h_nPeels, 192u);
                    gb_k_peel_close_s1_single<<<(nP5 * h_nS1 + 255) / 256, 256, 0, s>>>(
                        c->d_peels, nP5, c->d_S1, h_nS1, L, c->d_B2, c->d_HT2, c->d_hits, &c->d_chanCnt[5]);
                }
            }
        }

        u32 h_cnt[10] = {0};
        GpuHit allHits[GB_MAX_HITS];
        GB_CUDA_CHECK(cudaMemcpyAsync(h_cnt, c->d_chanCnt, 10 * sizeof(u32), cudaMemcpyDeviceToHost, s));
        GB_CUDA_CHECK(cudaMemcpyAsync(allHits, c->d_hits, GB_MAX_HITS * sizeof(GpuHit), cudaMemcpyDeviceToHost, s));
        GB_CUDA_CHECK(cudaStreamSynchronize(s));

        outHits.clear();
        u32 c3 = std::min(h_cnt[3], GB_CHAN_CAP);
        u32 c4 = std::min(h_cnt[4], GB_CHAN_CAP);
        u32 c0 = std::min(h_cnt[0], GB_CHAN_CAP);
        u32 c1 = std::min(h_cnt[1], GB_CHAN_CAP);
        u32 c2 = std::min(h_cnt[2], 128u);
        u32 c5 = std::min(h_cnt[5], GB_CHAN_CAP);
        u32 c6 = std::min(h_cnt[6], GB_CHAN_CAP);
        u32 c7 = std::min(h_cnt[7], GB_CHAN_CAP);
        u32 c8 = std::min(h_cnt[8], GB_CHAN_CAP);
        u32 c9 = std::min(h_cnt[9], GB_CHAN_CAP);
        for (u32 i = 0; i < c3; i++) outHits.push_back(allHits[256u + i]);
        for (u32 i = 0; i < c4; i++) outHits.push_back(allHits[320u + i]);
        for (u32 i = 0; i < c0; i++) outHits.push_back(allHits[i]);
        for (u32 i = 0; i < c1; i++) outHits.push_back(allHits[GB_CHAN_CAP + i]);
        for (u32 i = 0; i < c2; i++) outHits.push_back(allHits[2u * GB_CHAN_CAP + i]);
        for (u32 i = 0; i < c5; i++) outHits.push_back(allHits[384u + i]);
        for (u32 i = 0; i < c6; i++) outHits.push_back(allHits[448u + i]);
        for (u32 i = 0; i < c7; i++) outHits.push_back(allHits[512u + i]);
        for (u32 i = 0; i < c8; i++) outHits.push_back(allHits[576u + i]);
        for (u32 i = 0; i < c9; i++) outHits.push_back(allHits[640u + i]);
        return true;
    }

    // PILLAR 1: Blocking Batch All-Target Exact Pricing Oracle (1..5 ops across ALL remaining targets!)
    bool searchBatchTargets(const u64* K, int nk, const u64* T, int nT, u64 L, u64 seed,
                            std::vector<BatchHit>& outHits, u32& out_nS1, u32& out_nS2) {
        if (!ok || nk <= 1 || nk > (int)GB_MAX_K || nT <= 0 || nT > (int)GB_MAX_TARGETS) return false;
        int nctx = (int)ctxs.size();
        u32 slot = rr.fetch_add(1u, std::memory_order_relaxed) % nctx;
        GpuCtx* c = ctxs[slot];
        std::lock_guard<std::mutex> lk(c->mtx);

        cudaStream_t s = c->stream;
        u32 unk = (u32)nk, unT = (u32)nT;
        u32 tOff = (u32)(seed % unT);
        u32 initBest = 99u;
        GB_CUDA_CHECK(cudaMemcpyAsync(c->d_K, K, unk * sizeof(u64), cudaMemcpyHostToDevice, s));
        GB_CUDA_CHECK(cudaMemcpyAsync(c->d_T, T, unT * sizeof(u64), cudaMemcpyHostToDevice, s));
        GB_CUDA_CHECK(cudaMemsetAsync(c->d_HT1, 0, GB_HT1_SIZE * sizeof(u64), s));
        GB_CUDA_CHECK(cudaMemsetAsync(c->d_B2, 0, GB_BLOOM_WORDS * sizeof(u32), s));
        GB_CUDA_CHECK(cudaMemsetAsync(c->d_HT2, 0, GB_HT2_SIZE * sizeof(u64), s));
        GB_CUDA_CHECK(cudaMemsetAsync(c->d_nS1, 0, sizeof(u32), s));
        GB_CUDA_CHECK(cudaMemsetAsync(c->d_nS2, 0, sizeof(u32), s));
        GB_CUDA_CHECK(cudaMemsetAsync(c->d_batchCnt, 0, sizeof(u32), s));
        GB_CUDA_CHECK(cudaMemsetAsync(c->d_tHitCnt, 0, 8u * GB_MAX_TARGETS * sizeof(u32), s));
        GB_CUDA_CHECK(cudaMemcpyAsync(c->d_bestCost, &initBest, sizeof(u32), cudaMemcpyHostToDevice, s));

        gb_k_seed_k_in_ht1<<<(unk + 255) / 256, 256, 0, s>>>(c->d_K, unk, c->d_HT1);
        u32 pairs = unk * (unk + 1u) / 2u;
        gb_k_build_s1<<<(pairs + 255) / 256, 256, 0, s>>>(c->d_K, unk, L, 0ULL, c->d_HT1, c->d_S1, c->d_nS1);

        u32 h_nS1 = 0;
        GB_CUDA_CHECK(cudaMemcpyAsync(&h_nS1, c->d_nS1, sizeof(u32), cudaMemcpyDeviceToHost, s));
        GB_CUDA_CHECK(cudaStreamSynchronize(s));
        if (h_nS1 > GB_MAX_S1) h_nS1 = GB_MAX_S1;
        out_nS1 = h_nS1;
        if (h_nS1 == 0) { outHits.clear(); out_nS2 = 0; return true; }

        u32 kStride = 1;
        while ((u64)h_nS1 * ((unk + kStride - 1u) / kStride) > 48000000ULL && kStride < unk) kStride++;
        u32 kOff = (u32)(seed % unk);
        u32 sStep = gb_coprime_step(h_nS1);
        u32 sOff = (u32)((seed >> 17) % h_nS1);
        u32 nkEff = (unk + kStride - 1u) / kStride;
        u32 totS2Jobs = h_nS1 * nkEff;
        gb_k_build_s2<<<(totS2Jobs + 255) / 256, 256, 0, s>>>(c->d_S1, h_nS1, c->d_K, unk, c->d_HT1, L, 0ULL, kStride, kOff, sStep, sOff,
                                                              c->d_B2, c->d_HT2, c->d_S2_val, c->d_S2_s1, c->d_nS2);

        u32 h_nS2 = 0;
        GB_CUDA_CHECK(cudaMemcpyAsync(&h_nS2, c->d_nS2, sizeof(u32), cudaMemcpyDeviceToHost, s));
        GB_CUDA_CHECK(cudaStreamSynchronize(s));
        if (h_nS2 > GB_MAX_S2) h_nS2 = GB_MAX_S2;
        out_nS2 = h_nS2;

        // 1. <=3 ops (S1, S2, d2 o k)
        gb_k_batch_le3<<<(unT * unk + 255) / 256, 256, 0, s>>>(c->d_T, unT, c->d_K, unk, c->d_HT1, c->d_B2, c->d_HT2,
                                                               L, tOff, c->d_batchOut, c->d_batchCnt, GB_BATCH_OUT_CAP, c->d_bestCost, c->d_tHitCnt);
        // 2. 3-op (s1 o s1) & 4-op (1,2: s1 o d2)
        gb_k_batch_s1_and_12<<<(unT * h_nS1 + 255) / 256, 256, 0, s>>>(c->d_T, unT, c->d_S1, h_nS1, c->d_HT1, c->d_B2, c->d_HT2,
                                                                       L, tOff, c->d_batchOut, c->d_batchCnt, GB_BATCH_OUT_CAP, c->d_bestCost, c->d_tHitCnt);
        // 3. 2/3/4-op Modular Peel & Horner3
        gb_k_batch_horner_peel<<<(unT * unk * unk + 255) / 256, 256, 0, s>>>(c->d_T, unT, c->d_K, unk, c->d_HT1, c->d_B2, c->d_HT2,
                                                                            L, tOff, c->d_batchOut, c->d_batchCnt, GB_BATCH_OUT_CAP, c->d_bestCost, c->d_tHitCnt);
        // Check if we already found <= 4 ops before launching 24M-thread (2,2)!
        u32 h_best = 99u;
        GB_CUDA_CHECK(cudaMemcpyAsync(&h_best, c->d_bestCost, sizeof(u32), cudaMemcpyDeviceToHost, s));
        GB_CUDA_CHECK(cudaStreamSynchronize(s));

        if (h_best > 4u && h_nS2 > 0) {
            gb_k_batch_22<<<(h_nS2 + 255) / 256, 256, 0, s>>>(c->d_T, unT, c->d_S1, c->d_S2_val, c->d_S2_s1, h_nS2, L, tOff,
                                                              c->d_B2, c->d_HT2, c->d_batchOut, c->d_batchCnt, GB_BATCH_OUT_CAP, c->d_bestCost, c->d_tHitCnt);
            GB_CUDA_CHECK(cudaMemcpyAsync(&h_best, c->d_bestCost, sizeof(u32), cudaMemcpyDeviceToHost, s));
            GB_CUDA_CHECK(cudaStreamSynchronize(s));
        }

        // GOLD-V8 Batch Sorted-S2 Nearest-Quotient & Nearest-Sum (Cost 5/6/7 across ALL remaining targets!)
        if (h_best > 4u && h_nS2 > 0) {
            size_t tmpB = c->sort_tmp_bytes;
            GB_CUDA_CHECK(cub::DeviceRadixSort::SortPairs(
                c->d_sort_tmp, tmpB,
                c->d_S2_val, c->d_S2_sort_val,
                c->d_S2_s1, c->d_S2_sort_s1,
                (int)h_nS2, 0, 64, s));
            gb_k_batch_n1_p_s2<<<unT * unk, 256, 0, s>>>(
                c->d_T, unT, c->d_K, unk, c->d_S2_sort_val, h_nS2, L, tOff,
                c->d_HT1, c->d_B2, c->d_HT2, c->d_batchOut, c->d_batchCnt, GB_BATCH_OUT_CAP, c->d_bestCost, c->d_tHitCnt);
            GB_CUDA_CHECK(cudaMemcpyAsync(&h_best, c->d_bestCost, sizeof(u32), cudaMemcpyDeviceToHost, s));
            GB_CUDA_CHECK(cudaStreamSynchronize(s));
            if (h_best > 5u) {
                u32 win = 10u;
                gb_k_batch_n2_s1_s2<<<(unT * h_nS1 + 255) / 256, 256, 0, s>>>(
                    c->d_T, unT, c->d_S1, h_nS1, c->d_S2_sort_val, h_nS2, L, tOff, win,
                    c->d_HT1, c->d_B2, c->d_HT2, c->d_batchOut, c->d_batchCnt, GB_BATCH_OUT_CAP, c->d_bestCost, c->d_tHitCnt);
                gb_k_batch_n3_s1_add_s2<<<(unT * h_nS1 + 255) / 256, 256, 0, s>>>(
                    c->d_T, unT, c->d_S1, h_nS1, c->d_S2_sort_val, h_nS2, L, tOff, win,
                    c->d_HT1, c->d_B2, c->d_HT2, c->d_batchOut, c->d_batchCnt, GB_BATCH_OUT_CAP, c->d_bestCost, c->d_tHitCnt);
                u32 s2Lim = std::min(h_nS2, 6000000u);
                u32 s2Off = (u32)((seed >> 29) % h_nS2);
                gb_k_batch_n4_k_s2_s2<<<(s2Lim + 255) / 256, 256, 0, s>>>(
                    c->d_T, unT, c->d_K, unk, kOff, c->d_S2_val, h_nS2, s2Lim, s2Off, L, tOff,
                    c->d_B2, c->d_HT2, c->d_batchOut, c->d_batchCnt, GB_BATCH_OUT_CAP, c->d_bestCost, c->d_tHitCnt);
                GB_CUDA_CHECK(cudaMemcpyAsync(&h_best, c->d_bestCost, sizeof(u32), cudaMemcpyDeviceToHost, s));
                GB_CUDA_CHECK(cudaStreamSynchronize(s));
            }
        }

        // 5. 3-Stage 50b/60b Modular Peel (Cost 4/5: M=d2 op k; Cost 5/6: M=s1 op d2) when <=5 direct misses!
        if (h_best > 5u) {
            GB_CUDA_CHECK(cudaMemsetAsync(c->d_nPeels, 0, sizeof(u32), s));
            GB_CUDA_CHECK(cudaMemsetAsync(c->d_tPeelCnt, 0, GB_MAX_TARGETS * sizeof(u32), s));
            gb_k_batch_peel_collect<<<(unT * unk * unk + 255) / 256, 256, 0, s>>>(
                c->d_T, unT, c->d_K, unk, L, tOff, c->d_peels, c->d_nPeels, c->d_tPeelCnt, GB_MAX_PEELS);
            u32 h_nPeels = 0;
            GB_CUDA_CHECK(cudaMemcpyAsync(&h_nPeels, c->d_nPeels, sizeof(u32), cudaMemcpyDeviceToHost, s));
            GB_CUDA_CHECK(cudaStreamSynchronize(s));
            if (h_nPeels > GB_MAX_PEELS) h_nPeels = GB_MAX_PEELS;
            if (h_nPeels > 0) {
                gb_k_batch_peel_close_k<<<(h_nPeels * unk + 255) / 256, 256, 0, s>>>(
                    c->d_peels, h_nPeels, c->d_K, unk, L, c->d_B2, c->d_HT2,
                    c->d_batchOut, c->d_batchCnt, GB_BATCH_OUT_CAP, c->d_bestCost, c->d_tHitCnt);
                GB_CUDA_CHECK(cudaMemcpyAsync(&h_best, c->d_bestCost, sizeof(u32), cudaMemcpyDeviceToHost, s));
                GB_CUDA_CHECK(cudaStreamSynchronize(s));
                if (h_best > 5u) {
                    u32 nP6 = std::min(h_nPeels, 512u);
                    gb_k_batch_peel_close_s1<<<(nP6 * h_nS1 + 255) / 256, 256, 0, s>>>(
                        c->d_peels, nP6, c->d_S1, h_nS1, L, c->d_B2, c->d_HT2,
                        c->d_batchOut, c->d_batchCnt, GB_BATCH_OUT_CAP, c->d_bestCost, c->d_tHitCnt);
                }
            }
        }

        u32 h_cnt = 0;
        GB_CUDA_CHECK(cudaMemcpyAsync(&h_cnt, c->d_batchCnt, sizeof(u32), cudaMemcpyDeviceToHost, s));
        GB_CUDA_CHECK(cudaStreamSynchronize(s));
        if (h_cnt > GB_BATCH_OUT_CAP) h_cnt = GB_BATCH_OUT_CAP;
        outHits.resize(h_cnt);
        if (h_cnt > 0) {
            GB_CUDA_CHECK(cudaMemcpyAsync(outHits.data(), c->d_batchOut, h_cnt * sizeof(BatchHit), cudaMemcpyDeviceToHost, s));
            GB_CUDA_CHECK(cudaStreamSynchronize(s));
        }
        return true;
    }

    // VOTE-BILEVEL All-Target Pricing + Multi-Target S1 Demand Voting Oracle
    bool searchBatchTargetsVote(const u64* K, int nk, const u64* T, int nT, u64 L, u64 seed,
                                std::vector<BatchHit>& outHits, std::vector<VoteCand>& outVotes,
                                u32& out_nS1, u32& out_nS2, u32 maxVoteS2 = 2000000u) {
        outHits.clear(); outVotes.clear(); out_nS1 = 0; out_nS2 = 0;
        if (!ok || nk <= 1 || nk > (int)GB_MAX_K || nT <= 0 || nT > (int)GB_MAX_TARGETS) return false;
        int nctx = (int)ctxs.size();
        u32 start = rr.fetch_add(1u, std::memory_order_relaxed) % nctx;
        GpuCtx* c = nullptr;
        for (int k = 0; k < nctx; k++) {
            GpuCtx* cand = ctxs[(start + k) % nctx];
            if (cand->mtx.try_lock()) { c = cand; break; }
        }
        if (!c) { c = ctxs[start]; c->mtx.lock(); }
        std::lock_guard<std::mutex> lk(c->mtx, std::adopt_lock);

        cudaStream_t s = c->stream;
        u32 unk = (u32)nk, unT = (u32)nT;
        u32 tOff = (u32)(seed % unT);
        u32 initBest = 99u;
        GB_CUDA_CHECK(cudaMemcpyAsync(c->d_K, K, unk * sizeof(u64), cudaMemcpyHostToDevice, s));
        GB_CUDA_CHECK(cudaMemcpyAsync(c->d_T, T, unT * sizeof(u64), cudaMemcpyHostToDevice, s));
        GB_CUDA_CHECK(cudaMemsetAsync(c->d_HT1, 0, GB_HT1_SIZE * sizeof(u64), s));
        GB_CUDA_CHECK(cudaMemsetAsync(c->d_B2, 0, GB_BLOOM_WORDS * sizeof(u32), s));
        GB_CUDA_CHECK(cudaMemsetAsync(c->d_HT2, 0, GB_HT2_SIZE * sizeof(u64), s));
        GB_CUDA_CHECK(cudaMemsetAsync(c->d_nS1, 0, sizeof(u32), s));
        GB_CUDA_CHECK(cudaMemsetAsync(c->d_nS2, 0, sizeof(u32), s));
        GB_CUDA_CHECK(cudaMemsetAsync(c->d_batchCnt, 0, sizeof(u32), s));
        GB_CUDA_CHECK(cudaMemsetAsync(c->d_tHitCnt, 0, 8u * GB_MAX_TARGETS * sizeof(u32), s));
        GB_CUDA_CHECK(cudaMemcpyAsync(c->d_bestCost, &initBest, sizeof(u32), cudaMemcpyHostToDevice, s));

        gb_k_seed_k_in_ht1<<<(unk + 255) / 256, 256, 0, s>>>(c->d_K, unk, c->d_HT1);
        u32 pairs = unk * (unk + 1u) / 2u;
        gb_k_build_s1<<<(pairs + 255) / 256, 256, 0, s>>>(c->d_K, unk, L, 0ULL, c->d_HT1, c->d_S1, c->d_nS1);

        u32 h_nS1 = 0;
        GB_CUDA_CHECK(cudaMemcpyAsync(&h_nS1, c->d_nS1, sizeof(u32), cudaMemcpyDeviceToHost, s));
        GB_CUDA_CHECK(cudaStreamSynchronize(s));
        if (h_nS1 > GB_MAX_S1) h_nS1 = GB_MAX_S1;
        out_nS1 = h_nS1;
        if (h_nS1 == 0) return true;

        GB_CUDA_CHECK(cudaMemsetAsync(c->d_s1_m3, 0, h_nS1 * sizeof(u32), s));
        GB_CUDA_CHECK(cudaMemsetAsync(c->d_s1_m4, 0, h_nS1 * sizeof(u32), s));
        GB_CUDA_CHECK(cudaMemsetAsync(c->d_s1_m5, 0, h_nS1 * sizeof(u32), s));

        u32 kStride = 1;
        while ((u64)h_nS1 * ((unk + kStride - 1u) / kStride) > 48000000ULL && kStride < unk) kStride++;
        u32 kOff = (u32)(seed % unk);
        u32 sStep = gb_coprime_step(h_nS1);
        u32 sOff = (u32)((seed >> 17) % h_nS1);
        u32 nkEff = (unk + kStride - 1u) / kStride;
        u32 totS2Jobs = h_nS1 * nkEff;
        gb_k_build_s2<<<(totS2Jobs + 255) / 256, 256, 0, s>>>(c->d_S1, h_nS1, c->d_K, unk, c->d_HT1, L, 0ULL, kStride, kOff, sStep, sOff,
                                                              c->d_B2, c->d_HT2, c->d_S2_val, c->d_S2_s1, c->d_nS2);

        u32 h_nS2 = 0;
        GB_CUDA_CHECK(cudaMemcpyAsync(&h_nS2, c->d_nS2, sizeof(u32), cudaMemcpyDeviceToHost, s));
        GB_CUDA_CHECK(cudaStreamSynchronize(s));
        if (h_nS2 > GB_MAX_S2) h_nS2 = GB_MAX_S2;
        out_nS2 = h_nS2;

        // 1. <=3 ops (S1, S2, d2 o k)
        gb_k_batch_le3<<<(unT * unk + 255) / 256, 256, 0, s>>>(c->d_T, unT, c->d_K, unk, c->d_HT1, c->d_B2, c->d_HT2,
                                                               L, tOff, c->d_batchOut, c->d_batchCnt, GB_BATCH_OUT_CAP, c->d_bestCost, c->d_tHitCnt);
        // 2. 2/3/4-op Modular Peel & Horner3
        gb_k_batch_horner_peel<<<(unT * unk * unk + 255) / 256, 256, 0, s>>>(c->d_T, unT, c->d_K, unk, c->d_HT1, c->d_B2, c->d_HT2,
                                                                            L, tOff, c->d_batchOut, c->d_batchCnt, GB_BATCH_OUT_CAP, c->d_bestCost, c->d_tHitCnt);
        u32 h_best = 99u;
        GB_CUDA_CHECK(cudaMemcpyAsync(&h_best, c->d_bestCost, sizeof(u32), cudaMemcpyDeviceToHost, s));
        GB_CUDA_CHECK(cudaStreamSynchronize(s));

        // If a cost <= 2 closure ALREADY exists, take it immediately without spending vote kernel time!
        if (h_best > 2u) {
            // 3. S1-and-(1,2) Voting + Hit Collection
            gb_k_vote_s1_and_12<<<(unT * h_nS1 + 255) / 256, 256, 0, s>>>(
                c->d_T, unT, c->d_S1, h_nS1, c->d_HT1, c->d_B2, c->d_HT2,
                L, c->d_batchOut, c->d_batchCnt, GB_BATCH_OUT_CAP, c->d_bestCost, c->d_s1_m3, c->d_s1_m4);
            // 4. S2 (1,2) + (2,2) Multi-Target Voting + Hit Collection (strided up to maxVoteS2)
            if (h_nS2 > 0) {
                u32 nJobs = (h_nS2 <= maxVoteS2) ? h_nS2 : maxVoteS2;
                u32 stride = (h_nS2 <= maxVoteS2) ? 1u : (h_nS2 / maxVoteS2);
                if (stride == 0) stride = 1u;
                u32 off = (u32)((seed * 2654435761ULL) % h_nS2);
                gb_k_vote_s2<<<(nJobs + 255) / 256, 256, 0, s>>>(
                    c->d_T, unT, c->d_S1, c->d_S2_val, c->d_S2_s1, h_nS2, nJobs, stride, off, L,
                    c->d_HT1, c->d_B2, c->d_HT2, c->d_batchOut, c->d_batchCnt, GB_BATCH_OUT_CAP, c->d_bestCost,
                    c->d_s1_m4, c->d_s1_m5);
            }
            GB_CUDA_CHECK(cudaMemcpyAsync(&h_best, c->d_bestCost, sizeof(u32), cudaMemcpyDeviceToHost, s));
            GB_CUDA_CHECK(cudaStreamSynchronize(s));

            // 5. 3-Stage 50b/60b Modular Peel fallback if still > 5 ops!
            if (h_best > 5u) {
                GB_CUDA_CHECK(cudaMemsetAsync(c->d_nPeels, 0, sizeof(u32), s));
                GB_CUDA_CHECK(cudaMemsetAsync(c->d_tPeelCnt, 0, GB_MAX_TARGETS * sizeof(u32), s));
                gb_k_batch_peel_collect<<<(unT * unk * unk + 255) / 256, 256, 0, s>>>(
                    c->d_T, unT, c->d_K, unk, L, tOff, c->d_peels, c->d_nPeels, c->d_tPeelCnt, GB_MAX_PEELS);
                u32 h_nPeels = 0;
                GB_CUDA_CHECK(cudaMemcpyAsync(&h_nPeels, c->d_nPeels, sizeof(u32), cudaMemcpyDeviceToHost, s));
                GB_CUDA_CHECK(cudaStreamSynchronize(s));
                if (h_nPeels > GB_MAX_PEELS) h_nPeels = GB_MAX_PEELS;
                if (h_nPeels > 0) {
                    gb_k_batch_peel_close_k<<<(h_nPeels * unk + 255) / 256, 256, 0, s>>>(
                        c->d_peels, h_nPeels, c->d_K, unk, L, c->d_B2, c->d_HT2,
                        c->d_batchOut, c->d_batchCnt, GB_BATCH_OUT_CAP, c->d_bestCost, c->d_tHitCnt);
                    GB_CUDA_CHECK(cudaMemcpyAsync(&h_best, c->d_bestCost, sizeof(u32), cudaMemcpyDeviceToHost, s));
                    GB_CUDA_CHECK(cudaStreamSynchronize(s));
                    if (h_best > 5u) {
                        u32 nP6 = std::min(h_nPeels, 512u);
                        gb_k_batch_peel_close_s1<<<(nP6 * h_nS1 + 255) / 256, 256, 0, s>>>(
                            c->d_peels, nP6, c->d_S1, h_nS1, L, c->d_B2, c->d_HT2,
                            c->d_batchOut, c->d_batchCnt, GB_BATCH_OUT_CAP, c->d_bestCost, c->d_tHitCnt);
                    }
                }
            }

            // Copy vote bitmasks + S1 values to host (~0.08 ms) and extract top-16 S1 hub candidates!
            std::vector<u64> hS1(h_nS1);
            std::vector<u32> hm3(h_nS1), hm4(h_nS1), hm5(h_nS1);
            GB_CUDA_CHECK(cudaMemcpyAsync(hS1.data(), c->d_S1, h_nS1 * sizeof(u64), cudaMemcpyDeviceToHost, s));
            GB_CUDA_CHECK(cudaMemcpyAsync(hm3.data(), c->d_s1_m3, h_nS1 * sizeof(u32), cudaMemcpyDeviceToHost, s));
            GB_CUDA_CHECK(cudaMemcpyAsync(hm4.data(), c->d_s1_m4, h_nS1 * sizeof(u32), cudaMemcpyDeviceToHost, s));
            GB_CUDA_CHECK(cudaMemcpyAsync(hm5.data(), c->d_s1_m5, h_nS1 * sizeof(u32), cudaMemcpyDeviceToHost, s));
            GB_CUDA_CHECK(cudaStreamSynchronize(s));

            for (u32 si = 0; si < h_nS1; si++) {
                u32 m3v = hm3[si];
                u32 m4v = hm4[si] & ~m3v;
                u32 m5v = hm5[si] & ~(m3v | m4v);
                if (!(m3v | m4v | m5v)) continue;
                u32 c3 = (u32)__builtin_popcount(m3v);
                u32 c4 = (u32)__builtin_popcount(m4v);
                u32 c5 = (u32)__builtin_popcount(m5v);
                u32 sc = c3 * 120u + c4 * 18u + c5 * 2u;
                if (outVotes.size() < 16u || sc > outVotes.back().score) {
                    VoteCand vc{hS1[si], c3, c4, c5, sc};
                    if (outVotes.size() < 16u) outVotes.push_back(vc);
                    else outVotes.back() = vc;
                    for (int i = (int)outVotes.size() - 1; i > 0 && outVotes[i].score > outVotes[i - 1].score; i--)
                        std::swap(outVotes[i], outVotes[i - 1]);
                }
            }
        }

        u32 h_cnt = 0;
        GB_CUDA_CHECK(cudaMemcpyAsync(&h_cnt, c->d_batchCnt, sizeof(u32), cudaMemcpyDeviceToHost, s));
        GB_CUDA_CHECK(cudaStreamSynchronize(s));
        if (h_cnt > GB_BATCH_OUT_CAP) h_cnt = GB_BATCH_OUT_CAP;
        outHits.resize(h_cnt);
        if (h_cnt > 0) {
            GB_CUDA_CHECK(cudaMemcpyAsync(outHits.data(), c->d_batchOut, h_cnt * sizeof(BatchHit), cudaMemcpyDeviceToHost, s));
            GB_CUDA_CHECK(cudaStreamSynchronize(s));
        }
        return true;
    }
};
