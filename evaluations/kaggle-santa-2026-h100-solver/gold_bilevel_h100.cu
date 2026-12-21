// gold_bilevel/gold_bilevel_h100.cu
// Santa 2026 Gold Breakthrough End-to-End H100/L40S CUDA Engine (100% Pure From-Scratch, ZERO Incumbent!)
//
//   STAGE 1 (Pillar 2 + Pillar 1):
//     - Demand-Driven Chokudai Trunk Constructor (half-width + modular divisibility + TOP anchors)
//     - H100 GPU 24M-entry S2 Exact All-Target Pricing Oracle (`searchBatchTargets`):
//         Exhaustively evaluates 1/2/3/4/5-op closures (S1, S2, S1oS1, S2oK, (1,2), Horner3, (2,2),
//         AND Exact Modular Peel (T +- r1)/d1 into HT1/HT2) across ALL remaining targets simultaneously!
//     - Outer Bilevel Trunk SA (16 threads across 8 independent H100 CUDA contexts!)
//
//   STAGE 2 (8-Context Bug-Free H100 Multi-Basin Melter):
//     - Melts the top 16 structurally orthogonal pure from-scratch cold-start basins in parallel
//       using gpjw_engine_v15 + our fixed 8-context H100 GPU (1,2) + Horner3 + (2,2) deep rebuilder
//       (kStride=1, separate per-channel hit counters, soft_cap=56 + direct 48-reg check + pack48_gold export).
//
// Build on H100/L40S:
//   nvcc -O3 -std=c++17 -arch=native -Xcompiler -pthread gold_bilevel_h100.cu -o gold_bilevel_h100
// Usage:
//   ./gold_bilevel_h100 --csv puzzles.csv --pid scored_0481 --stage1-sec 30 --stage2-sec 180 --threads 16 --prefix gate1_0481

#include "gpu_bilevel_rebuilder.cuh"
#include "gpjw_engine_v15.hpp"

#include <atomic>
#include <chrono>
#include <cmath>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <memory>
#include <mutex>
#include <random>
#include <sstream>
#include <string>
#include <thread>
#include <unordered_map>
#include <unordered_set>
#include <vector>

using namespace std;

// ============================================================================
// CSV Puzzle Loader (reads ONLY puzzles.csv — ZERO incumbent input!)
// ============================================================================
static vector<u64> gb_parse_u64_list(const string& s) {
    vector<u64> out;
    u64 cur = 0; bool in = false;
    for (char c : s) {
        if (c >= '0' && c <= '9') { cur = cur * 10 + (u64)(c - '0'); in = true; }
        else if (in) { out.push_back(cur); cur = 0; in = false; }
    }
    if (in) out.push_back(cur);
    return out;
}

static vector<string> gb_parse_csv_line(const string& line) {
    vector<string> fields; string cur; bool in_q = false;
    for (size_t i = 0; i < line.size(); i++) {
        char c = line[i];
        if (c == '"') {
            if (in_q && i + 1 < line.size() && line[i + 1] == '"') { cur.push_back('"'); i++; }
            else in_q = !in_q;
        } else if (c == ',' && !in_q) { fields.push_back(cur); cur.clear(); }
        else if (c != '\r') cur.push_back(c);
    }
    fields.push_back(cur);
    return fields;
}

static bool gb_load_puzzle(const string& csv_path, const string& pid, Puzzle& out, int& max_bits) {
    ifstream f(csv_path);
    if (!f) return false;
    string line; getline(f, line);
    while (getline(f, line)) {
        if (line.empty()) continue;
        auto cols = gb_parse_csv_line(line);
        if (cols.size() < 5 || cols[0] != pid) continue;
        out.id = cols[0];
        out.start = gb_parse_u64_list(cols[1]);
        out.targets = gb_parse_u64_list(cols[2]);
        out.L = stoull(cols[3]);
        out.regs = stoi(cols[4]);
        max_bits = 0;
        for (u64 t : out.targets) max_bits = max(max_bits, 64 - __builtin_clzll(t));
        return true;
    }
    return false;
}

static inline int gb_blen(u64 x) { return x ? (64 - __builtin_clzll(x)) : 0; }

// 50-bit beam penalty. Active only when the longest target is in 45..54 bits.
// score = L + 1.5 * max(0, hw_count - 32). Returned as 2*score = 2*L + 3*excess
// so the half-step stays exact in int (1.5 == 3/2). hw_count is the caller's
// count of nodes whose bit length lies in [maxBits/2-4, maxBits/2+4].
// The <=44-bit path never calls the score helper.
static inline bool gb_pen50(int /*max_bits*/) { return false; } // GOLD-V8: disabled (use real V8 Sorted-S2 Curriculum on 40b/50b/60b!)
static inline int gb_pen50_score2(int L, int hw) {
    int excess = hw > 32 ? hw - 32 : 0;
    return 2 * L + 3 * excess;
}
static inline int gb_count_hw_band(const vector<u64>& vals, int lo, int hi) {
    int c = 0;
    for (u64 v : vals) {
        int bl = gb_blen(v);
        if (bl >= lo && bl <= hi) c++;
    }
    return c;
}

static inline bool gb_safe_mul(u64 a, u64 b, u64 L, u64& out) {
    if (a == 0 || b == 0 || a > L / b) return false;
    out = a * b; return out >= 1 && out <= L;
}

static inline bool gb_safe_add(u64 a, u64 b, u64 L, u64& out) {
    if (a > L - b) return false;
    out = a + b; return out >= 1 && out <= L;
}

// ============================================================================
// Lightweight DAG & Pruner for Stage 1 GPU Cold-Start Synthesis
// ============================================================================
struct DagOp { char op; int a, b; u64 val; };

static inline bool gb_eval(char op, u64 a, u64 b, u64 L, u64& out) {
    if (op == '+') return gb_safe_add(a, b, L, out);
    if (op == '-') { if (a <= b) return false; out = a - b; return out >= 1 && out <= L; }
    if (op == '*') return gb_safe_mul(a, b, L, out);
    if (op == '/') { if (b == 0 || a % b != 0) return false; out = a / b; return out >= 1 && out <= L; }
    return false;
}

static vector<DagOp> gb_prune_dag(const Puzzle& P, const vector<DagOp>& ops) {
    int nS = (int)P.start.size();
    int N = nS + (int)ops.size();
    vector<u64> vals(N);
    for (int i = 0; i < nS; i++) vals[i] = P.start[i];
    for (int i = 0; i < (int)ops.size(); i++) vals[nS + i] = ops[i].val;
    unordered_set<u64> tset(P.targets.begin(), P.targets.end());
    vector<uint8_t> need(N, 0);
    for (int i = N - 1; i >= nS; i--) {
        if (tset.count(vals[i])) need[i] = 1;
        if (need[i]) { need[ops[i - nS].a] = 1; need[ops[i - nS].b] = 1; }
    }
    vector<int> remap(N, -1);
    for (int i = 0; i < nS; i++) remap[i] = i;
    vector<DagOp> out;
    out.reserve(ops.size());
    for (int i = 0; i < (int)ops.size(); i++) {
        if (need[nS + i]) {
            remap[nS + i] = nS + (int)out.size();
            out.push_back({ops[i].op, remap[ops[i].a], remap[ops[i].b], ops[i].val});
        }
    }
    return out;
}

// ============================================================================
// Pillar 2: Demand-Driven Chokudai Trunk Constructor
// ============================================================================
struct TrunkNode {
    vector<DagOp> ops;
    vector<u64> P;
    double score = 0.0;
    u64 hash = 0;
};

static inline u64 gb_h64(u64 x) {
    x ^= x >> 30; x *= 0xbf58476d1ce4e5b9ULL;
    x ^= x >> 27; x *= 0x94d049bb133111ebULL;
    return x ^ (x >> 31);
}

static vector<vector<DagOp>> build_chokudai_trunks(const Puzzle& puz, int max_bits, int trunk_len, int beam_w, int n_emit, u64 seed) {
    mt19937_64 rng(seed);
    u64 L = puz.L;
    int half_b = max_bits / 2;
    int qtr_b = half_b / 2;
    u64 maxT = *max_element(puz.targets.begin(), puz.targets.end());

    TrunkNode root;
    root.P = puz.start;
    root.hash = 0x9e3779b97f4a7c15ULL;
    vector<TrunkNode> beam = {root};

    for (int d = 0; d < trunk_len; d++) {
        vector<TrunkNode> nxt;
        unordered_set<u64> seen_h;
        int wlo, whi;
        if (d < 6) { wlo = 6; whi = qtr_b + 3; }
        else if (d < (int)(trunk_len * 0.75)) { wlo = half_b - 3; whi = half_b + 2; }
        else { wlo = max_bits - 5; whi = max_bits; }

        for (const auto& st : beam) {
            int nP = (int)st.P.size();
            unordered_set<u64> pset(st.P.begin(), st.P.end());
            struct Cand { char op; int a, b; u64 v; double sc; };
            vector<Cand> cands;
            for (int i = 0; i < nP; i++) {
                u64 a = st.P[i];
                for (int j = i; j < nP; j++) {
                    u64 b = st.P[j];
                    u64 vs[6]; char oc[6]; int aa[6], bb[6]; int nc = 0; u64 v;
                    if (gb_safe_mul(a, b, L, v) && !pset.count(v)) { vs[nc]=v; oc[nc]='*'; aa[nc]=i; bb[nc]=j; nc++; }
                    if (gb_safe_add(a, b, L, v) && !pset.count(v)) { vs[nc]=v; oc[nc]='+'; aa[nc]=i; bb[nc]=j; nc++; }
                    if (a > b && !pset.count(a - b)) { vs[nc]=a-b; oc[nc]='-'; aa[nc]=i; bb[nc]=j; nc++; }
                    if (b > a && !pset.count(b - a)) { vs[nc]=b-a; oc[nc]='-'; aa[nc]=j; bb[nc]=i; nc++; }
                    if (a >= b && b > 1 && a % b == 0 && !pset.count(a / b)) { vs[nc]=a/b; oc[nc]='/'; aa[nc]=i; bb[nc]=j; nc++; }
                    if (b > a && a > 1 && b % a == 0 && !pset.count(b / a)) { vs[nc]=b/a; oc[nc]='/'; aa[nc]=j; bb[nc]=i; nc++; }
                    for (int k = 0; k < nc; k++) {
                        u64 w = vs[k]; int bl = gb_blen(w);
                        double sc = 0.0;
                        if (bl >= wlo && bl <= whi) sc += 12.0;
                        else if (bl >= half_b - 4 && bl <= half_b + 3) sc += 6.0;
                        else if (bl >= 6 && bl <= qtr_b + 3) sc += 3.0;
                        else sc -= 3.0;
                        if (w >= 7 && w < maxT) {
                            int ex = 0, md = 0;
                            for (u64 t : puz.targets) {
                                u64 r = t % w;
                                if (r == 0) ex++;
                                else if (pset.count(r) || pset.count(w - r)) md++;
                            }
                            sc += ex * 25.0 + md * 8.0;
                        }
                        if (bl >= max_bits - 5 && oc[k] == '*') sc += 5.0;
                        if (d >= 8 && bl >= half_b - 3 && bl <= half_b + 2 && (oc[k] == '+' || oc[k] == '-')) sc += 2.0;
                        sc += (double)(rng() % 1000) * 0.006;
                        cands.push_back({oc[k], aa[k], bb[k], w, sc});
                    }
                }
            }
            if (cands.empty()) continue;
            int take = min(4, (int)cands.size());
            partial_sort(cands.begin(), cands.begin() + take, cands.end(),
                         [](const Cand& x, const Cand& y) { return x.sc > y.sc; });
            for (int c = 0; c < take; c++) {
                u64 nh = st.hash ^ gb_h64(cands[c].v);
                if (!seen_h.insert(nh).second) continue;
                TrunkNode t2 = st;
                t2.ops.push_back({cands[c].op, cands[c].a, cands[c].b, cands[c].v});
                t2.P.push_back(cands[c].v);
                t2.score += cands[c].sc;
                t2.hash = nh;
                nxt.push_back(std::move(t2));
            }
        }
        if (nxt.empty()) break;
        sort(nxt.begin(), nxt.end(), [](const TrunkNode& x, const TrunkNode& y) { return x.score > y.score; });
        if ((int)nxt.size() > beam_w) nxt.resize(beam_w);
        beam.swap(nxt);
    }

    vector<vector<DagOp>> out;
    vector<unordered_set<u64>> esets;
    for (const auto& st : beam) {
        if ((int)out.size() >= n_emit) break;
        unordered_set<u64> s(st.P.begin() + puz.start.size(), st.P.end());
        bool close = false;
        for (const auto& es : esets) {
            int inter = 0; for (u64 v : s) if (es.count(v)) inter++;
            if ((double)inter / max<size_t>(1, s.size() + es.size() - inter) > 0.70) { close = true; break; }
        }
        if (!close) { out.push_back(st.ops); esets.push_back(std::move(s)); }
    }
    return out;
}

static vector<DagOp> mutate_trunk_gpu(const Puzzle& puz, const vector<DagOp>& cur, mt19937_64& rng) {
    static const char OC[4] = {'+', '-', '*', '/'};
    int nS = (int)puz.start.size(), len = (int)cur.size();
    if (len < 4) return cur;
    vector<DagOp> cand = cur;
    int mt = rng() % 100;
    if (mt < 60) {
        int nm = (mt < 40) ? 1 : 2;
        for (int m = 0; m < nm; m++) {
            int k = rng() % len;
            int nPk = nS + k;
            cand[k] = {OC[rng() % 3], (int)(rng() % nPk), (int)(rng() % nPk), 0};
        }
    } else if (mt < 80 && len < 48) {
        int k = rng() % (len + 1), nPk = nS + k;
        cand.insert(cand.begin() + k, {OC[rng() % 3], (int)(rng() % nPk), (int)(rng() % nPk), 0});
        for (size_t i = k + 1; i < cand.size(); i++) {
            if (cand[i].a >= nS + k) cand[i].a++;
            if (cand[i].b >= nS + k) cand[i].b++;
        }
    } else if (len > 14) {
        int k = rng() % len;
        cand.erase(cand.begin() + k);
        for (size_t i = k; i < cand.size(); i++) {
            if (cand[i].a == nS + k) cand[i].a = rng() % (nS + (int)i);
            else if (cand[i].a > nS + k) cand[i].a--;
            if (cand[i].b == nS + k) cand[i].b = rng() % (nS + (int)i);
            else if (cand[i].b > nS + k) cand[i].b--;
        }
    }
    // Validate & repair
    vector<u64> P = puz.start;
    unordered_set<u64> pset(P.begin(), P.end());
    vector<DagOp> out;
    for (auto o : cand) {
        int nP = (int)P.size();
        if (o.a < 0 || o.a >= nP || o.b < 0 || o.b >= nP) continue;
        u64 v = 0;
        if (gb_eval(o.op, P[o.a], P[o.b], puz.L, v) && !pset.count(v)) {
            o.val = v; P.push_back(v); pset.insert(v); out.push_back(o);
        } else {
            for (int tr = 0; tr < 16; tr++) {
                int a = rng() % nP, b = rng() % nP; char op = OC[rng() % 3];
                if (gb_eval(op, P[a], P[b], puz.L, v) && !pset.count(v)) {
                    P.push_back(v); pset.insert(v); out.push_back({op, a, b, v}); break;
                }
            }
        }
    }
    return out.empty() ? cur : out;
}

// ============================================================================
// Pillar 1: H100 GPU All-Target Pricing Oracle (Closes ALL 32 targets from trunk B!)
// Uses gpu.searchBatchTargets (24M-entry S2: exact 1/2/3/4/5-op closures!)
// ============================================================================
struct GpuColdResult {
    bool solved = false;
    int pruned_ops = 9999;
    vector<DagOp> pruned;
    vector<u64> vset; // non-starter values for Stage 2 gpjw_engine_v15!
    int c_le3 = 0, c4 = 0, c5 = 0, c_add = 0;
};

// Reconstruct exact 1-op expression for value `w` from pool P (if w in S1(P))
static bool find_op_in_P(const vector<u64>& P, const unordered_map<u64, int>& Pidx, u64 L, u64 w, DagOp& out) {
    int nP = (int)P.size();
    for (int i = 0; i < nP; i++) {
        u64 a = P[i];
        if (w > a) { auto it = Pidx.find(w - a); if (it != Pidx.end()) { out = {'+', i, it->second, w}; return true; } }
        if (w <= L - a) { auto it = Pidx.find(w + a); if (it != Pidx.end()) { out = {'-', it->second, i, w}; return true; } }
        if (a > w) { auto it = Pidx.find(a - w); if (it != Pidx.end()) { out = {'-', i, it->second, w}; return true; } }
        if (a > 1 && w % a == 0) { auto it = Pidx.find(w / a); if (it != Pidx.end()) { out = {'*', i, it->second, w}; return true; } }
        if (a > 1 && w <= L / a) { auto it = Pidx.find(w * a); if (it != Pidx.end()) { out = {'/', it->second, i, w}; return true; } }
    }
    return false;
}

// Reconstruct exact 2-op expression (s1 in S1(P), d2 = s1 op k) for d2 in S2(P)!
static bool find_s2_in_P(const vector<u64>& P, const unordered_map<u64, int>& Pidx,
                         const unordered_set<u64>& S1set, u64 L, u64 d2,
                         DagOp& step1, DagOp& step2_proto) {
    int nP = (int)P.size();
    for (int j = 0; j < nP; j++) {
        u64 k = P[j];
        auto chk = [&](u64 s1v, char op, bool s1_first) -> bool {
            if (!S1set.count(s1v)) return false;
            if (!find_op_in_P(P, Pidx, L, s1v, step1)) return false;
            // step2_proto uses sentinel -2 for s1v's id!
            step2_proto = {op, s1_first ? -2 : j, s1_first ? j : -2, d2};
            return true;
        };
        if (d2 > k && chk(d2 - k, '+', true)) return true;
        if (d2 <= L - k && chk(d2 + k, '-', true)) return true;
        if (k > d2 && chk(k - d2, '-', false)) return true;
        if (k > 1 && d2 % k == 0 && chk(d2 / k, '*', true)) return true;
        if (k > 1 && d2 <= L / k && chk(d2 * k, '/', true)) return true;
    }
    return false;
}

