// Santa 2026 - GOLD WAVE: pack48_gold.cpp
// Exact algebraic + multi-step zero-extension rematerialization register packer.
// Upgrades pack48_exact_algebraic.cpp with:
//   1. Portable C++17/20 standard headers (compiles cleanly with Apple clang++ & Linux g++)
//   2. Explicit rematerialization budget: maxlen = incumbent_len - 1 (argv[4]),
//      allowing 1..min(3, maxlen - n) rematerializations of clogged <=16b / long-lived constants
//   3. Zero-extension rematerialization: finds 1-step (and 2-step for <=16b) recipes from
//      operands ALREADY LIVE at the late-use split point so peak pressure strictly drops!
//   4. Duplicate-value-safe normalize(), eval(), recipes(), pivotCatalog(), naryRewrite(),
//      safe coalesce() (never undoes peak-reducing rematerializations), and multi-cut windowBeam
//   5. Exact internal self-verifying register emitter (impossible to emit invalid JSON)
//
// Usage: ./pack48_gold <seconds> <threads> <seed> [maxlen] [cap=48] [max_remats=3]
// Stdin: id ns nt limit n, starts, targets, then n lines: value op a b.
// Stdout: exact <=cap register program as JSON, or null.

#include <algorithm>
#include <array>
#include <atomic>
#include <chrono>
#include <climits>
#include <cmath>
#include <cstdint>
#include <functional>
#include <iostream>
#include <mutex>
#include <numeric>
#include <random>
#include <stdexcept>
#include <string>
#include <thread>
#include <unordered_map>
#include <unordered_set>
#include <utility>
#include <vector>

using namespace std;
using I = long long;
using W = __int128_t;

struct R {
    int a = -1, b = -1;
    char op = 0;
    bool operator==(const R& x) const { return a == x.a && b == x.b && op == x.op; }
};

struct N {
    I v = 0;
    R r{};
};

struct S {
    vector<N> n;
    vector<int> order;
};

struct E {
    int peak = 0, at = 0, area = 0;
    long long cost = LLONG_MAX;
    vector<int> use, pos;
};

static int ns = 0, nt = 0, cap = 48, maxlen = 0, origLen = 0, maxRemats = 3;
static I lim = 0;
static vector<I> targets;
static string pid;

static thread_local mt19937_64 rng;
static atomic<bool> foundAny{false};
static atomic<int> bestFoundLen{INT_MAX};
static mutex outputMutex;
static S answer, bestState;
static E bestEval;
static atomic<long long> iterations{0}, rewires{0}, assocs{0}, swaps{0};
static atomic<long long> beamStates{0}, targeted{0}, remats{0};

static inline double nowSec() {
    return chrono::duration<double>(chrono::steady_clock::now().time_since_epoch()).count();
}

static inline double ur() {
    return (rng() >> 11) * 0x1.0p-53;
}

static inline I calc(I a, I b, char op) {
    W z = 0;
    if (op == '+') {
        z = W(a) + b;
    } else if (op == '-') {
        if (a <= b) return 0;
        z = W(a) - b;
    } else if (op == '*') {
        z = W(a) * b;
    } else if (op == '/') {
        if (!b || a % b) return 0;
        z = W(a) / b;
    } else {
        return 0;
    }
    return (z > 0 && z <= lim) ? (I)z : 0;
}

// Duplicate-value-safe normalize: preserves distinct rematerialized nodes while
// pruning unreachable nodes and enforcing valid topological order within maxlen.
static bool normalize(S& s, bool eager = false, bool pull = false) {
    int n = (int)s.n.size();
    vector<int> mark(n, 0), need(n, 0), rank(n, n), ind(n, 0), rem(n, 0);
    vector<vector<int>> users(n);
    unordered_map<I, vector<int>> ixAll;
    ixAll.reserve(n * 2 + 16);
    for (int i = 0; i < n; i++) ixAll[s.n[i].v].push_back(i);

    for (int k = 0; k < (int)s.order.size(); k++) {
        int u = s.order[k];
        if (u >= 0 && u < n) rank[u] = k;
    }

    function<bool(int)> dfs = [&](int v) -> bool {
        if (v < 0 || v >= n) return false;
        if (v < ns) { need[v] = 1; return true; }
        if (mark[v] == 1) return false; // cycle
        if (mark[v] == 2) return true;
        mark[v] = 1;
        need[v] = 1;
        auto r = s.n[v].r;
        if (r.a < 0 || r.b < 0 || r.a >= n || r.b >= n ||
            calc(s.n[r.a].v, s.n[r.b].v, r.op) != s.n[v].v ||
            !dfs(r.a) || !dfs(r.b)) {
            return false;
        }
        mark[v] = 2;
        return true;
    };

    // Choose a valid node for each target (prefer starts, else lowest rank in order).
    vector<int> targetNodes;
    targetNodes.reserve(nt);
    for (I t : targets) {
        auto it = ixAll.find(t);
        if (it == ixAll.end()) return false;
        const auto& cands = it->second;
        int chosen = -1;
        // Prefer start node if present
        for (int u : cands) {
            if (u < ns) { chosen = u; break; }
        }
        if (chosen < 0) {
            // Prefer copy that is already in order with smallest rank, or any valid copy
            int bestR = INT_MAX;
            for (int u : cands) {
                if (rank[u] < bestR) { bestR = rank[u]; chosen = u; }
            }
            if (chosen < 0) chosen = cands.front();
        }
        if (!dfs(chosen)) {
            bool okAlt = false;
            for (int u : cands) {
                if (u != chosen && dfs(u)) { chosen = u; okAlt = true; break; }
            }
            if (!okAlt) return false;
        }
        targetNodes.push_back(chosen);
    }

    if (pull) {
        vector<int> roots = targetNodes;
        shuffle(roots.begin(), roots.end(), rng);
        vector<int> seen(n, 0);
        int seq = 0;
        function<void(int)> visit = [&](int v) {
            if (v < ns || seen[v]) return;
            seen[v] = 1;
            auto r = s.n[v].r;
            if (rng() % 2) swap(r.a, r.b);
            visit(r.a);
            visit(r.b);
            rank[v] = seq++;
        };
        for (int v : roots) visit(v);
    }

    int wanted = 0;
    for (int v = ns; v < n; v++) {
        if (need[v]) {
            wanted++;
            auto r = s.n[v].r;
            for (int a : {r.a, r.b}) {
                rem[a]++;
                if (a >= ns) {
                    ind[v]++;
                    users[a].push_back(v);
                }
            }
        }
    }
    if (wanted > maxlen) return false;

    int live = 0;
    for (int i = 0; i < ns; i++) live += (rem[i] > 0);
    vector<int> ready;
    ready.reserve(wanted);
    for (int v = ns; v < n; v++) {
        if (need[v] && ind[v] == 0) ready.push_back(v);
    }

    s.order.clear();
    s.order.reserve(wanted);
    while (!ready.empty()) {
        int q = 0;
        long long score = LLONG_MAX;
        for (int k = 0; k < (int)ready.size(); k++) {
            int v = ready[k];
            auto r = s.n[v].r;
            int freed = (rem[r.a] == (r.a == r.b ? 2 : 1)) + (r.a != r.b && rem[r.b] == 1);
            int delta = (rem[v] > 0) - freed;
            long long z = rank[v];
            if (eager && delta <= 0 && (freed > 0 || live < cap)) {
                z -= 100000LL + 1000LL * freed;
            }
            if (z < score) {
                score = z;
                q = k;
            }
        }
        int v = ready[q];
        ready[q] = ready.back();
        ready.pop_back();
        s.order.push_back(v);
        auto r = s.n[v].r;
        rem[r.a]--;
        rem[r.b]--;
        if (rem[r.a] == 0) live--;
        if (r.a != r.b && rem[r.b] == 0) live--;
        live += (rem[v] > 0);
        for (int u : users[v]) {
            if (--ind[u] == 0) ready.push_back(u);
        }
    }
    return (int)s.order.size() == wanted && wanted <= maxlen;
}

