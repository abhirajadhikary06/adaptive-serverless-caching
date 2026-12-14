# Adaptive Multi-Tier Caching for Serverless Architectures: Architectural Trade-Offs, Consistency Guarantees, and Empirical Evaluation

**Abhiraj Adhikary**  
*Department of Computer Science Engineering (Data Science)*  
`abhirajadhikary06@gmail.com`

---

### Abstract
Serverless Functions-as-a-Service (FaaS) platforms decouple stateless compute containers from persistent storage, imposing substantial network serialization and connection-establishment latency on state-dependent workloads. Extending the single-tier serverless caching benchmarks of Ghosh et al., this paper investigates a six-tier caching continuum ($E_1$–$E_6$) spanning direct PostgreSQL access, process-local memory ($L_1$), shared remote Redis ($L_2$), two-tier hierarchical caching, sliding-window adaptive admission with dynamic Time-To-Live (TTL) scaling, and cross-instance tombstone invalidation. Evaluated across 2,808 live production requests on Vercel Serverless, Neon PostgreSQL, and Upstash Redis under Zipfian skew, two-tier hierarchical caching ($E_4$) achieves a $2.36\times$ mean latency speedup, reduces median latency ($p_{50}$) from $3,250.79\text{ ms}$ to $479.21\text{ ms}$, and offloads $73.9\%$ of database reads. Under strict cross-instance consistency ($E_6$), synchronized version tombstones eliminate stale reads at the cost of a $17.8\%$ latency overhead on mutating operations. Because the production cloud configuration ($C=1,000, K=100$) operates in a capacity-unconstrained regime, we further conduct a capacity-constrained sweep ($C/K \in [0.10, 0.50]$) against LFU, ARC, and W-TinyLFU, showing that adaptive admission ($E_5$) reduces scan-induced evictions by $61.7\%$ over LRU while closely tracking state-of-the-art sketch-based filters.

**Keywords**—Serverless Computing, Function-as-a-Service, Multi-Tier Caching, Dynamic TTL, Cache Invalidation, Replacement Policies, Tail Latency.

---

## I. Introduction

Serverless computing, embodied by platforms such as AWS Lambda, Google Cloud Functions, Azure Functions, and Vercel Serverless, has transformed cloud application deployment by abstracting server provisioning and scaling behind event-driven execution handlers billed at millisecond granularity [1]. Despite these operational advantages, serverless runtimes suffer from what Hellerstein et al. termed the *statelessness paradox* [2]: compute containers scale elastically from zero to thousands of concurrent instances, yet remain ephemeral and isolated, unable to host durable, network-addressable state across invocations.

Separating stateless compute from persistent storage induces a pronounced data-shipping penalty. Whereas conventional microservice deployments rely on long-lived connection pools, local read replicas, and co-located memory caches [3], serverless functions executing at network edge points of presence must traverse wide-area network (WAN) boundaries and negotiate Transport Layer Security (TLS) handshakes for nearly every state lookup. Ghosh et al. [4] demonstrated that database round-trips from serverless functions can be up to $14\times$ slower than co-located virtual machine accesses.

Introducing cache-aside layers into serverless architectures resolves part of this bottleneck, but exposes four competing tensions. First, process-local memory ($L_1$) offers sub-millisecond lookups, yet its contents evaporate upon container scale-down and diverge across concurrent instances [5]. Second, offloading state to a shared remote cache ($L_2$) such as Redis restores cross-instance coherence, but reintroduces WAN/TLS round-trip delays. Third, serverless containers operate within constrained memory budgets where uncontrolled caching of transient keys pollutes the working set. Fourth, concurrent writes and deletions leave stale copies stranded in remote container heaps unless coordinated invalidation is enforced.

To quantify these trade-offs, this study addresses four research questions. First (RQ1), how do uncached database access, local memory, shared Redis, and hierarchical caching compare in client-perceived latency and database offloading? Second (RQ2), how severely does multi-instance container scheduling degrade local $L_1$ hit ratios, and can an $L_1 + L_2$ hierarchy bridge instance boundaries? Third (RQ3), how do sliding-window admission control and dynamic TTL scaling perform both in capacity-unconstrained cloud deployments and in capacity-constrained regimes compared against state-of-the-art replacement policies (LFU, ARC, and W-TinyLFU)? Fourth (RQ4), what write-amplification penalty is required to enforce strict cross-instance freshness via synchronized version tombstones?

