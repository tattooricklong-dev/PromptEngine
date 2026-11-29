# PromptEngine

Zero-dependency **Python 3.12+** standard-library prompt compiler, SQLite WAL fragment inversion workbench, and deterministic front-bench rule engine with `tcip-rpm` shared-memory IPC and `tarpit-transmuter` threat-intel ingestion.

## Architecture

1. **`engine_gui.py`**: Local prompt compilation workbench featuring intent-based auto-dial intensity estimation (`estimate_intent_level`), clipboard injection, front-bench JSON rule-set loading (`rules\*.json`), partitioned `.jsonl` bucket routing (`LocalBucketSink` with unsigned 32-bit `CRC32`), and ownership of the 32-byte `prompt_engine_tcip` `SharedMemoryRing` (`create=True` with `FileExistsError` writer reattach fallback and `try/finally` teardown).
2. **`parts_inverter.py`**: Idempotent SQLite WAL fragment indexer (`parts_ledger.db`, `timeout=15.0`, `PRAGMA journal_mode=WAL;`, `PRAGMA synchronous=NORMAL;`) that decomposes prompt buckets and verified `tarpit-transmuter` exports (`--threat-intel`) into reusable Tinker Toy slots (`ROLE_FRAME`, `DOMAIN_FRAGMENT`, `CODE_OR_PAYLOAD`, `CONSTRAINT_GUARD`, `OUTPUT_SCHEMA`), promotes proven golden parts (`golden_flag = 1`), and gates promotion when `ARBITER == "LOCKED"`.
3. **`rules/`**: Drop-in JSON governance profiles for the front bench:
   * **`strict-factual-grounding.json` (Deterministic Grounding)**: Enforces strict factual bounds, primary-source verification, and three-pass lookup before asking clarifying questions.
   * **`level10-anti-bureaucratic.json` (Anti-Bureaucratic)**: Strips filler, hedging, and corporate padding for direct mechanical clarity.
   * **`03_tarpit_threat_transmute.json`**: Routes deduplicated `threat_intel.jsonl` feeds through `parts_inverter.py --threat-intel` with canonical unsigned `CRC32` checks and `threat_intel_cursors` hit-count delta tracking.
   * **`04_tcip_backpressure_shedding.json`**: Governs `YIELDING` backpressure (`gradient < -50`) and `ARBITER == "LOCKED"` (`gradient >= 80`) shedding across the 32-byte `SharedMemoryRing`.

## Sibling Repository Layout

For out-of-the-box IPC and threat-intel cross-wiring without path overrides, clone the companion repositories side by side under a common parent directory (e.g., `B:\`):

```text
B:\
├── PromptEngine\        # Prompt compiler, parts_inverter.py, & front-bench rules
├── tcip-rpm\            # 32-byte SharedMemoryRing & RecursivePrefetchMedium
├── tarpit-transmuter\   # Bounded selectors tarpit & SQLite WAL threat-intel exporter
└── UniversalIronHUD\    # Bare-metal Windows telemetry HUD
```

## Storage, IPC & Arbiter Invariants

* **SQLite WAL Parity (`parts_ledger.db`)**: Every writer (`engine_gui.py`, `parts_inverter.py`, `ConsumerCompiler`, `AuditSink`) opens SQLite with `timeout=15.0`, `PRAGMA journal_mode=WAL;`, and `PRAGMA synchronous=NORMAL;` so concurrent readers (`?mode=ro`) and writers never fall back to rollback-journal locking.
* **32-Byte Half-Cache-Line IPC (`..\tcip-rpm`)**: `SharedMemoryRing` (`<I Bb4s Bb4s Bb4s 6s I`, `32B` CRC32-verified frames) anchors on `prompt_engine_tcip`. Transient CLI sweeps in `parts_inverter.py --ring prompt_engine_tcip` attach read-only (`create=False`, `close(unlink=False)`), falling back cleanly with `[HOLD]` when the GUI anchor is offline.
* **90% Arbiter Ceiling & Promotion Gate**: UI dial `10` maps deterministically to effective intensity `9` (`resolve_effective_intensity`). If `ARBITER == "LOCKED"` or a ring frame fails `CRC32`, `parts_inverter.py` holds `promote_golden_parts()` and logs the fault to `telemetry\pulse.txt`.
* **Threat-Intel Ingestion (`..\tarpit-transmuter\exports\threat_intel.jsonl`)**: `parts_inverter.py --threat-intel` reads via Win32 `FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE` (preventing `WinError 5` during `transmuter.py` atomic `os.replace`), validates canonical unsigned `CRC32` digests, and tracks per-signature counts in `threat_intel_cursors` so repeated sweeps or atomic snapshot rewrites ingest `0` duplicates.

## Usage & Validation

```powershell
# Launch the two-chamber GUI workbench & anchor prompt_engine_tcip
python engine_gui.py

# Sweep local prompt buckets + sibling tarpit threat_intel.jsonl with TCIP Arbiter gating
python parts_inverter.py --ring prompt_engine_tcip --threat-intel

# Inspect slot distribution (read-only SQLite URI) or assemble Rig/Tech golden skeleton
python parts_inverter.py --stats
python parts_inverter.py --assemble

# Validate syntax and run the full unittest suite under Python 3.12+ dev/error mode
python -X dev -W error -m py_compile engine_gui.py parts_inverter.py triad_prefetch_medium.py
$env:PYTHONPATH = "src\iron_prompt_engine;src;."
python -X dev -W error -m unittest discover -s tests -v
```