static E eval(const S& s) {
    E e;
    int n = (int)s.n.size();
    e.use.assign(n, 0);
    e.pos.assign(n, -1);
    for (int k = 0; k < (int)s.order.size(); k++) {
        int v = s.order[k];
        e.pos[v] = k;
        auto r = s.n[v].r;
        e.use[r.a]++;
        e.use[r.b]++;
    }
    auto rem = e.use;
    int live = 0;
    for (int i = 0; i < ns; i++) live += (rem[i] > 0);
    e.peak = live;
    e.at = (live > 0 ? 1 : 0);
    for (int v : s.order) {
        auto r = s.n[v].r;
        int before = live;
        rem[r.a]--;
        rem[r.b]--;
        if (rem[r.a] == 0) live--;
        if (r.a != r.b && rem[r.b] == 0) live--;
        int width = max(before, live + 1);
        if (width > e.peak) {
            e.peak = width;
            e.at = 1;
        } else if (width == e.peak) {
            e.at++;
        }
        live += (rem[v] > 0);
        e.area += live;
    }
    // Primary: peak register pressure; secondary: steps at peak; tertiary: liveness area + small len tie-break
    e.cost = 100000LL * e.peak + 100LL * e.at + e.area + 25LL * (long long)s.order.size();
    return e;
}

// Duplicate-value-safe recipe enumeration over active nodes (starts + s.order)
static vector<vector<R>> recipes(const S& s) {
    int n = (int)s.n.size();
    vector<int> active;
    active.reserve(ns + s.order.size());
    for (int i = 0; i < ns; i++) active.push_back(i);
    for (int v : s.order) active.push_back(v);

    unordered_map<I, vector<int>> ixAll;
    ixAll.reserve(active.size() * 2 + 16);
    for (int u : active) ixAll[s.n[u].v].push_back(u);

    vector<vector<R>> out(n);
    auto add = [&](int a, int b, char op) {
        I z = calc(s.n[a].v, s.n[b].v, op);
        if (!z) return;
        auto it = ixAll.find(z);
        if (it == ixAll.end()) return;
        for (int v : it->second) {
            if (v >= ns && v != a && v != b && out[v].size() < 64) {
                out[v].push_back({a, b, op});
            }
        }
    };
    int na = (int)active.size();
    for (int ia = 0; ia < na; ia++) {
        int a = active[ia];
        for (int ib = ia; ib < na; ib++) {
            int b = active[ib];
            add(a, b, '+');
            add(a, b, '*');
            add(a, b, '-');
            add(b, a, '-');
            add(a, b, '/');
            add(b, a, '/');
        }
    }
    return out;
}

static bool shiftMove(S& s, const E& e) {
    int m = (int)s.order.size();
    if (m <= 1) return false;
    int at = (int)(rng() % m), v = s.order[at];
    auto r = s.n[v].r;
    int lo = max(e.pos[r.a], e.pos[r.b]) + 1, hi = m - 1;
    for (int k = at + 1; k < m; k++) {
        auto x = s.n[s.order[k]].r;
        if (x.a == v || x.b == v) { hi = k - 1; break; }
    }
    if (lo >= hi) return false;
    int to = lo + (int)(rng() % (hi - lo + 1));
    if (to == at) return false;
    if (to < at) rotate(s.order.begin() + to, s.order.begin() + at, s.order.begin() + at + 1);
    else rotate(s.order.begin() + at, s.order.begin() + at + 1, s.order.begin() + to + 1);
    return true;
}

static bool pressurePull(S& s, const E& e) {
    int n = (int)s.n.size(), m = (int)s.order.size();
    vector<int> last(n, -1);
    for (int k = 0; k < m; k++) {
        auto r = s.n[s.order[k]].r;
        last[r.a] = max(last[r.a], k);
        last[r.b] = max(last[r.b], k);
    }
    int mx = 0;
    vector<int> width(m, 0), cuts;
    for (int k = 0; k < m; k++) {
        int w = 0;
        for (int v = 0; v < n; v++) {
            if ((v < ns || e.pos[v] >= 0) && e.pos[v] < k && last[v] >= k) w++;
        }
        width[k] = w;
        mx = max(mx, w);
    }
    for (int k = 0; k < m; k++) if (width[k] >= mx - 1) cuts.push_back(k);
    if (cuts.empty()) return false;
    int cut = cuts[rng() % cuts.size()];
    vector<int> live;
    for (int v = 0; v < n; v++) {
        if ((v < ns || e.pos[v] >= 0) && e.pos[v] < cut && last[v] > cut) live.push_back(v);
    }
    if (live.empty()) return false;
    int v = live[rng() % live.size()], consumer = s.order[last[v]];
    vector<int> mark(n, 0), pulled;
    function<void(int)> visit = [&](int u) {
        if (u < ns || e.pos[u] < cut || mark[u]) return;
        mark[u] = 1;
        auto r = s.n[u].r;
        if (e.pos[r.a] > e.pos[r.b]) swap(r.a, r.b);
        visit(r.a);
        visit(r.b);
        pulled.push_back(u);
    };
    visit(consumer);
    if (pulled.empty()) return false;
    vector<int> order;
    order.reserve(m);
    for (int k = 0; k < cut; k++) order.push_back(s.order[k]);
    for (int u : pulled) order.push_back(u);
    for (int k = cut; k < m; k++) if (!mark[s.order[k]]) order.push_back(s.order[k]);
    s.order = std::move(order);
    return normalize(s, true);
}