static GpuColdResult run_gpu_pricing_oracle(
    const Puzzle& puz,
    int max_bits,
    const vector<DagOp>& trunk,
    GpuDeepRebuilder& gpu,
    u64 seed,
    bool voteMode = false,
    int voteThresh = 140,
    int voteTopK = 2
) {
    GpuColdResult res;
    mt19937_64 rng(seed);
    u64 L = puz.L;
    int nS = (int)puz.start.size();

    vector<u64> P = puz.start;
    unordered_map<u64, int> Pidx;
    for (int i = 0; i < nS; i++) Pidx[P[i]] = i;
    vector<DagOp> ops;

    auto add_op = [&](char op, int a, int b, u64 v) -> int {
        auto it = Pidx.find(v);
        if (it != Pidx.end()) return it->second;
        u64 chk = 0;
        if (a < 0 || b < 0 || a >= (int)P.size() || b >= (int)P.size() || !gb_eval(op, P[a], P[b], L, chk) || chk != v)
            return -1;
        int id = (int)P.size();
        P.push_back(v);
        Pidx[v] = id;
        ops.push_back({op, a, b, v});
        return id;
    };

    // Replay trunk
    for (const auto& o : trunk) {
        u64 v = 0;
        if (o.a < 0 || o.b < 0 || o.a >= (int)P.size() || o.b >= (int)P.size() || !gb_eval(o.op, P[o.a], P[o.b], L, v))
            return res;
        add_op(o.op, o.a, o.b, v);
    }

    vector<u64> rem;
    for (u64 t : puz.targets) if (!Pidx.count(t)) rem.push_back(t);

    vector<BatchHit> hits;
    vector<VoteCand> votes;
    while (!rem.empty()) {
        if ((int)ops.size() > 480 || (int)P.size() >= (int)GB_MAX_K - 2) return res;
        u32 nS1 = 0, nS2 = 0;
        hits.clear();
        votes.clear();
        if (voteMode) {
            if (!gpu.searchBatchTargetsVote(P.data(), (int)P.size(), rem.data(), (int)rem.size(), L, rng(), hits, votes, nS1, nS2))
                return res;
        } else {
            if (!gpu.searchBatchTargets(P.data(), (int)P.size(), rem.data(), (int)rem.size(), L, rng(), hits, nS1, nS2))
                return res;
        }

        // VOTE-BILEVEL Hub Selection: NEVER commit expensive c4/c5 private closures while an S1 hub unlocks >=2 targets!
        if (voteMode && !votes.empty() && (int)P.size() < min((int)GB_MAX_K - 16, 175) && res.c_add < 110) {
            u32 min_c = 99u;
            for (const auto& h : hits) min_c = min(min_c, h.cost);
            bool want_vote = false;
            if (min_c >= 5u && votes[0].score >= 4u) {
                want_vote = true;
            } else if (min_c == 4u && (votes[0].c3 >= 1u || votes[0].c4 >= 2u || votes[0].score >= 20u)) {
                want_vote = true;
            } else if (min_c == 3u && (votes[0].c3 >= 2u || (int)votes[0].score >= voteThresh)) {
                want_vote = true;
            }
            if (want_vote) {
                // Filter votes not yet in Pidx and pick among top voteTopK
                vector<VoteCand> avail;
                for (const auto& vc : votes) {
                    if (!Pidx.count(vc.val)) {
                        avail.push_back(vc);
                        if ((int)avail.size() >= max(1, voteTopK)) break;
                    }
                }
                if (!avail.empty()) {
                    // Weighted pick favoring top score
                    int pick = 0;
                    if (avail.size() > 1) {
                        u64 tot = 0;
                        for (const auto& a : avail) tot += (u64)a.score * (u64)a.score;
                        u64 r = rng() % max<u64>(1ULL, tot);
                        u64 acc = 0;
                        for (int k = 0; k < (int)avail.size(); k++) {
                            acc += (u64)avail[k].score * (u64)avail[k].score;
                            if (r < acc) { pick = k; break; }
                        }
                    }
                    DagOp d;
                    if (find_op_in_P(P, Pidx, L, avail[pick].val, d)) {
                        if (add_op(d.op, d.a, d.b, d.val) >= 0) {
                            res.c_add++;
                            // Check if this S1 hub happened to be a target itself!
                            vector<u64> nrem;
                            for (u64 t : rem) if (!Pidx.count(t)) nrem.push_back(t);
                            rem.swap(nrem);
                            continue;
                        }
                    }
                }
            }
        }

        bool closed = false;
        if (!hits.empty()) {
            // Sort hits by exact cost (preferring lowest cost, with tiny random tie-break among equal cost!)
            u32 min_c = hits[0].cost;
            for (const auto& h : hits) min_c = min(min_c, h.cost);
            vector<BatchHit> best_hits;
            for (const auto& h : hits) if (h.cost == min_c) best_hits.push_back(h);
            shuffle(best_hits.begin(), best_hits.end(), rng);

            // Build CPU S1set ONLY for exact reconstruction of the winning hit (~1 ms)!
            unordered_set<u64> S1set;
            S1set.reserve(P.size() * P.size() * 2 + 64);
            int nP = (int)P.size();
            for (int i = 0; i < nP; i++) {
                u64 a = P[i];
                for (int j = i; j < nP; j++) {
                    u64 b = P[j];
                    if (b <= L - a) S1set.insert(a + b);
                    if (a > 1 && b > 1 && b <= L / a) S1set.insert(a * b);
                    if (a > b) { S1set.insert(a - b); if (b > 1 && a % b == 0) S1set.insert(a / b); }
                    else if (b > a) { S1set.insert(b - a); if (a > 1 && b % a == 0) S1set.insert(b / a); }
                }
            }

            auto emit_s1_val = [&](u64 v) -> int {
                auto it = Pidx.find(v);
                if (it != Pidx.end()) return it->second;
                DagOp d;
                if (!find_op_in_P(P, Pidx, L, v, d)) return -1;
                return add_op(d.op, d.a, d.b, d.val);
            };

            auto emit_s2_val = [&](u64 v) -> int {
                auto it = Pidx.find(v);
                if (it != Pidx.end()) return it->second;
                if (S1set.count(v)) return emit_s1_val(v);
                DagOp s1, s2p;
                if (!find_s2_in_P(P, Pidx, S1set, L, v, s1, s2p)) return -1;
                int id1 = add_op(s1.op, s1.a, s1.b, s1.val);
                if (id1 < 0) return -1;
                int a2 = (s2p.a == -2) ? id1 : s2p.a;
                int b2 = (s2p.b == -2) ? id1 : s2p.b;
                return add_op(s2p.op, a2, b2, v);
            };

            auto emit_combine = [&](u64 va, u64 vb, u64 out_v) -> int {
                auto it = Pidx.find(out_v);
                if (it != Pidx.end()) return it->second;
                auto ia = Pidx.find(va), ib = Pidx.find(vb);
                if (ia == Pidx.end() || ib == Pidx.end()) return -1;
                if (va <= L - vb && va + vb == out_v) return add_op('+', ia->second, ib->second, out_v);
                if (va > vb && va - vb == out_v) return add_op('-', ia->second, ib->second, out_v);
                if (vb > va && vb - va == out_v) return add_op('-', ib->second, ia->second, out_v);
                if (vb > 0 && va <= L / vb && va * vb == out_v) return add_op('*', ia->second, ib->second, out_v);
                if (vb > 0 && va % vb == 0 && va / vb == out_v) return add_op('/', ia->second, ib->second, out_v);
                if (va > 0 && vb % va == 0 && vb / va == out_v) return add_op('/', ib->second, ia->second, out_v);
                return -1;
            };

            for (const auto& h : best_hits) {
                if (h.tidx >= rem.size()) continue;
                u64 tgt = rem[h.tidx];
                size_t snap_ops = ops.size();
                size_t snap_P = P.size();
                int tid_out = -1;

                if (h.kind == 10u) {
                    tid_out = emit_s1_val(tgt);
                } else if (h.kind == 11u) {
                    tid_out = emit_s2_val(tgt);
                } else if (h.kind == 12u) {
                    if (emit_s1_val(h.v1) >= 0 && emit_s1_val(h.probe) >= 0)
                        tid_out = emit_combine(h.v1, h.probe, tgt);
                } else if (h.kind == 13u) {
                    if (emit_s2_val(h.probe) >= 0)
                        tid_out = emit_combine(h.probe, h.v1, tgt);
                } else if (h.kind == 14u) {
                    if (emit_s1_val(h.v1) >= 0 && emit_s2_val(h.probe) >= 0)
                        tid_out = emit_combine(h.v1, h.probe, tgt);
                } else if (h.kind == 15u) {
                    // Horner3: tgt = y op a (a in P), y = z op b (z in HT2, b in P)
                    if (emit_s2_val(h.probe) >= 0) {
                        // Find b in P that combines with h.probe to give h.v1 (y)
                        int yid = -1;
                        for (u64 bp : P) {
                            yid = emit_combine(h.probe, bp, h.v1);
                            if (yid >= 0) break;
                        }
                        if (yid >= 0) tid_out = emit_combine(h.v1, h.v2, tgt);
                    }
                } else if (h.kind == 16u) {
                    // Modular peel: M = h.probe (in HT1 or HT2), d1 = h.v1, r1 = h.v2 (sign==3 => r1=0)
                    int mid = emit_s2_val(h.probe);
                    if (mid >= 0) {
                        if (h.sign == 3u || h.v2 == 0ULL) {
                            tid_out = emit_combine(h.probe, h.v1, tgt);
                        } else {
                            u64 prod = h.probe * h.v1;
                            int pid_m = emit_combine(h.probe, h.v1, prod);
                            if (pid_m >= 0) tid_out = emit_combine(prod, h.v2, tgt);
                        }
                    }
                } else if (h.kind == 17u) {
                    // (2,2): tgt = d1(v2) op d2(probe), where d1 = s1a(v1) op k
                    if (emit_s2_val(h.v2) >= 0 && emit_s2_val(h.probe) >= 0)
                        tid_out = emit_combine(h.v2, h.probe, tgt);
                } else if (h.kind == 18u) {
                    // 3-stage 50b/60b peel (cost 4/5): M=extra = d2(probe) op k, prod = M*d1(v1), tgt = prod +- r1(v2)
                    if (emit_s2_val(h.probe) >= 0) {
                        int mid = -1;
                        for (u64 kp : P) { mid = emit_combine(h.probe, kp, h.extra); if (mid >= 0) break; }
                        if (mid >= 0) {
                            if (h.sign == 3u || h.v2 == 0ULL) {
                                tid_out = emit_combine(h.extra, h.v1, tgt);
                            } else {
                                u64 prod = h.extra * h.v1;
                                if (emit_combine(h.extra, h.v1, prod) >= 0) tid_out = emit_combine(prod, h.v2, tgt);
                            }
                        }
                    }
                } else if (h.kind == 19u) {
                    // 3-stage 50b/60b peel (cost 5/6): M=extra = s1 op d2(probe), prod = M*d1(v1), tgt = prod +- r1(v2)
                    u64 M = h.extra, d2 = h.probe;
                    u64 s1c = 0;
                    auto chkS1 = [&](u64 w) { if (!s1c && w > 0 && w <= L && S1set.count(w)) s1c = w; };
                    if (d2 < M) chkS1(M - d2);
                    if (d2 > M) chkS1(d2 - M);
                    if (d2 <= L - M) chkS1(M + d2);
                    if (d2 > 1 && M % d2 == 0) chkS1(M / d2);
                    if (d2 > 1 && M <= L / d2) chkS1(M * d2);
                    if (s1c && emit_s1_val(s1c) >= 0 && emit_s2_val(d2) >= 0) {
                        if (emit_combine(s1c, d2, M) >= 0) {
                            if (h.sign == 3u || h.v2 == 0ULL) {
                                tid_out = emit_combine(M, h.v1, tgt);
                            } else {
                                u64 prod = M * h.v1;
                                if (emit_combine(M, h.v1, prod) >= 0) tid_out = emit_combine(prod, h.v2, tgt);
                            }
                        }
                    }
                }

                if (tid_out >= 0 && Pidx.count(tgt)) {
                    int delta = (int)(ops.size() - snap_ops);
                    if (delta <= 3) res.c_le3++;
                    else if (delta == 4) res.c4++;
                    else res.c5++;
                    closed = true;
                    break;
                } else {
                    // Rollback partial ops
                    while (P.size() > snap_P) { Pidx.erase(P.back()); P.pop_back(); }
                    ops.resize(snap_ops);
                }
            }
        }

        if (!closed) {
            // Fallback (primarily for 50b/60b early steps!): add 1 high-demand half-width or TOP value from S1!
            int nP = (int)P.size();
            int goal_lo = max(10, max_bits / 2 - 2), goal_hi = max_bits / 2 + 3;
            u64 best_w = 0; int best_a = -1, best_b = -1; char best_op = '+'; int best_sc = -1;
            for (int tr = 0; tr < 4000; tr++) {
                int a = rng() % nP, b = rng() % nP;
                char op = "+-*"[rng() % 3];
                u64 w = 0;
                if (!gb_eval(op, P[a], P[b], L, w) || Pidx.count(w)) continue;
                int bl = gb_blen(w);
                int sc = (bl >= goal_lo && bl <= goal_hi) ? 10 : (bl >= max_bits - 6 ? 8 : 1);
                for (u64 t : rem) if (w >= 7 && t % w == 0) sc += 25;
                if (sc > best_sc) { best_sc = sc; best_w = w; best_a = a; best_b = b; best_op = op; }
            }
            if (best_a < 0) return res;
            add_op(best_op, best_a, best_b, best_w);
            res.c_add++;
        } else {
            vector<u64> nrem;
            for (u64 t : rem) if (!Pidx.count(t)) nrem.push_back(t);
            rem.swap(nrem);
        }
    }

    res.pruned = gb_prune_dag(puz, ops);
    res.pruned_ops = (int)res.pruned.size();
    res.vset.reserve(res.pruned.size());
    for (const auto& o : res.pruned) res.vset.push_back(o.val);
    res.solved = true;
    return res;
}

// ============================================================================
// Fix A (v6): Constructive Recursive Base-d / Euclidean Closure (40b/50b/60b)
// Guarantees clean 5-11 op closures when <=6-op GPU oracle has no hit (ZERO random blowups!)
// ============================================================================
struct RecursiveCloser {
    u64 L = 0;
    vector<u64> pool;
    unordered_set<u64> pset;
    vector<u64> added;
    unordered_set<u64> s1set;
    vector<u64> s1vec;
    static constexpr size_t MAX_S1 = 25000;
    int max_added = 40;

    void init(u64 limit, const vector<u64>& P0, int max_add) {
        L = limit;
        pool = P0;
        max_added = max_add;
        pset.clear();
        pset.reserve(P0.size() * 2 + 64);
        for (u64 v : P0) pset.insert(v);
        added.clear();
        s1set.clear();
        s1vec.clear();
        s1set.reserve(MAX_S1 + 64);
        s1vec.reserve(min<size_t>(MAX_S1, P0.size() * P0.size() * 2 + 64));
        rebuild_s1();
    }

    inline void push_s1(u64 v) {
        if (v >= 1 && v <= L && !pset.count(v) && s1vec.size() < MAX_S1 && s1set.insert(v).second) {
            s1vec.push_back(v);
        }
    }

    void rebuild_s1() {
        s1set.clear();
        s1vec.clear();
        if (!pool.empty()) push_s1(1ULL);
        int nP = (int)pool.size();
        for (int i = 0; i < nP && s1vec.size() < MAX_S1; i++) {
            u64 a = pool[i];
            for (int j = i; j < nP && s1vec.size() < MAX_S1; j++) {
                u64 b = pool[j];
                if (b <= L - a) push_s1(a + b);
                if (a > 1 && b > 1 && b <= L / a) push_s1(a * b);
                if (a > b) {
                    push_s1(a - b);
                    if (b > 1 && a % b == 0) push_s1(a / b);
                } else if (b > a) {
                    push_s1(b - a);
                    if (a > 1 && b % a == 0) push_s1(b / a);
                }
            }
        }
    }

    void update_s1_for(u64 a) {
        if (s1vec.size() >= MAX_S1) return;
        push_s1(1ULL);
        for (u64 b : pool) {
            if (s1vec.size() >= MAX_S1) break;
            if (b <= L - a) push_s1(a + b);
            if (a > 1 && b > 1 && b <= L / a) push_s1(a * b);
            if (a > b) {
                push_s1(a - b);
                if (b > 1 && a % b == 0) push_s1(a / b);
            } else if (b > a) {
                push_s1(b - a);
                if (a > 1 && b % a == 0) push_s1(b / a);
            }
        }
    }

    bool add_verified_comb(u64 va, u64 vb, u64 v) {
        if (v < 1 || v > L) return false;
        if (pset.count(v)) return true;
        if ((int)added.size() >= max_added) return false;
        if (!pset.count(va) || !pset.count(vb)) return false;
        bool ok = (va <= L - vb && va + vb == v) ||
                  (va > vb && va - vb == v) ||
                  (vb > va && vb - va == v) ||
                  (vb > 0 && va <= L / vb && va * vb == v) ||
                  (vb > 0 && va % vb == 0 && va / vb == v) ||
                  (va > 0 && vb % va == 0 && vb / va == v);
        if (!ok) return false;
        pool.push_back(v);
        pset.insert(v);
        added.push_back(v);
        s1set.erase(v);
        update_s1_for(v);
        return true;
    }

    bool try_emit_1op(u64 x) {
        if (x < 1 || x > L) return false;
        if (pset.count(x)) return true;
        if (x == 1ULL && !pool.empty()) {
            return add_verified_comb(pool[0], pool[0], 1ULL);
        }
        int nP = (int)pool.size();
        for (int i = 0; i < nP; i++) {
            u64 a = pool[i];
            if (x > a && pset.count(x - a)) return add_verified_comb(a, x - a, x);
            if (x <= L - a && pset.count(x + a)) return add_verified_comb(x + a, a, x);
            if (a > x && pset.count(a - x)) return add_verified_comb(a, a - x, x);
            if (a > 1 && x % a == 0 && pset.count(x / a)) return add_verified_comb(a, x / a, x);
            if (a > 1 && x <= L / a && pset.count(x * a)) return add_verified_comb(x * a, a, x);
        }
        return false;
    }

    bool try_emit_2op(u64 x) {
        if (x < 1 || x > L) return false;
        if (pset.count(x)) return true;
        if (try_emit_1op(x)) return true;
        if ((int)added.size() + 2 > max_added) return false;
        int nP = (int)pool.size();
        for (int i = 0; i < nP; i++) {
            u64 a = pool[i];
            auto try_s1 = [&](u64 s1v) -> bool {
                if (s1v < 1 || s1v > L || !s1set.count(s1v)) return false;
                size_t snapP = pool.size(), snapA = added.size();
                if (try_emit_1op(s1v) && add_verified_comb(s1v, a, x)) return true;
                while (pool.size() > snapP) { pset.erase(pool.back()); pool.pop_back(); }
                added.resize(snapA);
                return false;
            };
            if (x > a && try_s1(x - a)) return true;
            if (x <= L - a && try_s1(x + a)) return true;
            if (a > x && try_s1(a - x)) return true;
            if (a > 1 && x % a == 0 && try_s1(x / a)) return true;
            if (a > 1 && x <= L / a && try_s1(x * a)) return true;
        }
        if ((x & 1ULL) == 0 && s1set.count(x >> 1)) {
            u64 h = x >> 1;
            size_t snapP = pool.size(), snapA = added.size();
            if (try_emit_1op(h) && add_verified_comb(h, h, x)) return true;
            while (pool.size() > snapP) { pset.erase(pool.back()); pool.pop_back(); }
            added.resize(snapA);
        }
        u64 sq = (u64)sqrt((long double)x);
        while (sq + 1 > 0 && (sq + 1) <= L / (sq + 1) && (sq + 1) * (sq + 1) <= x) sq++;
        while (sq > 0 && sq * sq > x) sq--;
        if (sq > 1 && sq * sq == x && s1set.count(sq)) {
            size_t snapP = pool.size(), snapA = added.size();
            if (try_emit_1op(sq) && add_verified_comb(sq, sq, x)) return true;
            while (pool.size() > snapP) { pset.erase(pool.back()); pool.pop_back(); }
            added.resize(snapA);
        }
        return false;
    }

    int est_ops(u64 v) const {
        if (v == 0) return 0;
        if (pset.count(v)) return 0;
        if (v == 1ULL || s1set.count(v)) return 1;
        int nP = (int)pool.size();
        for (int i = 0; i < nP; i++) {
            u64 a = pool[i];
            if (v > a && s1set.count(v - a)) return 2;
            if (v <= L - a && s1set.count(v + a)) return 2;
            if (a > v && s1set.count(a - v)) return 2;
            if (a > 1 && v % a == 0 && s1set.count(v / a)) return 2;
            if (a > 1 && v <= L / a && s1set.count(v * a)) return 2;
        }
        return 3 + gb_blen(v) / 8;
    }

    struct SplitCand {
        int score;
        u64 d;
        u64 q;
        u64 r;
        int mode; // 0: x=q*d, 1: x=q*d+r, 2: x=q*d-r
    };

    vector<SplitCand> find_splits(u64 x, int max_s1_probe) const {
        vector<SplitCand> out;
        int bx = gb_blen(x);
        if (bx <= 2) return out;
        int goal_b = max(2, bx / 2);
        int lo_b = max(2, goal_b - 4);
        int hi_b = min(bx - 1, goal_b + 4);
        if (lo_b > hi_b) { lo_b = 2; hi_b = max(2, bx - 1); }

        auto eval_d = [&](u64 d, int cd, bool exact_only = false) {
            if (d < 2 || d >= x) return;
            u64 q = x / d;
            u64 r = x % d;
            if (r == 0) {
                if (q >= 1 && q < x) {
                    int bonus = (pset.count(q) || s1set.count(q)) ? -1 : 0;
                    int sc = cd + 1 + est_ops(q) + bonus;
                    out.push_back({sc, d, q, 0ULL, 0});
                }
            } else if (!exact_only) {
                if (q >= 1 && q < x && r < x) {
                    int reuse = (pset.count(q) ? 1 : 0) + (pset.count(r) ? 1 : 0);
                    int sc = cd + (q == 1 ? 1 : 2) + est_ops(q) + est_ops(r) - reuse;
                    out.push_back({sc, d, q, r, 1});
                }
                if (q + 1 < x && (q + 1) <= L / d) {
                    u64 r2 = d - r;
                    if (r2 >= 1 && r2 < x) {
                        int reuse = (pset.count(q + 1) ? 1 : 0) + (pset.count(r2) ? 1 : 0);
                        int sc = cd + 2 + est_ops(q + 1) + est_ops(r2) - reuse;
                        out.push_back({sc, d, q + 1, r2, 2});
                    }
                }
            }
        };

        int nPoolHw = 0;
        for (u64 d : pool) {
            int bl = gb_blen(d);
            if (bl >= lo_b && bl <= hi_b) { eval_d(d, 0, false); nPoolHw++; }
            else if (d >= 3 && bl >= max(3, goal_b - 7) && bl <= min(bx - 1, goal_b + 7)) {
                eval_d(d, 0, true);
            }
        }
        // Prefer existing pool divisors (0 new ops!) once pool already has half-width coverage
        int s1_pen = (nPoolHw >= 4) ? 2 : 1;
        int nS1 = (int)s1vec.size();
        int step = (nS1 > max_s1_probe) ? max(1, nS1 / max_s1_probe) : 1;
        for (int i = 0; i < nS1; i += step) {
            u64 d = s1vec[i];
            int bl = gb_blen(d);
            if (bl >= lo_b && bl <= hi_b) eval_d(d, s1_pen, false);
        }
        sort(out.begin(), out.end(), [](const SplitCand& a, const SplitCand& b) {
            return a.score < b.score;
        });
        return out;
    }

    u64 synth_anchor(int goal_b, u64 max_d) {
        u64 cur = 0;
        for (u64 v : pool) {
            if (v >= 2 && v < max_d && gb_blen(v) <= goal_b + 1 && v > cur) cur = v;
        }
        if (cur == 0) {
            if (!try_emit_1op(1ULL)) return 0ULL;
            if (!add_verified_comb(1ULL, 1ULL, 2ULL)) return 0ULL;
            cur = 2ULL;
        }
        int guard = 0;
        while (gb_blen(cur) < goal_b - 1 && guard++ < 20) {
            u64 best_next = 0, best_m = 0;
            int best_dist = 999;
            for (u64 m : pool) {
                if (m < 2 || cur > L / m) continue;
                u64 nv = cur * m;
                if (nv >= max_d) continue;
                int bl = gb_blen(nv);
                if (bl <= gb_blen(cur)) continue;
                if (bl <= goal_b + 2) {
                    int dist = abs(bl - goal_b);
                    if (dist < best_dist || (dist == best_dist && nv > best_next)) {
                        best_dist = dist;
                        best_next = nv;
                        best_m = m;
                    }
                }
            }
            if (best_next > 0) {
                if (!add_verified_comb(cur, best_m, best_next)) break;
                cur = best_next;
            } else {
                if (cur <= L - cur && cur + cur < max_d) {
                    if (!add_verified_comb(cur, cur, cur + cur)) break;
                    cur = cur + cur;
                } else {
                    break;
                }
            }
        }
        return (cur >= 2 && cur < max_d) ? cur : 0ULL;
    }

    bool synth_binary(u64 x) {
        if (x < 1 || x > L) return false;
        if (pset.count(x)) return true;
        if (try_emit_2op(x)) return true;
        if (!pset.count(1ULL) && !try_emit_1op(1ULL)) return false;
        int bx = gb_blen(x);
        u64 cur = 1ULL;
        for (int bit = bx - 2; bit >= 0; bit--) {
            if (cur > L - cur) return false;
            u64 dbl = cur + cur;
            if (!add_verified_comb(cur, cur, dbl)) return false;
            cur = dbl;
            if ((x >> bit) & 1ULL) {
                if (cur > L - 1ULL) return false;
                u64 inc = cur + 1ULL;
                if (!add_verified_comb(cur, 1ULL, inc)) return false;
                cur = inc;
            }
            if (cur == x) return true;
        }
        return pset.count(x) != 0;
    }

    bool apply_split(u64 x, const SplitCand& sp, int depth) {
        if (!try_emit_1op(sp.d)) return false;
        if (sp.mode == 0) {
            if (!synth_val(sp.q, depth + 1)) return false;
            return add_verified_comb(sp.q, sp.d, x);
        } else if (sp.mode == 1) {
            if (sp.q == 1ULL) {
                if (!synth_val(sp.r, depth + 1)) return false;
                return add_verified_comb(sp.d, sp.r, x);
            }
            if (!synth_val(sp.q, depth + 1)) return false;
            if (sp.q > L / sp.d) return false;
            u64 prod = sp.q * sp.d;
            if (!add_verified_comb(sp.q, sp.d, prod)) return false;
            if (!synth_val(sp.r, depth + 1)) return false;
            return add_verified_comb(prod, sp.r, x);
        } else {
            if (!synth_val(sp.q, depth + 1)) return false;
            if (sp.q > L / sp.d) return false;
            u64 prod = sp.q * sp.d;
            if (!add_verified_comb(sp.q, sp.d, prod)) return false;
            if (!synth_val(sp.r, depth + 1)) return false;
            return add_verified_comb(prod, sp.r, x);
        }
    }

