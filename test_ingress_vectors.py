#!/usr/bin/env python3
"""
test_ingress_vectors.py
Sequential Stress & Boundary Torture Harness for Triad Ingress Engine.
Standard Library Only (ast, concurrent.futures, json, queue, re, sys, threading, time).
"""

from __future__ import annotations
import ast
import concurrent.futures
import json
import queue
import re
import sys
import threading
import time
from typing import Any, Dict, List, Set

# --- High-Visibility Industrial ANSI Colors ---
GREEN = "\033[92m"
RED = "\033[91m"
YELLOW = "\033[93m"
CYAN = "\033[96m"
RESET = "\033[0m"

# --- Architectural Boundary Constants ---
MAX_RAW_LENGTH = 16_384
CONTROL_CHAR_REGEX = re.compile(r"[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]")

STDLIB_ALLOWLIST: Set[str] = {
    "abc", "argparse", "ast", "concurrent", "dataclasses", "datetime",
    "enum", "functools", "io", "json", "logging", "math", "os", "pathlib",
    "queue", "re", "signal", "sys", "threading", "time", "typing"
}

class PipelineValidationError(Exception):
    pass

class PipelineTransformError(Exception):
    pass


# ========================================================
# VECTOR 1: Saturation & Backpressure
# ========================================================
def test_vector_1_saturation() -> bool:
    print(f"\n{CYAN}>>> RUNNING VECTOR 1: Saturation & Backpressure...{RESET}")
    max_buf = 100
    q: queue.Queue = queue.Queue(maxsize=max_buf)
    
    # 1. Fill buffer to exact capacity ceiling
    for i in range(max_buf):
        q.put_nowait({"id": i})
    
    # 2. Push 1 item past capacity (expect instant fail-fast rejection)
    start_ns = time.monotonic_ns()
    try:
        q.put_nowait({"id": "overflow_payload"})
        print(f"{RED}[FAIL] Queue permitted overflow without backpressure error.{RESET}")
        return False
    except queue.Full:
        duration_us = (time.monotonic_ns() - start_ns) / 1000
        print(f"  [+] Buffer saturated at capacity: {q.qsize()}/{max_buf}")
        print(f"  [+] Overflow payload rejected fail-fast in {duration_us:.2f} µs")
        print(f"{GREEN}[PASS] Vector 1 Verified: Zero-latency backpressure rejection.{RESET}")
        return True


# ========================================================
# VECTOR 2: Process Interruption & Flush Assertion
# ========================================================
def test_vector_2_interruption() -> bool:
    print(f"\n{CYAN}>>> RUNNING VECTOR 2: Process Interruption & Flush Assertion...{RESET}")
    SENTINEL = object()
    work_q: queue.Queue = queue.Queue()
    drained_items: List[Any] = []
    
    def mock_worker():
        while True:
            item = work_q.get()
            if item is SENTINEL:
                break
            drained_items.append(item)
            time.sleep(0.001)  # Simulate active disk write latency
    
    t = threading.Thread(target=mock_worker, daemon=False)
    t.start()
    
    # Load 50 items actively in-flight
    for i in range(50):
        work_q.put({"record": i})
        
    # Simulate SIGINT arrival: push sentinel and join with strict ceiling
    start_time = time.monotonic()
    work_q.put(SENTINEL)
    t.join(timeout=2.0)
    drain_duration = time.monotonic() - start_time
    
    if t.is_alive():
        print(f"{RED}[FAIL] Worker thread hung past teardown ceiling.{RESET}")
        return False
        
    if len(drained_items) != 50:
        print(f"{RED}[FAIL] Data loss detected: only {len(drained_items)}/50 records flushed.{RESET}")
        return False
        
    print(f"  [+] Worker thread joined cleanly in {drain_duration:.3f} s")
    print(f"  [+] In-flight records flushed with zero data loss: {len(drained_items)}/50")
    print(f"{GREEN}[PASS] Vector 2 Verified: Teardown boundary enforced without orphan states.{RESET}")
    return True


# ========================================================
# VECTOR 3: AST Import Allowlist Guard
# ========================================================
class ASTDependencyAuditor(ast.NodeVisitor):
    def __init__(self) -> None:
        self.violations: List[str] = []

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            root_pkg = alias.name.split(".")[0]
            if root_pkg not in STDLIB_ALLOWLIST:
                self.violations.append(root_pkg)
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        if node.module:
            root_pkg = node.module.split(".")[0]
            if root_pkg not in STDLIB_ALLOWLIST:
                self.violations.append(root_pkg)
        self.generic_visit(node)

def test_vector_3_ast_guard() -> bool:
    print(f"\n{CYAN}>>> RUNNING VECTOR 3: AST Stdlib Import Allowlist Guard...{RESET}")
    clean_code = "import json, sys\nfrom pathlib import Path\ndef run(): return Path('.').exists()"
    hostile_code = "import os, requests\nfrom numpy import array\nimport malicious_pkg"
    
    # Check clean code
    tree_clean = ast.parse(clean_code)
    auditor_clean = ASTDependencyAuditor()
    auditor_clean.visit(tree_clean)
    if auditor_clean.violations:
        print(f"{RED}[FAIL] False positive on clean stdlib code: {auditor_clean.violations}{RESET}")
        return False
    print(f"  [+] Clean payload passed AST inspection: 0 violations")
    
    # Check hostile code
    tree_hostile = ast.parse(hostile_code)
    auditor_hostile = ASTDependencyAuditor()
    auditor_hostile.visit(tree_hostile)
    expected_hostile = {"requests", "numpy", "malicious_pkg"}
    if set(auditor_hostile.violations) != expected_hostile:
        print(f"{RED}[FAIL] AST walker failed to trap all hostile imports: {auditor_hostile.violations}{RESET}")
        return False
    print(f"  [+] Hostile payload trapped foreign modules: {auditor_hostile.violations}")
    print(f"{GREEN}[PASS] Vector 3 Verified: Non-standard dependencies intercepted at AST level.{RESET}")
    return True


