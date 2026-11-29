# Iron Prompt Engine // Portable Offline Appliance Profile

> **Field Deployment Specification for Air-Gapped Commercial & Clinical Operational Hardware.**

---

## 🖥️ 1. Hardware Baseline Specifications

### Tier 1: Dedicated Mini-PC Edge Appliance (Turnkey Field Node)

*Target: POS Counters, Gas Stations, Auto Repair Depots, Surgery Center Sterile Processing Rooms.*

| Component | Minimum Specification | Recommended Specification |
| :--- | :--- | :--- |
| **Form Factor** | VESA-mountable Mini-PC (e.g. Minisforum / Beelink / Intel NUC) | Industrial Fanless Mini-PC (DIN-Rail or VESA) |
| **Processor** | 6-Core / 12-Thread x86_64 (e.g. Intel Core i5-12450H or AMD Ryzen 5 7530U) | 8-Core / 16-Thread (AMD Ryzen 7 7840HS or Intel Core Ultra 7) |
| **System Memory** | 16 GB DDR4/DDR5 | 32 GB DDR5 (Allocates 6–8 GB directly to iGPU/NPU shared memory) |
| **Primary Storage** | 256 GB NVMe M.2 PCIe 3.0 SSD | 512 GB NVMe PCIe 4.0 SSD (Read: >3,500 MB/s, Write: >2,500 MB/s) |
| **Secondary Storage** | Internal SATA or secondary M.2 partition | Dedicated high-endurance SATA/NVMe for `.jsonl` logging and SQLite DBs |
| **Power Budget** | 35W – 65W total system draw (standard 19V DC brick, UPS compatible) | 65W-rated 19V DC supply with UPS support |
| **Inference Rate** | **14 – 20 tokens/sec** (4-bit quantized 8B model via AVX2/AVX-512) | **28 – 42 tokens/sec** (with Radeon 780M / Intel Arc iGPU acceleration) |

---

### Tier 2: Dedicated Back-Office Workstation / Multi-Tenant Gateway

*Target: Central Distribution Centers, Large Clinics, Hardware Diagnostic Rigs (Alienware R16).*

| Component | Specification |
| :--- | :--- |
| **Processor** | Intel Core i9-14900KF / Ryzen 9 7950X (24 Cores / 32 Threads) |
| **Dedicated GPU** | NVIDIA GeForce RTX 4080 (16 GB GDDR6X) or RTX 4070 Ti Super (16 GB) |
| **System Memory** | 32 GB – 64 GB DDR5-5600 |
| **Storage Architecture** | Dual NVMe + 3.0 TB Enterprise SATAPlatter (HGST Ultrastar 7K6000 @ 7200 RPM) |
| **Inference Rate** | **85 – 115 tokens/sec** (sub-500ms prompt round-trip and table generation) |

---

## 🔒 2. Security & Air-Gap Profile

- **Zero Inbound Internet Ports:** The daemon binds exclusively to local loopback (`127.0.0.1:8124`). No WAN routing or port forwarding is required or permitted.
- **Data Sovereignty:** Financial purchase orders, customer inventory levels, and patient surgical tray logs never leave the physical chassis.
- **Zero Third-Party Cloud APIs:** Pure local execution via Ollama/llama.cpp runtime on loopback port `11434`.
- **Integrity Seal:** Every exported document and purchase order receives a deterministic SHA-256 cryptographic seal for tamper-evident paper audits.

---

## ⚙️ 3. Software Deployment Architecture

1. **Operating System:** Windows 10/11 Pro or IoT Enterprise LTSC (Long-Term Servicing Channel).
2. **Local Daemon:** Installed as a persistent service via `deploy\install_daemon.ps1` (triggers on system startup before user login).
3. **Model Runtime:** Ollama Windows Service hosting `llama3:8b-instruct-q4_K_M` (~4.7 GB storage footprint).
4. **Configuration File:** Locked at `deploy\appliance.config.json` defining store ID, budget caps, and physical capacity constraints.

---

## 🛠️ 4. Quick Field Commissioning Steps

```powershell
# 1. Pull verified 8B quantized model
& "$env:LOCALAPPDATA\Programs\Ollama\ollama.exe" pull llama3

# 2. Register background daemon
PowerShell -ExecutionPolicy Bypass -File "B:\PromptEngine\deploy\install_daemon.ps1" -Action Install

# 3. Verify health
PowerShell -ExecutionPolicy Bypass -File "B:\PromptEngine\deploy\install_daemon.ps1" -Action Status
```