We answer these questions by constructing a standardized six-tier experimental architecture ($E_1$–$E_6$) deployed on production Vercel Serverless Functions, Neon PostgreSQL, and Upstash Redis, complemented by a capacity-constrained replacement evaluation ($C/K \in [0.10, 0.50]$) under both Zipfian and scan-polluted workloads.

---

## II. Related Work and Background

Serverless platforms manage container lifecycles through two distinct invocation paths [6]. When no warm sandbox is available, a cold start allocates a container, initializes the language runtime, and loads dependencies, introducing latency spikes of hundreds of milliseconds to several seconds [7]. Following execution, platforms retain containers in a paused warm state for several minutes, preserving global heap variables and open network sockets across subsequent requests [5]. Our $L_1$ cache tiers exploit this warm container persistence while relying on $L_2$ and authoritative storage during cold transitions.

Prior systems have explored stateful abstractions for serverless analytics and workflows. Pocket [8] and InfiniCache [9] build distributed ephemeral caches across dedicated clusters or harvested lambda memory, while Anna [10] and Cloudburst [11] pair autoscaling key-value stores with lattice-based consistency. Although effective, these architectures require custom cluster orchestration or co-located compute-storage nodes outside standard commercial FaaS abstractions. Closer to our setting, Ghosh et al. [4] benchmarked local memory and remote Memcached on AWS Lambda and OpenWhisk, establishing the latency advantage of in-process caching. However, their evaluation did not examine two-tier $L_1 + L_2$ hierarchies, adaptive admission under memory pressure, or cross-instance invalidation.

In classical cache management, Least Recently Used (LRU) eviction is vulnerable to scan-heavy workloads that flush frequently accessed keys [12]. Adaptive Replacement Cache (ARC) [12] addresses this by dynamically balancing recency and frequency lists via ghost histories, whereas Window-TinyLFU (W-TinyLFU) [13] combines a small admission window, a 4-bit Count-Min Sketch frequency filter, and a Segmented LRU main cache. Because serverless environments bill for CPU time and restrict heap sizes, we evaluate whether a lightweight sliding-window threshold filter ($E_5$) can mitigate scan pollution while comparing its behavior directly against LRU, LFU, ARC, and W-TinyLFU.

---

## III. System Architecture and Mathematical Model

We implement six progressive data-access configurations ($E_1$ through $E_6$) behind an identical RESTful interface (`/records/{id}`) backed by a shared PostgreSQL database and Redis cluster. Table I defines all mathematical symbols used throughout our formulation and evaluation.

### TABLE I: Summary of Mathematical Notation

| Symbol | Definition |
| :--- | :--- |
| $\mathcal{K}, K$ | Keyspace set of unique record identifiers and its cardinality ($K = \|\mathcal{K}\|$) |
| $R, N$ | Request trace $R = \{r_1, \dots, r_N\}$ of total length $N$ |
| $r_i = (k_i, o_i, t_i)$ | $i$-th request: key $k_i \in \mathcal{K}$, operation $o_i \in \{\text{GET}, \text{PUT}, \text{DELETE}\}$, timestamp $t_i$ |
| $T_X, \mu(T_X)$ | Client-perceived read latency random variable for tier $X$ and its sample mean |
| $S_X$ | Mean latency speedup multiplier of tier $X$ relative to baseline $E_1$ |
| $H_{L_1}, H_{L_2}, N_{\text{reads}}$ | Counts of $L_1$ hits, $L_2$ hits, and total valid `GET` requests |
| $R_{\text{served}}$ | Effective cache-served ratio across $L_1$ and $L_2$ |
| $C$ | Process-local $L_1$ cache capacity (maximum resident entries) |
| $W, \theta$ | Sliding admission window duration (s) and minimum access threshold |
| $F_W(k, t), f$ | Observed access count of key $k$ in $[t-W, t]$, abbreviated as $f = F_W(k, t)$ |
| $\text{TTL}_{\min}, \text{TTL}_{\max}, \Delta_{\text{step}}$ | Minimum TTL ($5\text{s}$), maximum TTL ($300\text{s}$), and frequency step ($30\text{s}$) |
| $V_{\text{local}}(k), V_{\text{shared}}(k)$ | Cached local version and authoritative Redis version of key $k$ |
| $C_{\text{stale}}(k)$ | Boolean staleness predicate for key $k$ in tier $E_6$ |
| $\alpha$ | Zipfian skewness parameter ($\alpha = 1.2$) |
| $p_{50}, p_{90}, p_{95}, p_{99}$ | 50th, 90th, 95th, and 99th percentile read latencies |

