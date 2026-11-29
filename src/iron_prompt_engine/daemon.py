#!/usr/bin/env python3
"""
MODULE: iron_prompt_engine.daemon
ROLE: Headless background service daemon for offline edge appliances.
PURPOSE: Runs as a persistent background service (Windows Service / Task Scheduler)
         providing an offline local HTTP API (127.0.0.1:8124) for POS registers,
         terminals, and local applications.
COMPLIANCE: Standard library http.server and json only (Zero External Dependencies).
"""

from __future__ import annotations

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import signal
import sys
import threading
import time
from typing import Any, Dict, Optional

# Local imports
_pkg_dir = Path(__file__).resolve().parent
if str(_pkg_dir) not in sys.path:
    sys.path.insert(0, str(_pkg_dir))

from .compiler import ExecutionCompiler, InputValidator, SpecificationProfile, ReviewFocus
from .client import ModelInferenceClient
from .storeops.compiler import StoreExecutionCompiler, StoreOrderProfile
from .storeops.exporter import OrderExporter as StoreOrderExporter
from .sterile_supply_probe import SterileSupplyCompiler
from .exporters import TableParser, PurchaseOrderExporter
from .sandbox import create_standard_sandbox

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8124


class ApplianceDaemonHandler(BaseHTTPRequestHandler):
    """HTTP request dispatcher for offline edge appliance operations."""

    compiler = ExecutionCompiler()
    inference_client = ModelInferenceClient()
    store_compiler = StoreExecutionCompiler()
    sterile_compiler = SterileSupplyCompiler()

    def _send_json_response(self, status_code: int, payload: Dict[str, Any]) -> None:
        raw = json.dumps(payload, indent=2).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:
        """Health and status inspection endpoint."""
        if self.path in ("/", "/health", "/status"):
            is_model_online = self.inference_client.is_endpoint_healthy(timeout=1.0)
            self._send_json_response(200, {
                "service": "iron-prompt-engine-daemon",
                "status": "OPERATIONAL",
                "timestamp": datetime_iso(),
                "local_llm_online": is_model_online,
                "listening_address": f"{self.server.server_address[0]}:{self.server.server_address[1]}",
                "capabilities": [
                    "POST /api/v1/compile",
                    "POST /api/v1/dispatch",
                    "POST /api/v1/sandbox/execute",
                    "POST /api/v1/storeops/order",
                    "POST /api/v1/sterileops/schedule",
                ]
            })
        else:
            self._send_json_response(404, {"error": "Endpoint not found", "path": self.path})

    def do_POST(self) -> None:
        """Operational task dispatch endpoints."""
        content_length = int(self.headers.get("Content-Length", 0))
        if content_length <= 0:
            self._send_json_response(400, {"error": "Missing request body"})
            return

        body_bytes = self.rfile.read(content_length)
        try:
            req_data = json.loads(body_bytes.decode("utf-8"))
        except json.JSONDecodeError as err:
            self._send_json_response(400, {"error": f"Invalid JSON payload: {err}"})
            return

        # Route 1: General Prompt Compilation
        if self.path == "/api/v1/compile":
            self._handle_compile(req_data)
        # Route 2: Full Triad Compilation + Local Llama 3 Inference
        elif self.path == "/api/v1/dispatch":
            self._handle_dispatch(req_data)
        # Route 3: Hardened Sandboxed Execution
        elif self.path == "/api/v1/sandbox/execute":
            self._handle_sandbox_execute(req_data)
        # Route 4: Store Operations / Retail Clerk Order
        elif self.path == "/api/v1/storeops/order":
            self._handle_storeops(req_data)
        # Route 5: Sterile Processing & Surgical Readiness
        elif self.path == "/api/v1/sterileops/schedule":
            self._handle_sterileops(req_data)
        else:
            self._send_json_response(404, {"error": "Unknown POST route", "path": self.path})

    def _handle_compile(self, data: Dict[str, Any]) -> None:
        raw_prompt = data.get("prompt", "")
        profile = data.get("profile", "technical_spec")
        focus = data.get("focus", "failure_audit")
        with_vitals = data.get("with_vitals", True)

        try:
            compiled = self.compiler.compile(
                raw_prompt=raw_prompt,
                profile=profile,
                focus=focus,
                with_vitals=with_vitals,
            )
            self._send_json_response(200, compiled)
        except Exception as err:
            self._send_json_response(422, {"status": "VALIDATION_FAILED", "error": str(err)})

    def _handle_dispatch(self, data: Dict[str, Any]) -> None:
        raw_prompt = data.get("prompt", "")
        profile = data.get("profile", "technical_spec")
        focus = data.get("focus", "failure_audit")
        temp = float(data.get("temperature", 0.15))

        try:
            compiled = self.compiler.compile(
                raw_prompt=raw_prompt,
                profile=profile,
                focus=focus,
                with_vitals=True,
            )
            inference_res = self.inference_client.dispatch(compiled, temperature=temp, execute=True)
            self._send_json_response(200, {
                "status": "SUCCESS",
                "compiled_contract": compiled,
                "inference_result": inference_res,
            })
        except Exception as err:
            self._send_json_response(500, {"status": "DISPATCH_FAILED", "error": str(err)})

    def _handle_sandbox_execute(self, data: Dict[str, Any]) -> None:
        cmd = data.get("command")
        if not cmd:
            self._send_json_response(400, {"status": "EXECUTION_REJECTED", "error": "Missing 'command' parameter"})
            return

        memory_limit_mb = int(data.get("memory_limit_mb", 512))
        cpu_percent = int(data.get("cpu_percent", 80))
        timeout_ms = int(data.get("timeout_ms", 15000))
        max_processes = int(data.get("max_processes", 8))
        cwd = data.get("cwd")

        try:
            supervisor = create_standard_sandbox(
                memory_limit_mb=memory_limit_mb,
                cpu_percent=cpu_percent,
                time_limit_ms=timeout_ms,
                max_processes=max_processes,
            )
            with supervisor:
                res = supervisor.execute_and_capture(
                    command=cmd,
                    cwd=cwd,
                    timeout_ms=timeout_ms,
                )

            self._send_json_response(200, {
                "status": "SANDBOX_EXECUTION_COMPLETE",
                "returncode": res.returncode,
                "timed_out": res.timed_out,
                "stdout": res.stdout,
                "stderr": res.stderr,
                "telemetry": {
                    "total_processes": res.telemetry.total_processes,
                    "active_processes": res.telemetry.active_processes,
                    "terminated_processes": res.telemetry.terminated_processes,
                    "total_user_time_ms": res.telemetry.total_user_time_ms,
                    "total_kernel_time_ms": res.telemetry.total_kernel_time_ms,
                    "peak_process_memory_mb": round(res.telemetry.peak_process_memory_mb, 2),
                    "peak_job_memory_mb": round(res.telemetry.peak_job_memory_mb, 2),
                    "read_operations": res.telemetry.read_operation_count,
                    "write_operations": res.telemetry.write_operation_count,
                    "read_bytes": res.telemetry.read_transfer_bytes,
                    "write_bytes": res.telemetry.write_transfer_bytes,
                },
            })
        except Exception as err:
            self._send_json_response(500, {"status": "SANDBOX_EXECUTION_FAILED", "error": str(err)})

    def _handle_storeops(self, data: Dict[str, Any]) -> None:
        order_text = data.get("order", "")
        budget = float(data.get("budget", 350.0))
        auto_export = bool(data.get("auto_export", True))

        try:
            compiler = StoreExecutionCompiler(max_order_budget_usd=budget)
            compiled = compiler.compile(clerk_prompt=order_text, profile=StoreOrderProfile.PURCHASE_ORDER)
            inference_res = self.inference_client.dispatch(compiled, temperature=0.15, execute=True)
            response_text = inference_res.get("response", "")

            export_data: Dict[str, Any] = {}
            if auto_export and response_text:
                orders_dir = Path("B:/PromptEngine/StoreOps/orders")
                orders_dir.mkdir(parents=True, exist_ok=True)
                ts = datetime_iso().replace(":", "-").replace(".", "_")

                items = StoreOrderExporter.parse_markdown_table(response_text)
                if not items:
                    inv = compiled.get("inventory_snapshot", {}).get("inventory_records", [])
                    items = [
                        {
                            "sku": it["sku"],
                            "name": it["name"],
                            "vendor_id": it["vendor_id"],
                            "current_stock": it["current_stock"],
                            "shelf_space": it["available_shelf_space"],
                            "reorder_units": min(it["available_shelf_space"], int(budget // max(it["wholesale_cost_usd"], 0.01))),
                            "wholesale_cost": it["wholesale_cost_usd"],
                            "line_total": round(min(it["available_shelf_space"], int(budget // max(it["wholesale_cost_usd"], 0.01))) * it["wholesale_cost_usd"], 2),
                        }
                        for it in inv if it["status"] == "REORDER_REQUIRED"
                    ]

                csv_file = orders_dir / f"daemon_order_{ts}.csv"
                sheet_file = orders_dir / f"daemon_po_{ts}.txt"
                StoreOrderExporter.export_csv(items, csv_file)
                StoreOrderExporter.export_signed_sheet(items, sheet_file, budget_limit_usd=budget)
                export_data = {"csv_file": str(csv_file), "po_sheet": str(sheet_file), "line_items": len(items)}

            self._send_json_response(200, {
                "status": "ORDER_PROCESSED",
                "compiled": compiled,
                "model_output": response_text,
                "exports": export_data,
            })
        except Exception as err:
            self._send_json_response(422, {"status": "ORDER_REJECTED", "error": str(err)})

    def _handle_sterileops(self, data: Dict[str, Any]) -> None:
        prompt_text = data.get("request", "")
        profile = data.get("profile", "surgical_case_readiness")

        try:
            compiled = self.sterile_compiler.compile(raw_prompt=prompt_text, profile=profile)
            inference_res = self.inference_client.dispatch(compiled, temperature=0.15, execute=True)

            self._send_json_response(200, {
                "status": "STERILE_LOGISTICS_AUDITED",
                "compiled": compiled,
                "model_output": inference_res.get("response", ""),
                "regulatory_clamps": compiled.get("clamp_warnings", []),
            })
        except Exception as err:
            self._send_json_response(422, {"status": "CLINICAL_REQUEST_REJECTED", "error": str(err)})

    def log_message(self, format: str, *args: Any) -> None:
        """Suppress standard logging to stderr in daemon mode unless desired."""
        pass


def datetime_iso() -> str:
    from datetime import datetime
    return datetime.now().isoformat()


def run_daemon(host: str = DEFAULT_HOST, port: int = DEFAULT_PORT) -> None:
    """Run persistent edge appliance HTTP server."""
    server_address = (host, port)
    httpd = ThreadingHTTPServer(server_address, ApplianceDaemonHandler)
    print(f"[+] Iron Prompt Engine Daemon listening on http://{host}:{port}")

    def _shutdown_handler(signum: int, frame: Any) -> None:
        print("\n[!] Daemon shutdown signal received. Terminating...")
        threading.Thread(target=httpd.shutdown).start()

    signal.signal(signal.SIGINT, _shutdown_handler)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _shutdown_handler)

    try:
        httpd.serve_forever()
    finally:
        httpd.server_close()
        print("[+] Daemon server closed cleanly.")


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="iron-daemon",
        description="Headless Background Daemon for Offline Edge Appliance Operations"
    )
    parser.add_argument("--host", default=DEFAULT_HOST, help=f"Binding host (default: {DEFAULT_HOST})")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"Binding port (default: {DEFAULT_PORT})")
    args = parser.parse_args(argv)

    run_daemon(host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