static bool rootPull(S& s, const E& e) {
    unordered_set<I> ts(targets.begin(), targets.end());
    vector<int> roots;
    for (int v : s.order) if (ts.count(s.n[v].v)) roots.push_back(v);
    if (roots.size() < 2) return false;
    sort(roots.begin(), roots.end(), [&](int a, int b) { return e.pos[a] < e.pos[b]; });
    int a = (int)(rng() % roots.size()), b = (int)(rng() % roots.size());
    if (a == b) b = (a + 1) % (int)roots.size();
    swap(roots[a], roots[b]);
    vector<int> order, seen(s.n.size(), 0);
    function<void(int)> visit = [&](int v) {
        if (v < ns || seen[v]) return;
        seen[v] = 1;
        auto r = s.n[v].r;
        if (e.pos[r.a] > e.pos[r.b]) swap(r.a, r.b);
        visit(r.a);
        visit(r.b);
        order.push_back(v);
    };
    for (int v : roots) visit(v);
    s.order = std::move(order);
    return normalize(s, true);
}

static bool assocMove(S& s, const E& e) {
    unordered_set<I> ts(targets.begin(), targets.end());
    int root = s.order[rng() % s.order.size()];
    char rop = s.n[root].r.op;
    bool mul = (rop == '*' || rop == '/');
    vector<int> slots;
    vector<pair<int, int>> leaves;
    auto same = [&](int v) {
        if (v < ns) return false;
        char o = s.n[v].r.op;
        return mul ? (o == '*' || o == '/') : (o == '+' || o == '-');
    };
    function<void(int, int, bool)> flatten = [&](int v, int sign, bool force) {
        if ((force || (e.use[v] == 1 && !ts.count(s.n[v].v))) && same(v) && slots.size() < 4) {
            slots.push_back(v);
            auto r = s.n[v].r;
            flatten(r.a, sign, false);
            flatten(r.b, sign * ((r.op == '-' || r.op == '/') ? -1 : 1), false);
        } else {
            leaves.push_back({v, sign});
        }
    };
    flatten(root, 1, true);
    if (leaves.size() < 3 || leaves.size() > 5) return false;
    shuffle(leaves.begin(), leaves.end(), rng);
    vector<int> internals;
    for (int v : slots) if (v != root) internals.push_back(v);
    internals.push_back(root);
    int next = 0;
    bool ok = true;
    function<pair<int, int>(int, int)> build = [&](int l, int r) -> pair<int, int> {
        if (r - l == 1) return leaves[l];
        int mid = l + 1 + (int)(rng() % (r - l - 1));
        auto [a, sa] = build(l, mid);
        auto [b, sb] = build(mid, r);
        if (!ok) return {a, sa};
        char op;
        int sign;
        if (sa == sb) {
            op = mul ? '*' : '+';
            sign = sa;
        } else {
            op = mul ? '/' : '-';
            if (sa < 0) { swap(a, b); swap(sa, sb); }
            sign = 1;
            if (!mul && s.n[a].v < s.n[b].v) { swap(a, b); sign = -1; }
        }
        I z = calc(s.n[a].v, s.n[b].v, op);
        if (!z && mul && op == '/') { swap(a, b); sign = -sign; z = calc(s.n[a].v, s.n[b].v, op); }
        if (!z || next >= (int)internals.size()) { ok = false; return {a, sign}; }
        int v = internals[next++];
        s.n[v] = {z, {a, b, op}};
        return {v, sign};
    };
    I original = s.n[root].v;
    auto [last, sign] = build(0, (int)leaves.size());
    return ok && sign == 1 && last == root && s.n[root].v == original && normalize(s, true, false);
}

struct Pivot {
    int v, u;
    I z;
    R make, consume;
};

static vector<Pivot> pivotCatalog(const S& s, const E& e) {
    vector<int> active;
    active.reserve(ns + s.order.size());
    for (int i = 0; i < ns; i++) active.push_back(i);
    for (int v : s.order) active.push_back(v);

    unordered_map<I, vector<R>> cloud;
    unordered_set<I> known, ts(targets.begin(), targets.end());
    for (int u : active) known.insert(s.n[u].v);

    auto add = [&](int a, int b, char op) {
        I z = calc(s.n[a].v, s.n[b].v, op);
        if (z && !known.count(z) && cloud[z].size() < 8) cloud[z].push_back({a, b, op});
    };
    int na = (int)active.size();
    for (int ia = 0; ia < na; ia++) {
        int a = active[ia];
        for (int ib = ia; ib < na; ib++) {
            int b = active[ib];
            add(a, b, '+'); add(a, b, '*');
            add(a, b, '-'); add(b, a, '-');
            add(a, b, '/'); add(b, a, '/');
        }
    }
    int n = (int)s.n.size();
    vector<int> consumer(n, -1);
    for (int u : s.order) {
        auto r = s.n[u].r;
        consumer[r.a] = u;
        consumer[r.b] = u;
    }
    vector<Pivot> out;
    for (int v : s.order) {
        if (e.use[v] == 1 && !ts.count(s.n[v].v)) {
            int u = consumer[v];
            if (u < 0) continue;
            I t = s.n[u].v;
            auto hit = [&](W w, int c, char op, bool rev) {
                if (w <= 0 || w > lim) return;
                I z = (I)w;
                auto it = cloud.find(z);
                if (it == cloud.end()) return;
                for (auto r : it->second) {
                    if (r.a != v && r.b != v && r.a != u && r.b != u) {
                        out.push_back({v, u, z, r, rev ? R{c, v, op} : R{v, c, op}});
                    }
                }
            };
            for (int c : active) {
                if (c == v || c == u) continue;
                I x = s.n[c].v;
                hit(W(t) - x, c, '+', false);
                hit(W(t) + x, c, '-', false);
                hit(W(x) - t, c, '-', true);
                if (t % x == 0) hit(t / x, c, '*', false);
                hit(W(t) * x, c, '/', false);
                if (x % t == 0) hit(x / t, c, '/', true);
            }
        }
    }
    return out;
}