### A. Performance and Policy Formulation

Let $R = \{r_1, r_2, \dots, r_N\}$ denote an ordered sequence of $N$ client requests, where each request $r_i = (k_i, o_i, t_i)$ targets key $k_i \in \mathcal{K}$ with operation $o_i \in \{\text{GET}, \text{PUT}, \text{DELETE}\}$ at arrival time $t_i$. For any tier $X \in \{E_1, \dots, E_6\}$, let $T_X$ denote the distribution of end-to-end read latencies and $\mu(T_X)$ its arithmetic mean. The latency speedup multiplier $S_X$ relative to the uncached baseline $E_1$ is defined as:

$$S_X = \frac{\mu(T_{E_1})}{\mu(T_X)}.$$

To quantify database offloading, the effective cache-served ratio $R_{\text{served}}$ measures the fraction of valid read requests $N_{\text{reads}}$ satisfied by either local memory ($H_{L_1}$) or shared Redis ($H_{L_2}$) without querying PostgreSQL:

$$R_{\text{served}} = \frac{H_{L_1} + H_{L_2}}{N_{\text{reads}}}.$$

In tier $E_5$, local cache admission is governed by a backward-looking sliding window of duration $W = 60\text{ s}$ and an admission threshold $\theta = 2$. At time $t$, the window frequency $F_W(k, t)$ of key $k$ is computed over prior requests $r_j \in R$:

$$F_W(k, t) = \sum_{j=1}^{N} \mathbb{I}\bigl(k_j = k \;\wedge\; t - W \le t_j \le t\bigr),$$

where $\mathbb{I}(\cdot)$ is the indicator function. Upon a database miss, key $k$ is admitted to $L_1$ ($A(k,t)=1$) if and only if $F_W(k, t) \ge \theta$:

$$A(k, t) = \begin{cases} 1 \ (\text{ADMIT}), & \text{if } F_W(k, t) \ge \theta, \\ 0 \ (\text{REJECT}), & \text{otherwise.} \end{cases}$$

Setting $f = F_W(k, t)$ for an admitted entry, its retention lifetime scales linearly between $\text{TTL}_{\min} = 5\text{ s}$ and $\text{TTL}_{\max} = 300\text{ s}$ with step size $\Delta_{\text{step}} = 30\text{ s}$:

$$\text{TTL}(f) = \min\Bigl(\text{TTL}_{\max},\, \max\bigl(\text{TTL}_{\min},\, \text{TTL}_{\min} + (f - 1)\Delta_{\text{step}}\bigr)\Bigr).$$

In tier $E_6$, cross-instance freshness is maintained by comparing the local integer version $V_{\text{local}}(k)$ stored in container memory against the authoritative shared version $V_{\text{shared}}(k)$ stored in Redis. A local $L_1$ hit is declared stale ($C_{\text{stale}}(k)$) and immediately evicted whenever:

$$C_{\text{stale}}(k) \iff V_{\text{shared}}(k) > V_{\text{local}}(k).$$

When a record is deleted, a tombstone marker with a $30\text{ s}$ TTL is written to Redis to prevent concurrent containers from serving stale local copies:

$$\text{Tombstone}(k) \implies \text{SET}\bigl(\texttt{e6:tb:}k,\, \texttt{"DEL"},\, \text{TTL}=30\text{s}\bigr).$$

### TABLE II: Progressive Experimental Tier Architectural Matrix

