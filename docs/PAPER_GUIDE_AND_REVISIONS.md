# Research Paper Revision Summary & Section-by-Section Guide

This document summarizes how the revised IEEE manuscript ([`paper.tex`](../paper.tex) / [`IEEE_RESEARCH_PAPER.md`](./IEEE_RESEARCH_PAPER.md)) differs from the initial draft and provides a detailed section-by-section walkthrough for review defense.

---

## Part 1: How the Revised Paper Differs from the Previous Draft

| Dimension | Previous Draft | Current Version (`paper.tex`) |
| :--- | :--- | :--- |
| **Abstract** | 3 long paragraphs (~310 words) repeating background and listing micro-metrics. | **1 tight IEEE paragraph (175 words)** stating problem, 6-tier setup, headline cloud results, and SOTA capacity findings. |
| **Writing Style** | **19 bullet/numbered lists** (`\textbf{Label:} ...`), reading like an LLM summary. | **0 bullet/numbered lists**—rewritten as connected, academic IEEE prose with natural transitions. |
| **Math Rigor** | Several symbols ($T_X, f, K, \mathcal{K}, \alpha, p_{50}\text{--}p_{99}$) were undefined or inconsistent across equations and algorithms. | Added **Table I (Summary of Mathematical Notation)** defining every symbol upfront and unified notation across Equations (1)–(7) and Algorithms 1–2. |
| **SOTA Comparison** | Only compared internal tiers ($E_1$–$E_6$) against each other; TinyLFU and ARC were cited but never tested. | Added **Section V-E, Table IV, and Figure 8** comparing $E_4$ (LRU) and $E_5$-Adaptive against **LFU**, **ARC**, and **W-TinyLFU**. |
| **Capacity Dynamics** | Only tested $C = 1,000$ on $K = 100$ keys ($10\times$ larger than keyspace), so LRU replacement never triggered. | Explicitly distinguishes the unconstrained cloud regime ($C/K = 10$) and adds a **capacity-constrained sweep ($C/K \in [0.10, 0.50]$)** under Zipfian and scan-polluted workloads. |
| **LaTeX Formatting** | Had a stray `` `zipf_scan` `` math-mode leak, an undefined `\LABEL` macro in Algorithm 2, and a wide `tab:tier_specs`. | Fixed all LaTeX bugs; all 5 tables are margin-locked (`\resizebox`), **0 stray backticks**, **34/34 matched environments**. |

---

## Part 2: In-Depth Section-by-Section Walkthrough

### 1. Title, Author & Abstract
- **Purpose:** Establishes the scope and summarizes the entire contribution in 175 words.
- **Core Thesis:** Serverless compute-storage decoupling creates two competing problems: container isolation (which breaks local $L_1$ caches) and cross-instance staleness (which breaks consistency). The paper evaluates the full design space ($E_1$–$E_6$) in production and under constrained memory against SOTA policies.

### 2. Section I — Introduction
- **Statelessness Paradox:** Serverless scales elastically and bills per millisecond, yet containers are ephemeral and isolated, unable to hold durable shared state.
- **Data-Shipping Penalty:** Unlike VMs with local connection pools, serverless functions cross WAN and TLS boundaries on every DB query (citing Ghosh et al., $14\times$ penalty).
- **Four Tensions of Serverless Caching:**
  1. $L_1$ RAM is fast ($0.05\text{ ms}$) but evaporates on cold starts and diverges across concurrent instances.
  2. $L_2$ Redis shares state across instances, but adds WAN/TLS round-trips.
  3. Small container heaps suffer cache pollution from one-hit wonders.
  4. Concurrent `PUT`/`DELETE` operations leave stale copies in other containers' $L_1$ caches.
- **Research Questions (RQ1–RQ4):** Directly map to the Results subsections (RQ1: latency & DB offload; RQ2: multi-instance isolation; RQ3: adaptive admission in unconstrained cloud vs. constrained SOTA comparisons; RQ4: consistency invalidation cost).

### 3. Section II — Related Work and Background
- **Serverless Lifecycles:** Explains **cold starts** (sandbox + runtime init) vs. **warm invocations** (containers stay paused for minutes, keeping heap memory and TCP sockets alive—the mechanism that makes $L_1$ in-process caching viable).
- **Serverless Caching Systems:** Differentiates the study from cluster-heavy systems like **Pocket**, **InfiniCache**, **Anna**, and **Cloudburst**, and positions it as the multi-tier, consistency-aware extension of **Ghosh et al. (UCC 2019)**.
- **Replacement Policies:** Introduces why **LRU** fails on scans, and summarizes **ARC** (recency + frequency via ghost lists) and **W-TinyLFU** (4-bit Count-Min Sketch + Doorkeeper + Segmented LRU).