// Multi-cut exact-state windowed beam scheduler (up to 60-node window per pass).
static bool windowBeam(S& s, double deadline, int offset = 0) {
    for (int pass = 0; pass < 4; pass++) {
        E e = eval(s);
        if (e.peak <= cap) return true;
        int m = (int)s.order.size(), n = (int)s.n.size();
        vector<int> last(n, -1);
        for (int k = 0; k < m; k++) {
            auto r = s.n[s.order[k]].r;
            last[r.a] = max(last[r.a], k);
            last[r.b] = max(last[r.b], k);
        }
        int cut = -1;
        for (int k = 0; k < m; k++) {
            int w = 0;
            for (int v = 0; v < n; v++) {
                if ((v < ns || e.pos[v] >= 0) && e.pos[v] < k && last[v] >= k) w++;
            }
            auto r = s.n[s.order[k]].r;
            int freed = (last[r.a] == k) + (r.a != r.b && last[r.b] == k);
            if (max(w, w - freed + 1) > cap) { cut = k; break; }
        }
        if (cut < 0) return true;

        int L = max(0, cut - 25 + offset), R = min(m, L + 60);
        L = max(0, R - 60);
        int w = R - L;
        if (w <= 1) return false;

        vector<int> wi(n, -1);
        for (int i = 0; i < w; i++) wi[s.order[L + i]] = i;
        vector<uint64_t> deps(w, 0), users(n, 0);
        vector<int> suffix(n, 0);
        for (int k = L; k < m; k++) {
            auto r = s.n[s.order[k]].r;
            for (int v : {r.a, r.b}) {
                if (k < R) users[v] |= 1ULL << (k - L);
                else suffix[v] = 1;
            }
        }
        for (int i = 0; i < w; i++) {
            auto r = s.n[s.order[L + i]].r;
            for (int v : {r.a, r.b}) if (wi[v] >= 0) deps[i] |= 1ULL << wi[v];
        }
        int initial = 0;
        for (int v = 0; v < n; v++) {
            if ((v < ns || e.pos[v] >= 0) && e.pos[v] < L && (users[v] || suffix[v])) initial++;
        }
        if (initial > cap) return false;

        struct B { uint64_t mask; array<unsigned char, 60> seq; int live, area; };
        vector<B> cur(1);
        cur[0].mask = 0; cur[0].live = initial; cur[0].area = 0;
        bool okWin = true;
        for (int d = 0; d < w; d++) {
            if (nowSec() > deadline) return false;
            vector<B> next;
            unordered_map<uint64_t, int> seen;
            next.reserve(32768);
            for (const auto& b : cur) {
                for (int j = 0; j < w; j++) {
                    if (!(b.mask >> j & 1) && (deps[j] & b.mask) == deps[j]) {
                        uint64_t mask = b.mask | (1ULL << j);
                        int v = s.order[L + j];
                        auto r = s.n[v].r;
                        int freed = (!suffix[r.a] && !(users[r.a] & ~mask)) +
                                    (r.a != r.b && !suffix[r.b] && !(users[r.b] & ~mask));
                        if (max(b.live, b.live - freed + 1) > cap) continue;
                        int live = b.live - freed + (suffix[v] || bool(users[v] & ~mask));
                        int area = b.area + live;
                        auto it = seen.find(mask);
                        if (it != seen.end() && next[it->second].area <= area) continue;
                        B nb = b;
                        nb.mask = mask;
                        nb.seq[d] = (unsigned char)j;
                        nb.live = live;
                        nb.area = area;
                        if (it == seen.end()) {
                            seen[mask] = (int)next.size();
                            next.push_back(nb);
                        } else {
                            next[it->second] = nb;
                        }
                    }
                }
            }
            beamStates += (long long)next.size();
            if (next.empty()) { okWin = false; break; }
            auto less = [](const B& a, const B& b) { return a.area + 16 * a.live < b.area + 16 * b.live; };
            if (next.size() > 4096) {
                nth_element(next.begin(), next.begin() + 4096, next.end(), less);
                next.resize(4096);
            }
            cur = std::move(next);
        }
        if (!okWin) return false;
        auto b = *min_element(cur.begin(), cur.end(), [](const B& a, const B& b) { return a.area < b.area; });
        auto old = s.order;
        for (int j = 0; j < w; j++) s.order[L + j] = old[L + b.seq[j]];
        offset = 0;
    }
    return eval(s).peak <= cap;
}

static bool targetedRewrite(S& s, double deadline) {
    E e = eval(s);
    int n = (int)s.n.size(), m = (int)s.order.size();
    vector<int> last(n, -1);
    vector<vector<int>> cons(n);
    for (int k = 0; k < m; k++) {
        int u = s.order[k];
        auto r = s.n[u].r;
        for (int v : {r.a, r.b}) {
            last[v] = max(last[v], k);
            if (cons[v].empty() || cons[v].back() != u) cons[v].push_back(u);
        }
    }
    int L = -1, R = -1;
    for (int k = 0; k < m; k++) {
        int live = 0;
        for (int v = 0; v < n; v++) {
            if ((v < ns || e.pos[v] >= 0) && e.pos[v] < k && last[v] >= k) live++;
        }
        auto r = s.n[s.order[k]].r;
        int freed = (last[r.a] == k) + (r.a != r.b && last[r.b] == k);
        if (max(live, live - freed + 1) >= e.peak) {
            if (L < 0) L = k;
            R = k;
        }
    }
    if (L < 0) return false;
    auto rr = recipes(s);
    S best = s;
    E be = e;
    auto consider = [&](S c) {
        if (nowSec() > deadline || !normalize(c, true)) return;
        E ce = eval(c);
        targeted++;
        if (ce.cost < be.cost) { best = std::move(c); be = std::move(ce); }
    };
    for (int v = 0; v < n && nowSec() < deadline; v++) {
        if ((v < ns || e.pos[v] >= 0) && e.pos[v] < L && last[v] >= L) {
            vector<int> late;
            for (int u : cons[v]) if (e.pos[u] >= L) late.push_back(u);
            if (late.empty() || late.size() > 2) continue;
            vector<vector<::R>> alt;
            for (int u : late) {
                vector<::R> a;
                for (auto r : rr[u]) {
                    if (r.a != v && r.b != v && e.pos[r.a] < e.pos[u] && e.pos[r.b] < e.pos[u]) a.push_back(r);
                }
                alt.push_back(std::move(a));
            }
            if (alt[0].empty() || (alt.size() == 2 && alt[1].empty())) continue;
            for (auto a : alt[0]) {
                if (alt.size() == 1) {
                    S c = s; c.n[late[0]].r = a; consider(std::move(c));
                } else {
                    for (auto b : alt[1]) {
                        S c = s; c.n[late[0]].r = a; c.n[late[1]].r = b; consider(std::move(c));
                    }
                }
            }
        }
    }
    auto pc = pivotCatalog(s, e);
    shuffle(pc.begin(), pc.end(), rng);
    for (auto p : pc) {
        if (nowSec() > deadline) break;
        int at = e.pos[p.v];
        if (at < 0 || e.pos[p.u] < L) continue;
        bool bridge = (at < L && last[p.v] >= L);
        if (!bridge && e.pos[p.u] > R + 25) continue;
        S c = s;
        c.n[p.v] = {p.z, p.make};
        c.n[p.u].r = p.consume;
        consider(std::move(c));
    }
    if (be.cost < e.cost) { s = std::move(best); return true; }
    return false;
}