| Tier | Configuration Name | $L_1$ Local Cache | $L_2$ Remote Cache | Invalidation Protocol |
| :--- | :--- | :--- | :--- | :--- |
| $E_1$ | Baseline Direct DB | None | None | Direct Authoritative (No Cache) |
| $E_2$ | Process-Local RAM | Bounded LRU ($C=1,000$, 30s TTL) | None | Local Process Eviction Only |
| $E_3$ | Shared Redis Cache | None | Upstash Redis (TLS TCP, 60s TTL) | Shared Redis Key Deletion |
| $E_4$ | Hierarchical Hybrid | Bounded LRU ($C=1,000$, 30s TTL) | Upstash Redis (TLS TCP, 60s TTL) | Dual $L_1$ Local + $L_2$ Redis Invalidation |
| $E_5$ | Adaptive Hybrid | Sliding LFU + Dynamic TTL (5s–300s) | Upstash Redis (TLS TCP, 60s TTL) | Frequency Reset + Dual Invalidation |
| $E_6$ | Adaptive Invalidation | Versioned LRU + Tombstone Check | Upstash Redis (TLS TCP, 60s TTL) | Synchronized Tombstone Broadcast ($vX$) |

### B. Progressive Tier Architecture

Table II summarizes the progression from $E_1$ to $E_6$. Tier $E_1$ serves as the uncached baseline, routing every `GET`, `PUT`, and `DELETE` directly to Neon PostgreSQL over pooled TLS connections. Tier $E_2$ adds a thread-safe, bounded LRU cache (`OrderedDict` protected by `threading.Lock`) inside the Python container heap with a $30\text{ s}$ TTL, eliminating network I/O on warm hits. Tier $E_3$ removes local memory and routes lookups to an external Upstash Redis cluster over TLS TCP using isolated key namespaces (`e3:record:{id}`), sharing cached state across all serverless instances.

Tier $E_4$ combines $E_2$ and $E_3$ into a two-level hierarchy ($L_1 \rightarrow L_2 \rightarrow \text{PostgreSQL}$). On an $L_1$ miss and $L_2$ hit, the record is promoted into $L_1$; on a double miss, it is fetched from PostgreSQL and populated into both $L_2$ and $L_1$. Mutating operations write through to PostgreSQL and invalidate both $L_1$ and $L_2$. Tier $E_5$ augments $E_4$ with the adaptive admission and dynamic TTL engine formalized in Equations (3)–(5), withholding $L_1$ admission from one-hit-wonder keys. Finally, tier $E_6$ adds synchronized version validation and tombstone broadcasting: every `PUT` increments the database version and broadcasts $V_{\text{shared}}(k)$ to Redis, while every $L_1$ hit validates $V_{\text{local}}(k)$ against $V_{\text{shared}}(k)$ before returning.

---

## IV. Implementation and Experimental Methodology

All six tiers were deployed as independent Python 3.11 Flask applications on Vercel Serverless Functions operating across edge regions `bom1` (Mumbai) and `iad1` (Washington, D.C.) with $1,024\text{ MB}$ container memory. Authoritative persistence is hosted on Neon Serverless PostgreSQL 16 in AWS `us-east-1` behind PgBouncer TLS 1.3 connection pooling, while shared $L_2$ caching runs on Upstash Redis 7.0 in AWS `us-east-1` over TLS TCP (port 6379). Each tier instruments internal execution stages with `time.perf_counter()` and emits standardized diagnostic headers (`X-Cache-Layer`, `X-Cache-Status`, `X-Database-Time-Ms`, `X-L1-Time-Ms`, `X-L2-Time-Ms`, `X-Adaptive-TTL`, and `X-Version-Status`).

For the production cloud evaluation, our multi-threaded load harness (`orchestrator.py`) clears both PostgreSQL and Redis prior to each run and seeds $K = 100$ records padded to exactly $256\text{ bytes}$. Requests follow a Zipfian distribution ($\alpha = 1.2$) with an operation mix of $91.0\%$ `GET`, $5.1\%$ `PUT`, and $3.9\%$ `DELETE`. Each tier is evaluated across three independent repetitions using 5 concurrent worker threads after a 20-request warm-up phase, yielding 468 measured operations per tier and $N = 2,808$ total cloud requests.

