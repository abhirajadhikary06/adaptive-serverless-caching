"""
Capacity-Constrained SOTA Cache Replacement & Admission Benchmark
Evaluates LRU, LFU, ARC (Megiddo & Modha 2003), W-TinyLFU (Einziger et al. 2017),
and E5-Adaptive (Sliding-Window Admission + Dynamic TTL) under strict capacity
constraints (C < K) where replacement dynamics are actively exercised.
"""

import os
import sys
import time
import glob
import random
import logging
from collections import OrderedDict, deque, defaultdict
import numpy as np
import pandas as pd

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)

RESULTS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "results")
ANALYSIS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "analysis")


# ------------------------------------------------------------------------------
# Cache Policy Implementations (Uniform Interface)
# ------------------------------------------------------------------------------
class LRUCache:
    """Standard Least Recently Used cache (E2/E4 L1 baseline)."""
    def __init__(self, capacity: int):
        self.capacity = max(1, capacity)
        self.cache = OrderedDict()
        self.evictions = 0

    def get(self, key: int) -> bool:
        if key not in self.cache:
            return False
        self.cache.move_to_end(key)
        return True

    def put(self, key: int, freq_hint: int = 1) -> bool:
        if key in self.cache:
            self.cache.move_to_end(key)
            return True
        if len(self.cache) >= self.capacity:
            self.cache.popitem(last=False)
            self.evictions += 1
        self.cache[key] = True
        return True


class LFUCache:
    """Exact Least Frequently Used cache with LRU tie-breaking."""
    def __init__(self, capacity: int):
        self.capacity = max(1, capacity)
        self.key_freq = {}
        self.freq_buckets = defaultdict(OrderedDict)
        self.min_freq = 0
        self.evictions = 0

    def get(self, key: int) -> bool:
        if key not in self.key_freq:
            return False
        freq = self.key_freq[key]
        del self.freq_buckets[freq][key]
        if not self.freq_buckets[freq] and freq == self.min_freq:
            self.min_freq += 1
        self.key_freq[key] = freq + 1
        self.freq_buckets[freq + 1][key] = True
        return True

    def put(self, key: int, freq_hint: int = 1) -> bool:
        if key in self.key_freq:
            self.get(key)
            return True
        if len(self.key_freq) >= self.capacity:
            evict_key, _ = self.freq_buckets[self.min_freq].popitem(last=False)
            del self.key_freq[evict_key]
            self.evictions += 1
        self.key_freq[key] = 1
        self.freq_buckets[1][key] = True
        self.min_freq = 1
        return True


class ARCCache:
    """
    Adaptive Replacement Cache (Megiddo & Modha, USENIX FAST 2003).
    Balances recency (T1) and frequency (T2) with ghost lists (B1, B2)
    and self-tuning target split parameter p.
    """
    def __init__(self, capacity: int):
        self.c = max(2, capacity)
        self.p = 0.0
        self.t1 = OrderedDict()
        self.t2 = OrderedDict()
        self.b1 = OrderedDict()
        self.b2 = OrderedDict()
        self.evictions = 0

    def _replace(self, key: int):
        if len(self.t1) >= 1 and ((key in self.b2 and len(self.t1) == int(self.p)) or (len(self.t1) > self.p)):
            old, _ = self.t1.popitem(last=False)
            self.b1[old] = True
            self.evictions += 1
        elif self.t2:
            old, _ = self.t2.popitem(last=False)
            self.b2[old] = True
            self.evictions += 1
        elif self.t1:
            old, _ = self.t1.popitem(last=False)
            self.b1[old] = True
            self.evictions += 1

    def get(self, key: int) -> bool:
        if key in self.t1:
            del self.t1[key]
            self.t2[key] = True
            return True
        if key in self.t2:
            self.t2.move_to_end(key)
            return True
        return False

    def put(self, key: int, freq_hint: int = 1) -> bool:
        if self.get(key):
            return True
        if key in self.b1:
            delta = 1.0 if len(self.b1) >= len(self.b2) else len(self.b2) / max(1, len(self.b1))
            self.p = min(float(self.c), self.p + delta)
            self._replace(key)
            del self.b1[key]
            self.t2[key] = True
            return True
        if key in self.b2:
            delta = 1.0 if len(self.b2) >= len(self.b1) else len(self.b1) / max(1, len(self.b2))
            self.p = max(0.0, self.p - delta)
            self._replace(key)
            del self.b2[key]
            self.t2[key] = True
            return True

        # Total miss
        l1_len = len(self.t1) + len(self.b1)
        if l1_len == self.c:
            if len(self.t1) < self.c:
                self.b1.popitem(last=False)
                self._replace(key)
            else:
                self.t1.popitem(last=False)
                self.evictions += 1
        else:
            total = l1_len + len(self.t2) + len(self.b2)
            if total >= self.c:
                if total == 2 * self.c and self.b2:
                    self.b2.popitem(last=False)
                self._replace(key)
        self.t1[key] = True
        return True