// GOLD UPGRADE: Zero-Extension 1-step & 2-step Rematerialization of clogged <=16b & long-lived constants.
// Splits live range of a node crossing the peak pressure interval by recomputing it right before
// its late consumer(s) from operands ALREADY ALIVE at the split point (zero live-range extension!).
static bool rematerializeOne(S& s, double deadline) {
    if ((int)s.order.size() >= maxlen) return false;
    E e = eval(s);
    int n = (int)s.n.size(), m = (int)s.order.size();
    vector<int> last(n, -1);
    vector<vector<int>> usesOf(n);
    for (int k = 0; k < m; k++) {
        auto r = s.n[s.order[k]].r;
        last[r.a] = max(last[r.a], k);
        last[r.b] = max(last[r.b], k);
        if (usesOf[r.a].empty() || usesOf[r.a].back() != k) usesOf[r.a].push_back(k);
        if (r.b != r.a && (usesOf[r.b].empty() || usesOf[r.b].back() != k)) usesOf[r.b].push_back(k);
    }

    // Identify peak pressure interval [L_pk, R_pk]
    int L_pk = -1, R_pk = -1;
    vector<int> stepWidth(m, 0);
    for (int k = 0; k < m; k++) {
        int live = 0;
        for (int v = 0; v < n; v++) {
            if ((v < ns || e.pos[v] >= 0) && e.pos[v] < k && last[v] >= k) live++;
        }
        auto r = s.n[s.order[k]].r;
        int freed = (last[r.a] == k) + (r.a != r.b && last[r.b] == k);
        stepWidth[k] = max(live, live - freed + 1);
        if (stepWidth[k] >= e.peak) {
            if (L_pk < 0) L_pk = k;
            R_pk = k;
        }
    }
    if (L_pk < 0) return false;

    // Collect candidate (v, split_idx) pairs straddling the peak cut, prioritizing <=16b constants & widest idle gaps!
    struct Cand { int v, j, gap; bool small16, crossesPeak; };
    vector<Cand> cands;
    for (int v = ns; v < n; v++) {
        if (e.pos[v] < 0 || usesOf[v].size() < 2) continue;
        bool small16 = (s.n[v].v <= 65535LL);
        const auto& us = usesOf[v];
        for (int j = 1; j < (int)us.size(); j++) {
            int g = us[j] - us[j - 1];
            if (g < 3) continue;
            bool cross = (us[j - 1] < L_pk && us[j] >= L_pk) || (us[j - 1] <= R_pk && us[j] > R_pk) ||
                         (us[j - 1] < R_pk && us[j] >= L_pk);
            if (!cross && !small16) continue;
            cands.push_back({v, j, g, small16, cross});
        }
    }
    sort(cands.begin(), cands.end(), [](const Cand& a, const Cand& b) {
        if (a.crossesPeak != b.crossesPeak) return a.crossesPeak > b.crossesPeak;
        if (a.small16 != b.small16) return a.small16 > b.small16;
        return a.gap > b.gap;
    });
    if (cands.size() > 96) cands.resize(96);

    S best = s;
    E be = e;
    auto tryRecipe = [&](int v, int splitPos, R rec) {
        S c = s;
        int nv = (int)c.n.size();
        c.n.push_back({c.n[v].v, rec});
        for (int k = splitPos; k < m; k++) {
            auto& r = c.n[c.order[k]].r;
            if (r.a == v) r.a = nv;
            if (r.b == v) r.b = nv;
        }
        c.order.insert(c.order.begin() + splitPos, nv);
        if (!normalize(c, true)) return;
        E ce = eval(c);
        if (ce.cost < be.cost) {
            best = std::move(c);
            be = std::move(ce);
        }
    };

    // Also try 2-step zero-extension rematerialization for <=16b constants when we have >= 2 budget!
    bool allow2Step = ((int)s.order.size() + 2 <= maxlen);

    for (const auto& cd : cands) {
        if (nowSec() > deadline) break;
        int v = cd.v;
        int splitPos = usesOf[v][cd.j];
        I targetV = s.n[v].v;

        // 1. Always test original recipe (fast path)
        tryRecipe(v, splitPos, s.n[v].r);

        // 2. Find ALL nodes ALREADY LIVE at splitPos (zero live-range extension!)
        vector<int> alive;
        alive.reserve(64);
        for (int u = 0; u < n; u++) {
            if (u == v) continue;
            if ((u < ns || e.pos[u] >= 0) && e.pos[u] < splitPos && last[u] >= splitPos) {
                alive.push_back(u);
            }
        }
        // Search 1-step zero-extension recipes from alive x alive
        int foundZeroExt = 0;
        int na = (int)alive.size();
        for (int ia = 0; ia < na && foundZeroExt < 6; ia++) {
            int a = alive[ia];
            I va = s.n[a].v;
            for (int ib = ia; ib < na && foundZeroExt < 6; ib++) {
                int b = alive[ib];
                I vb = s.n[b].v;
                if (calc(va, vb, '+') == targetV) { tryRecipe(v, splitPos, {a, b, '+'}); foundZeroExt++; }
                if (calc(va, vb, '*') == targetV) { tryRecipe(v, splitPos, {a, b, '*'}); foundZeroExt++; }
                if (calc(va, vb, '-') == targetV) { tryRecipe(v, splitPos, {a, b, '-'}); foundZeroExt++; }
                if (calc(vb, va, '-') == targetV) { tryRecipe(v, splitPos, {b, a, '-'}); foundZeroExt++; }
                if (calc(va, vb, '/') == targetV) { tryRecipe(v, splitPos, {a, b, '/'}); foundZeroExt++; }
                if (calc(vb, va, '/') == targetV) { tryRecipe(v, splitPos, {b, a, '/'}); foundZeroExt++; }
            }
        }

        // 3. If <=16b constant and no 1-step zero-extension found and budget >= 2, try 2-step zero-extension!
        if (cd.small16 && !foundZeroExt && allow2Step && be.peak > cap && na >= 2) {
            unordered_map<I, R> s1;
            s1.reserve(na * na * 2 + 16);
            auto put1 = [&](int a, int b, char op) {
                I z = calc(s.n[a].v, s.n[b].v, op);
                if (z && z <= 100000000LL && !s1.count(z)) s1[z] = {a, b, op};
            };
            for (int ia = 0; ia < na; ia++) {
                int a = alive[ia];
                put1(a, a, '/'); // 1 = a / a (always free from any live reg!)
                for (int ib = ia; ib < na; ib++) {
                    int b = alive[ib];
                    put1(a, b, '+'); put1(a, b, '-'); put1(b, a, '-');
                    put1(a, b, '*'); put1(a, b, '/'); put1(b, a, '/');
                }
            }
            bool hit2 = false;
            auto try2 = [&](int cIdx, char op2, bool rev, I needMid) {
                if (hit2 || needMid <= 0) return;
                auto it = s1.find(needMid);
                if (it == s1.end()) return;
                S c = s;
                int midIdx = (int)c.n.size();
                c.n.push_back({needMid, it->second});
                int nv = (int)c.n.size();
                c.n.push_back({targetV, rev ? R{cIdx, midIdx, op2} : R{midIdx, cIdx, op2}});
                for (int k = splitPos; k < m; k++) {
                    auto& r = c.n[c.order[k]].r;
                    if (r.a == v) r.a = nv;
                    if (r.b == v) r.b = nv;
                }
                c.order.insert(c.order.begin() + splitPos, {midIdx, nv});
                if (!normalize(c, true)) return;
                E ce = eval(c);
                if (ce.cost < be.cost) {
                    best = std::move(c);
                    be = std::move(ce);
                    hit2 = true;
                }
            };
            for (int ia = 0; ia < na && !hit2; ia++) {
                int cIdx = alive[ia];
                I vc = s.n[cIdx].v;
                if (targetV > vc) try2(cIdx, '+', false, targetV - vc);
                try2(cIdx, '-', false, targetV + vc);
                if (vc > targetV) try2(cIdx, '-', true, vc - targetV);
                if (vc > 0 && targetV % vc == 0) try2(cIdx, '*', false, targetV / vc);
                if (W(targetV) * vc <= lim) try2(cIdx, '/', false, targetV * vc);
                if (targetV > 0 && vc % targetV == 0) try2(cIdx, '/', true, vc / targetV);
            }
        }
        if (be.peak <= cap) break;
    }

    if (be.cost < e.cost) {
        s = std::move(best);
        remats++;
        return true;
    }
    return false;
}