Because the production deployment sets $C = 1,000$ for $K = 100$ ($C/K = 10$), $L_1$ capacity is never exhausted in the cloud run, isolating TTL expiration and multi-instance isolation effects. To exercise replacement dynamics directly and benchmark against state-of-the-art algorithms, we complement the cloud study with a capacity-constrained evaluation ($C \in \{10, 20, 30, 50\}$ for $K = 100$, i.e., $C/K \in [0.10, 0.50]$) across 5,000 requests per run (averaged over 3 seeds) comparing LRU ($E_4$), LFU, ARC [12], W-TinyLFU [13], and our $E_5$ adaptive admission policy under both pure Zipfian ($\alpha = 1.2$) and Zipfian-with-scan ($75\%$ Zipfian, $25\%$ unique sequential keys) workloads.

---

## V. Empirical Evaluation and Results

### TABLE III: Empirical Serverless Caching Latency and Hit Ratio Comparison Across Progressive Tiers (E1–E6)

| Tier | Reqs | Reads | Mean (ms) | Std (ms) | $p_{50}$ (ms) | $p_{90}$ (ms) | $p_{95}$ (ms) | $p_{99}$ (ms) | $L_1$ Hits | $L_2$ Hits | DB Miss | Hit Ratio | Speedup | Errors |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| $E_1$ | 468 | 426 | 2838.08 | 1171.16 | 3250.79 | 4418.58 | 4577.55 | 5418.23 | 0 | 0 | 426 | 0.0% | 1.00$\times$ | 0 |
| $E_2$ | 468 | 426 | 1839.13 | 1525.49 | 1814.03 | 4097.86 | 4634.92 | 4876.91 | 176 | 0 | 250 | 41.3% | 1.54$\times$ | 0 |
| $E_3$ | 468 | 426 | 1297.67 | 1241.65 | 602.98 | 3421.02 | 4250.03 | 4954.32 | 0 | 310 | 116 | 72.8% | 2.19$\times$ | 0 |
| $E_4$ | 468 | 426 | **1200.13** | 1431.35 | **479.21** | 3812.20 | 4525.88 | 5205.42 | 207 | 108 | 111 | **73.9%** | **2.36$\times$** | 0 |
| $E_5$ | 468 | 426 | 2058.61 | 1852.49 | 1451.55 | 4832.74 | 5035.05 | 5303.05 | 175 | 30 | 221 | 48.1% | 1.38$\times$ | 0 |
| $E_6$ | 468 | 426 | 2067.73 | 1659.38 | 1410.79 | 4812.85 | 4992.14 | 5280.09 | 150 | 47 | 229 | 46.2% | 1.37$\times$ | 0 |

Table III summarizes the production cloud measurements across all 2,808 operations, with zero HTTP errors observed in any tier.

### A. Latency Acceleration and Multi-Instance Effects (RQ1 & RQ2)