### 4. Section III — System Architecture and Mathematical Model
- **Table I (Mathematical Notation):** Defines every symbol before use ($\mathcal{K}, K, R, N, T_X, \mu(\cdot), S_X, H_{L_1}, H_{L_2}, N_{\text{reads}}, R_{\text{served}}, C, W, \theta, F_W(k,t), f, \text{TTL}_{\min}, \text{TTL}_{\max}, \Delta_{\text{step}}, V_{\text{local}}, V_{\text{shared}}, C_{\text{stale}}, \alpha, p_{50}\text{--}p_{99}$).
- **Equations (1)–(7):** Formalizes Speedup $S_X$, Cache-Served Ratio $R_{\text{served}}$, Sliding-Window Frequency $F_W(k,t)$ & Admission $A(k,t)$, Dynamic TTL $\text{TTL}(f)$, Staleness Predicate $C_{\text{stale}}(k)$, and Tombstone Broadcasting (`e6:tb:`).
- **Table II & Algorithms 1–2:** Details the progression $E_1 \rightarrow E_6$ and the exact execution steps for adaptive admission ($E_5$) and synchronized version validation/invalidation ($E_6$).

### 5. Section IV — Implementation and Experimental Methodology
- **Cloud Stack:** Vercel Python 3.11 (`bom1` / `iad1`, $1,024\text{ MB}$ RAM) + Neon PostgreSQL 16 (AWS `us-east-1`, PgBouncer TLS 1.3) + Upstash Redis 7.0 (AWS `us-east-1`, TLS port 6379), instrumented via `time.perf_counter()` and `X-*` diagnostic headers.
- **Cloud Benchmark Setup:** Clean DB/Redis reset, $K=100$ records padded to $256\text{ bytes}$, Zipfian skew ($\alpha=1.2$), $91.0\%$ `GET` / $5.1\%$ `PUT` / $3.9\%$ `DELETE`, 5 worker threads, 20-request warm-up, 3 repetitions $\rightarrow$ **2,808 measured requests**.
- **Capacity-Constrained SOTA Sweep:** Explains that $C=1,000, K=100$ ($C/K=10$) isolates TTL/instance-isolation effects, so a capacity-constrained sweep ($C \in \{10, 20, 30, 50\}$, $5,000$ requests $\times$ 3 seeds) exercises true replacement dynamics against LRU, LFU, ARC, and W-TinyLFU.

### 6. Section V — Empirical Evaluation and Results
- **Table III & Section V-A (RQ1 & RQ2 — Figures 1, 2, 4):** $L_1$ hits execute in $0.05\text{ ms}$ vs. $691.10\text{ ms}$ DB ($>3,800\times$ internal speedup), yet $E_2$ only hits $41.3\%$ end-to-end due to container isolation. $E_4$ bridges this with $L_2$ Redis ($48.6\%$ $L_1$ + $25.4\%$ $L_2$ = $73.9\%$ total hit ratio, $2.36\times$ speedup, $479.21\text{ ms}$ $p_{50}$).
- **Section V-B (RQ3 — Figure 3):** Step CDF maps the three latency regimes ($<800\text{ ms}$ cache, $800\text{–}2,200\text{ ms}$ policy/version, $>2,200\text{ ms}$ DB) and explains why $E_5$ ($48.1\%$ hit ratio) trades initial warm-up misses when capacity is unconstrained.
- **Section V-C (RQ4 — Figure 5):** $E_6$ eliminates stale reads via $<1\text{ ms}$ local version eviction at a $17.8\%$ write/delete latency penalty ($3,708.88\text{ ms}$ `PUT`, $3,702.32\text{ ms}$ `DELETE` vs. $3,130.14\text{ ms}$ in $E_1$).
- **Section V-D (Figures 6 & 7):** $p_{50}$ drops $6.8\times$ in $E_4$, while $p_{99}$ converges ($4,876\text{–}5,418\text{ ms}$) due to platform cold starts and WAN jitter; Figure 7 maps $E_1 \rightarrow E_2 \rightarrow E_4$ as the Pareto frontier.
- **Section V-E (Table IV & Figure 8):** Under `zipf_scan` at $C=20$, LRU thrashes ($29.24\%$ $L_1$ hit ratio, $3,518$ evictions), whereas $E_5$-Adaptive cuts evictions by $61.7\%$ (to $1,348$) and lifts hit ratio to $37.05\%$ (and $54.53\%$ at $C=50$, beating ARC's $53.69\%$ and tracking W-TinyLFU's $54.95\%$).

### 7. Sections VI, VII & VIII — Guidelines, Threats to Validity & Conclusion
- **Guidelines (Table V):** $E_4$ for read-heavy eventual consistency, $E_6$ for strict consistency, $E_5$/W-TinyLFU for scan-heavy constrained heaps, and $E_3$ for cold bursty workloads.
- **Threats to Validity:** Addresses WAN jitter, provider specificity, and trace-driven simulation assumptions.
- **Conclusion:** Summarizes cloud + SOTA findings and proposes integrating W-TinyLFU into $E_6$ and gossip-based invalidation as future work.