static bool rematerializeMulti(S& s, double deadline) {
    bool any = false;
    int budget = min(maxRemats, max(0, maxlen - (int)s.order.size()));
    for (int step = 0; step < budget && nowSec() < deadline; step++) {
        if (eval(s).peak <= cap) break;
        if (!rematerializeOne(s, deadline)) break;
        any = true;
        // Quick windowBeam after each remat to see if peak already dropped to <= cap!
        if (eval(s).peak > cap && eval(s).peak <= cap + 2) {
            windowBeam(s, min(deadline, nowSec() + 0.15), 0);
        }
        if (eval(s).peak <= cap) break;
    }
    return any;
}

// Safe coalesce: only merges duplicate values if it does NOT increase peak above max(old_peak, cap).
static bool coalesceSafe(S& s) {
    E oldE = eval(s);
    S z;
    unordered_map<I, int> ix;
    vector<int> old(s.n.size(), -1);
    for (int i = 0; i < ns; i++) {
        old[i] = i;
        ix[s.n[i].v] = i;
        z.n.push_back(s.n[i]);
    }
    for (int v : s.order) {
        auto r = s.n[v].r;
        if (old[r.a] < 0 || old[r.b] < 0) return false;
        if (ix.count(s.n[v].v)) {
            old[v] = ix[s.n[v].v];
            continue;
        }
        old[v] = (int)z.n.size();
        ix[s.n[v].v] = old[v];
        z.n.push_back({s.n[v].v, {old[r.a], old[r.b], r.op}});
        z.order.push_back(old[v]);
    }
    if (!normalize(z, true)) return false;
    E newE = eval(z);
    if (newE.peak <= cap || newE.peak <= oldE.peak) {
        s = std::move(z);
        return true;
    }
    return false;
}

