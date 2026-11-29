# Iron Prompt Engine

> **Deterministic, reality-grounded prompt compilation and offline operational guardrails.**

Built with zero external pip dependencies. Operates under strict boundary constraints to eliminate LLM hallucinations across technical engineering and commercial retail operations.

---

## 🏛 Core Architecture

```text
[Untrained / Raw Input] 
       │
       ▼
[Stage 1: Ingestion & InputValidator] ──► Rejects hollow prompts, empty buffers, and corporate buzzwords.
       │
       ▼
[Stage 2: Reality Probe Hydration]    ──► Samples cold state (Win32 Vitals / SQLite POS Inventory).
       │
       ▼
[Stage 3: Contract Assembler]         ──► Synthesizes non-hallucinatory system contracts.
       │
       ▼
[Stage 4: Specification Profile]      ──► Binds deliverable format (technical_spec, purchase_order).
       │
       ▼
[Stage 5: Verification & Review]      ──► Enforces failure boundary declarations and budget caps.
       │
       ▼
[ModelInferenceClient]                ──► Dispatches to local Ollama (Llama 3 @ T=0.15) via stdlib urllib.
```

---

## 📦 Installation

To install in editable mode:

```powershell
a
```

---

## 🚀 CLI Commands

### 1. Unified Triad Runner

```powershell
# Compile prompt, hydrate with live Win32 vitals (CPU/RAM/VRAM/Drive B:), and stream to Llama 3:
iron-triad "Audit GPU VRAM headroom and SATA disk write latency on drive B" --live
```

### 2. Core Execution Compiler

```powershell
# Compile engineering prompt with strict constraints:
iron-compiler "Audit memory paging bottlenecks when load spikes" --with-vitals --json
```

### 3. Local Model Transport Client

```powershell
# Check health of local Ollama server:
iron-inference --check-health

# Stream direct tokens:
iron-inference "Explain thread concurrency" --execute --stream
```

### 4. Retail Store Operations Demonstration

```powershell
# Clerk orders milk and energy drinks:
iron-store-demo "order milk and energy drinks"

# Failure-case demonstration: clerk attempts to over-order 100 cases ($4,200 vs $350 budget):
iron-store-demo --test-overbudget
```

### 5. Native Win32 Job Object Sandbox

```powershell
# Run untrusted commands/tools safely confined in a kernel job object:
iron-sandbox --memory-limit-mb 256 --timeout-ms 5000 -- python -c "print('Inside sandbox')"

# Run with structured JSON telemetry output:
iron-sandbox --json -- powershell -Command "Get-Process"
```

---

## 🛡 Verification & Compliance

- **Zero Pip Dependencies:** Pure Python standard library (`ctypes`, `sqlite3`, `urllib`, `dataclasses`, `re`, `shutil`).
- **Offline Delivery:** Operates without external cloud connectivity.
- **Kernel-Enforced Sandboxing:** Native Win32 Job Objects (`CREATE_SUSPENDED`, `ResumeThread`, `SetInformationJobObject`) guarantee compute rate caps, virtual memory ceilings, process count limits, and zero-escape execution.
- **Physical Headroom:** Cooler and shelf space limits physically enforce maximum reorder quantities.
- **Financial Bounds:** Orders exceeding authorized budget caps are clamped at the middleware layer before inference.