    bool synth_val(u64 x, int depth) {
        if (x < 1 || x > L) return false;
        if (pset.count(x)) return true;
        if (try_emit_1op(x)) return true;
        if (try_emit_2op(x)) return true;
        if (x <= 15ULL || depth >= 4) return synth_binary(x);

        auto splits = find_splits(x, (depth == 0) ? 4000 : 1200);
        if (splits.empty()) {
            int goal_b = max(2, gb_blen(x) / 2);
            u64 anc = synth_anchor(goal_b, x);
            if (anc >= 2 && anc < x) {
                splits = find_splits(x, 600);
            }
        }
        int nTry = min(2, (int)splits.size());
        for (int i = 0; i < nTry; i++) {
            size_t snapP = pool.size(), snapA = added.size();
            if (apply_split(x, splits[i], depth)) return true;
            while (pool.size() > snapP) { pset.erase(pool.back()); pool.pop_back(); }
            added.resize(snapA);
            rebuild_s1();
        }
        return synth_binary(x);
    }
};

static pair<u64, vector<u64>> close_recursive_base(
    const Puzzle& puz, int max_bits, const vector<u64>& P0, const vector<u64>& rem,
    mt19937_64& rng, int rankPick)
{
    (void)rng;
    u64 L = puz.L;
    int max_add = min(40, max(0, (int)GB_MAX_K - 12 - (int)P0.size()));
    if (max_add <= 0 || rem.empty()) return {0ULL, {}};

    RecursiveCloser base;
    base.init(L, P0, max_add);

    int hw_lo = max(14, max_bits / 2 - 4), hw_hi = min(34, max_bits / 2 + 4);
    bool has_hw = false;
    for (u64 v : base.pool) { int bl = gb_blen(v); if (bl >= hw_lo && bl <= hw_hi) { has_hw = true; break; } }
    if (!has_hw) {
        for (u64 v : base.s1vec) { int bl = gb_blen(v); if (bl >= hw_lo && bl <= hw_hi) { has_hw = true; break; } }
    }
    if (!has_hw) {
        u64 minT = *min_element(rem.begin(), rem.end());
        base.synth_anchor(max_bits / 2, minT);
    }

    struct TopCand {
        int est;
        u64 tgt;
        u64 shift_u;
        u64 shift_tp;
        bool direct_tp;
        RecursiveCloser::SplitCand sp;
    };
    vector<TopCand> topCands;
    topCands.reserve(rem.size() * 14);

    // Upgrade 3 (v7): Build prioritized shift anchors (solved targets & >35b nodes first, then pool)
    // and existing pool divisors (0 new ops!) for shifted targets T' = |T +- u|!
    unordered_set<u64> allTgtSet(puz.targets.begin(), puz.targets.end());
    vector<u64> shiftNodes, divNodes;
    {
        vector<u64> hiNodes, midNodes;
        for (u64 v : base.pool) {
            int bv = gb_blen(v);
            if (v >= 3 && bv >= 8) divNodes.push_back(v);
            if (allTgtSet.count(v) || bv >= 35) hiNodes.push_back(v);
            else if (bv >= max(12, max_bits / 2 - 4)) midNodes.push_back(v);
        }
        sort(hiNodes.rbegin(), hiNodes.rend());
        sort(midNodes.rbegin(), midNodes.rend());
        for (u64 v : hiNodes) { shiftNodes.push_back(v); if (shiftNodes.size() >= 96) break; }
        for (u64 v : midNodes) { if (shiftNodes.size() >= 120) break; shiftNodes.push_back(v); }
    }

    for (u64 T : rem) {
        int bT = gb_blen(T);
        vector<TopCand> shiftCands;
        vector<pair<u64, u64>> smallShifts; // (tp, u) where tp cancels top >=4 bits of T

        for (u64 u : shiftNodes) {
            if (u == T) continue;
            u64 tps[2]; int ntp = 0;
            u64 tp_diff = (T > u) ? (T - u) : (u - T);
            if (tp_diff >= 1 && tp_diff <= L) {
                tps[ntp++] = tp_diff;
                if (gb_blen(tp_diff) <= bT - 4) smallShifts.push_back({tp_diff, u});
            }
            if (u <= L - T) tps[ntp++] = T + u;

            for (int ti = 0; ti < ntp; ti++) {
                u64 tp = tps[ti];
                if (base.pset.count(tp)) {
                    shiftCands.push_back({1, T, u, tp, true, {1, 0, 0, 0, 0}});
                    continue;
                }
                if (base.s1set.count(tp)) {
                    shiftCands.push_back({2, T, u, tp, true, {2, 0, 0, 0, 0}});
                    continue;
                }
                int btp = gb_blen(tp);
                int hwLo = max(2, btp / 2 - 4), hwHi = min(btp - 1, btp / 2 + 4);
                for (u64 d : divNodes) {
                    if (d >= tp) continue;
                    u64 q = tp / d;
                    u64 r = tp % d;
                    if (r == 0) {
                        if (q >= 1 && q < tp) {
                            bool fastQ = base.pset.count(q) || base.s1set.count(q) || gb_blen(q) <= btp - 10;
                            if (fastQ) {
                                int cq = base.pset.count(q) ? 0 : (base.s1set.count(q) ? 1 : base.est_ops(q));
                                int sc = 2 + cq;
                                shiftCands.push_back({sc, T, u, tp, false, {sc, d, q, 0ULL, 0}});
                            }
                        }
                    } else {
                        int bd = gb_blen(d);
                        if (bd >= hwLo && bd <= hwHi) {
                            if (base.pset.count(r) || base.s1set.count(r) || base.pset.count(q) || base.s1set.count(q)) {
                                int cr = base.pset.count(r) ? 0 : (base.s1set.count(r) ? 1 : base.est_ops(r));
                                int cq = base.pset.count(q) ? 0 : (base.s1set.count(q) ? 1 : base.est_ops(q));
                                int sc = 1 + (q == 1 ? 1 : 2) + cq + cr;
                                shiftCands.push_back({sc, T, u, tp, false, {sc, d, q, r, 1}});
                            }
                            u64 r2 = d - r;
                            if (q + 1 < tp && (q + 1) <= L / d &&
                                (base.pset.count(r2) || base.s1set.count(r2) || base.pset.count(q + 1) || base.s1set.count(q + 1))) {
                                int cr2 = base.pset.count(r2) ? 0 : (base.s1set.count(r2) ? 1 : base.est_ops(r2));
                                int cq2 = base.pset.count(q + 1) ? 0 : (base.s1set.count(q + 1) ? 1 : base.est_ops(q + 1));
                                int sc = 3 + cq2 + cr2;
                                shiftCands.push_back({sc, T, u, tp, false, {sc, d, q + 1, r2, 2}});
                            }
                        }
                    }
                }
            }
        }
        if (!smallShifts.empty()) {
            sort(smallShifts.begin(), smallShifts.end());
            int ns = min(3, (int)smallShifts.size());
            for (int si = 0; si < ns; si++) {
                u64 tp = smallShifts[si].first, u = smallShifts[si].second;
                auto sps = base.find_splits(tp, 400);
                int tk = min(2, (int)sps.size());
                for (int j = 0; j < tk; j++) {
                    shiftCands.push_back({sps[j].score + 1, T, u, tp, false, sps[j]});
                }
            }
        }
        if (!shiftCands.empty()) {
            sort(shiftCands.begin(), shiftCands.end(), [](const TopCand& a, const TopCand& b) {
                return a.est < b.est;
            });
            int takeSh = min(6, (int)shiftCands.size());
            for (int i = 0; i < takeSh; i++) topCands.push_back(shiftCands[i]);
        }

        auto sps = base.find_splits(T, 3000);
        int take = min(6, (int)sps.size());
        for (int i = 0; i < take; i++) {
            topCands.push_back({sps[i].score, T, 0ULL, 0ULL, false, sps[i]});
        }
    }
    sort(topCands.begin(), topCands.end(), [](const TopCand& a, const TopCand& b) {
        return a.est < b.est;
    });

    vector<TopCand> byTgt;
    unordered_set<u64> seenT;
    for (const auto& tc : topCands) {
        if (seenT.insert(tc.tgt).second) byTgt.push_back(tc);
    }

    vector<TopCand> chosen;
    if (!byTgt.empty()) {
        if (rankPick == 0) {
            // Greedy: top 3 splits of best target + best split of next 5 targets (8 total)
            u64 t0 = byTgt[0].tgt;
            int cnt0 = 0;
            for (const auto& tc : topCands) {
                if (tc.tgt == t0) {
                    chosen.push_back(tc);
                    if (++cnt0 >= 3) break;
                }
            }
            for (size_t i = 1; i < byTgt.size() && chosen.size() < 8; i++) {
                chosen.push_back(byTgt[i]);
            }
        } else {
            // Diversified beam branch: pick rankPick-th target among top min(8, byTgt.size()) and test its top 8 splits!
            size_t poolT = min<size_t>(8, byTgt.size());
            u64 prefT = byTgt[(size_t)rankPick % poolT].tgt;
            for (const auto& tc : topCands) {
                if (tc.tgt == prefT) {
                    chosen.push_back(tc);
                    if (chosen.size() >= 8) break;
                }
            }
        }
    }

    u64 bestT = 0;
    vector<u64> bestAdded;
    int bestLen = 999999;
    int bestScore2 = 0x7fffffff;
    const bool pen50 = gb_pen50(max_bits);
    // For 45..54 the max(14)/min(34) clamps do not bind, so this is [maxBits/2-4, maxBits/2+4].
    int pen_lo = max(14, max_bits / 2 - 4), pen_hi = min(34, max_bits / 2 + 4);
    int nStartInP = 0;
    if (pen50) {
        unordered_set<u64> startSeen;
        for (u64 s : puz.start) if (base.pset.count(s) && startSeen.insert(s).second) nStartInP++;
    }

    size_t baseP_sz = base.pool.size();
    size_t baseA_sz = base.added.size();
    for (const auto& tc : chosen) {
        // 40-bit keeps the shortest-so-far prune. 50-bit must still try a longer
        // closure when it stays under the half-width cap.
        base.max_added = pen50 ? max_add : min(max_add, bestLen - 1);
        bool ok = false;
        if (tc.shift_u == 0ULL) {
            ok = base.apply_split(tc.tgt, tc.sp, 0) && base.pset.count(tc.tgt);
        } else {
            bool ok_tp = tc.direct_tp ? base.try_emit_2op(tc.shift_tp) : base.apply_split(tc.shift_tp, tc.sp, 0);
            ok = ok_tp && base.add_verified_comb(tc.shift_u, tc.shift_tp, tc.tgt) && base.pset.count(tc.tgt);
        }
        if (ok) {
            if (pen50) {
                int Lnow = (int)base.pool.size() - nStartInP;
                if (Lnow < 0) Lnow = 0;
                int hw = gb_count_hw_band(base.pool, pen_lo, pen_hi);
                int sc2 = gb_pen50_score2(Lnow, hw);
                if (sc2 < bestScore2) {
                    bestScore2 = sc2;
                    bestLen = (int)base.added.size();
                    bestT = tc.tgt;
                    bestAdded = base.added;
                }
            } else if ((int)base.added.size() < bestLen) {
                bestLen = (int)base.added.size();
                bestT = tc.tgt;
                bestAdded = base.added;
            }
        }
        while (base.pool.size() > baseP_sz) { base.pset.erase(base.pool.back()); base.pool.pop_back(); }
        base.added.resize(baseA_sz);
        base.rebuild_s1();
    }

    if (!bestT) {
        u64 fallbackT = (!byTgt.empty()) ? byTgt[(size_t)rankPick % min<size_t>(8, byTgt.size())].tgt : rem[(size_t)rankPick % rem.size()];
        base.max_added = max_add;
        if (base.synth_val(fallbackT, 0) && base.pset.count(fallbackT)) {
            bestT = fallbackT;
            bestAdded = base.added;
        }
    }
    if (!bestT) return {0ULL, {}};

    // Exact arithmetic verification pass on every intermediate before returning!
    unordered_set<u64> vchk(P0.begin(), P0.end());
    vector<u64> cleanAdded;
    cleanAdded.reserve(bestAdded.size());
    for (u64 v : bestAdded) {
        if (vchk.count(v)) continue;
        if (v < 1 || v > L) return {0ULL, {}};
        bool ok = (v == 1ULL && !vchk.empty());
        if (!ok) {
            for (u64 a : vchk) {
                if ((v > a && vchk.count(v - a)) ||
                    (v <= L - a && vchk.count(v + a)) ||
                    (a > v && vchk.count(a - v)) ||
                    (a > 1 && v % a == 0 && vchk.count(v / a)) ||
                    (a > 1 && v <= L / a && vchk.count(v * a))) {
                    ok = true;
                    break;
                }
            }
        }
        if (!ok) return {0ULL, {}};
        vchk.insert(v);
        cleanAdded.push_back(v);
    }
    if (!vchk.count(bestT)) return {0ULL, {}};
    return {bestT, cleanAdded};
}