static bool naryRewrite(S& s, double deadline) {
    E e = eval(s);
    S best = s;
    E be = e;
    unordered_set<I> ts(targets.begin(), targets.end());
    for (int root : s.order) {
        if (nowSec() > deadline) break;
        bool mul = (s.n[root].r.op == '*');
        if (!mul && s.n[root].r.op != '+' && s.n[root].r.op != '-') continue;
        vector<int> slots;
        vector<pair<int, int>> leaves;
        function<void(int, int, bool)> flat = [&](int v, int sign, bool force) {
            char op = s.n[v].r.op;
            bool same = mul ? (op == '*') : (op == '+' || op == '-');
            if (v >= ns && same && (force || (e.use[v] == 1 && !ts.count(s.n[v].v)))) {
                slots.push_back(v);
                auto r = s.n[v].r;
                flat(r.a, sign, false);
                flat(r.b, sign * (r.op == '-' ? -1 : 1), false);
            } else {
                leaves.push_back({v, sign});
            }
        };
        flat(root, 1, true);
        int k = (int)leaves.size();
        if (k < 3 || k > 12) continue;
        int count = 1 << k;
        vector<I> val(count, 0);
        vector<int> sgn(count, 1), peak(count, 100000), area(count, INT_MAX), ready(count, -1), split(count, 0);
        for (int mask = 1; mask < count; mask++) {
            W sum = mul ? 1 : 0;
            int rt = -1;
            bool legal = true;
            for (int j = 0; j < k; j++) {
                if (mask >> j & 1) {
                    I v = s.n[leaves[j].first].v;
                    if (mul) {
                        if (sum > W(lim) / v) { legal = false; break; }
                        sum *= v;
                    } else {
                        sum += W(leaves[j].second) * v;
                    }
                    rt = max(rt, e.pos[leaves[j].first]);
                }
            }
            if (!legal || sum == 0 || sum > lim || sum < -W(lim)) continue;
            sgn[mask] = sum < 0 ? -1 : 1;
            val[mask] = (I)(sum < 0 ? -sum : sum);
            ready[mask] = rt;
            if (!(mask & (mask - 1))) { peak[mask] = 1; area[mask] = 0; continue; }
            int anchor = mask & -mask;
            for (int a = (mask - 1) & mask; a; a = (a - 1) & mask) {
                if (!(a & anchor)) continue;
                int b = mask ^ a;
                if (!b || !val[a] || !val[b] || peak[a] >= 100000 || peak[b] >= 100000) continue;
                int p = min(max(peak[a], peak[b] + 1), max(peak[b], peak[a] + 1));
                int ar = area[a] + area[b] + abs(ready[a] - ready[b]);
                if (p < peak[mask] || (p == peak[mask] && ar < area[mask])) {
                    peak[mask] = p;
                    area[mask] = ar;
                    split[mask] = a;
                }
            }
        }
        if (!split.back()) continue;
        S c = s;
        vector<int> inner;
        for (int v : slots) if (v != root) inner.push_back(v);
        inner.push_back(root);
        int next = 0;
        function<int(int)> build = [&](int mask) -> int {
            if (!(mask & (mask - 1))) return leaves[__builtin_ctz((unsigned)mask)].first;
            int a = split[mask], b = mask ^ a;
            int x = build(a), y = build(b);
            char op = mul ? '*' : '+';
            if (!mul && sgn[a] != sgn[b]) {
                op = '-';
                if (c.n[x].v < c.n[y].v) swap(x, y);
            }
            int v = inner[next++];
            c.n[v] = {val[mask], {x, y, op}};
            return v;
        };
        build(count - 1);
        if (!normalize(c, true)) continue;
        coalesceSafe(c);
        auto ce = eval(c);
        if (ce.cost < be.cost || ((int)c.order.size() < (int)best.order.size() && ce.peak <= be.peak)) {
            best = std::move(c);
            be = std::move(ce);
        }
    }
    if (be.cost < e.cost || best.order.size() < s.order.size()) {
        s = std::move(best);
        return true;
    }
    return false;
}

static void recordSolution(S cand) {
    // Try to drop any unnecessary rematerializations while staying <= cap!
    if ((int)cand.order.size() > origLen) coalesceSafe(cand);
    E ce = eval(cand);
    if (ce.peak > cap || (int)cand.order.size() > maxlen) return;
    lock_guard<mutex> g(outputMutex);
    int clen = (int)cand.order.size();
    if (!foundAny || clen < bestFoundLen.load()) {
        answer = std::move(cand);
        bestEval = std::move(ce);
        bestFoundLen.store(clen);
        foundAny.store(true);
    }
}

static void runWorker(S initial, double deadline, unsigned seed) {
    rng.seed(seed);
    S s = initial;
    if (eval(s).peak <= cap) {
        recordSolution(s);
        return;
    }
    double prep = min(deadline, nowSec() + 1.5);
    naryRewrite(s, min(prep, nowSec() + 0.35));
    targetedRewrite(s, prep);
    windowBeam(s, min(deadline, nowSec() + 0.8), int(seed % 17) - 8);
    if (eval(s).peak <= cap) {
        recordSolution(s);
        if (bestFoundLen.load() <= origLen) return;
    }

    // Immediate multi-step rematerialization attempt if maxlen > origLen
    if (eval(s).peak > cap && (int)s.order.size() < maxlen) {
        S sr = s;
        if (rematerializeMulti(sr, min(deadline, nowSec() + 0.6))) {
            if (eval(sr).peak <= cap) {
                recordSolution(sr);
            } else if (eval(sr).peak < eval(s).peak) {
                s = std::move(sr);
            }
        }
    }

    S best = s;
    normalize(s, true, (seed & 1) != 0);
    E e = eval(s), be = e;
    auto rr = recipes(s);
    auto pivots = pivotCatalog(s, e);
    int cycle = 0;
    double reset = nowSec() + 0.55;

    while (nowSec() < deadline) {
        if (foundAny && bestFoundLen.load() <= origLen) break; // Optimal length achieved!
        iterations++;
        S c = s;
        int k = (int)(rng() % 100);
        bool changed = false, values = false;
        if (k < 42) {
            changed = shiftMove(c, e);
        } else if (k < 51) {
            changed = pressurePull(c, e);
        } else if (k < 57) {
            changed = rootPull(c, e);
        } else if (k < 72) {
            int v = c.order[rng() % c.order.size()];
            if (v < (int)rr.size() && !rr[v].empty()) {
                c.n[v].r = rr[v][rng() % rr[v].size()];
                changed = normalize(c, true);
                if (changed) rewires++;
            }
        } else if (k < 92) {
            changed = assocMove(c, e);
            values = changed;
            if (changed) assocs++;
        } else if (k < 97) {
            if (!pivots.empty()) {
                auto p = pivots[rng() % pivots.size()];
                if (p.v < (int)c.n.size() && p.u < (int)c.n.size() &&
                    p.make.a < (int)c.n.size() && p.make.b < (int)c.n.size() &&
                    e.use[p.v] == 1 &&
                    calc(c.n[p.make.a].v, c.n[p.make.b].v, p.make.op) == p.z) {
                    c.n[p.v] = {p.z, p.make};
                    c.n[p.u].r = p.consume;
                    changed = normalize(c, true);
                }
            }
            values = changed;
            if (changed) swaps++;
        } else {
            changed = normalize(c, true, true);
        }
        if (!changed) continue;
        E ce = eval(c);
        double phase = fmod(nowSec(), 0.55) / 0.55;
        double temp = 12000.0 * pow(0.0001, phase);
        if (ce.cost <= e.cost || ur() < exp(double(e.cost - ce.cost) / temp)) {
            s = std::move(c);
            e = std::move(ce);
            if (values) rr = recipes(s);
        }
        if (e.cost < be.cost) { best = s; be = e; }
        if (e.peak <= cap) {
            recordSolution(s);
            if (bestFoundLen.load() <= origLen) break;
        }
        if (nowSec() > reset) {
            cycle++;
            if (cycle % 4 == 0) {
                S z = best;
                naryRewrite(z, min(deadline, nowSec() + 0.15));
                windowBeam(z, min(deadline, nowSec() + 0.15), int(rng() % 31) - 15);
                if (eval(z).peak > cap && (int)z.order.size() < maxlen) {
                    rematerializeMulti(z, min(deadline, nowSec() + 0.25));
                }
                E ze = eval(z);
                if (ze.cost < be.cost) { best = z; be = ze; }
                if (ze.peak <= cap) {
                    recordSolution(z);
                    if (bestFoundLen.load() <= origLen) break;
                }
            }
            // Also try fresh zero-remat path to see if a shorter solution without remat exists
            s = (cycle % 6 == 0) ? initial : best;
            normalize(s, (cycle & 1) != 0, cycle % 4 == 0);
            e = eval(s);
            rr = recipes(s);
            if (cycle % 4 == 0) pivots = pivotCatalog(s, e);
            reset = nowSec() + 0.55;
        }
    }
    lock_guard<mutex> g(outputMutex);
    if (!foundAny && be.cost < bestEval.cost) {
        bestEval = be;
        bestState = best;
    }
}