Figures 1 ([`fig1_latency_distribution_boxplot.png`](file:///c:/Abhiraj/OpenSource/adaptive-serverless-caching/benchmarks/analysis/fig1_latency_distribution_boxplot.png)) and 2 ([`fig2_speedup_lollipop.png`](file:///c:/Abhiraj/OpenSource/adaptive-serverless-caching/benchmarks/analysis/fig2_speedup_lollipop.png)) illustrate the read latency distributions and speedup multipliers relative to $E_1$. Direct PostgreSQL access ($E_1$) incurs a mean client latency of $2,838.08\text{ ms}$ ($p_{50} = 3,250.79\text{ ms}$) due to cross-cloud TLS connection setup and query execution. Adding process-local memory ($E_2$) lowers mean latency to $1,839.13\text{ ms}$ ($1.54\times$ speedup). Internal server telemetry confirms that $L_1$ hits execute in $0.05\text{ ms}$ compared to $691.10\text{ ms}$ for cold database queries—an internal speedup exceeding $3,800\times$. However, $E_2$ exhibits a bimodal distribution and a $41.3\%$ hit ratio because concurrent requests are routed across separate warm Vercel containers whose private $L_1$ heaps are initially empty.

Shared Redis ($E_3$) eliminates this instance-isolation barrier, raising the hit ratio to $72.8\%$ and cutting median latency to $602.98\text{ ms}$ ($2.19\times$ mean speedup). Combining both layers in the hierarchical hybrid tier ($E_4$) yields the strongest cloud performance: $48.6\%$ of reads resolve in $L_1$ RAM and $25.4\%$ in $L_2$ Redis, achieving a $73.9\%$ total hit ratio, a $2.36\times$ mean speedup ($1,200.13\text{ ms}$), and an $85.3\%$ reduction in median latency ($479.21\text{ ms}$). Figure 4 ([`fig4_layer_resolution_breakdown.png`](file:///c:/Abhiraj/OpenSource/adaptive-serverless-caching/benchmarks/analysis/fig4_layer_resolution_breakdown.png)) confirms how $L_2$ rescues cross-instance $L_1$ misses that would otherwise fall through to PostgreSQL.

### B. Latency Regimes and Adaptive Overhead (RQ3)

The empirical Step CDF in Figure 3 ([`fig3_latency_step_cdf.png`](file:///c:/Abhiraj/OpenSource/adaptive-serverless-caching/benchmarks/analysis/fig3_latency_step_cdf.png)) partitions request latencies into three operational regimes: an edge-and-cache acceleration zone ($< 800\text{ ms}$) where $E_4$ and $E_3$ satisfy over $70\%$ of reads, an intermediate policy-evaluation zone ($800\text{–}2,200\text{ ms}$), and an authoritative database fallback zone ($> 2,200\text{ ms}$). In the unconstrained cloud runs ($C=1,000, K=100$), $E_5$ achieves a $48.1\%$ hit ratio ($2,058.61\text{ ms}$ mean) because its admission filter ($\theta=2$) intentionally rejects first-time reads. While this protects heap capacity and dynamically extends hot-key TTLs from $5\text{ s}$ up to $300\text{ s}$, rejecting first accesses penalizes hit rate when capacity is abundant—motivating our constrained-capacity evaluation in Section V-E.

### C. Consistency Invalidation vs. Write Amplification (RQ4)

Figure 5 ([`fig5_crud_latency_profile.png`](file:///c:/Abhiraj/OpenSource/adaptive-serverless-caching/benchmarks/analysis/fig5_crud_latency_profile.png)) contrasts read acceleration against mutating operation overhead. While $E_4$ cuts read latency by $57.7\%$ ($1,200.13\text{ ms}$ vs. $2,838.08\text{ ms}$), enforcing strict cross-instance consistency in $E_6$ increases `PUT` latency from $3,130.14\text{ ms}$ ($E_1$) to $3,708.88\text{ ms}$ and `DELETE` latency from $3,138.62\text{ ms}$ to $3,702.32\text{ ms}$—an average write/delete penalty of $17.8\%$. This overhead stems from synchronous version-marker broadcasts and $30\text{ s}$ tombstone writes to Redis over TLS. In exchange, version checks on $L_1$ hits detect stale container state in under $1\text{ ms}$ locally (`STALE_EVICTED`), closing the multi-instance staleness window that persists for up to $30\text{ s}$ in $E_4$.

### D. Tail Latency Convergence and Pareto Optimality

As shown in Figure 6 ([`fig6_tail_latency_percentiles.png`](file:///c:/Abhiraj/OpenSource/adaptive-serverless-caching/benchmarks/analysis/fig6_tail_latency_percentiles.png)), caching reduces median latency by up to $6.8\times$ ($479.21\text{ ms}$ in $E_4$ vs. $3,250.79\text{ ms}$ in $E_1$), yet $p_{99}$ tail latencies converge between $4,876\text{ ms}$ and $5,418\text{ ms}$ across all six tiers. This convergence indicates that the $1\%$ tail is governed by underlying serverless platform dynamics—cold container initialization, TLS renegotiation, and WAN route jitter—rather than cache lookup logic. Plotting mean read latency against cache hit ratio in Figure 7 ([`fig7_pareto_frontier.png`](file:///c:/Abhiraj/OpenSource/adaptive-serverless-caching/benchmarks/analysis/fig7_pareto_frontier.png)) traces the Pareto efficiency frontier ($E_1 \rightarrow E_2 \rightarrow E_4$), confirming $E_4$ as the Pareto-optimal configuration when stale reads within the $30\text{ s}$ TTL window are tolerable.

### E. Capacity-Constrained Comparison Against SOTA Policies

To evaluate replacement dynamics when $C < K$, Table IV and Figure 8 ([`fig8_sota_capacity_comparison.png`](file:///c:/Abhiraj/OpenSource/adaptive-serverless-caching/benchmarks/analysis/fig8_sota_capacity_comparison.png)) compare LRU ($E_4$), LFU, ARC [12], W-TinyLFU [13], and $E_5$-Adaptive across $C/K \in \{0.10, 0.20, 0.30, 0.50\}$. Under pure Zipfian traffic, frequency-aware policies outperform recency-based LRU at tight capacities ($C=20$): W-TinyLFU ($54.83\%$) and LFU ($54.77\%$) lead, followed by ARC ($50.45\%$), $E_5$-Adaptive ($48.33\%$), and LRU ($46.65\%$). As capacity reaches $50\%$ of the keyspace, all policies converge near $71.6\%$–$74.1\%$ because the Zipfian hot set fits comfortably in $L_1$.

### TABLE IV: Capacity-Constrained Policy Comparison ($K=100$, 5,000 Requests $\times$ 3 Seeds)

| Workload | Policy | $L_1$ Hit ($C=20$) | Evictions ($C=20$) | $L_1$ Hit ($C=50$) | Evictions ($C=50$) |
| :--- | :--- | ---: | ---: | ---: | ---: |
| Zipfian | LRU ($E_4$) | 46.65% | 2,647 | 71.61% | 1,369 |
| Zipfian | LFU | 54.77% | 2,242 | **74.12%** | 1,244 |
| Zipfian | ARC | 50.45% | 2,457 | 71.71% | 1,364 |
| Zipfian | W-TinyLFU | **54.83%** | **430** | 73.95% | **377** |
| Zipfian | $E_5$-Adaptive | 48.33% | 2,056 | 71.89% | 848 |
| Zipf+Scan | LRU ($E_4$) | 29.24% | 3,518 | 44.09% | 2,746 |
| Zipf+Scan | LFU | 40.73% | 2,943 | 54.39% | 2,230 |
| Zipf+Scan | ARC | 38.93% | 3,033 | 53.69% | 2,266 |
| Zipf+Scan | W-TinyLFU | **41.01%** | **330** | **54.95%** | **312** |
| Zipf+Scan | $E_5$-Adaptive | 37.05% | 1,348 | 54.53% | 447 |

Under scan pollution (`zipf_scan`), the value of admission control becomes clear. Standard LRU ($E_4$) suffers severe thrashing at $C=20$, dropping to a $29.24\%$ $L_1$ hit ratio with $3,518$ evictions. By rejecting $1,779$ transient scan keys, $E_5$-Adaptive reduces evictions by $61.7\%$ (to $1,348$) and raises the $L_1$ hit ratio to $37.05\%$ (+7.81 percentage points over LRU). At $C=50$, $E_5$-Adaptive reaches $54.53\%$, outperforming ARC ($53.69\%$) and closely tracking W-TinyLFU ($54.95\%$). Meanwhile, W-TinyLFU achieves the lowest eviction churn across all regimes ($312$–$430$ evictions) via its Count-Min Sketch admission filter, identifying W-TinyLFU as an attractive future drop-in replacement for $E_5$'s $L_1$ tier.

---

## VI. Discussion and Architectural Guidelines

Our measurements highlight a pronounced multi-region cloud serialization penalty: local PostgreSQL queries complete in $\sim 230\text{ ms}$, whereas cross-cloud queries from Vercel edge functions to Neon PostgreSQL average $691\text{ ms}$ internally and $2,838\text{ ms}$ client-perceived. Consequently, eliminating network hops via $L_1$ RAM yields $>3,800\times$ internal acceleration.

Practitioners should select among tiers based on workload constraints, as summarized in Table V. Read-heavy microservices tolerant of bounded staleness achieve the highest efficiency with $E_4$ ($2.36\times$ speedup, $73.9\%$ hit ratio). Consistency-critical workloads such as inventory or ledger updates require $E_6$ to eliminate stale reads at a $17.8\%$ mutating-operation cost. Memory-constrained containers exposed to scan traffic benefit from $E_5$ (or W-TinyLFU) to avoid LRU thrashing, whereas highly ephemeral burst workloads with low container reuse favor $E_3$ to share state immediately via $L_2$.

### TABLE V: Architectural Decision Framework for Serverless Practitioners

| Workload Profile | Tier | Architectural Justification |
| :--- | :--- | :--- |
| Read-Heavy / Eventual | $E_4$ | Optimal cloud latency ($2.36\times$ speedup, $73.9\%$ hit ratio, $479\text{ ms } p_{50}$). |
| Consistency-Critical | $E_6$ | Eliminates stale reads via tombstones ($17.8\%$ write/delete cost). |
| Constrained / Scan-Heavy | $E_5$ | Cuts scan evictions by $61.7\%$ vs. LRU; dynamic TTL ($5\text{s}$–$300\text{s}$). |
| Ephemeral Cold Bursts | $E_3$ | Bypasses empty $L_1$ heaps; $72.8\%$ cross-instance $L_2$ hit ratio. |

---

## VII. Threats to Validity

To mitigate internal validity risks from public WAN jitter, we executed three independent repetitions per cloud tier following 20-request warm-ups and cross-checked client timings against server-side instrumentation headers. Regarding external validity, although container recycling heuristics differ across commercial FaaS providers, the underlying physical constraints—process isolation, bounded heaps, and remote TLS serialization—are shared across serverless platforms. Finally, for construct validity, our capacity-constrained SOTA evaluation uses trace-driven simulation parameterized by empirical cloud latencies rather than live multi-region re-deployments, and assumes stationary Zipfian and scan mixes.

---

## VIII. Conclusion and Future Work

We evaluated a six-tier caching continuum ($E_1$–$E_6$) on production serverless infrastructure alongside a capacity-constrained comparison against state-of-the-art replacement algorithms. In unconstrained cloud deployments, two-tier hierarchical caching ($E_4$) delivers a $2.36\times$ mean latency speedup and $73.9\%$ database offload, while synchronized tombstone invalidation ($E_6$) guarantees cross-instance freshness at a $17.8\%$ write/delete latency penalty. Under constrained cache capacities ($C/K \in [0.10, 0.50]$) with scan pollution, adaptive frequency admission ($E_5$) cuts LRU evictions by $61.7\%$ and rivals ARC, while W-TinyLFU establishes the upper bound for eviction efficiency. Future work will integrate W-TinyLFU directly into the $E_6$ invalidation runtime and investigate decentralized gossip protocols for lower-overhead version propagation.

---

### References

1. M. Zaharia et al., "Cloud programming simplified: A Berkeley view on serverless computing," *Commun. ACM*, vol. 64, no. 7, pp. 58–67, 2021.
2. J. M. Hellerstein et al., "Serverless computing: One step forward, two steps back," in *Proc. CIDR*, 2019.
3. J. Dean and L. A. Barroso, "The tail at scale," *Commun. ACM*, vol. 56, no. 2, pp. 74–80, 2013.
4. B. Ghosh et al., "Caching Techniques to Improve Latency in Serverless Architectures," in *Proc. IEEE/ACM UCC*, 2019, pp. 101–110.
5. L. Wang et al., "Peeking behind the curtains of serverless platforms," in *Proc. USENIX ATC*, 2018, pp. 133–146.
6. M. Shahrad et al., "Serverless in the wild: Characterizing and optimizing the serverless workload at Microsoft Azure," in *Proc. USENIX ATC*, 2020, pp. 205–218.
7. P. Silva et al., "Prebaking functions to warm up serverless computing," in *Proc. Middleware*, 2020.
8. A. Klimovic et al., "Pocket: Elastic ephemeral storage for serverless analytics," in *Proc. USENIX ATC*, 2018, pp. 427–444.
9. A. Wang et al., "InfiniCache: Exploiting ephemeral serverless functions to build a cost-effective memory cache," in *Proc. USENIX FAST*, 2020, pp. 267–281.
10. C. Wu et al., "Anna: A KVS for any scale," in *IEEE ICDE*, 2019, pp. 400–411.
11. V. Sreekanti et al., "Cloudburst: Stateful serverless functions with low latency," *Proc. VLDB Endow.*, vol. 13, no. 12, pp. 2438–2452, 2020.
12. S. Megiddo and D. S. Modha, "ARC: A self-tuning, low overhead replacement cache," in *Proc. USENIX FAST*, 2003, pp. 115–130.
13. G. Einziger, R. Friedman, and B. Manes, "TinyLFU: A highly efficient cache admission policy," *IEEE TKDE*, vol. 29, no. 4, pp. 782–795, 2017.