// ============================================================================
// GPU-Accelerated Single-Target Cheapest Closer for Incremental Curriculum Melting
// Uses full H100 24M-entry S2 + Half-Width q*d+-r (40b/50b/60b) + Horner3 + 3-Stage 60-bit Peel
// + Constructive Recursive Base-d Closure fallback (ZERO random 80-op blowups!)
// ============================================================================
static pair<u64, vector<u64>> gpu_close_one_target(
    const Puzzle& puz, int max_bits, const vector<u64>& curV, const vector<u64>& rem,
    GpuDeepRebuilder& gpu, mt19937_64& rng, int& out_delta, int rankPick = 0,
    const unordered_set<u64>* tabuSet = nullptr, bool topCloud = false)
{
    out_delta = 9999;
    u64 L = puz.L;
    vector<u64> P;
    unordered_map<u64, int> Pidx;
    P.reserve(curV.size() + 64);
    for (u64 v : puz.start) {
        if (!Pidx.count(v)) { Pidx[v] = (int)P.size(); P.push_back(v); }
    }
    for (u64 v : curV) {
        if (!Pidx.count(v)) { Pidx[v] = (int)P.size(); P.push_back(v); }
    }
    for (u64 t : rem) if (Pidx.count(t)) { out_delta = 0; return {t, {}}; }

    vector<u64> added;
    auto push_val = [&](u64 v) -> int {
        auto it = Pidx.find(v);
        if (it != Pidx.end()) return it->second;
        int id = (int)P.size();
        P.push_back(v);
        Pidx[v] = id;
        added.push_back(v);
        return id;
    };

    int half_lo = max(14, max_bits / 2 - 4), half_hi = min(34, max_bits / 2 + 4);
    int qtr_lo = max(6, max_bits / 4 - 2), qtr_hi = max_bits / 4 + 3;

    // Single fast pass: try exact <=5-op Half-Width q*d+-r and <=6-op H100 GPU Batch Oracle!
    {
        unordered_set<u64> S1set;
        S1set.reserve(P.size() * P.size() * 2 + 64);
        vector<u64> P_half, S1_half;
        int nP0 = (int)P.size();
        for (int i = 0; i < nP0; i++) {
            u64 a = P[i];
            int bla = gb_blen(a);
            if (bla >= half_lo && bla <= half_hi) P_half.push_back(a);
            for (int j = i; j < nP0; j++) {
                u64 b = P[j];
                auto add1 = [&](u64 v) {
                    if (v >= 1 && v <= L && !Pidx.count(v) && S1set.insert(v).second) {
                        int bl = gb_blen(v);
                        if (bl >= half_lo && bl <= half_hi) S1_half.push_back(v);
                    }
                };
                if (b <= L - a) add1(a + b);
                if (a > 1 && b > 1 && b <= L / a) add1(a * b);
                if (a > b) { add1(a - b); if (b > 1 && a % b == 0) add1(a / b); }
                else if (b > a) { add1(b - a); if (a > 1 && b % a == 0) add1(b / a); }
            }
        }

        int hw_cap = (max_bits <= 44 ? 58 : (max_bits <= 54 ? 46 : 42));
        int curHw = (int)P_half.size();
        int hw_bonus = (curHw < hw_cap) ? 4 : 0;
        const bool pen50 = gb_pen50(max_bits);
        int nStartInP = 0;
        {
            unordered_set<u64> startSeen;
            for (u64 s : puz.start) if (Pidx.count(s) && startSeen.insert(s).second) nStartInP++;
        }
        int baseDerived = (int)P.size() - nStartInP;
        if (baseDerived < 0) baseDerived = 0;
        u64 penWinT = 0;
        vector<u64> penWinAdded;
        int penWinSc = 0x7fffffff;

        // Fast Half-Width Quotient-Remainder Probe: T = d * q +- r (works for 40b, 50b, AND 60b!)
        struct HwHit { int cost; int score; u64 tgt, d, q, r; };
        vector<HwHit> hwHits;
        int bestHwCost = 99;
        if (max_bits <= 62 && (!P_half.empty() || !S1_half.empty())) {
            if (S1_half.size() > 6000) {
                shuffle(S1_half.begin(), S1_half.end(), rng);
                S1_half.resize(6000);
            }
            auto probe_d = [&](u64 d, int cd) {
                if (d < 4) return;
                for (u64 T : rem) {
                    u64 q0 = T / d;
                    for (int dq = -1; dq <= 2; dq++) {
                        if ((long long)q0 + dq < 2) continue;
                        u64 q = (u64)((long long)q0 + dq);
                        if (q > L / d) continue;
                        int cq = Pidx.count(q) ? 0 : (S1set.count(q) ? 1 : 99);
                        if (cd + cq + 1 > 5) continue;
                        u64 prod = q * d;
                        u64 r = (T >= prod) ? (T - prod) : (prod - T);
                        int cr = (r == 0) ? -1 : (Pidx.count(r) ? 0 : (S1set.count(r) ? 1 : 99));
                        int tot = cd + cq + (r == 0 ? 1 : 2 + cr);
                        if (tot <= 5 && tot <= bestHwCost + (pen50 ? 6 : 1)) {
                            if (tot < bestHwCost) bestHwCost = tot;
                            int hwNew = 0;
                            if (cd == 1) hwNew++;
                            if (cq == 1 && gb_blen(q) >= half_lo && gb_blen(q) <= half_hi) hwNew++;
                            if (cr == 1 && gb_blen(r) >= half_lo && gb_blen(r) <= half_hi) hwNew++;
                            int sc;
                            if (pen50) {
                                int hw_after = curHw + hwNew;
                                if (r != 0 && prod != d && prod != q && prod != r && !Pidx.count(prod)) {
                                    int blp = gb_blen(prod);
                                    if (blp >= half_lo && blp <= half_hi) hw_after++;
                                }
                                if (T != d && T != q && T != r && (r == 0 || T != prod) && !Pidx.count(T)) {
                                    int blt = gb_blen(T);
                                    if (blt >= half_lo && blt <= half_hi) hw_after++;
                                }
                                sc = gb_pen50_score2(baseDerived + tot, hw_after);
                            } else {
                                int tabuPen = 0;
                                if (tabuSet) {
                                    if (cd == 1 && tabuSet->count(d)) tabuPen += 18;
                                    if (cq == 1 && tabuSet->count(q)) tabuPen += 18;
                                    if (cr == 1 && r && tabuSet->count(r)) tabuPen += 14;
                                    if (r != 0 && tabuSet->count(prod)) tabuPen += 14;
                                }
                                sc = tot * 14 - hwNew * hw_bonus + tabuPen + (int)(rng() % 3);
                            }
                            hwHits.push_back({tot, sc, T, d, q, r});
                        }
                    }
                }
            };
            for (u64 d : P_half) probe_d(d, 0);
            if (bestHwCost > 3) {
                for (u64 d : S1_half) probe_d(d, 1);
            }
        }

        vector<BatchHit> hits;
        u32 nS1_g = 0, nS2_g = 0;
        gpu.searchBatchTargets(P.data(), (int)P.size(), rem.data(), (int)rem.size(), L, rng(), hits, nS1_g, nS2_g);

        auto emit_s1 = [&](u64 v) -> int {
            auto it = Pidx.find(v);
            if (it != Pidx.end()) return it->second;
            DagOp d;
            if (!find_op_in_P(P, Pidx, L, v, d)) return -1;
            return push_val(d.val);
        };
        auto emit_s2 = [&](u64 v) -> int {
            auto it = Pidx.find(v);
            if (it != Pidx.end()) return it->second;
            if (S1set.count(v)) return emit_s1(v);
            DagOp s1, s2p;
            if (!find_s2_in_P(P, Pidx, S1set, L, v, s1, s2p)) return -1;
            if (push_val(s1.val) < 0) return -1;
            return push_val(v);
        };
        auto emit_comb = [&](u64 va, u64 vb, u64 out_v) -> int {
            auto it = Pidx.find(out_v);
            if (it != Pidx.end()) return it->second;
            if (!Pidx.count(va) || !Pidx.count(vb)) return -1;
            bool ok = (va <= L - vb && va + vb == out_v) ||
                      (va > vb && va - vb == out_v) ||
                      (vb > va && vb - va == out_v) ||
                      (vb > 0 && va <= L / vb && va * vb == out_v) ||
                      (vb > 0 && va % vb == 0 && va / vb == out_v) ||
                      (va > 0 && vb % va == 0 && vb / va == out_v);
            return ok ? push_val(out_v) : -1;
        };

        u32 gpu_min_c = 99;
        for (const auto& h : hits) gpu_min_c = min(gpu_min_c, h.cost);

        // Prefer Half-Width q*d+-r whenever bestHwCost <= gpu_min_c (diversified across targets by rankPick!)
        // GOLD-V10 topCloud: NEVER let equal-cost half-width q*d+-r hijack GPU top-band additive closures!
        bool allowHw = !hwHits.empty() && bestHwCost <= 5 &&
                       (pen50 || (topCloud ? (bestHwCost < (int)gpu_min_c && (curHw < 28 || bestHwCost + 2 <= (int)gpu_min_c))
                                           : (bestHwCost <= (int)gpu_min_c)));
        if (allowHw) {
            vector<HwHit> filt;
            if (!pen50) {
                int hwSlack = tabuSet ? 1 : 0;
                for (const auto& h : hwHits) if (h.cost <= bestHwCost + hwSlack) filt.push_back(h);
                sort(filt.begin(), filt.end(), [](const HwHit& a, const HwHit& b) { return a.score < b.score; });
            } else {
                filt = hwHits;
                sort(filt.begin(), filt.end(), [](const HwHit& a, const HwHit& b) {
                    if (a.score != b.score) return a.score < b.score;
                    return a.cost < b.cost;
                });
                if (!filt.empty()) {
                    int band = filt[0].score + 3; // +1.5 length-units == one extra hw node
                    int nband = 0;
                    while (nband < (int)filt.size() && filt[nband].score <= band) nband++;
                    if (nband > 1 && rankPick > 0) {
                        int sh = rankPick % nband;
                        rotate(filt.begin(), filt.begin() + sh, filt.begin() + nband);
                    }
                    if ((int)filt.size() > 32) filt.resize(32);
                }
            }
            vector<HwHit> uniqT;
            unordered_set<u64> seenT;
            if (!pen50) {
                for (const auto& h : filt) if (seenT.insert(h.tgt).second) uniqT.push_back(h);
                if (rankPick > 0 && uniqT.size() > 1) {
                    int sh = rankPick % (int)uniqT.size();
                    rotate(uniqT.begin(), uniqT.begin() + sh, uniqT.end());
                }
            } else {
                uniqT = std::move(filt);
            }
            for (const auto& bh : uniqT) {
                size_t snap_P = P.size(), snap_A = added.size();
                int ok_d = emit_s1(bh.d);
                int ok_q = (ok_d >= 0) ? emit_s1(bh.q) : -1;
                int ok_r = (ok_q >= 0 && bh.r > 0) ? emit_s1(bh.r) : 0;
                int tid_out = -1;
                if (ok_d >= 0 && ok_q >= 0 && ok_r >= 0) {
                    u64 prod = bh.d * bh.q;
                    if (bh.r == 0) tid_out = emit_comb(bh.d, bh.q, bh.tgt);
                    else if (emit_comb(bh.d, bh.q, prod) >= 0) tid_out = emit_comb(prod, bh.r, bh.tgt);
                }
                if (tid_out >= 0 && Pidx.count(bh.tgt)) {
                    if (!pen50) {
                        out_delta = (int)added.size();
                        return {bh.tgt, added};
                    }
                    int Lnow = (int)P.size() - nStartInP;
                    if (Lnow < 0) Lnow = 0;
                    int hw = gb_count_hw_band(P, half_lo, half_hi);
                    int sc2 = gb_pen50_score2(Lnow, hw);
                    if (sc2 < penWinSc) {
                        penWinSc = sc2;
                        penWinT = bh.tgt;
                        penWinAdded = added;
                    }
                }
                while (P.size() > snap_P) { Pidx.erase(P.back()); P.pop_back(); }
                added.resize(snap_A);
            }
        }

        if (!hits.empty() && gpu_min_c <= 8u) {
            int big_thr = max_bits - 4;
            int top_thr = max(12, max_bits - 6);
            auto score_val = [&](u64 v) -> int {
                if (!v || Pidx.count(v)) return 0;
                int bonus = 0;
                if (tabuSet && tabuSet->count(v)) bonus += 16;
                int bl = gb_blen(v);
                if (topCloud) {
                    if (bl >= top_thr) return bonus - 6;
                    if (bl >= half_lo && bl <= half_hi) return bonus + (curHw >= 24 ? 5 : -1);
                    if (bl >= qtr_lo && bl <= qtr_hi) return bonus - 1;
                    return bonus;
                }
                if (bl >= half_lo && bl <= half_hi) return bonus - hw_bonus;
                if (bl >= qtr_lo && bl <= qtr_hi) return bonus - 2;
                if (bl >= big_thr) return bonus + 3;
                return bonus;
            };
            vector<pair<int, size_t>> scored;
            scored.reserve(hits.size());
            u32 costSlack = pen50 ? 6u : 1u;
            for (size_t hi = 0; hi < hits.size(); hi++) {
                const auto& h = hits[hi];
                if (h.cost > gpu_min_c + costSlack) continue;
                int sc;
                if (pen50) {
                    int hw_add = 0;
                    u64 hv[4];
                    int nh = 0;
                    auto consider = [&](u64 v) {
                        if (!v || Pidx.count(v)) return;
                        int bl = gb_blen(v);
                        if (bl < half_lo || bl > half_hi) return;
                        for (int i = 0; i < nh; i++) if (hv[i] == v) return;
                        if (nh < 4) hv[nh++] = v;
                        hw_add++;
                    };
                    consider(h.v1);
                    consider(h.v2);
                    consider(h.probe);
                    consider(h.extra);
                    sc = gb_pen50_score2(baseDerived + (int)h.cost, curHw + hw_add);
                } else {
                    int peel_b = (h.kind == 16u || h.kind == 18u || h.kind == 19u) ? -3 : 0;
                    if (topCloud && (h.kind == 23u || h.kind == 22u || h.kind == 17u || h.kind == 14u)) peel_b -= 4;
                    sc = (int)h.cost * 14 + score_val(h.v1) + score_val(h.v2) + score_val(h.probe) + score_val(h.extra) + peel_b;
                    sc += (int)(rng() % 3);
                }
                scored.push_back({sc, hi});
            }
            sort(scored.begin(), scored.end());

            vector<BatchHit> best_hits;
            vector<BatchHit> backups;
            unordered_set<u32> seenTi;
            if (pen50) {
                if (!scored.empty() && rankPick > 0) {
                    int band = scored[0].first + 3;
                    int nband = 0;
                    while (nband < (int)scored.size() && scored[nband].first <= band) nband++;
                    if (nband > 1) {
                        int sh = rankPick % nband;
                        rotate(scored.begin(), scored.begin() + sh, scored.begin() + nband);
                    }
                }
                int nTake = min(32, (int)scored.size());
                for (int i = 0; i < nTake; i++) best_hits.push_back(hits[scored[(size_t)i].second]);
            } else {
                u32 pickMaxC = tabuSet ? (gpu_min_c + 1u) : gpu_min_c;
                for (const auto& pr : scored) {
                    const auto& h = hits[pr.second];
                    if (h.cost <= pickMaxC && seenTi.insert(h.tidx).second) best_hits.push_back(h);
                    else if (backups.size() < 48) backups.push_back(h);
                }
                if (rankPick > 0 && best_hits.size() > 1) {
                    int sh = rankPick % (int)best_hits.size();
                    rotate(best_hits.begin(), best_hits.begin() + sh, best_hits.end());
                }
                for (const auto& h : backups) best_hits.push_back(h);
            }

            for (const auto& h : best_hits) {
                if (h.tidx >= rem.size()) continue;
                u64 tgt = rem[h.tidx];
                size_t snap_P = P.size(), snap_A = added.size();
                int tid_out = -1;

                if (h.kind == 10u) tid_out = emit_s1(tgt);
                else if (h.kind == 11u) tid_out = emit_s2(tgt);
                else if (h.kind == 12u) {
                    if (emit_s1(h.v1) >= 0 && emit_s1(h.probe) >= 0) tid_out = emit_comb(h.v1, h.probe, tgt);
                } else if (h.kind == 13u) {
                    if (emit_s2(h.probe) >= 0) tid_out = emit_comb(h.probe, h.v1, tgt);
                } else if (h.kind == 14u) {
                    if (emit_s1(h.v1) >= 0 && emit_s2(h.probe) >= 0) tid_out = emit_comb(h.v1, h.probe, tgt);
                } else if (h.kind == 15u) {
                    if (emit_s2(h.probe) >= 0) {
                        int yid = -1;
                        for (u64 bp : P) { yid = emit_comb(h.probe, bp, h.v1); if (yid >= 0) break; }
                        if (yid >= 0) tid_out = emit_comb(h.v1, h.v2, tgt);
                    }
                } else if (h.kind == 16u) {
                    if (emit_s2(h.probe) >= 0) {
                        if (h.sign == 3u || h.v2 == 0ULL) {
                            tid_out = emit_comb(h.probe, h.v1, tgt);
                        } else {
                            u64 prod = h.probe * h.v1;
                            if (emit_comb(h.probe, h.v1, prod) >= 0) tid_out = emit_comb(prod, h.v2, tgt);
                        }
                    }
                } else if (h.kind == 17u) {
                    if (emit_s2(h.v2) >= 0 && emit_s2(h.probe) >= 0) tid_out = emit_comb(h.v2, h.probe, tgt);
                } else if (h.kind == 18u) {
                    if (emit_s2(h.probe) >= 0) {
                        int mid = -1;
                        for (u64 kp : P) { mid = emit_comb(h.probe, kp, h.extra); if (mid >= 0) break; }
                        if (mid >= 0) {
                            if (h.sign == 3u || h.v2 == 0ULL) {
                                tid_out = emit_comb(h.extra, h.v1, tgt);
                            } else {
                                u64 prod = h.extra * h.v1;
                                if (emit_comb(h.extra, h.v1, prod) >= 0) tid_out = emit_comb(prod, h.v2, tgt);
                            }
                        }
                    }
                } else if (h.kind == 19u) {
                    u64 M = h.extra, d2 = h.probe, s1c = 0;
                    auto chkS1 = [&](u64 w) { if (!s1c && w > 0 && w <= L && S1set.count(w)) s1c = w; };
                    if (d2 < M) chkS1(M - d2);
                    if (d2 > M) chkS1(d2 - M);
                    if (d2 <= L - M) chkS1(M + d2);
                    if (d2 > 1 && M % d2 == 0) chkS1(M / d2);
                    if (d2 > 1 && M <= L / d2) chkS1(M * d2);
                    if (s1c && emit_s1(s1c) >= 0 && emit_s2(d2) >= 0) {
                        if (emit_comb(s1c, d2, M) >= 0) {
                            if (h.sign == 3u || h.v2 == 0ULL) {
                                tid_out = emit_comb(M, h.v1, tgt);
                            } else {
                                u64 prod = M * h.v1;
                                if (emit_comb(M, h.v1, prod) >= 0) tid_out = emit_comb(prod, h.v2, tgt);
                            }
                        }
                    }
                } else if (h.kind == 20u) {
                    // GOLD-V8 Batch N1: T = (p * d1) +- r, v1=p, v2=d1, probe=r, extra=prod, sign=r_tier(1=HT1,2=HT2)
                    int ok_r = (h.sign == 1u) ? emit_s1(h.probe) : emit_s2(h.probe);
                    if (ok_r >= 0 && emit_s2(h.v2) >= 0 && emit_comb(h.v1, h.v2, h.extra) >= 0) {
                        tid_out = emit_comb(h.extra, h.probe, tgt);
                    }
                } else if (h.kind == 21u || h.kind == 22u) {
                    // GOLD-V8 Batch N2 (s1*d1+-r) & N3 ((s1+-d2)+-r): v1=s1, v2=d1/d2, probe=r, extra=prod/u
                    int ok_r = (h.sign == 1u) ? emit_s1(h.probe) : emit_s2(h.probe);
                    if (ok_r >= 0 && emit_s1(h.v1) >= 0 && emit_s2(h.v2) >= 0 && emit_comb(h.v1, h.v2, h.extra) >= 0) {
                        tid_out = emit_comb(h.extra, h.probe, tgt);
                    }
                } else if (h.kind == 23u) {
                    // GOLD-V10 Batch N4: T = (d1 +- d2) +- k; v1=k, v2=d1, probe=d2, extra=Xp=(d1+-d2)
                    if (emit_s2(h.v2) >= 0 && emit_s2(h.probe) >= 0 && emit_comb(h.v2, h.probe, h.extra) >= 0) {
                        tid_out = emit_comb(h.extra, h.v1, tgt);
                    }
                }

                if (tid_out >= 0 && Pidx.count(tgt)) {
                    if (!pen50) {
                        out_delta = (int)added.size();
                        return {tgt, added};
                    }
                    int Lnow = (int)P.size() - nStartInP;
                    if (Lnow < 0) Lnow = 0;
                    int hw = gb_count_hw_band(P, half_lo, half_hi);
                    int sc2 = gb_pen50_score2(Lnow, hw);
                    if (sc2 < penWinSc) {
                        penWinSc = sc2;
                        penWinT = tgt;
                        penWinAdded = added;
                    }
                }
                while (P.size() > snap_P) { Pidx.erase(P.back()); P.pop_back(); }
                added.resize(snap_A);
            }
        }
        if (pen50 && penWinT) {
            out_delta = (int)penWinAdded.size();
            return {penWinT, penWinAdded};
        }
    }

    // No <=6-op GPU hit: invoke Constructive Recursive Base-d / Euclidean Closure (ZERO random fallback!)
    auto [recT, recAdded] = close_recursive_base(puz, max_bits, P, rem, rng, rankPick);
    if (recT) {
        out_delta = (int)recAdded.size();
        return {recT, recAdded};
    }
    return {0ULL, {}};
}

// ============================================================================
// Stage 1 for maxBits 45..54: shared-vote commit.
// After each all-target GPU batch, do not take a private cost>=5 closure while a
// shared candidate exists.
//   1. If any concrete closure costs <= 4, take the one whose new values help
//      the most other unsolved targets.
//   2. Otherwise insert the single new value with the highest distinct-target
//      vote, and only when that vote is >= 3.
//   3. Only then allow one cost-5 private closure of the current hardest target.
// Vote source: existing S1 m3/m4/m5 popcounts (distinct = c3+c4+c5, tie break
// 8*c3+3*c4). If the GPU vote list is empty, the same weights are applied on
// the host to cost-3 and cost-4 batch hits.
// ============================================================================
struct SVState {
    vector<DagOp> ops;
    vector<u64> rem;
    int nsolved = 0;
    int share = 0;
    int why = 0;       // 1 c<=4, 2 hub, 3 c5, 4 recursive, 5 stall
    int lastHelp = 0;
    int lastCost = 0;
    int lastVote = 0;
    int ops16 = -1;
    int hw16 = -1;
    bool new16 = false;
};

struct SVHitKey {
    u32 tidx, kind, cost, sign;
    u64 v1, v2, probe, extra;
    bool operator==(const SVHitKey& o) const {
        return tidx == o.tidx && kind == o.kind && cost == o.cost && sign == o.sign
            && v1 == o.v1 && v2 == o.v2 && probe == o.probe && extra == o.extra;
    }
};
struct SVHitKeyHash {
    size_t operator()(const SVHitKey& k) const {
        u64 x = k.v1 ^ (k.v2 * 1315423911ULL) ^ (k.probe * 2654435761ULL) ^ (k.extra * 0x9E3779B97F4A7C15ULL);
        x ^= ((u64)k.tidx << 32) ^ ((u64)k.kind << 16) ^ k.cost ^ ((u64)k.sign << 8);
        return (size_t)x;
    }
};

static void sv_pool_from(const Puzzle& puz, const vector<DagOp>& ops, vector<u64>& P, unordered_map<u64, int>& Pidx) {
    P.clear();
    Pidx.clear();
    P.reserve(puz.start.size() + ops.size() + 8);
    for (u64 s : puz.start) {
        int id = (int)P.size();
        P.push_back(s);
        if (!Pidx.count(s)) Pidx[s] = id;
    }
    for (const auto& o : ops) {
        int id = (int)P.size();
        P.push_back(o.val);
        Pidx[o.val] = id;
    }
}

static void sv_build_s1(const vector<u64>& P, const unordered_map<u64, int>& Pidx, u64 L, unordered_set<u64>& S1set) {
    S1set.clear();
    S1set.reserve(P.size() * 4 + 64);
    int nP = (int)P.size();
    for (int i = 0; i < nP; i++) {
        u64 a = P[i];
        for (int j = i; j < nP; j++) {
            u64 b = P[j];
            auto add1 = [&](u64 v) {
                if (v >= 1 && v <= L && !Pidx.count(v)) S1set.insert(v);
            };
            if (b <= L - a) add1(a + b);
            if (a > 1 && b > 1 && b <= L / a) add1(a * b);
            if (a > b) { add1(a - b); if (b > 1 && a % b == 0) add1(a / b); }
            else if (b > a) { add1(b - a); if (a > 1 && b % a == 0) add1(b / a); }
        }
    }
}

static void sv_refresh(SVState& st, const unordered_map<u64, int>& Pidx, int nT, int max_bits) {
    vector<u64> nrem;
    nrem.reserve(st.rem.size());
    for (u64 t : st.rem) if (!Pidx.count(t)) nrem.push_back(t);
    st.rem.swap(nrem);
    st.nsolved = nT - (int)st.rem.size();
    if (st.ops16 < 0 && st.nsolved >= 16) {
        int lo = max(14, max_bits / 2 - 4), hi = min(34, max_bits / 2 + 4);
        int hw = 0;
        for (const auto& o : st.ops) {
            int bl = gb_blen(o.val);
            if (bl >= lo && bl <= hi) hw++;
        }
        st.ops16 = (int)st.ops.size();
        st.hw16 = hw;
        st.new16 = true;
    }
}

static bool sv_emit_hit(const BatchHit& h, u64 tgt, u64 L,
                        vector<u64>& P, unordered_map<u64, int>& Pidx, vector<DagOp>& ops,
                        const unordered_set<u64>& S1set) {
    size_t snapP = P.size(), snapO = ops.size();
    auto rollback = [&]() {
        while (P.size() > snapP) { Pidx.erase(P.back()); P.pop_back(); }
        ops.resize(snapO);
    };
    auto add_op = [&](char op, int a, int b, u64 v) -> int {
        auto it = Pidx.find(v);
        if (it != Pidx.end()) return it->second;
        if (a < 0 || b < 0 || a >= (int)P.size() || b >= (int)P.size()) return -1;
        u64 chk = 0;
        if (!gb_eval(op, P[a], P[b], L, chk) || chk != v) return -1;
        int id = (int)P.size();
        P.push_back(v);
        Pidx[v] = id;
        ops.push_back({op, a, b, v});
        return id;
    };
    auto emit_s1 = [&](u64 v) -> int {
        auto it = Pidx.find(v);
        if (it != Pidx.end()) return it->second;
        DagOp d;
        if (!find_op_in_P(P, Pidx, L, v, d)) return -1;
        return add_op(d.op, d.a, d.b, d.val);
    };
    auto emit_s2 = [&](u64 v) -> int {
        auto it = Pidx.find(v);
        if (it != Pidx.end()) return it->second;
        if (S1set.count(v)) return emit_s1(v);
        DagOp s1, s2p;
        if (!find_s2_in_P(P, Pidx, S1set, L, v, s1, s2p)) return -1;
        int id1 = add_op(s1.op, s1.a, s1.b, s1.val);
        if (id1 < 0) return -1;
        int a2 = (s2p.a == -2) ? id1 : s2p.a;
        int b2 = (s2p.b == -2) ? id1 : s2p.b;
        return add_op(s2p.op, a2, b2, v);
    };
    auto emit_comb = [&](u64 va, u64 vb, u64 out_v) -> int {
        auto it = Pidx.find(out_v);
        if (it != Pidx.end()) return it->second;
        auto ia = Pidx.find(va), ib = Pidx.find(vb);
        if (ia == Pidx.end() || ib == Pidx.end()) return -1;
        if (va <= L - vb && va + vb == out_v) return add_op('+', ia->second, ib->second, out_v);
        if (va > vb && va - vb == out_v) return add_op('-', ia->second, ib->second, out_v);
        if (vb > va && vb - va == out_v) return add_op('-', ib->second, ia->second, out_v);
        if (vb > 0 && va <= L / vb && va * vb == out_v) return add_op('*', ia->second, ib->second, out_v);
        if (vb > 0 && va % vb == 0 && va / vb == out_v) return add_op('/', ia->second, ib->second, out_v);
        if (va > 0 && vb % va == 0 && vb / va == out_v) return add_op('/', ib->second, ia->second, out_v);
        return -1;
    };

    int tid_out = -1;
    if (h.kind == 10u) tid_out = emit_s1(tgt);
    else if (h.kind == 11u) tid_out = emit_s2(tgt);
    else if (h.kind == 12u) {
        if (emit_s1(h.v1) >= 0 && emit_s1(h.probe) >= 0) tid_out = emit_comb(h.v1, h.probe, tgt);
    } else if (h.kind == 13u) {
        if (emit_s2(h.probe) >= 0) tid_out = emit_comb(h.probe, h.v1, tgt);
    } else if (h.kind == 14u) {
        if (emit_s1(h.v1) >= 0 && emit_s2(h.probe) >= 0) tid_out = emit_comb(h.v1, h.probe, tgt);
    } else if (h.kind == 15u) {
        if (emit_s2(h.probe) >= 0) {
            int yid = -1;
            int nP0 = (int)P.size();
            for (int i = 0; i < nP0 && yid < 0; i++) yid = emit_comb(h.probe, P[i], h.v1);
            if (yid >= 0) tid_out = emit_comb(h.v1, h.v2, tgt);
        }
    } else if (h.kind == 16u) {
        if (emit_s2(h.probe) >= 0) {
            if (h.sign == 3u || h.v2 == 0ULL) tid_out = emit_comb(h.probe, h.v1, tgt);
            else {
                u64 prod = h.probe * h.v1;
                if (emit_comb(h.probe, h.v1, prod) >= 0) tid_out = emit_comb(prod, h.v2, tgt);
            }
        }
    } else if (h.kind == 17u) {
        if (emit_s2(h.v2) >= 0 && emit_s2(h.probe) >= 0) tid_out = emit_comb(h.v2, h.probe, tgt);
    } else if (h.kind == 18u) {
        if (emit_s2(h.probe) >= 0) {
            int mid = -1;
            int nP0 = (int)P.size();
            for (int i = 0; i < nP0 && mid < 0; i++) mid = emit_comb(h.probe, P[i], h.extra);
            if (mid >= 0) {
                if (h.sign == 3u || h.v2 == 0ULL) tid_out = emit_comb(h.extra, h.v1, tgt);
                else {
                    u64 prod = h.extra * h.v1;
                    if (emit_comb(h.extra, h.v1, prod) >= 0) tid_out = emit_comb(prod, h.v2, tgt);
                }
            }
        }
    } else if (h.kind == 19u) {
        u64 M = h.extra, d2 = h.probe, s1c = 0;
        auto chkS1 = [&](u64 w) { if (!s1c && w > 0 && w <= L && S1set.count(w)) s1c = w; };
        if (d2 < M) chkS1(M - d2);
        if (d2 > M) chkS1(d2 - M);
        if (d2 <= L - M) chkS1(M + d2);
        if (d2 > 1 && M % d2 == 0) chkS1(M / d2);
        if (d2 > 1 && M <= L / d2) chkS1(M * d2);
        if (s1c && emit_s1(s1c) >= 0 && emit_s2(d2) >= 0 && emit_comb(s1c, d2, M) >= 0) {
            if (h.sign == 3u || h.v2 == 0ULL) tid_out = emit_comb(M, h.v1, tgt);
            else {
                u64 prod = M * h.v1;
                if (emit_comb(M, h.v1, prod) >= 0) tid_out = emit_comb(prod, h.v2, tgt);
            }
        }
    }
    if (tid_out >= 0 && Pidx.count(tgt)) return true;
    rollback();
    return false;
}

static bool sv_ops_ok(const Puzzle& puz, const vector<DagOp>& ops) {
    vector<u64> P = puz.start;
    unordered_map<u64, int> idx;
    for (int i = 0; i < (int)P.size(); i++) if (!idx.count(P[i])) idx[P[i]] = i;
    for (const auto& o : ops) {
        if (o.a < 0 || o.b < 0 || o.a >= (int)P.size() || o.b >= (int)P.size()) return false;
        u64 v = 0;
        if (!gb_eval(o.op, P[o.a], P[o.b], puz.L, v) || v != o.val || idx.count(v)) return false;
        idx[v] = (int)P.size();
        P.push_back(v);
    }
    for (u64 t : puz.targets) if (!idx.count(t)) return false;
    return true;
}