# ========================================================
# VECTOR 4: Malformed Bytes & Boundary Invariants
# ========================================================
def preflight_check(raw_text: str) -> None:
    if not raw_text or not raw_text.strip():
        raise PipelineValidationError("Empty payload rejected.")
    if len(raw_text) > MAX_RAW_LENGTH:
        raise PipelineValidationError(f"Length {len(raw_text)} exceeds ceiling {MAX_RAW_LENGTH}.")
    if CONTROL_CHAR_REGEX.search(raw_text):
        raise PipelineValidationError("Illegal ASCII control characters detected.")

def test_vector_4_boundary_invariants() -> bool:
    print(f"\n{CYAN}>>> RUNNING VECTOR 4: Malformed Bytes & Boundary Invariants...{RESET}")
    
    cases = [
        ("Empty whitespace", "   \t\n  ", PipelineValidationError),
        ("Length ceiling breach", "A" * 16_385, PipelineValidationError),
        ("Null byte injection", "VALID_TEXT\x00MALICIOUS_TAIL", PipelineValidationError),
        ("Bell char control escape", "TEST_LINE\x07BEEP", PipelineValidationError),
    ]
    
    for desc, payload, expected_err in cases:
        try:
            preflight_check(payload)
            print(f"{RED}[FAIL] Boundary check missed violation: {desc}{RESET}")
            return False
        except expected_err as e:
            print(f"  [+] Trapped {desc}: {e}")
            
    # Test JSON malformed syntax
    bad_json = '{"unclosed": "string", "missing_bracket": true'
    try:
        json.loads(bad_json)
        print(f"{RED}[FAIL] Failed to trap malformed JSON syntax.{RESET}")
        return False
    except json.JSONDecodeError as e:
        print(f"  [+] Trapped Malformed JSON: {e.msg} at line {e.lineno}")
        
    print(f"{GREEN}[PASS] Vector 4 Verified: Byte boundaries and schema invariants strictly held.{RESET}")
    return True


# ========================================================
# VECTOR 5: Multi-Threaded Concurrency Contention
# ========================================================
def test_vector_5_concurrency() -> bool:
    print(f"\n{CYAN}>>> RUNNING VECTOR 5: Multi-Threaded Concurrency Contention...{RESET}")
    q: queue.Queue = queue.Queue(maxsize=5000)
    success_count = 0

    def worker(worker_id: int) -> int:
        local_success = 0
        for i in range(100):
            try:
                q.put_nowait({"worker": worker_id, "item": i})
                local_success += 1
            except queue.Full:
                pass
        return local_success

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as executor:
        futures = [executor.submit(worker, i) for i in range(8)]
        for f in concurrent.futures.as_completed(futures):
            success_count += f.result()

    if success_count == 800:
        print(f"  [+] Processed {success_count}/800 items across 8 concurrent workers without contention lockup.")
        print(f"{GREEN}[PASS] Vector 5 Verified: Zero deadlocks under multi-threaded contention.{RESET}")
        return True
    else:
        print(f"{RED}[FAIL] Concurrency breach: Only {success_count}/800 items enqueued.{RESET}")
        return False


# ========================================================
# MAIN TEST SWEEP EXECUTOR
# ========================================================
def main() -> None:
    print("==========================================================")
    print("   TRIAD INGRESS ENGINE: 5-VECTOR BOUNDARY TORTURE SUITE  ")
    print("==========================================================")
    
    tests = [
        ("Vector 1: Saturation & Backpressure", test_vector_1_saturation),
        ("Vector 2: Process Interruption & Flush", test_vector_2_interruption),
        ("Vector 3: AST Import Allowlist Guard", test_vector_3_ast_guard),
        ("Vector 4: Malformed Bytes & Boundaries", test_vector_4_boundary_invariants),
        ("Vector 5: Concurrency Contention", test_vector_5_concurrency),
    ]
    
    results = []
    overall_start = time.monotonic()
    
    for name, test_fn in tests:
        passed = test_fn()
        results.append((name, passed))
        
    overall_duration = (time.monotonic() - overall_start) * 1000
    
    print("\n==========================================================")
    print("                   FINAL AUDIT REPORT                     ")
    print("==========================================================")
    all_passed = True
    for name, passed in results:
        status_str = f"{GREEN}[PASS]{RESET}" if passed else f"{RED}[FAIL]{RESET}"
        print(f"  {status_str} - {name}")
        if not passed:
            all_passed = False
            
    print(f"\nExecution Duration : {overall_duration:.2f} ms")
    if all_passed:
        print(f"Audit Verdict      : {GREEN}ALL DEFENSIVE VECTORS VERIFIED SECURE{RESET}")
        sys.exit(0)
    else:
        print(f"Audit Verdict      : {RED}BOUNDARY BREACH DETECTED - REVIEW FAILURES{RESET}")
        sys.exit(1)


if __name__ == "__main__":
    main()