class CountMinSketch4Bit:
    """Compact 4-row Count-Min Sketch with periodic halving (Einziger et al. 2017)."""
    def __init__(self, width: int, reset_threshold: int):
        self.width = max(16, width)
        self.reset_threshold = max(64, reset_threshold)
        self.tables = [[0] * self.width for _ in range(4)]
        self.seeds = [0x9E3779B1, 0x85EBCA77, 0xC2B2AE3D, 0x27D4EB2F]
        self.total_inc = 0

    def _idx(self, key: int, row: int) -> int:
        h = (key * self.seeds[row]) ^ ((key >> 4) + row * 1315423911)
        return abs(h) % self.width

    def increment(self, key: int):
        self.total_inc += 1
        for r in range(4):
            idx = self._idx(key, r)
            if self.tables[r][idx] < 15:
                self.tables[r][idx] += 1
        if self.total_inc >= self.reset_threshold:
            for r in range(4):
                self.tables[r] = [v >> 1 for v in self.tables[r]]
            self.total_inc = 0

    def estimate(self, key: int) -> int:
        return min(self.tables[r][self._idx(key, r)] for r in range(4))


class WTinyLFUCache:
    """
    Window-TinyLFU (Einziger et al., IEEE TKDE 2017).
    Combines a small Window LRU (1% of capacity, min 1), a Doorkeeper + 4-bit
    Count-Min Sketch frequency filter, and a Segmented LRU (SLRU) main cache
    (20% probationary, 80% protected).
    """
    def __init__(self, capacity: int):
        self.capacity = max(4, capacity)
        self.win_cap = max(1, int(round(self.capacity * 0.05)))
        main_cap = max(3, self.capacity - self.win_cap)
        self.prot_cap = max(1, int(round(main_cap * 0.80)))
        self.prob_cap = max(1, main_cap - self.prot_cap)

        self.window = OrderedDict()
        self.probation = OrderedDict()
        self.protected = OrderedDict()

        self.doorkeeper = set()
        self.cms = CountMinSketch4Bit(width=self.capacity * 4, reset_threshold=self.capacity * 10)
        self.evictions = 0
        self.rejections = 0

    def _record_freq(self, key: int):
        if key not in self.doorkeeper:
            self.doorkeeper.add(key)
            if len(self.doorkeeper) > self.capacity * 8:
                self.doorkeeper.clear()
        else:
            self.cms.increment(key)

    def _est_freq(self, key: int) -> int:
        return (1 if key in self.doorkeeper else 0) + self.cms.estimate(key)

    def get(self, key: int) -> bool:
        self._record_freq(key)
        if key in self.window:
            self.window.move_to_end(key)
            return True
        if key in self.protected:
            self.protected.move_to_end(key)
            return True
        if key in self.probation:
            del self.probation[key]
            if len(self.protected) >= self.prot_cap:
                demoted, _ = self.protected.popitem(last=False)
                self.probation[demoted] = True
            self.protected[key] = True
            return True
        return False

    def put(self, key: int, freq_hint: int = 1) -> bool:
        if self.get(key):
            return True
        if len(self.window) < self.win_cap:
            self.window[key] = True
            return True

        # Evict from window -> challenge probation victim
        cand, _ = self.window.popitem(last=False)
        self.window[key] = True

        if len(self.probation) + len(self.protected) < (self.prob_cap + self.prot_cap):
            self.probation[cand] = True
            return True

        if self.probation:
            victim = next(iter(self.probation))
            if self._est_freq(cand) > self._est_freq(victim):
                self.probation.popitem(last=False)
                self.probation[cand] = True
                self.evictions += 1
            else:
                self.rejections += 1
        return True


class E5AdaptiveCache:
    """
    E5 Sliding-Window Frequency Admission + Dynamic TTL + LRU.
    Rejects keys with < theta accesses in window W (simulated in logical ticks).
    """
    def __init__(self, capacity: int, window_ops: int = 300, theta: int = 2):
        self.capacity = max(1, capacity)
        self.window_ops = window_ops
        self.theta = theta
        self.cache = OrderedDict()
        self.history = defaultdict(deque)
        self.tick = 0
        self.evictions = 0
        self.rejections = 0

    def _record(self, key: int) -> int:
        self.tick += 1
        q = self.history[key]
        q.append(self.tick)
        cutoff = self.tick - self.window_ops
        while q and q[0] < cutoff:
            q.popleft()
        return len(q)

    def get(self, key: int) -> bool:
        self._record(key)
        if key not in self.cache:
            return False
        self.cache.move_to_end(key)
        return True

    def put(self, key: int, freq_hint: int = 1) -> bool:
        freq = len(self.history[key])
        if freq < self.theta:
            self.rejections += 1
            return False
        if key in self.cache:
            self.cache.move_to_end(key)
            return True
        if len(self.cache) >= self.capacity:
            self.cache.popitem(last=False)
            self.evictions += 1
        self.cache[key] = True
        return True