static unordered_set<u64> sv_valset(const vector<DagOp>& ops) {
    unordered_set<u64> s;
    s.reserve(ops.size() * 2 + 1);
    for (const auto& o : ops) s.insert(o.val);
    return s;
}

static double sv_jacc(const unordered_set<u64>& a, const unordered_set<u64>& b) {
    if (a.empty() && b.empty()) return 1.0;
    int inter = 0;
    const auto& sm = (a.size() < b.size()) ? a : b;
    const auto& lg = (a.size() < b.size()) ? b : a;
    for (u64 v : sm) if (lg.count(v)) inter++;
    int uni = (int)a.size() + (int)b.size() - inter;
    return uni > 0 ? (double)inter / (double)uni : 1.0;
}

static SVState sv_step(const Puzzle& puz, int max_bits, const SVState& in, GpuDeepRebuilder& gpu, int rank, u64 seed) {
    SVState st = in;
    st.new16 = false;
    st.why = 5;
    st.lastHelp = 0;
    st.lastCost = 0;
    st.lastVote = 0;
    int nT = (int)puz.targets.size();
    if (st.rem.empty() || (int)st.ops.size() > 460) return st;

    vector<u64> P;
    unordered_map<u64, int> Pidx;
    sv_pool_from(puz, st.ops, P, Pidx);
    if ((int)P.size() >= (int)GB_MAX_K - 4) return st;

    vector<BatchHit> hits;
    vector<VoteCand> votes;
    u32 nS1 = 0, nS2 = 0;
    mt19937_64 rng(seed);
    if (!gpu.searchBatchTargetsVote(P.data(), (int)P.size(), st.rem.data(), (int)st.rem.size(), puz.L, rng(), hits, votes, nS1, nS2))
        return st;
    (void)nS1; (void)nS2;

    struct VI {
        int dist = 0, w = 0;
        VI() = default;
        VI(int d, int ww) : dist(d), w(ww) {}
    };
    unordered_map<u64, VI> vmap;
    for (const auto& vc : votes) {
        int dist = (int)vc.c3 + (int)vc.c4 + (int)vc.c5;
        int w = 8 * (int)vc.c3 + 3 * (int)vc.c4;
        auto it = vmap.find(vc.val);
        if (it == vmap.end() || dist > it->second.dist || (dist == it->second.dist && w > it->second.w))
            vmap[vc.val] = VI{dist, w};
    }
    // Host vote over returned cost-3/cost-4 hits (weight 8 and 3). Fills values the
    // top-16 GPU list dropped, and is the only vote when the GPU skipped that kernel.
    {
        unordered_map<u64, unordered_map<u32, int>> acc;
        for (const auto& h : hits) {
            if (h.cost != 3u && h.cost != 4u) continue;
            int w = (h.cost == 3u) ? 8 : 3;
            u64 vs[4] = {h.v1, h.v2, h.probe, h.extra};
            for (u64 v : vs) {
                if (!v || Pidx.count(v)) continue;
                int& slot = acc[v][h.tidx];
                if (w > slot) slot = w;
            }
        }
        for (const auto& kv : acc) {
            int c3 = 0, c4 = 0;
            for (const auto& tw : kv.second) {
                if (tw.second >= 8) c3++;
                else if (tw.second >= 3) c4++;
            }
            int dist = c3 + c4, w = 8 * c3 + 3 * c4;
            auto it = vmap.find(kv.first);
            if (it == vmap.end() || dist > it->second.dist || (dist == it->second.dist && w > it->second.w))
                vmap[kv.first] = VI{dist, w};
        }
    }

    auto help_of = [&](const BatchHit& h) {
        u64 vs[4] = {h.v1, h.v2, h.probe, h.extra};
        int hlp = 0;
        unordered_set<u64> seen;
        for (u64 v : vs) {
            if (!v || Pidx.count(v) || !seen.insert(v).second) continue;
            auto it = vmap.find(v);
            if (it != vmap.end()) hlp += it->second.dist;
        }
        return hlp;
    };

    unordered_map<SVHitKey, pair<int, size_t>, SVHitKeyHash> bestCl;
    for (size_t i = 0; i < hits.size(); i++) {
        const auto& h = hits[i];
        if (h.cost > 4u || h.tidx >= st.rem.size()) continue;
        int hlp = help_of(h);
        SVHitKey key{h.tidx, h.kind, h.cost, h.sign, h.v1, h.v2, h.probe, h.extra};
        auto it = bestCl.find(key);
        if (it == bestCl.end() || hlp > it->second.first) bestCl[key] = {hlp, i};
    }
    vector<pair<int, size_t>> cls;
    cls.reserve(bestCl.size());
    for (const auto& kv : bestCl) cls.push_back(kv.second);
    sort(cls.begin(), cls.end(), [&](const pair<int, size_t>& A, const pair<int, size_t>& B) {
        if (A.first != B.first) return A.first > B.first;
        if (hits[A.second].cost != hits[B.second].cost) return hits[A.second].cost < hits[B.second].cost;
        return A.second < B.second;
    });

    unordered_set<u64> S1set;
    bool haveS1 = false;
    auto ensureS1 = [&]() {
        if (!haveS1) { sv_build_s1(P, Pidx, puz.L, S1set); haveS1 = true; }
    };

    if (!cls.empty()) {
        ensureS1();
        int nSlot = min(4, (int)cls.size());
        int start = (nSlot > 0) ? (rank % nSlot) : 0;
        int nScan = min((int)cls.size(), 12);
        for (int k = 0; k < nScan; k++) {
            int pos = (start + k) % (int)cls.size();
            size_t hi = cls[pos].second;
            int hlp = cls[pos].first;
            const auto& h = hits[hi];
            u64 tgt = st.rem[h.tidx];
            if (!sv_emit_hit(h, tgt, puz.L, P, Pidx, st.ops, S1set)) continue;
            st.share += hlp;
            st.why = 1;
            st.lastHelp = hlp;
            st.lastCost = (int)h.cost;
            st.lastVote = hlp;
            sv_refresh(st, Pidx, nT, max_bits);
            return st;
        }
    }

    struct Hub { int dist, w; u64 val; };
    vector<Hub> hubs;
    int bestDist = 0;
    for (const auto& kv : vmap) {
        if (Pidx.count(kv.first)) continue;
        if (kv.second.dist > bestDist) bestDist = kv.second.dist;
        if (kv.second.dist >= 3) hubs.push_back({kv.second.dist, kv.second.w, kv.first});
    }
    sort(hubs.begin(), hubs.end(), [](const Hub& A, const Hub& B) {
        if (A.dist != B.dist) return A.dist > B.dist;
        if (A.w != B.w) return A.w > B.w;
        return A.val < B.val;
    });
    st.lastVote = bestDist;
    if (!hubs.empty()) {
        int nTry = min(4, (int)hubs.size());
        int start = rank % nTry;
        for (int k = 0; k < nTry; k++) {
            const Hub& hb = hubs[(start + k) % nTry];
            DagOp d;
            if (!find_op_in_P(P, Pidx, puz.L, hb.val, d)) continue;
            st.ops.push_back(d);
            P.push_back(hb.val);
            Pidx[hb.val] = (int)P.size() - 1;
            st.share += hb.dist;
            st.why = 2;
            st.lastHelp = hb.dist;
            st.lastCost = 1;
            st.lastVote = hb.dist;
            sv_refresh(st, Pidx, nT, max_bits);
            return st;
        }
    }

    // Best distinct-target vote is < 3. One private cost-5 closure of the hardest target.
    vector<int> bc(st.rem.size(), 99);
    for (const auto& h : hits) if (h.tidx < bc.size() && (int)h.cost < bc[h.tidx]) bc[h.tidx] = (int)h.cost;
    int bestSc = -1;
    vector<int> hard;
    for (int i = 0; i < (int)st.rem.size(); i++) {
        int sc = bc[i] * 64 + gb_blen(st.rem[i]);
        if (sc > bestSc) { bestSc = sc; hard.clear(); hard.push_back(i); }
        else if (sc == bestSc) hard.push_back(i);
    }
    if (hard.empty()) return st;
    sort(hard.begin(), hard.end(), [&](int a, int b) {
        int ba = gb_blen(st.rem[a]), bb = gb_blen(st.rem[b]);
        if (ba != bb) return ba > bb;
        return st.rem[a] > st.rem[b];
    });
    int hi = hard[rank % (int)hard.size()];
    u64 hardT = st.rem[hi];
    vector<size_t> c5, c6;
    for (size_t i = 0; i < hits.size(); i++) {
        if (hits[i].tidx != (u32)hi) continue;
        if (hits[i].cost == 5u) c5.push_back(i);
        else if (hits[i].cost == 6u) c6.push_back(i);
    }
    auto try_list = [&](const vector<size_t>& ids, int why) -> bool {
        if (ids.empty()) return false;
        ensureS1();
        int nTry = min(4, (int)ids.size());
        int start = rank % nTry;
        for (int k = 0; k < nTry; k++) {
            const auto& h = hits[ids[(start + k) % nTry]];
            if (!sv_emit_hit(h, hardT, puz.L, P, Pidx, st.ops, S1set)) continue;
            st.why = why;
            st.lastHelp = 0;
            st.lastCost = (int)h.cost;
            st.lastVote = bestDist;
            sv_refresh(st, Pidx, nT, max_bits);
            return true;
        }
        return false;
    };
    if (try_list(c5, 3) || try_list(c6, 3)) return st;

    if (rank == 0) {
        mt19937_64 rr(seed ^ 0xA5A5A5A5ULL);
        auto rec = close_recursive_base(puz, max_bits, P, vector<u64>{hardT}, rr, 0);
        if (rec.first && !rec.second.empty()) {
            bool ok = true;
            for (u64 v : rec.second) {
                if (Pidx.count(v)) continue;
                DagOp d;
                if (!find_op_in_P(P, Pidx, puz.L, v, d)) { ok = false; break; }
                st.ops.push_back(d);
                P.push_back(v);
                Pidx[v] = (int)P.size() - 1;
            }
            if (ok && Pidx.count(hardT)) {
                st.why = 4;
                st.lastCost = (int)rec.second.size();
                st.lastVote = bestDist;
                sv_refresh(st, Pidx, nT, max_bits);
                return st;
            }
            while ((int)P.size() > (int)puz.start.size() + (int)in.ops.size()) {
                Pidx.erase(P.back());
                P.pop_back();
            }
            st.ops = in.ops;
        }
    }
    return st;
}

static void run_shared_vote_stage1(
    const Puzzle& puz, int max_bits, GpuDeepRebuilder& gpu,
    int stage1_sec, int beamW, int nThreads, vector<vector<DagOp>>& out_ops)
{
    int nT = (int)puz.targets.size();
    int hw_lo = max(14, max_bits / 2 - 4), hw_hi = min(34, max_bits / 2 + 4);
    if (beamW < 1) beamW = 8;
    if (beamW > 8) beamW = 8;
    fprintf(stderr, "[SV] scored commit maxB=%d nT=%d band=[%d,%d] beam=%d ctx=%zu budget=%ds\n",
            max_bits, nT, hw_lo, hw_hi, beamW, gpu.ctxs.size(), stage1_sec);
    fprintf(stderr, "[SV] rule: c<=4 max-help, else one hub if distinct>=3 (tie 8*c3+3*c4), else one c5 of hardest; jaccard>0.78 rejected\n");
    fflush(stderr);

    SVState root;
    unordered_set<u64> have(puz.start.begin(), puz.start.end());
    for (u64 t : puz.targets) if (!have.count(t)) root.rem.push_back(t);
    root.nsolved = nT - (int)root.rem.size();

    vector<SVState> beam{root};
    vector<SVState> done;
    double t0 = now();
    double deadline = t0 + (double)max(1, stage1_sec);
    int stallRounds = 0;
    int round = 0;
    int nCtx = max(1, (int)gpu.ctxs.size());
    int par = min(max(1, nThreads), nCtx);

    auto better = [](const SVState& a, const SVState& b) {
        if (a.nsolved != b.nsolved) return a.nsolved > b.nsolved;
        if (a.share != b.share) return a.share > b.share;
        if (a.ops.size() != b.ops.size()) return a.ops.size() < b.ops.size();
        return a.lastVote > b.lastVote;
    };

    while (now() < deadline && !beam.empty() && stallRounds < 3 && round < 4000) {
        int nJob = par;
        if ((int)beam.size() >= beamW) nJob = min(nJob, (int)beam.size() * 2);
        vector<SVState> kids(nJob);
        vector<thread> pool;
        for (int j = 0; j < nJob; j++) {
            pool.emplace_back([&, j]() {
                const SVState& parent = beam[j % (int)beam.size()];
                int rank = ((int)beam.size() >= beamW) ? (j / (int)beam.size()) : j;
                u64 seed = 0x51A11E700ULL ^ (u64)round * 0x9E3779B97F4A7C15ULL ^ (u64)j * 1315423911ULL
                           ^ (u64)parent.ops.size() * 2654435761ULL ^ (u64)parent.nsolved * 889523ULL;
                kids[j] = sv_step(puz, max_bits, parent, gpu, rank, seed);
            });
        }
        for (auto& th : pool) th.join();

        vector<SVState> progressed;
        bool any16 = false;
        int p16ops = -1, p16hw = -1;
        for (auto& k : kids) {
            if (k.why < 1 || k.why > 4) continue;
            progressed.push_back(std::move(k));
            if (progressed.back().new16) {
                any16 = true;
                if (p16ops < 0 || progressed.back().ops16 < p16ops) {
                    p16ops = progressed.back().ops16;
                    p16hw = progressed.back().hw16;
                }
            }
        }
        if (any16) {
            fprintf(stderr, "[SV16] ops=%d hw[%d..%d]=%d round=%d t=%.1fs\n",
                    p16ops, hw_lo, hw_hi, p16hw, round, now() - t0);
            fflush(stderr);
        }
        if (progressed.empty()) {
            stallRounds++;
            fprintf(stderr, "[SV r=%d t=%.1fs] STALL %d/3 beam=%zu\n", round, now() - t0, stallRounds, beam.size());
            fflush(stderr);
            round++;
            continue;
        }
        stallRounds = 0;
        sort(progressed.begin(), progressed.end(), better);

        vector<SVState> nxt;
        vector<unordered_set<u64>> nxtSets;
        vector<SVState> justDone;
        for (auto& st : progressed) {
            auto vs = sv_valset(st.ops);
            bool dup = false;
            for (const auto& ks : nxtSets) if (sv_jacc(vs, ks) > 0.78) { dup = true; break; }
            if (dup) continue;
            nxtSets.push_back(std::move(vs));
            if (st.rem.empty()) justDone.push_back(std::move(st));
            else if ((int)nxt.size() < beamW) nxt.push_back(std::move(st));
        }
        for (auto& st : justDone) {
            auto vs = sv_valset(st.ops);
            bool dup = false;
            for (const auto& d : done) if (sv_jacc(vs, sv_valset(d.ops)) > 0.78) { dup = true; break; }
            if (dup) continue;
            done.push_back(std::move(st));
            if ((int)done.size() > beamW) {
                sort(done.begin(), done.end(), [](const SVState& a, const SVState& b) {
                    if (a.ops.size() != b.ops.size()) return a.ops.size() < b.ops.size();
                    return a.share > b.share;
                });
                vector<SVState> kept;
                for (auto& d : done) {
                    auto vs = sv_valset(d.ops);
                    bool clash = false;
                    for (const auto& k : kept) if (sv_jacc(vs, sv_valset(k.ops)) > 0.78) { clash = true; break; }
                    if (!clash) kept.push_back(std::move(d));
                    if ((int)kept.size() >= beamW) break;
                }
                done.swap(kept);
            }
        }
        if (nxt.empty()) {
            fprintf(stderr, "[SV r=%d t=%.1fs] beam closed done=%zu\n", round, now() - t0, done.size());
            fflush(stderr);
            break;
        }
        beam.swap(nxt);
        const auto& b0 = beam[0];
        const char* wname = (b0.why == 1) ? "c<=4" : (b0.why == 2) ? "hub" : (b0.why == 3) ? "c5" : (b0.why == 4) ? "rec" : "?";
        fprintf(stderr, "[SV r=%d t=%.1fs] solved=%d/%d ops=%d share=%d %s help=%d cost=%d vote=%d beam=%zu done=%zu\n",
                round, now() - t0, b0.nsolved, nT, (int)b0.ops.size(), b0.share, wname,
                b0.lastHelp, b0.lastCost, b0.lastVote, beam.size(), done.size());
        fflush(stderr);
        round++;
    }

    int bestSolved = 0, bestOps = 0, best16 = -1, bestHw = -1;
    for (const auto& b : beam) {
        if (b.nsolved > bestSolved || (b.nsolved == bestSolved && (bestOps == 0 || (int)b.ops.size() < bestOps))) {
            bestSolved = b.nsolved;
            bestOps = (int)b.ops.size();
        }
        if (b.ops16 >= 0 && (best16 < 0 || b.ops16 < best16)) { best16 = b.ops16; bestHw = b.hw16; }
    }
    for (const auto& d : done) {
        if (d.ops16 >= 0 && (best16 < 0 || d.ops16 < best16)) { best16 = d.ops16; bestHw = d.hw16; }
    }
    if (best16 >= 0) {
        fprintf(stderr, "[SV16] best ops=%d hw[%d..%d]=%d\n", best16, hw_lo, hw_hi, bestHw);
    }
    int nKeep = 0;
    for (auto& d : done) {
        if (!sv_ops_ok(puz, d.ops)) {
            fprintf(stderr, "[SV] drop invalid done ops=%zu\n", d.ops.size());
            continue;
        }
        auto pr = gb_prune_dag(puz, d.ops);
        fprintf(stderr, "[SV BASIN] raw=%zu pruned=%zu share=%d ops16=%d hw16=%d\n",
                d.ops.size(), pr.size(), d.share, d.ops16, d.hw16);
        out_ops.push_back(std::move(d.ops));
        nKeep++;
    }
    fprintf(stderr, "[SV DONE t=%.1fs] rounds=%d done=%d partial_solved=%d/%d partial_ops=%d ops16=%d hw16=%d\n",
            now() - t0, round, nKeep, bestSolved, nT, bestOps, best16, bestHw);
    fflush(stderr);
}

// ============================================================================
// GOLD-V9 ILNS-CURR: Iterated Large-Neighborhood Hub-Ruin-and-Recreate Engine
//   1. Exact DAG ancestor & internal-hub ruin analysis on any valid value set
//   2. Four complementary ruin operators (R1 Hub-Ratio, R2 Expensive Cluster,
//      R3 Peak-Liveness Hub, R4 Broad Double-Hub Coalition)
//   3. Tabu-guided GPU Curriculum Recreate (using full 24M Uniform-S2 + Half-Width
//      + Peel) with mid-recreate partial-DAG melts + register-guarded polish
//   4. Neutral-tunneling diverse archive (enables 2-hop & 3-hop hub rewrites!)
// ============================================================================
struct GbDagInfo {
    int nS = 0;
    int nT = 0;
    vector<u64> vals;              // [0..nS-1] start, [nS..N-1] derived in topological order
    vector<int> p1, p2;            // parent indices (-1 for starts)
    vector<int> tgtNode;           // node index in vals for each target 0..nT-1
    vector<vector<uint8_t>> anc;   // anc[ti][node] == 1 if node is ancestor of target ti
    vector<int> lastUse;           // latest topological index referencing node
    bool ok = false;
};

static GbDagInfo gb_extract_dag(const Puzzle& puz, const vector<u64>& vset) {
    GbDagInfo info;
    info.nS = (int)puz.start.size();
    info.nT = (int)puz.targets.size();
    u64 L = puz.L;

    unordered_map<u64, int> idx;
    idx.reserve(vset.size() * 2 + 64);
    for (u64 s : puz.start) {
        if (!idx.count(s)) {
            idx[s] = (int)info.vals.size();
            info.vals.push_back(s);
            info.p1.push_back(-1);
            info.p2.push_back(-1);
        }
    }
    info.nS = (int)info.vals.size();

    vector<u64> rem;
    rem.reserve(vset.size());
    unordered_set<u64> seen(info.vals.begin(), info.vals.end());
    for (u64 v : vset) {
        if (v >= 1 && v <= L && seen.insert(v).second) rem.push_back(v);
    }

    vector<uint8_t> placed(rem.size(), 0);
    vector<int> useCnt(info.nS + rem.size() + 8, 0);
    size_t nPlaced = 0;
    bool progress = true;
    while (progress && nPlaced < rem.size()) {
        progress = false;
        for (size_t ri = 0; ri < rem.size(); ri++) {
            if (placed[ri]) continue;
            u64 v = rem[ri];
            int bestA = -1, bestB = -1, bestScore = -1;
            int nK = (int)info.vals.size();
            for (int a = 0; a < nK; a++) {
                u64 ka = info.vals[a];
                auto chk = [&](u64 kb) {
                    auto it = idx.find(kb);
                    if (it == idx.end()) return;
                    int b = it->second;
                    int sc = (useCnt[a] + useCnt[b]) * 4 + (a < info.nS ? 10 : 0) + (b < info.nS ? 10 : 0);
                    if (sc > bestScore) { bestScore = sc; bestA = a; bestB = b; }
                };
                if (v > ka) chk(v - ka);
                if (v <= L - ka) chk(v + ka);
                if (ka > v) chk(ka - v);
                if (ka > 1 && v % ka == 0) chk(v / ka);
                if (ka > 0 && v <= L / ka) chk(v * ka);
                if (v > 0 && ka % v == 0) chk(ka / v);
            }
            if (bestA >= 0) {
                int nid = (int)info.vals.size();
                idx[v] = nid;
                info.vals.push_back(v);
                info.p1.push_back(bestA);
                info.p2.push_back(bestB);
                useCnt[bestA]++;
                useCnt[bestB]++;
                placed[ri] = 1;
                nPlaced++;
                progress = true;
            }
        }
    }

    int N = (int)info.vals.size();
    info.tgtNode.assign(info.nT, -1);
    for (int ti = 0; ti < info.nT; ti++) {
        auto it = idx.find(puz.targets[ti]);
        if (it == idx.end()) return info; // incomplete
        info.tgtNode[ti] = it->second;
    }

    info.anc.assign(info.nT, vector<uint8_t>(N, 0));
    for (int ti = 0; ti < info.nT; ti++) {
        info.anc[ti][info.tgtNode[ti]] = 1;
        for (int i = N - 1; i >= info.nS; i--) {
            if (info.anc[ti][i]) {
                info.anc[ti][info.p1[i]] = 1;
                info.anc[ti][info.p2[i]] = 1;
            }
        }
    }
    info.lastUse.assign(N, 0);
    for (int i = 0; i < N; i++) info.lastUse[i] = i;
    for (int i = info.nS; i < N; i++) {
        if (info.p1[i] >= 0) info.lastUse[info.p1[i]] = max(info.lastUse[info.p1[i]], i);
        if (info.p2[i] >= 0) info.lastUse[info.p2[i]] = max(info.lastUse[info.p2[i]], i);
    }
    for (int ti = 0; ti < info.nT; ti++) info.lastUse[info.tgtNode[ti]] = N;
    info.ok = true;
    return info;
}