// Self-verifying exact register allocator and JSON emitter
static bool emitVerified(const S& s) {
    auto e = eval(s);
    if (e.peak > cap) return false;
    vector<int> reg(s.n.size(), -1), freeRegs, rem = e.use;
    for (int i = 0; i < ns; i++) {
        if (rem[i]) reg[i] = i;
        else freeRegs.push_back(i);
    }
    for (int i = ns; i < cap; i++) freeRegs.push_back(i);

    struct Ins { char op; int a, b, d; };
    vector<Ins> prog;
    prog.reserve(s.order.size());

    for (int v : s.order) {
        auto r = s.n[v].r;
        int a = reg[r.a], b = reg[r.b];
        if (a < 0 || b < 0) return false;
        rem[r.a]--;
        rem[r.b]--;
        if (rem[r.a] == 0) { freeRegs.push_back(a); reg[r.a] = -1; }
        if (r.b != r.a && rem[r.b] == 0) { freeRegs.push_back(b); reg[r.b] = -1; }
        if (freeRegs.empty()) return false;
        int d = freeRegs.back();
        freeRegs.pop_back();
        reg[v] = d;
        prog.push_back({r.op, a, b, d});
        if (rem[v] == 0) { freeRegs.push_back(d); reg[v] = -1; }
    }

    // Independent exact replay verification
    vector<I> regs(cap, 0);
    unordered_set<I> seen;
    for (int i = 0; i < ns; i++) { regs[i] = s.n[i].v; seen.insert(regs[i]); }
    for (const auto& ins : prog) {
        if (ins.a < 0 || ins.a >= cap || ins.b < 0 || ins.b >= cap || ins.d < 0 || ins.d >= cap) return false;
        if (regs[ins.a] <= 0 || regs[ins.b] <= 0) return false;
        I v = calc(regs[ins.a], regs[ins.b], ins.op);
        if (!v) return false;
        regs[ins.d] = v;
        seen.insert(v);
    }
    for (I t : targets) {
        if (!seen.count(t)) return false;
    }

    cout << "[";
    for (size_t i = 0; i < prog.size(); i++) {
        if (i) cout << ",";
        cout << "[\"" << prog[i].op << "\"," << prog[i].a << "," << prog[i].b << "," << prog[i].d << "]";
    }
    cout << "]\n";
    return true;
}

int main(int argc, char** argv) {
    ios::sync_with_stdio(false);
    cin.tie(nullptr);
    double seconds = argc > 1 ? stod(argv[1]) : 15.0;
    int threads = argc > 2 ? max(1, stoi(argv[2])) : 4;
    unsigned seed = argc > 3 ? (unsigned)stoul(argv[3]) : 6208u;

    int nInput = 0;
    if (!(cin >> pid >> ns >> nt >> lim >> nInput)) {
        cerr << "invalid header\n";
        return 2;
    }
    origLen = nInput;
    maxlen = (argc > 4) ? stoi(argv[4]) : nInput;
    if (maxlen < nInput) maxlen = nInput;
    if (argc > 5) cap = stoi(argv[5]);
    if (argc > 6) maxRemats = max(0, stoi(argv[6]));

    S s;
    unordered_map<I, int> latestIdx;
    s.n.reserve(ns + nInput + 16);
    for (int i = 0; i < ns; i++) {
        I v;
        cin >> v;
        latestIdx[v] = i;
        s.n.push_back({v, {}});
    }
    targets.resize(nt);
    for (int i = 0; i < nt; i++) cin >> targets[i];

    // Sequential read: latestIdx[x] binds to the most recently defined copy of x,
    // cleanly supporting BOTH unique-value DAGs and already-rematerialized DAGs!
    for (int i = 0; i < nInput; i++) {
        I v, a, b;
        char op;
        cin >> v >> op >> a >> b;
        auto ita = latestIdx.find(a);
        auto itb = latestIdx.find(b);
        if (ita == latestIdx.end() || itb == latestIdx.end()) {
            cerr << "missing operand value at line " << i << "\n";
            return 2;
        }
        int idx = (int)s.n.size();
        s.n.push_back({v, {ita->second, itb->second, op}});
        latestIdx[v] = idx;
        s.order.push_back(idx);
    }
    if (!cin || !normalize(s)) {
        cerr << "invalid input DAG\n";
        return 2;
    }

    E original = eval(s);
    bestEval = original;
    bestState = s;

    double start = nowSec();
    vector<thread> pool;
    for (int j = 0; j < threads; j++) {
        pool.emplace_back(runWorker, s, start + seconds, seed + (unsigned)j * 99991u);
    }
    for (auto& t : pool) t.join();

    bool emitted = false;
    if (foundAny) {
        emitted = emitVerified(answer);
    }
    if (!emitted) cout << "null\n";

    int outLen = emitted ? (int)answer.order.size() : (int)s.order.size();
    int outPeak = emitted ? eval(answer).peak : bestEval.peak;
    int addedRemats = emitted ? max(0, outLen - origLen) : 0;
    cerr << pid
         << " initial_peak=" << original.peak
         << " best_peak=" << outPeak
         << " orig_len=" << origLen
         << " maxlen=" << maxlen
         << " out_len=" << outLen
         << " remats_used=" << addedRemats
         << " ok=" << (emitted ? 1 : 0)
         << " iterations=" << iterations.load()
         << " rewires=" << rewires.load()
         << " assoc=" << assocs.load()
         << " swaps=" << swaps.load()
         << " beam_states=" << beamStates.load()
         << " targeted=" << targeted.load()
         << " remat_hits=" << remats.load()
         << " seconds=" << (nowSec() - start) << "\n";
    return 0;
}