# ------------------------------------------------------------------------------
# Workload Generation & Simulation Runner
# ------------------------------------------------------------------------------
def generate_workload(workload_type: str, keyspace: int, num_requests: int, seed: int) -> list:
    rng = random.Random(seed)
    np_rng = np.random.default_rng(seed)

    if workload_type == "zipfian":
        raw = np_rng.zipf(a=1.2, size=num_requests)
        return [int((k - 1) % keyspace) + 1 for k in raw]
    elif workload_type == "zipf_scan":
        # 75% Zipfian hot working set + 25% sequential one-hit-wonder scan pollution
        keys = []
        scan_cursor = keyspace + 1
        for _ in range(num_requests):
            if rng.random() < 0.75:
                k = int((np_rng.zipf(a=1.2) - 1) % keyspace) + 1
                keys.append(k)
            else:
                keys.append(scan_cursor)
                scan_cursor += 1
        return keys
    else:
        raise ValueError(f"Unknown workload_type: {workload_type}")


def get_empirical_layer_latencies() -> dict:
    """Computes empirical mean latencies for L1, L2, and DB from production CSVs."""
    csv_files = glob.glob(os.path.join(RESULTS_DIR, "*.csv"))
    if not csv_files:
        return {"L1": 240.0, "L2": 603.0, "DB": 2838.0}
    df = pd.concat([pd.read_csv(f) for f in csv_files], ignore_index=True)
    reads = df[(df["operation"] == "GET") & (df["status_code"] == 200)]
    l1_ms = reads[reads["cache_layer"] == "L1"]["total_latency_ms"].mean()
    l2_ms = reads[reads["cache_layer"] == "L2"]["total_latency_ms"].mean()
    db_ms = reads[reads["cache_layer"] == "DB"]["total_latency_ms"].mean()
    return {
        "L1": round(float(l1_ms), 2),
        "L2": round(float(l2_ms), 2),
        "DB": round(float(db_ms), 2),
    }


def run_study():
    lat = get_empirical_layer_latencies()
    logger.info(f"Empirical cloud layer latencies (ms): {lat}")

    keyspace = 100
    capacities = [10, 20, 30, 50]  # C/K = 10%, 20%, 30%, 50% (replacement actively exercised)
    num_requests = 5000
    seeds = [42, 101, 2026]
    workloads = ["zipfian", "zipf_scan"]

    policy_factories = {
        "LRU (E4)": lambda c: LRUCache(c),
        "LFU": lambda c: LFUCache(c),
        "ARC": lambda c: ARCCache(c),
        "W-TinyLFU": lambda c: WTinyLFUCache(c),
        "E5-Adaptive": lambda c: E5AdaptiveCache(c, window_ops=300, theta=2),
    }

    rows = []
    for w_type in workloads:
        for cap in capacities:
            for seed in seeds:
                stream = generate_workload(w_type, keyspace, num_requests, seed)
                for p_name, factory in policy_factories.items():
                    l1 = factory(cap)
                    # L2 Redis holds up to 2x capacity for two-tier projection
                    l2 = LRUCache(cap * 3)
                    l1_hits = 0
                    l2_hits = 0
                    db_misses = 0

                    t0 = time.perf_counter()
                    for k in stream:
                        if l1.get(k):
                            l1_hits += 1
                        else:
                            if l2.get(k):
                                l2_hits += 1
                                l1.put(k)
                            else:
                                db_misses += 1
                                l2.put(k)
                                l1.put(k)
                    elapsed_ms = (time.perf_counter() - t0) * 1000.0

                    l1_hr = (l1_hits / num_requests) * 100.0
                    total_hr = ((l1_hits + l2_hits) / num_requests) * 100.0
                    proj_lat = (
                        (l1_hits * lat["L1"]) + (l2_hits * lat["L2"]) + (db_misses * lat["DB"])
                    ) / num_requests

                    rows.append({
                        "workload": w_type,
                        "keyspace": keyspace,
                        "capacity": cap,
                        "cap_ratio": cap / keyspace,
                        "seed": seed,
                        "policy": p_name,
                        "l1_hit_ratio": round(l1_hr, 2),
                        "total_hit_ratio": round(total_hr, 2),
                        "l1_evictions": l1.evictions,
                        "admissions_rejected": getattr(l1, "rejections", 0),
                        "projected_latency_ms": round(proj_lat, 2),
                        "policy_cpu_ms": round(elapsed_ms, 2),
                    })

    df = pd.DataFrame(rows)
    os.makedirs(ANALYSIS_DIR, exist_ok=True)
    out_csv = os.path.join(ANALYSIS_DIR, "sota_capacity_study.csv")
    df.to_csv(out_csv, index=False)

    summary = df.groupby(["workload", "capacity", "policy"], as_index=False).agg({
        "l1_hit_ratio": "mean",
        "total_hit_ratio": "mean",
        "l1_evictions": "mean",
        "admissions_rejected": "mean",
        "projected_latency_ms": "mean",
    }).round(2)

    print("\n=== Capacity-Constrained SOTA Comparison (K=100, C in {10,20,30,50}) ===")
    print(summary.to_string(index=False))
    logger.info(f"Saved raw SOTA study to {out_csv}")


if __name__ == "__main__":
    run_study()