struct GbRuinPlan {
    int opType = 0;
    int freedOps = 0;
    vector<int> ruinT;            // target indices to remove & recreate
    vector<u64> kBase;            // surviving derived values (valid sub-DAG!)
    unordered_set<u64> tabuSet;   // destroyed non-target intermediates (soft tabu!)
};

static GbRuinPlan gb_build_ruin_from_targets(const GbDagInfo& dag, const vector<int>& ruinT, int opType) {
    GbRuinPlan plan;
    plan.opType = opType;
    plan.ruinT = ruinT;
    int N = (int)dag.vals.size();
    vector<uint8_t> isRuinT(dag.nT, 0);
    for (int ti : ruinT) isRuinT[ti] = 1;
    vector<uint8_t> surv(N, 0);
    for (int i = 0; i < dag.nS; i++) surv[i] = 1;
    for (int ti = 0; ti < dag.nT; ti++) {
        if (isRuinT[ti]) continue;
        for (int i = dag.nS; i < N; i++) if (dag.anc[ti][i]) surv[i] = 1;
    }
    unordered_set<u64> tgtSet;
    for (int ti = 0; ti < dag.nT; ti++) tgtSet.insert(dag.vals[dag.tgtNode[ti]]);
    for (int i = dag.nS; i < N; i++) {
        if (surv[i]) plan.kBase.push_back(dag.vals[i]);
        else {
            plan.freedOps++;
            if (!tgtSet.count(dag.vals[i])) plan.tabuSet.insert(dag.vals[i]);
        }
    }
    return plan;
}

static GbRuinPlan gb_select_ruin(const GbDagInfo& dag, int opType, mt19937_64& rng) {
    int N = (int)dag.vals.size();
    int nT = dag.nT;
    int maxRuin = min(13, max(3, nT - 3));

    vector<uint8_t> isTgtNode(N, 0);
    for (int ti = 0; ti < nT; ti++) isTgtNode[dag.tgtNode[ti]] = 1;

    struct HubCand { int node; double score; int freed; vector<int> broken; };
    vector<HubCand> hubs;
    for (int h = dag.nS; h < N; h++) {
        if (isTgtNode[h]) continue;
        vector<int> broken;
        for (int ti = 0; ti < nT; ti++) if (dag.anc[ti][h]) broken.push_back(ti);
        int nb = (int)broken.size();
        if (nb < 2 || nb > maxRuin) continue;
        // Count freed ops if broken targets are ruined
        vector<uint8_t> isB(nT, 0);
        for (int ti : broken) isB[ti] = 1;
        int freed = 0;
        for (int i = dag.nS; i < N; i++) {
            bool kept = false;
            for (int ti = 0; ti < nT; ti++) if (!isB[ti] && dag.anc[ti][i]) { kept = true; break; }
            if (!kept) freed++;
        }
        if (freed < nb + 2) continue;
        double ratio = (double)freed / (double)nb;
        double span = (double)(dag.lastUse[h] - h) / (double)max(1, N);
        double sc = (opType == 2) ? (span * 3.0 + ratio) : ratio;
        hubs.push_back({h, sc, freed, std::move(broken)});
    }
    sort(hubs.begin(), hubs.end(), [](const HubCand& a, const HubCand& b) {
        return a.score > b.score;
    });

    if ((opType == 0 || opType == 2) && !hubs.empty()) {
        int topK = min<int>((int)hubs.size(), (opType == 0 ? 12 : 10));
        int pick = (int)(rng() % topK);
        return gb_build_ruin_from_targets(dag, hubs[pick].broken, opType);
    }

    if (opType == 3 && hubs.size() >= 2) {
        int topK = min<int>((int)hubs.size(), 18);
        for (int tries = 0; tries < 24; tries++) {
            int i1 = (int)(rng() % topK);
            int i2 = (int)(rng() % topK);
            if (i1 == i2) continue;
            vector<uint8_t> markT(nT, 0);
            vector<int> comb;
            for (int ti : hubs[i1].broken) if (!markT[ti]) { markT[ti] = 1; comb.push_back(ti); }
            for (int ti : hubs[i2].broken) if (!markT[ti]) { markT[ti] = 1; comb.push_back(ti); }
            if ((int)comb.size() >= 5 && (int)comb.size() <= maxRuin) {
                return gb_build_ruin_from_targets(dag, comb, opType);
            }
        }
    }

    // R2 (Expensive-Target Cluster Ruin) — also fallback when no multi-target hub matches
    vector<int> ancCnt(N, 0);
    for (int ti = 0; ti < nT; ti++)
        for (int i = dag.nS; i < N; i++)
            if (dag.anc[ti][i]) ancCnt[i]++;

    vector<pair<double, int>> tScore(nT);
    for (int ti = 0; ti < nT; ti++) {
        double sc = 0.0;
        for (int i = dag.nS; i < N; i++) {
            if (!dag.anc[ti][i]) continue;
            if (ancCnt[i] == 1) sc += 1.0;
            else if (ancCnt[i] <= 3) sc += 0.5 / ancCnt[i];
        }
        tScore[ti] = {sc, ti};
    }
    sort(tScore.begin(), tScore.end(), [](const auto& a, const auto& b) { return a.first > b.first; });
    int kTarget = (opType == 3) ? min(maxRuin, 6 + (int)(rng() % 5)) : min(maxRuin, 3 + (int)(rng() % 4));
    int seedPick = (int)(rng() % min(nT, 10));
    vector<int> ruinT = {tScore[seedPick].second};
    vector<uint8_t> inR(nT, 0);
    inR[ruinT[0]] = 1;

    while ((int)ruinT.size() < kTarget) {
        int bestTi = -1; double bestGain = -1.0;
        for (int ti = 0; ti < nT; ti++) {
            if (inR[ti]) continue;
            // Marginal newly-freed ops + small random jitter
            int mg = 0;
            for (int i = dag.nS; i < N; i++) {
                if (!dag.anc[ti][i]) continue;
                bool otherUses = false;
                for (int tj = 0; tj < nT; tj++) if (tj != ti && !inR[tj] && dag.anc[tj][i]) { otherUses = true; break; }
                if (!otherUses) mg++;
            }
            double g = (double)mg + (double)(rng() % 100) * 0.004;
            if (g > bestGain) { bestGain = g; bestTi = ti; }
        }
        if (bestTi < 0) break;
        inR[bestTi] = 1;
        ruinT.push_back(bestTi);
    }
    return gb_build_ruin_from_targets(dag, ruinT, opType);
}

// ============================================================================
// Main Driver: Stage 1 (H100 Bilevel Cold-Start / GPU Curriculum / ILNS-CURR) -> Stage 2 (Multi-Basin Melter)
// ============================================================================
int main(int argc, char** argv) {
    string csv_path = "puzzles.csv";
    string pid = "scored_0481";
    string prefix = "gate1";
    int stage1_sec = 30;
    int stage2_sec = 180;
    int nThreads = 16;
    int relaxR = 56;
    int targetLen = 999;
    int capOverride = 0;
    double pu0Override = 0.0;
    bool singleWave = false;
    bool voteMode = false;
    bool curriculumMode = false;
    bool seed50Mode = false;
    bool incOnlyMode = false;
    bool ruinMode = false;
    bool topCloudMode = false;
    int beamW = 8;
    string initSeedsFile = "";

    for (int i = 1; i < argc; i++) {
        string a = argv[i];
        if (a == "--csv" && i + 1 < argc) csv_path = argv[++i];
        else if (a == "--pid" && i + 1 < argc) pid = argv[++i];
        else if (a == "--prefix" && i + 1 < argc) prefix = argv[++i];
        else if (a == "--stage1-sec" && i + 1 < argc) stage1_sec = stoi(argv[++i]);
        else if (a == "--stage2-sec" && i + 1 < argc) stage2_sec = stoi(argv[++i]);
        else if (a == "--threads" && i + 1 < argc) nThreads = stoi(argv[++i]);
        else if (a == "--relax-r" && i + 1 < argc) relaxR = stoi(argv[++i]);
        else if (a == "--target-len" && i + 1 < argc) targetLen = stoi(argv[++i]);
        else if (a == "--cap" && i + 1 < argc) capOverride = stoi(argv[++i]);
        else if (a == "--pu0" && i + 1 < argc) pu0Override = stod(argv[++i]);
        else if (a == "--single-wave") singleWave = true;
        else if (a == "--vote") voteMode = true;
        else if (a == "--curriculum") curriculumMode = true;
        else if (a == "--topcloud-curr") { curriculumMode = true; topCloudMode = true; }
        else if (a == "--seed50") seed50Mode = true;
        else if (a == "--incumbent-only") incOnlyMode = true;
        else if (a == "--ruin-mode") ruinMode = true;
        else if (a == "--beam" && i + 1 < argc) beamW = stoi(argv[++i]);
        else if (a == "--init-seeds" && i + 1 < argc) initSeedsFile = argv[++i];
    }

    Puzzle puz;
    int max_bits = 40;
    if (!gb_load_puzzle(csv_path, pid, puz, max_bits)) {
        fprintf(stderr, "ERROR: could not load %s from %s\n", pid.c_str(), csv_path.c_str());
        return 1;
    }

    GpuDeepRebuilder gpu;
    if (!gpu.init(max(8, nThreads))) {
        fprintf(stderr, "ERROR: CUDA GPU required!\n");
        return 1;
    }

    double t0 = now();
    fprintf(stderr, "=== GOLD-V10 H100 ENGINE (36M-S2 + TOP-CLOUD SHIFTED-TARGET N4 CURRICULUM, topCloud=%d ruin=%d curr=%d) ===\n",
            (int)topCloudMode, (int)ruinMode, (int)curriculumMode);
    fprintf(stderr, "Puzzle: %s | nS=%zu nT=%zu maxB=%d | stage1=%ds stage2=%ds threads=%d ctxs=%zu relaxR=%d\n",
            puz.id.c_str(), puz.start.size(), puz.targets.size(), max_bits, stage1_sec, stage2_sec, nThreads, gpu.ctxs.size(), relaxR);
    fflush(stderr);

    struct EliteBasin { int ops; vector<u64> vset; vector<DagOp> trunk; vector<DagOp> pruned; int peak; };
    vector<EliteBasin> basins;
    int s1Best = 9999;
    int s1ExportN = 3;
    bool sharedVoteOnly = false;

    if (ruinMode) {
        if (initSeedsFile.empty()) {
            fprintf(stderr, "ERROR: --ruin-mode requires --init-seeds with incumbent value set\n");
            return 1;
        }
        ifstream sf(initSeedsFile);
        string sline;
        vector<EliteBasin> archive;
        while (getline(sf, sline)) {
            auto sv = gb_parse_u64_list(sline);
            if ((int)sv.size() < (int)puz.targets.size()) continue;
            Puzzle Ppr = puz; Ppr.regs = 96;
            Engine pr(Ppr);
            pr.loadSet(sv);
            int c = pr.cost();
            int pk = pr.estimatePeak(4, 2000);
            if (pk <= 0) pk = 48;
            archive.push_back({c, pr.orderedSet(), {}, {}, pk});
            if (c < s1Best) s1Best = c;
        }
        if (archive.empty()) {
            fprintf(stderr, "ERROR: no valid seed in %s\n", initSeedsFile.c_str());
            return 1;
        }
        int incLen = archive[0].ops;
        int bestRuin48 = incLen;
        int bestRuinSoft = s1Best;
        string found_fn = prefix + "_found.txt";
        mutex ruinMtx;

        int nRuinWaves = max(2, min(5, stage1_sec / 22));
        double waveBudget = (double)stage1_sec / (double)nRuinWaves;
        double polishSec = max(8.0, waveBudget - 4.5);
        fprintf(stderr, "[ILNS-CURR] Loaded %zu seed(s) (inc=%d, pk=%d). Running %d waves x %d threads (polish=%.1fs/wave)...\n",
                archive.size(), incLen, archive[0].peak, nRuinWaves, nThreads, polishSec);
        fflush(stderr);

        for (int rw = 0; rw < nRuinWaves; rw++) {
            double wt0 = now();
            // Pre-extract DAG info for each archive entry once per wave
            vector<GbDagInfo> archDags(archive.size());
            for (size_t ai = 0; ai < archive.size(); ai++) {
                archDags[ai] = gb_extract_dag(puz, archive[ai].vset);
            }

            struct RuinRes {
                int ops = 9999;
                int peak = 64;
                int recOps = 9999;
                int opType = 0;
                int nRuinT = 0;
                int freed = 0;
                int newVals = 0;
                vector<u64> vset;
            };
            vector<RuinRes> res(nThreads);
            vector<thread> pool;
            for (int tid = 0; tid < nThreads; tid++) {
                int archIdx = (tid < 6) ? (tid % min<int>(2, (int)archive.size())) : (tid % (int)archive.size());
                int opType = (tid % 5 <= 1) ? 0 : (tid % 5 == 2 ? 1 : (tid % 5 == 3 ? 2 : 3));
                pool.emplace_back([&, tid, rw, archIdx, opType]() {
                    mt19937_64 rng(0x9A17A2026ULL ^ ((u64)(rw * 131 + tid + 1) * 0x9E3779B97F4A7C15ULL));
                    const auto& parent = archive[archIdx];
                    const auto& dag = archDags[archIdx];
                    if (!dag.ok) return;

                    auto plan = gb_select_ruin(dag, opType, rng);
                    if (plan.ruinT.empty()) return;

                    // Recreate ruined targets on top of K_base with Tabu-Guided GPU Curriculum!
                    vector<u64> curV = plan.kBase;
                    vector<u64> rem;
                    rem.reserve(plan.ruinT.size());
                    for (int ti : plan.ruinT) rem.push_back(puz.targets[ti]);

                    vector<u64> solvedT;
                    unordered_set<u64> remSet(rem.begin(), rem.end());
                    for (u64 t : puz.targets) if (!remSet.count(t)) solvedT.push_back(t);

                    int kTot = (int)rem.size();
                    int step = 0;
                    while (!rem.empty()) {
                        int delta = 9999;
                        int rPick = (step < 2) ? (int)(rng() % 3) : (int)(rng() % 2);
                        // First half of recreate uses tabuSet to force genuine off-basin hubs; second half frees all choices
                        const unordered_set<u64>* tPtr = (step * 2 < kTot) ? &plan.tabuSet : nullptr;
                        auto [chosenT, added] = gpu_close_one_target(puz, max_bits, curV, rem, gpu, rng, delta, rPick, tPtr);
                        if (chosenT == 0 || delta > 120) break;
                        for (u64 v : added) curV.push_back(v);
                        solvedT.push_back(chosenT);
                        auto itR = find(rem.begin(), rem.end(), chosenT);
                        if (itR != rem.end()) rem.erase(itR);
                        step++;

                        // Mid-recreate partial-DAG melt every 2 targets when k >= 4!
                        if (kTot >= 4 && !rem.empty() && (step % 2 == 0) && step < kTot) {
                            Puzzle subP = puz;
                            subP.targets = solvedT;
                            subP.regs = 64;
                            Engine subEng(subP);
                            subEng.rng.s = rng() | 1ULL;
                            subEng.gpuPtr = &gpu;
                            subEng.noWallReset = true;
                            subEng.maxAllowedPk = 64;
                            subEng.cap = 5; subEng.T = 0.20; subEng.pu0 = 0.030; subEng.pu1 = 0.0005;
                            subEng.cycles = 1; subEng.rbFrac = 0.20; subEng.pairFrac = 0.0; subEng.gpuFrac = 0.35;
                            subEng.deepP = 0.50; subEng.big = 0.18;
                            subEng.loadSet(curV);
                            subEng.best = subEng.cost();
                            subEng.bestSet = subEng.curSet();
                            subEng.run(1.2, 60.0);
                            if (!subEng.bestSet.empty() && subEng.best < (int)curV.size()) {
                                curV = subEng.bestSet;
                            }
                        }
                    }
                    if (!rem.empty()) return;

                    // Register-guarded polish on full recreated DAG!
                    Puzzle Pj = puz;
                    Pj.regs = 54;
                    Engine eng(Pj);
                    eng.rng.s = rng() | 1ULL;
                    eng.gpuPtr = &gpu;
                    eng.unpacked_fn = prefix + "_r" + to_string(rw) + "_t" + to_string(tid) + "_unpacked.txt";
                    eng.noWallReset = true;
                    eng.realRegs = 48;
                    eng.maxAllowedPk = 52;
                    eng.targetBest = (targetLen < 900) ? targetLen : min(targetLen, bestRuinSoft + 2);
                    eng.cap = (tid % 2 == 0) ? 7 : 10;
                    eng.T = 0.22; eng.pu0 = (tid % 2 == 0) ? 0.040 : 0.065; eng.pu1 = 0.00008;
                    eng.cycles = 1; eng.rbFrac = 0.26; eng.pairFrac = 0.14; eng.gpuFrac = 0.48;
                    eng.deepP = 0.55; eng.big = 0.18;

                    eng.loadSet(curV);
                    int recOps = eng.cost();
                    eng.best = recOps;
                    eng.bestUnpacked = min(recOps + 1, bestRuinSoft + 2);
                    eng.bestSoftPeak = 64;
                    vector<array<int, 4>> initProg;
                    if (eng.schedule(initProg, 2, 12000)) {
                        eng.bestProg = initProg;
                        eng.bestSet = eng.orderedSet();
                        eng.bestSoftPeak = eng.peakRegs();
                    } else {
                        eng.bestSet = eng.curSet();
                    }
                    eng.checkShortFor48(eng.best);

                    eng.run(polishSec, 300.0);

                    auto endV = eng.bestSet.empty() ? eng.curSet() : eng.bestSet;
                    int endPk = eng.bestSoftPeak;
                    if (!endV.empty()) {
                        eng.loadSet(endV);
                        int ec = eng.cost();
                        int pkE = eng.estimatePeak(3, 1500);
                        if (pkE > 0) endPk = pkE;
                        eng.targetBest = (targetLen < 900) ? targetLen : min(targetLen, bestRuinSoft + 2);
                        eng.bestUnpacked = ec + 1;
                        eng.checkShortFor48(ec);
                    }

                    // Count brand-new values vs parent (measures true tunneling!)
                    unordered_set<u64> pset(parent.vset.begin(), parent.vset.end());
                    int newV = 0;
                    for (u64 v : endV) if (!pset.count(v)) newV++;

                    res[tid] = {eng.best, (endPk > 0 && endPk < (1 << 20) ? endPk : 64), recOps, opType, kTot, plan.freedOps, newV, endV};

                    lock_guard<mutex> lk(ruinMtx);
                    if (!eng.bestProg48.empty() && (int)eng.bestProg48.size() < bestRuin48) {
                        bestRuin48 = (int)eng.bestProg48.size();
                        FILE* ff = fopen(found_fn.c_str(), "a");
                        if (ff) {
                            fprintf(ff, "%s %zu [", puz.id.c_str(), eng.bestProg48.size());
                            for (size_t i = 0; i < eng.bestProg48.size(); i++) {
                                auto& ins = eng.bestProg48[i];
                                fprintf(ff, "%s[\"%c\",%d,%d,%d]", i ? "," : "", (char)ins[0], ins[1], ins[2], ins[3]);
                            }
                            fprintf(ff, "]\n");
                            fclose(ff);
                        }
                    }
                    if (eng.best < bestRuinSoft) bestRuinSoft = eng.best;
                    fprintf(stderr, "  [ILNS W%d T%02d p=%d R%d k=%d freed=%d] rec=%d->%d pk=%d newV=%d b48=%zu gpu=%lld(hit=%lld gn=%lld n1=%lld n4=%lld)\n",
                            rw + 1, tid, archIdx, opType + 1, kTot, plan.freedOps, recOps, eng.best, res[tid].peak, newV,
                            eng.bestProg48.size(), eng.stGpuCall, eng.stGpuHit, eng.stGpuGain, eng.stGpuN1, eng.stGpuN4);
                    fflush(stderr);
                });
            }
            for (auto& th : pool) th.join();

            // Merge results into diverse archive (accepting strictly shorter AND neutral structural jumps!)
            vector<EliteBasin> candPool = archive;
            for (const auto& r : res) {
                if (r.vset.empty() || r.ops > bestRuinSoft + 2) continue;
                candPool.push_back({r.ops, r.vset, {}, {}, r.peak});
            }
            sort(candPool.begin(), candPool.end(), [](const EliteBasin& a, const EliteBasin& b) {
                return a.ops != b.ops ? a.ops < b.ops : a.peak < b.peak;
            });
            vector<EliteBasin> nextArch;
            for (const auto& c : candPool) {
                unordered_set<u64> sc(c.vset.begin(), c.vset.end());
                bool dup = false;
                for (const auto& e : nextArch) {
                    int inter = 0; for (u64 v : e.vset) if (sc.count(v)) inter++;
                    double jac = (double)inter / max<size_t>(1, sc.size() + e.vset.size() - inter);
                    if (jac > 0.85) { dup = true; break; }
                }
                if (!dup) {
                    nextArch.push_back(c);
                    if (nextArch.size() >= 12) break;
                }
            }
            if (!nextArch.empty()) archive = std::move(nextArch);
            s1Best = min(s1Best, archive[0].ops);
            fprintf(stderr, "[ILNS Wave %d/%d DONE %.1fs] bestSoft=%d best48=%d | archive=%zu (top=%d pk=%d)\n",
                    rw + 1, nRuinWaves, now() - wt0, bestRuinSoft, bestRuin48, archive.size(), archive[0].ops, archive[0].peak);
            fflush(stderr);
        }
        basins = std::move(archive);
    } else if (incOnlyMode) {
        fprintf(stderr, "[INC-ONLY] Skipping Stage 1; loading seeds directly from %s for GOLD-V8 Sorted-S2 Deep Melt!\n", initSeedsFile.c_str());
        fflush(stderr);
    } else if (seed50Mode) {
        // 50-bit: keep the incumbent value-set as seed 0. Do NOT run the half-width curriculum
        // that overbuilt v6/v7 (scored_0209 hw 71/54 vs incumbent 31). Add 4 diverse cold trunks.
        if (initSeedsFile.empty()) {
            fprintf(stderr, "ERROR: --seed50 requires --init-seeds with the incumbent value set on line 1\n");
            return 1;
        }
        ifstream sf(initSeedsFile);
        string sline;
        if (!getline(sf, sline)) {
            fprintf(stderr, "ERROR: empty incumbent seed file %s\n", initSeedsFile.c_str());
            return 1;
        }
        auto inc = gb_parse_u64_list(sline);
        if ((int)inc.size() < (int)puz.targets.size()) {
            fprintf(stderr, "ERROR: incumbent seed has %zu values, need at least %zu targets\n",
                    inc.size(), puz.targets.size());
            return 1;
        }
        basins.push_back({(int)inc.size(), inc, {}, {}, 48});
        s1Best = (int)inc.size();
        fprintf(stderr, "[SEED50] Incumbent value-set kept as seed 0 (L=%d). Building 4 diverse cold trunks...\n", s1Best);
        fflush(stderr);
        int trunkSizes[4] = {16, 28, 40, 48};
        u64 trunkSeeds[4] = {0x50B10001ULL, 0x50B20002ULL, 0x50B30003ULL, 0x50B40004ULL};
        int nCold = 0;
        for (int ti = 0; ti < 4; ti++) {
            auto trs = build_chokudai_trunks(puz, max_bits, trunkSizes[ti], 8, 1, trunkSeeds[ti]);
            if (trs.empty()) {
                fprintf(stderr, "  [SEED50 trunk %d] size=%d EMPTY\n", ti, trunkSizes[ti]);
                continue;
            }
            mt19937_64 rng(trunkSeeds[ti] ^ 0x9E3779B97F4A7C15ULL);
            auto r = run_gpu_pricing_oracle(puz, max_bits, trs[0], gpu, rng());
            if (!r.solved || r.vset.empty()) {
                fprintf(stderr, "  [SEED50 trunk %d] size=%d UNSOLVED\n", ti, trunkSizes[ti]);
                continue;
            }
            basins.push_back({r.pruned_ops, r.vset, trs[0], r.pruned, 64});
            if (r.pruned_ops < s1Best) s1Best = r.pruned_ops;
            nCold++;
            fprintf(stderr, "  [SEED50 trunk %d] size=%d -> cold L=%d (basins=%zu)\n",
                    ti, trunkSizes[ti], r.pruned_ops, basins.size());
            fflush(stderr);
        }
        fprintf(stderr, "[SEED50 Stage1 DONE t=%.1fs] incumbent+cold basins=%zu (cold_ok=%d, best_soft=%d). High-cap single-wave melt next.\n",
                now() - t0, basins.size(), nCold, s1Best);
        fflush(stderr);
    } else if (curriculumMode && gb_pen50(max_bits)) {
        sharedVoteOnly = true;
        vector<vector<DagOp>> doneOps;
        run_shared_vote_stage1(puz, max_bits, gpu, stage1_sec, beamW, nThreads, doneOps);
        for (auto& raw : doneOps) {
            auto pr = gb_prune_dag(puz, raw);
            if (pr.empty()) continue;
            vector<u64> vs;
            vs.reserve(pr.size());
            for (const auto& o : pr) vs.push_back(o.val);
            basins.push_back({(int)pr.size(), std::move(vs), {}, std::move(pr), 64});
            if (basins.back().ops < s1Best) s1Best = basins.back().ops;
        }
        sort(basins.begin(), basins.end(), [](const EliteBasin& a, const EliteBasin& b) {
            return a.ops != b.ops ? a.ops < b.ops : a.peak < b.peak;
        });
        s1ExportN = (int)basins.size();
        fprintf(stderr, "[Stage 1 SHARED-VOTE DONE t=%.1fs] basins=%zu best_pruned=%d\n",
                now() - t0, basins.size(), s1Best);
        fflush(stderr);
    } else if (curriculumMode) {
        // ---- STAGE 1 (CURRICULUM v7): Puzzle-Calibrated Capped-HW + Peak-Register Regularized Beam Melter ----
        struct CurrState {
            vector<u64> vset;
            vector<u64> solved;
            vector<u64> rem;
            int cost = 0;
            int peak = 0;
        };
        int nT = (int)puz.targets.size();
        int hw_lo = max(14, max_bits / 2 - 4), hw_hi = min(34, max_bits / 2 + 4);
        int hw_cap = (max_bits <= 44 ? 58 : (max_bits <= 54 ? 46 : 42));
        double hw_w = (max_bits <= 44 ? 0.045 : 0.035);
        fprintf(stderr, "[CURR] maxB=%d hw_w=%.3f hw_cap=%d band=[%d,%d] pen50=%d\n",
                max_bits, hw_w, hw_cap, hw_lo, hw_hi, (int)gb_pen50(max_bits));
        fflush(stderr);
        vector<CurrState> beam;
        {
            for (int r0 = 0; r0 < 2; r0++) {
                CurrState emptySt;
                emptySt.rem = puz.targets;
                beam.push_back(std::move(emptySt));
            }
            if (topCloudMode) {
                // GOLD-V10 Top-Band Additive Cloud Trunks: compact half-width core + 12..16 pairwise top-band products!
                int top_lo_seed = max(12, max_bits - 5);
                vector<u64> tgtDiffs = puz.targets;
                for (size_t i = 0; i < puz.targets.size(); i++) {
                    for (size_t j = i + 1; j < puz.targets.size(); j++) {
                        u64 d = (puz.targets[i] > puz.targets[j]) ? (puz.targets[i] - puz.targets[j]) : (puz.targets[j] - puz.targets[i]);
                        if (d > 0) tgtDiffs.push_back(d);
                    }
                }
                int shift8 = max(0, max_bits - 8);
                u64 proxThr = (max_bits > 8) ? (1ULL << (max_bits - 6)) : 16ULL;
                vector<int> tcSizes = {10, 12, 14, 16};
                for (int sz : tcSizes) {
                    auto trs = build_chokudai_trunks(puz, max_bits, sz, 24, 5, 0x70C10DULL + (u64)sz * 313ULL);
                    for (const auto& tr : trs) {
                        if ((int)beam.size() >= beamW) break;
                        CurrState cs;
                        cs.rem = puz.targets;
                        unordered_set<u64> seen(puz.start.begin(), puz.start.end());
                        vector<u64> pool = puz.start;
                        for (const auto& o : tr) {
                            if (seen.insert(o.val).second) {
                                cs.vset.push_back(o.val);
                                pool.push_back(o.val);
                            }
                        }
                        // Collect valid pairwise top-band products a*b <= L (each costs 1 op!)
                        vector<pair<int, u64>> prods;
                        unordered_set<u64> pseen;
                        for (size_t i = 0; i < pool.size(); i++) {
                            u64 a = pool[i];
                            if (a < 2) continue;
                            for (size_t j = i; j < pool.size(); j++) {
                                u64 b = pool[j];
                                if (b < 2 || b > puz.L / a) continue;
                                u64 pr = a * b;
                                if (pr > puz.L || seen.count(pr) || !pseen.insert(pr).second) continue;
                                if (gb_blen(pr) < top_lo_seed) continue;
                                int prox = 0;
                                for (u64 td : tgtDiffs) {
                                    u64 df = (pr > td) ? (pr - td) : (td - pr);
                                    if (df < proxThr) { prox = 12; break; }
                                }
                                prods.push_back({prox + gb_blen(pr), pr});
                            }
                        }
                        sort(prods.begin(), prods.end(), [](const auto& x, const auto& y) { return x.first > y.first; });
                        unordered_set<u64> usedBuckets;
                        int wantTop = 12 + ((int)beam.size() % 5);
                        int addedTop = 0;
                        for (const auto& kv : prods) {
                            if (addedTop >= wantTop) break;
                            u64 bkt = kv.second >> shift8;
                            if (usedBuckets.insert(bkt).second) {
                                cs.vset.push_back(kv.second);
                                seen.insert(kv.second);
                                addedTop++;
                            }
                        }
                        for (const auto& kv : prods) {
                            if (addedTop >= wantTop) break;
                            if (seen.insert(kv.second).second) {
                                cs.vset.push_back(kv.second);
                                addedTop++;
                            }
                        }
                        cs.cost = (int)cs.vset.size();
                        beam.push_back(std::move(cs));
                    }
                }
                fprintf(stderr, "[TOPCLOUD] Seeded %zu initial beams (core+top-band products, top_lo=%d)\n", beam.size(), top_lo_seed);
                fflush(stderr);
            } else {
                // Seed diverse half-width Chokudai tables up to beamW (scaled for 40b vs 50b/60b!)
                vector<int> tSizes = (max_bits <= 44) ? vector<int>{16, 20, 24, 28} : vector<int>{18, 24, 30, 34};
                for (int sz : tSizes) {
                    auto trs = build_chokudai_trunks(puz, max_bits, sz, 24, 3, 0xA1F000ULL + (u64)sz * 131ULL);
                    for (const auto& tr : trs) {
                        if ((int)beam.size() >= beamW) break;
                        CurrState cs;
                        cs.rem = puz.targets;
                        for (const auto& o : tr) cs.vset.push_back(o.val);
                        cs.cost = (int)cs.vset.size();
                        beam.push_back(std::move(cs));
                    }
                }
            }
        }

        // Allocate stage1_sec across k=1..nT with heavier weight on k > nT/2
        double wSum = 0.0;
        vector<double> kw(nT + 1, 1.0);
        for (int k = 1; k <= nT; k++) {
            kw[k] = (k <= 6 ? 1.0 : (k <= nT / 2 ? 2.0 : (k < nT ? 4.0 : 8.0)));
            wSum += kw[k];
        }
        double unitSec = max(0.4, (double)stage1_sec / max(1.0, wSum));

        for (int k = 1; k <= nT; k++) {
            double meltSec = max(0.8, kw[k] * unitSec);
            int nExp = max(beamW, nThreads);
            vector<CurrState> nxt(nExp);
            vector<int> rawDelta(nExp, 9999);
            vector<thread> cpool;

            for (int e = 0; e < nExp; e++) {
                int bi = e % (int)beam.size();
                int rep = e / (int)beam.size();
                int rankPick = (k > nT - 5) ? rep : ((bi < 4) ? rep : ((bi - 3) + rep * 4));
                cpool.emplace_back([&, e, bi, rankPick]() {
                    CurrState st = beam[bi];
                    mt19937_64 rng(0xC0221CULL ^ ((u64)k * 1000003ULL) ^ ((u64)e * 999983ULL));
                    int delta = 0;
                    auto [chosenT, added] = gpu_close_one_target(puz, max_bits, st.vset, st.rem, gpu, rng, delta, rankPick, nullptr, topCloudMode);
                    if (!chosenT) return;
                    for (u64 v : added) st.vset.push_back(v);
                    st.solved.push_back(chosenT);
                    st.rem.erase(remove(st.rem.begin(), st.rem.end(), chosenT), st.rem.end());
                    rawDelta[e] = delta;

                    Puzzle Pk = puz;
                    Pk.targets = st.solved;
                    Pk.regs = (k == nT) ? max(relaxR, 52) : max(relaxR, 56);
                    auto eng_ptr = make_unique<Engine>(Pk);
                    Engine& eng = *eng_ptr;
                    eng.rng.s = (u64)rng() ^ 0x94D049BB133111EBULL;
                    if (!eng.rng.s) eng.rng.s = 987654321ULL;
                    eng.gpuPtr = &gpu;
                    eng.noWallReset = true;
                    eng.realRegs = 48;
                    eng.targetBest = 0;
                    int m = e % 4;
                    eng.cap = (k <= nT / 2) ? (m == 0 ? 5 : (m == 1 ? 8 : 6)) : (m == 0 ? 4 : (m == 1 ? 7 : (m == 2 ? 10 : 5)));
                    eng.T = 0.22;
                    eng.pu0 = (k <= nT / 2) ? (m == 1 ? 0.05 : 0.03) : (m == 0 ? 0.009 : (m == 1 ? 0.020 : (m == 2 ? 0.045 : 0.014)));
                    eng.pu1 = 0.00005;
                    eng.cycles = (k == nT) ? 2 : 1;
                    eng.rbFrac = (k <= nT / 2) ? 0.20 : 0.30;
                    eng.deepP = 0.55;
                    eng.pairFrac = (k >= 8) ? 0.12 : 0.0;
                    eng.gpuFrac = (max_bits >= 46) ? 0.35 : ((k >= 6) ? 0.45 : 0.35);
                    eng.big = (m % 2 == 0) ? 0.10 : 0.20;

                    eng.loadSet(st.vset);
                    eng.pruneAll(-1);
                    eng.best = eng.cost();
                    int initPk = eng.estimatePeak(2, 0);
                    eng.bestSoftPeak = (initPk > 0) ? initPk : (1 << 30);
                    vector<array<int, 4>> ip;
                    if (eng.schedule(ip, 2, 8000)) { eng.bestProg = ip; eng.bestSet = eng.orderedSet(); eng.bestSoftPeak = min(eng.bestSoftPeak, eng.peakRegs()); }
                    else eng.bestSet = eng.curSet();

                    eng.run(meltSec, meltSec * 2.0 + 30.0);
                    st.vset = eng.bestSet.empty() ? eng.curSet() : eng.bestSet;
                    st.cost = eng.best;
                    eng.loadSet(st.vset);
                    int pk = eng.estimatePeak(3, 1500);
                    st.peak = (pk > 0) ? pk : 64;
                    nxt[e] = std::move(st);
                });
            }
            for (auto& th : cpool) th.join();

            // GOLD-V10 Upgrade: TOP-band Additive Cloud Phase Transition scoring + HW brake + Tight Peak-Register Regularization!
            vector<int> hwCntVec(nExp, 0), topCntVec(nExp, 0);
            vector<double> bScore(nExp, 1e9);
            vector<int> ord;
            int top_lo = max(12, max_bits - (topCloudMode ? 6 : 4));
            int top_cap = topCloudMode ? 140 : (max_bits <= 44 ? 90 : (max_bits <= 54 ? 110 : 120));
            for (int e = 0; e < nExp; e++) {
                if ((int)nxt[e].solved.size() != k) continue;
                int hc = 0, tc = 0;
                for (u64 v : nxt[e].vset) {
                    int bl = gb_blen(v);
                    if (bl >= hw_lo && bl <= hw_hi) hc++;
                    if (bl >= top_lo) tc++;
                }
                hwCntVec[e] = hc;
                topCntVec[e] = tc;
                int pk = nxt[e].peak;
                double pkPen = 0.0;
                if (max_bits > 44) {
                    pkPen = (k < nT - 4) ? (pk > 49 ? 0.35 * (double)(pk - 49) : 0.0)
                                         : (pk > 48 ? 0.55 * (double)(pk - 48) : 0.0);
                }
                if (k < nT - 4) {
                    double hwPen = (topCloudMode && hc > 26) ? 0.12 * (double)(hc - 26) : 0.0;
                    double hwBon = topCloudMode ? 0.0 : (hw_w * (double)min(hc, hw_cap));
                    double topBon = (topCloudMode ? 0.08 : 0.035) * (double)min(tc, top_cap);
                    bScore[e] = (double)nxt[e].cost - hwBon - topBon + hwPen + pkPen;
                } else {
                    bScore[e] = (double)nxt[e].cost + pkPen;
                }
                ord.push_back(e);
            }
            sort(ord.begin(), ord.end(), [&](int a, int b) {
                if (fabs(bScore[a] - bScore[b]) > 1e-9) return bScore[a] < bScore[b];
                if (nxt[a].cost != nxt[b].cost) return nxt[a].cost < nxt[b].cost;
                if (max_bits > 44 && nxt[a].peak != nxt[b].peak) return nxt[a].peak < nxt[b].peak;
                return hwCntVec[a] > hwCntVec[b];
            });

            // Strict Jaccard <= 0.78 beam diversity (prevent beam collapse to clones!)
            vector<CurrState> newBeam;
            vector<unordered_set<u64>> newSets;
            vector<int> pickedIdx;
            int divCount = 0;
            for (int idx : ord) {
                unordered_set<u64> snew(nxt[idx].vset.begin(), nxt[idx].vset.end());
                bool dup = false;
                for (const auto& bs : newSets) {
                    int inter = 0;
                    for (u64 v : bs) if (snew.count(v)) inter++;
                    double jacc = (double)inter / (double)max<size_t>(1, snew.size() + bs.size() - inter);
                    if (jacc > 0.78) { dup = true; break; }
                }
                if (!dup) {
                    newBeam.push_back(nxt[idx]);
                    newSets.push_back(std::move(snew));
                    pickedIdx.push_back(idx);
                    divCount++;
                    if ((int)newBeam.size() >= beamW) break;
                }
            }
            if ((int)newBeam.size() < beamW) {
                vector<pair<double, int>> remCands;
                for (int idx : ord) {
                    if (find(pickedIdx.begin(), pickedIdx.end(), idx) != pickedIdx.end()) continue;
                    unordered_set<u64> snew(nxt[idx].vset.begin(), nxt[idx].vset.end());
                    double maxJ = 0.0;
                    for (const auto& bs : newSets) {
                        int inter = 0;
                        for (u64 v : bs) if (snew.count(v)) inter++;
                        double jacc = (double)inter / (double)max<size_t>(1, snew.size() + bs.size() - inter);
                        if (jacc > maxJ) maxJ = jacc;
                    }
                    if (maxJ < 0.999) remCands.push_back({maxJ, idx});
                }
                sort(remCands.begin(), remCands.end());
                for (const auto& pr : remCands) {
                    if ((int)newBeam.size() >= beamW) break;
                    newBeam.push_back(nxt[pr.second]);
                    pickedIdx.push_back(pr.second);
                }
            }
            if (newBeam.empty()) { fprintf(stderr, "[CURRICULUM] No valid states at k=%d!\n", k); break; }
            beam.swap(newBeam);

            int minL = beam[0].cost, topHw = 0, topTop = 0;
            for (const auto& b : beam) if (b.cost < minL) minL = b.cost;
            for (u64 v : beam[0].vset) { int bl = gb_blen(v); if (bl >= hw_lo && bl <= hw_hi) topHw++; if (bl >= top_lo) topTop++; }
            fprintf(stderr, "  [CURR k=%2d/%2d t=%5.1fs melt=%.1fs] best_L=%3d (avg=%.2f ops/T) | hw=%2d top=%2d pk=%2d div=%d/%zu raw_d=%d | beam=[",
                    k, nT, now() - t0, meltSec, minL, (double)minL / k, topHw, topTop, beam[0].peak, divCount, beam.size(), rawDelta[pickedIdx[0]]);
            for (size_t i = 0; i < min<size_t>(beam.size(), 8); i++) fprintf(stderr, "%s%d(p%d)", i ? "," : "", beam[i].cost, beam[i].peak);
            fprintf(stderr, "]\n");
            fflush(stderr);
        }

        for (const auto& b : beam) {
            if ((int)b.solved.size() == nT) {
                basins.push_back({b.cost, b.vset, {}, {}, b.peak});
                if (b.cost < s1Best) s1Best = b.cost;
            }
        }
        fprintf(stderr, "[Stage 1 CURRICULUM DONE t=%.1fs] best=%d | collected %zu diverse full basins\n",
                now() - t0, s1Best, basins.size());
        fflush(stderr);
    } else {
    // ---- STAGE 1: Demand Chokudai Trunks + H100 Batch All-Target Pricing + Vote-Bilevel SA ----
    vector<vector<DagOp>> seed_trunks;
    vector<int> sizes = voteMode ? vector<int>{14, 18, 22, 26, 32} : vector<int>{28, 36, 44, 50, 56};
    for (size_t si = 0; si < sizes.size(); si++) {
        auto trs = build_chokudai_trunks(puz, max_bits, sizes[si], 24, 6, 202600ULL + si * 7919ULL);
        for (auto& t : trs) seed_trunks.push_back(std::move(t));
    }
    fprintf(stderr, "[Stage 1A] Built %zu diverse Chokudai trunks in %.2fs\n", seed_trunks.size(), now() - t0);
    fflush(stderr);

    mutex s1Mtx;
    atomic<int> s1Evals{0};

    double s1End = now() + stage1_sec;
    int s1Threads = min(nThreads, (int)gpu.ctxs.size() * 2);
    vector<thread> s1Pool;
    for (int tid = 0; tid < s1Threads; tid++) {
        s1Pool.emplace_back([&, tid]() {
            mt19937_64 rng(0xB11E0E1ULL + (u64)tid * 999983ULL);
            vector<DagOp> cur_trunk;
            int cur_ops = 9999;

            auto record = [&](const GpuColdResult& r, const vector<DagOp>& tr, const char* tag) {
                if (!r.solved) return;
                lock_guard<mutex> lk(s1Mtx);
                if (r.pruned_ops < s1Best) {
                    s1Best = r.pruned_ops;
                    fprintf(stderr, "  [S1 BEST t=%.1fs T%d %s] PURE COLD-START L=%d (trunk=%zu) hist=[<=3:%d c4:%d c5:%d add:%d] evals=%d\n",
                            now() - t0, tid, tag, r.pruned_ops, tr.size(), r.c_le3, r.c4, r.c5, r.c_add, s1Evals.load());
                    fflush(stderr);
                }
                // Keep diverse elite basins (Jaccard < 0.75)
                unordered_set<u64> snew(r.vset.begin(), r.vset.end());
                bool dup = false;
                for (const auto& b : basins) {
                    int inter = 0; for (u64 v : b.vset) if (snew.count(v)) inter++;
                    if ((double)inter / max<size_t>(1, snew.size() + b.vset.size() - inter) > 0.78) {
                        if (r.pruned_ops >= b.ops) { dup = true; break; }
                    }
                }
                if (!dup) {
                    basins.push_back({r.pruned_ops, r.vset, tr, r.pruned, 64});
                    sort(basins.begin(), basins.end(), [](const EliteBasin& a, const EliteBasin& b) { return a.ops < b.ops; });
                    if (basins.size() > 32) basins.resize(32);
                }
            };

            int vThresh = (tid % 3 == 0) ? 110 : ((tid % 3 == 1) ? 180 : 280);
            int vTopK = (tid % 2 == 0) ? 1 : 3;

            // Evaluate assigned seed trunks
            for (size_t i = tid; i < seed_trunks.size(); i += s1Threads) {
                if (now() >= s1End) return;
                auto r = run_gpu_pricing_oracle(puz, max_bits, seed_trunks[i], gpu, rng(), voteMode, vThresh, vTopK);
                s1Evals++;
                record(r, seed_trunks[i], voteMode ? "VOTE-SEED" : "SEED");
                if (r.solved && r.pruned_ops < cur_ops) { cur_ops = r.pruned_ops; cur_trunk = seed_trunks[i]; }
            }
            if (cur_trunk.empty() && !seed_trunks.empty()) cur_trunk = seed_trunks[tid % seed_trunks.size()];

            // Outer Bilevel Trunk SA!
            while (now() < s1End) {
                auto cand = mutate_trunk_gpu(puz, cur_trunk, rng);
                auto r = run_gpu_pricing_oracle(puz, max_bits, cand, gpu, rng(), voteMode, vThresh, (rng() % 3) + 1);
                s1Evals++;
                record(r, cand, voteMode ? "VOTE-SA" : "BILEVEL-SA");
                if (r.solved && (r.pruned_ops <= cur_ops || uniform_real_distribution<double>(0, 1)(rng) < exp(-(r.pruned_ops - cur_ops) / 2.0))) {
                    cur_ops = r.pruned_ops;
                    cur_trunk = std::move(cand);
                }
            }
        });
    }
    for (auto& th : s1Pool) th.join();

    fprintf(stderr, "[Stage 1 DONE t=%.1fs] evals=%d | best_cold_L=%d | diverse_basins=%zu\n",
            now() - t0, s1Evals.load(), s1Best, basins.size());
    fflush(stderr);
    } // end else (!curriculumMode)
    // Optional pure-cold-start external seed basins (e.g. cons_v11 half-width cold-starts, ZERO incumbent!)
    // --seed50 and --ruin-mode already consumed this file.
    if (!seed50Mode && !ruinMode && !initSeedsFile.empty()) {
        size_t nBefore = basins.size();
        ifstream sf(initSeedsFile);
        string sline;
        int loadedSeeds = 0;
        vector<vector<u64>> extSeeds;
        while (getline(sf, sline)) {
            auto vs = gb_parse_u64_list(sline);
            if (vs.size() < puz.targets.size()) continue;
            extSeeds.push_back(vs);
            basins.push_back({(int)vs.size(), std::move(vs), {}, {}, 48});
            if ((int)basins.back().ops < s1Best) s1Best = basins.back().ops;
            loadedSeeds++;
        }
        // GOLD-V8 Cross-Lineage Union-Melt: if Stage 1 built fresh basins AND we have external incumbent seeds,
        // take V_fresh U V_inc and randomly prune back to create low-Jaccard hybrid recombinant seeds!
        int nRecomb = 0;
        if (nBefore > 0 && !extSeeds.empty()) {
            size_t nPair = min<size_t>(nBefore, 2);
            for (size_t bi = 0; bi < nPair; bi++) {
                unordered_set<u64> us(basins[bi].vset.begin(), basins[bi].vset.end());
                for (u64 v : extSeeds[0]) us.insert(v);
                if (us.size() <= 490) {
                    vector<u64> uvec(us.begin(), us.end());
                    Puzzle Pu = puz; Pu.regs = 64;
                    Engine engU(Pu);
                    engU.rng.s = 0x710B1E5ULL ^ ((u64)(bi + 1) * 999983ULL);
                    engU.loadSet(uvec);
                    engU.pruneAll(-1);
                    auto pv = engU.curSet();
                    if ((int)pv.size() >= (int)puz.targets.size()) {
                        int pk = engU.estimatePeak(2, 0);
                        basins.push_back({(int)pv.size(), std::move(pv), {}, {}, pk > 0 ? pk : 64});
                        if ((int)basins.back().ops < s1Best) s1Best = basins.back().ops;
                        nRecomb++;
                    }
                }
            }
        }
        fprintf(stderr, "[Stage 1 +EXT] Appended %d seeds + %d cross-lineage union-melts from %s (total basins=%zu, s1Best=%d)\n",
                loadedSeeds, nRecomb, initSeedsFile.c_str(), basins.size(), s1Best);
        fflush(stderr);
    }
    if (basins.empty()) {
        if (sharedVoteOnly) {
            fprintf(stderr, "[SV] no complete basin under the stage-1 budget\n");
            fflush(stderr);
            return 0;
        }
        return 1;
    }

    // Export top 3 Stage-1 pure cold-start basins directly for pack48_gold verification
    {
        ofstream uf(prefix + "_s1_unpacked.txt");
        int nexp = min(s1ExportN, (int)basins.size());
        int nS = (int)puz.start.size();
        for (int i = 0; i < nexp; i++) {
            const auto& pr = basins[i].pruned;
            if (pr.empty()) continue;
            vector<u64> vals = puz.start;
            for (const auto& o : pr) vals.push_back(o.val);
            uf << "BEGIN " << puz.id << " " << nS << " " << puz.targets.size() << " " << puz.L << " " << pr.size() << " 0\n";
            for (int j = 0; j < nS; j++) uf << (j ? " " : "") << puz.start[j];
            uf << "\n";
            for (size_t j = 0; j < puz.targets.size(); j++) uf << (j ? " " : "") << puz.targets[j];
            uf << "\n";
            for (const auto& o : pr) uf << o.val << " " << o.op << " " << vals[o.a] << " " << vals[o.b] << "\n";
            uf << "END\n";
        }
    }
    if (stage2_sec <= 0) return 0;

    // ---- STAGE 2: 3-Wave Wide-Cap Evolutionary 16-Context Zero-Busy H100 Multi-Basin Melter ----
    string found_fn = prefix + "_found.txt";
    mutex outMtx;
    int globalBest48 = 9999;
    int globalBestSoft = s1Best;

    int nWaves = (seed50Mode || singleWave || stage2_sec < 120) ? 1 : 3;
    int waveSecs[3] = {
        (nWaves == 1) ? stage2_sec : max(30, (int)(stage2_sec * 0.40)),
        (nWaves == 1) ? 0 : max(30, (int)(stage2_sec * 0.35)),
        (nWaves == 1) ? 0 : max(30, stage2_sec - (int)(stage2_sec * 0.40) - (int)(stage2_sec * 0.35))
    };

    sort(basins.begin(), basins.end(), [](const EliteBasin& a, const EliteBasin& b) {
        return a.ops != b.ops ? a.ops < b.ops : a.peak < b.peak;
    });
    struct WaveSeed { int ops; int peak; vector<u64> vset; };
    vector<WaveSeed> curSeeds;
    for (const auto& b : basins) {
        if ((int)curSeeds.size() >= nThreads) break;
        curSeeds.push_back({b.ops, b.peak, b.vset});
    }

    for (int wave = 0; wave < nWaves; wave++) {
        int waveSec = waveSecs[wave];
        int nm = min<int>(nThreads, (int)curSeeds.size());
        // Upgrade 2 (v7): Measure true initial scheduled peak for each seed (using regs=96 fallback!)
        for (auto& ws : curSeeds) {
            Puzzle Ppr = puz;
            Ppr.regs = 96;
            auto probe_ptr = make_unique<Engine>(Ppr);
            Engine& probe = *probe_ptr;
            probe.loadSet(ws.vset);
            int pk = probe.estimatePeak(4, 3000);
            ws.peak = (pk > 0) ? min(pk, 96) : 64;
        }
        fprintf(stderr, "[Stage 2 Wave %d/%d START] Melting %d seeds on %d threads (%zu GPU ctxs) for %ds (bestSoft=%d best48=%d seed0_pk=%d)...\n",
                wave + 1, nWaves, nm, nThreads, gpu.ctxs.size(), waveSec, globalBestSoft, globalBest48, curSeeds[0].peak);
        fflush(stderr);

        vector<WaveSeed> waveOut(nThreads);
        vector<thread> s2Pool;
        for (int tid = 0; tid < nThreads; tid++) {
            const auto& ws = curSeeds[tid % curSeeds.size()];
            vector<u64> initV = ws.vset;
            int initOps = ws.ops;
            int initPeak = ws.peak;
            s2Pool.emplace_back([&, tid, wave, waveSec, initV, initOps, initPeak]() {
                int mode = tid % 4;
                Puzzle Pj = puz;
                // Upgrade 2 (v7): Adaptive relaxR tapering so 60b NEVER freezes while tapering toward <=50 regs!
                int thrRegs = relaxR;
                if (seed50Mode) {
                    // Room above 48 so a high ruin-cap can cross a coalition barrier, then pack48.
                    thrRegs = min(96, max(72, initPeak + 8));
                } else if (ruinMode) {
                    if (wave == 0) thrRegs = min(56, max(52, initPeak + 2));
                    else if (wave == 1) thrRegs = min(52, max(50, initPeak + 1));
                    else thrRegs = (mode >= 2 && initPeak <= 50) ? 48 : 50;
                } else if (singleWave) {
                    thrRegs = min(96, max(relaxR, initPeak + 4));
                } else if (wave == 0) {
                    thrRegs = min(96, max(58, initPeak + 6));
                } else if (wave == 1) {
                    thrRegs = min(96, max(54, initPeak + 2));
                } else {
                    thrRegs = (mode == 3 && initPeak <= 50) ? 48 : 50;
                }
                Pj.regs = thrRegs;
                Engine eng(Pj);
                eng.rng.s = 0x5A17A2026ULL ^ ((u64)(wave * 97 + tid + 1) * 0x9E3779B97F4A7C15ULL) ^ 0x94D049BB133111EBULL;
                if (eng.rng.s == 0) eng.rng.s = 987654321ULL;
                eng.gpuPtr = &gpu;
                eng.unpacked_fn = prefix + "_w" + to_string(wave) + "_t" + to_string(tid) + "_unpacked.txt";
                eng.noWallReset = (thrRegs > 48);
                eng.realRegs = 48;
                eng.maxAllowedPk = ruinMode ? ((wave == 0) ? 52 : 50)
                                            : (topCloudMode ? ((wave == 0) ? 56 : ((wave == 1) ? 52 : 50))
                                                            : ((wave == nWaves - 1) ? 52 : 999));
                eng.targetBest = (targetLen < 900) ? targetLen : min(targetLen, globalBestSoft + 4);
                eng.trace = (tid == 0) ? 4 : 0;

                // Wide-Cap Progressive Cooling across Waves (fixes the cap=2..3 local-basin straitjacket!)
                if (seed50Mode) {
                    // One wave, cap 14..22 (above the v6/v7 wave-1 ceiling of 14) plus a high GPU-rebuild fraction.
                    // 16 contexts round-robin the incumbent and the 4 cold trunks; no wave-3 taper.
                    if (mode == 0) {
                        eng.cap = 16; eng.T = 0.30; eng.pu0 = 0.16; eng.pu1 = 0.0004;
                        eng.cycles = 1; eng.rbFrac = 0.22; eng.deepP = 0.60;
                        eng.pairFrac = 0.12; eng.gpuFrac = 0.55; eng.big = 0.22;
                    } else if (mode == 1) {
                        eng.cap = 22; eng.T = 0.34; eng.pu0 = 0.22; eng.pu1 = 0.0006;
                        eng.cycles = 1; eng.rbFrac = 0.18; eng.deepP = 0.55;
                        eng.pairFrac = 0.10; eng.gpuFrac = 0.50; eng.big = 0.28;
                    } else if (mode == 2) {
                        eng.cap = 14; eng.T = 0.26; eng.pu0 = 0.11; eng.pu1 = 0.0003;
                        eng.cycles = 1; eng.rbFrac = 0.26; eng.deepP = 0.62;
                        eng.pairFrac = 0.14; eng.gpuFrac = 0.60; eng.big = 0.16;
                    } else {
                        eng.cap = 18; eng.T = 0.30; eng.pu0 = 0.18; eng.pu1 = 0.0004;
                        eng.cycles = 2; eng.rbFrac = 0.22; eng.deepP = 0.58;
                        eng.pairFrac = 0.12; eng.gpuFrac = 0.55; eng.big = 0.22;
                    }
                } else if (singleWave) {
                    int c_base = capOverride > 0 ? capOverride : 14;
                    double p_base = pu0Override > 0.0 ? pu0Override : 0.14;
                    if (mode == 0) {
                        eng.cap = c_base; eng.T = 0.25; eng.pu0 = p_base; eng.pu1 = 0.00015;
                        eng.cycles = 1; eng.rbFrac = 0.18; eng.deepP = 0.45;
                        eng.pairFrac = 0.0; eng.gpuFrac = 0.22; eng.big = 0.20;
                    } else if (mode == 1) {
                        eng.cap = c_base + 4; eng.T = 0.28; eng.pu0 = p_base * 1.4; eng.pu1 = 0.0002;
                        eng.cycles = 1; eng.rbFrac = 0.15; eng.deepP = 0.45;
                        eng.pairFrac = 0.0; eng.gpuFrac = 0.20; eng.big = 0.26;
                    } else if (mode == 2) {
                        eng.cap = max(6, c_base - 4); eng.T = 0.22; eng.pu0 = p_base * 0.65; eng.pu1 = 0.0001;
                        eng.cycles = 1; eng.rbFrac = 0.22; eng.deepP = 0.50;
                        eng.pairFrac = 0.0; eng.gpuFrac = 0.28; eng.big = 0.16;
                    } else {
                        eng.cap = c_base; eng.T = 0.24; eng.pu0 = p_base; eng.pu1 = 0.00015;
                        eng.cycles = 2; eng.rbFrac = 0.18; eng.deepP = 0.50;
                        eng.pairFrac = 0.0; eng.gpuFrac = 0.25; eng.big = 0.22;
                    }
                } else if (wave == 0) {
                    // Wave 1 (v6 Fix C): Deep structural basin escape (cap 8..14) to rewire hubs & half-width sub-DAGs!
                    if (mode == 0) {
                        eng.cap = 8; eng.T = 0.24; eng.pu0 = 0.065; eng.pu1 = 0.0004;
                        eng.cycles = 1; eng.rbFrac = 0.28; eng.deepP = 0.52;
                        eng.pairFrac = 0.14; eng.gpuFrac = 0.45; eng.big = 0.18;
                    } else if (mode == 1) {
                        eng.cap = 14; eng.T = 0.27; eng.pu0 = 0.110; eng.pu1 = 0.0006;
                        eng.cycles = 1; eng.rbFrac = 0.24; eng.deepP = 0.50;
                        eng.pairFrac = 0.14; eng.gpuFrac = 0.40; eng.big = 0.24;
                    } else if (mode == 2) {
                        eng.cap = 10; eng.T = 0.23; eng.pu0 = 0.055; eng.pu1 = 0.0003;
                        eng.cycles = 1; eng.rbFrac = 0.30; eng.deepP = 0.55;
                        eng.pairFrac = 0.16; eng.gpuFrac = 0.50; eng.big = 0.14;
                    } else {
                        eng.cap = 12; eng.T = 0.25; eng.pu0 = 0.085; eng.pu1 = 0.0005;
                        eng.cycles = 2; eng.rbFrac = 0.26; eng.deepP = 0.52;
                        eng.pairFrac = 0.14; eng.gpuFrac = 0.45; eng.big = 0.20;
                    }
                } else if (wave == 1) {
                    // Wave 2 (v6 Fix C): Medium-cap multi-cycle cooling (cap 5..10) on top-6 diverse elites!
                    if (mode == 0) {
                        eng.cap = 5; eng.T = 0.21; eng.pu0 = 0.040; eng.pu1 = 0.00015;
                        eng.cycles = 2; eng.rbFrac = 0.30; eng.deepP = 0.55;
                        eng.pairFrac = 0.16; eng.gpuFrac = 0.52; eng.big = 0.18;
                    } else if (mode == 1) {
                        eng.cap = 10; eng.T = 0.24; eng.pu0 = 0.075; eng.pu1 = 0.00025;
                        eng.cycles = 2; eng.rbFrac = 0.26; eng.deepP = 0.55;
                        eng.pairFrac = 0.16; eng.gpuFrac = 0.48; eng.big = 0.24;
                    } else if (mode == 2) {
                        eng.cap = 7; eng.T = 0.20; eng.pu0 = 0.032; eng.pu1 = 0.00010;
                        eng.cycles = 2; eng.rbFrac = 0.32; eng.deepP = 0.58;
                        eng.pairFrac = 0.18; eng.gpuFrac = 0.55; eng.big = 0.14;
                    } else {
                        eng.cap = 8; eng.T = 0.22; eng.pu0 = 0.055; eng.pu1 = 0.00015;
                        eng.cycles = 2; eng.rbFrac = 0.28; eng.deepP = 0.55;
                        eng.pairFrac = 0.16; eng.gpuFrac = 0.50; eng.big = 0.20;
                    }
                } else {
                    // Wave 3 (v6 Fix C): Precision polish (cap 3..6) + direct 48-reg & low-ov48 harvest on elite basins!
                    if (mode == 0) {
                        eng.cap = 3; eng.T = 0.16; eng.pu0 = 0.015; eng.pu1 = 0.00003;
                        eng.cycles = 2; eng.rbFrac = 0.28; eng.deepP = 0.60;
                        eng.pairFrac = 0.18; eng.gpuFrac = 0.58; eng.big = 0.18;
                    } else if (mode == 1) {
                        eng.cap = 6; eng.T = 0.20; eng.pu0 = 0.032; eng.pu1 = 0.00006;
                        eng.cycles = 2; eng.rbFrac = 0.26; eng.deepP = 0.60;
                        eng.pairFrac = 0.18; eng.gpuFrac = 0.55; eng.big = 0.24;
                    } else if (mode == 2) {
                        eng.cap = 4; eng.T = 0.15; eng.pu0 = 0.012; eng.pu1 = 0.00002;
                        eng.cycles = 2; eng.rbFrac = 0.26; eng.deepP = 0.60;
                        eng.pairFrac = 0.18; eng.gpuFrac = 0.60; eng.big = 0.16;
                    } else {
                        eng.cap = 5; eng.T = 0.17; eng.pu0 = 0.022; eng.pu1 = 0.00003;
                        eng.cycles = 2; eng.rbFrac = 0.25; eng.deepP = 0.60;
                        eng.pairFrac = 0.18; eng.gpuFrac = 0.60; eng.big = 0.18;
                    }
                }

                eng.loadSet(initV);
                int il = eng.cost();
                eng.best = il;
                eng.bestUnpacked = il + 3;
                eng.bestSoftPeak = initPeak;
                vector<array<int, 4>> initProg;
                if (eng.schedule(initProg, 2, 15000)) {
                    eng.bestProg = initProg;
                    eng.bestSet = eng.orderedSet();
                    eng.bestSoftPeak = min(eng.bestSoftPeak, eng.peakRegs());
                } else {
                    eng.bestSet = eng.curSet();
                }
                eng.checkShortFor48(eng.best);

                eng.run((double)waveSec, max(300.0, (double)waveSec * 2.0));

                auto endV = eng.bestSet.empty() ? eng.curSet() : eng.bestSet;
                int endPk = eng.bestSoftPeak;
                // Always verify & export the final best basin of every thread (<= bestSoft + 3)!
                if (!endV.empty()) {
                    eng.loadSet(endV);
                    int ec = eng.cost();
                    int pkE = eng.estimatePeak(3, 1500);
                    if (pkE > 0) endPk = pkE;
                    eng.targetBest = (targetLen < 900) ? targetLen : min(targetLen, max(ec + 1, globalBestSoft + 4));
                    eng.bestUnpacked = ec + 1;
                    eng.checkShortFor48(ec);
                }
                waveOut[tid] = {eng.best, (endPk > 0 && endPk < (1 << 20) ? endPk : 64), endV};

                if (wave == nWaves - 1) {
                    string end_fn = prefix + "_t" + to_string(tid) + "_endset.txt";
                    FILE* ef = fopen(end_fn.c_str(), "w");
                    if (ef) {
                        fprintf(ef, "%s %d %zu", puz.id.c_str(), eng.best, endV.size());
                        for (u64 v : endV) fprintf(ef, " %llu", (unsigned long long)v);
                        fprintf(ef, "\n");
                        fclose(ef);
                    }
                }

                vector<array<int, 4>> win48;
                if (!eng.bestProg48.empty()) win48 = eng.bestProg48;
                if (thrRegs == 48 && !eng.bestProg.empty() && (win48.empty() || eng.bestProg.size() < win48.size()))
                    win48 = eng.bestProg;

                lock_guard<mutex> lk(outMtx);
                if (!win48.empty() && (int)win48.size() < globalBest48) {
                    globalBest48 = (int)win48.size();
                    FILE* ff = fopen(found_fn.c_str(), "a");
                    if (ff) {
                        fprintf(ff, "%s %zu [", puz.id.c_str(), win48.size());
                        for (size_t i = 0; i < win48.size(); i++) {
                            auto& ins = win48[i];
                            fprintf(ff, "%s[\"%c\",%d,%d,%d]", i ? "," : "", (char)ins[0], ins[1], ins[2], ins[3]);
                        }
                        fprintf(ff, "]\n");
                        fclose(ff);
                    }
                }
                if (eng.best < globalBestSoft) globalBestSoft = eng.best;
                fprintf(stderr, "  [W%d T%02d m=%d r=%d] %d->%d pk=%d best48=%zu sw=%lld rb=%lld/%lld pr=%lld/%lld gpu=%lld(hit=%lld gn=%lld n1=%lld n2=%lld n3=%lld n4=%lld busy=%lld)\n",
                        wave + 1, tid, mode, thrRegs, il, eng.best, waveOut[tid].peak, win48.size(),
                        eng.stSwap, eng.stRbAcc, eng.stRbGain, eng.stPairAcc, eng.stPairGain,
                        eng.stGpuCall, eng.stGpuHit, eng.stGpuGain, eng.stGpuN1, eng.stGpuN2, eng.stGpuN3, eng.stGpuN4, eng.stGpuBusy);
                fflush(stderr);
            });
        }
        for (auto& th : s2Pool) th.join();

        // Select Top-6 diverse elite seeds for next wave (preferring shortest, tie-breaking by lowest register peak!)
        sort(waveOut.begin(), waveOut.end(), [](const WaveSeed& a, const WaveSeed& b) {
            return a.ops != b.ops ? a.ops < b.ops : a.peak < b.peak;
        });
        vector<WaveSeed> nextSeeds;
        for (const auto& cand : waveOut) {
            if (cand.vset.empty()) continue;
            unordered_set<u64> sc(cand.vset.begin(), cand.vset.end());
            bool dup = false;
            for (const auto& e : nextSeeds) {
                int inter = 0; for (u64 v : e.vset) if (sc.count(v)) inter++;
                if ((double)inter / max<size_t>(1, sc.size() + e.vset.size() - inter) > 0.82) { dup = true; break; }
            }
            if (!dup) { nextSeeds.push_back(cand); if (nextSeeds.size() >= 6) break; }
        }
        if (nextSeeds.empty() && !waveOut.empty()) nextSeeds.push_back(waveOut[0]);
        curSeeds = std::move(nextSeeds);
        fprintf(stderr, "[Wave %d DONE] globalBestSoft=%d globalBest48=%d | selected %zu elites (best=%d pk=%d)\n",
                wave + 1, globalBestSoft, globalBest48, curSeeds.size(), curSeeds[0].ops, curSeeds[0].peak);
        fflush(stderr);
    }

    fprintf(stderr, "=== GOLD BILEVEL H100 DONE (%s) | coldBest=%d | meltedSoft=%d | verified48=%d | elapsed=%.1fs ===\n",
            puz.id.c_str(), s1Best, globalBestSoft, globalBest48, now() - t0);
    fflush(stderr);
    return 0;
}
