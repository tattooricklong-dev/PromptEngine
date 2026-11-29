#!/usr/bin/env python3
"""
MODULE: iron_prompt_engine.client
ROLE: Direct dispatch to model endpoints with calibrated parameters and streaming.
COMPLIANCE: Standard library urllib only (Zero External Dependencies).
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any, Callable, Dict, Iterator, Optional
import urllib.error
import urllib.request


class ModelInferenceClient:
    def __init__(
        self,
        api_endpoint: str = "http://localhost:11434/api/generate",
        model: str = "llama3",
        stream: bool = False,
    ) -> None:
        self.api_endpoint = api_endpoint
        self.model = model
        self.stream = stream

    def is_endpoint_healthy(self, timeout: float = 2.0) -> bool:
        """Probe if local inference server is listening without sending inference payload."""
        base_url = "/".join(self.api_endpoint.split("/")[:3])
        for target in (f"{base_url}/api/tags", base_url):
            try:
                req = urllib.request.Request(target, method="GET")
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    if resp.status in (200, 404):
                        return True
            except Exception:
                continue
        return False

    def list_local_models(self, timeout: float = 2.0) -> list[str]:
        """Fetch list of locally downloaded models from the inference server."""
        base_url = "/".join(self.api_endpoint.split("/")[:3])
        try:
            req = urllib.request.Request(f"{base_url}/api/tags", method="GET")
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                return [m.get("name", "") for m in data.get("models", [])]
        except Exception:
            return []

    def stream_generate(
        self,
        compiled_payload: Dict[str, Any],
        temperature: float = 0.15,
        timeout: float = 60.0,
    ) -> Iterator[str]:
        """
        Stream tokens directly from the model using standard library urllib chunk reading.
        Yields decoded text chunks as they arrive from Ollama/vLLM.
        """
        request_body = {
            "model": self.model,
            "system": compiled_payload.get("system_instruction", ""),
            "prompt": compiled_payload.get("user_prompt", compiled_payload.get("user_payload", "")),
            "stream": True,
            "options": {
                "temperature": temperature,
                "top_p": 0.9,
            },
        }
        req_data = json.dumps(request_body).encode("utf-8")
        req = urllib.request.Request(
            self.api_endpoint,
            data=req_data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as response:
                for raw_line in response:
                    line = raw_line.decode("utf-8").strip()
                    if not line:
                        continue
                    try:
                        chunk = json.loads(line)
                        token = chunk.get("response", "")
                        if token:
                            yield token
                        if chunk.get("done", False):
                            break
                    except json.JSONDecodeError:
                        continue
        except urllib.error.URLError as err:
            yield f"\n[!] INFERENCE_ENDPOINT_ERROR: {err.reason}\n"
        except Exception as err:
            yield f"\n[!] STREAM_ERROR: {err}\n"

    def dispatch(
        self,
        compiled_payload: Dict[str, Any],
        temperature: float = 0.15,
        execute: bool = False,
        timeout: float = 15.0,
        stream_callback: Optional[Callable[[str], None]] = None,
    ) -> Dict[str, Any]:
        """
        Dispatches payload to the inference endpoint.
        Low temperature (<0.3) locks down hallucinations and enforces deterministic answers.
        If execute=True, performs a live HTTP POST using stdlib urllib.request.
        If stream_callback is supplied, tokens are streamed live to the callback.
        """
        use_streaming = bool(stream_callback or self.stream)
        prompt_text = compiled_payload.get("user_prompt", compiled_payload.get("user_payload", ""))
        request_body = {
            "model": self.model,
            "system": compiled_payload.get("system_instruction", ""),
            "prompt": prompt_text,
            "stream": use_streaming,
            "options": {
                "temperature": temperature,
                "top_p": 0.9,
            },
        }

        transport_packet = {
            "target_endpoint": self.api_endpoint,
            "model": self.model,
            "request_body": request_body,
            "state": "DISPATCH_READY",
        }

        if not execute:
            return transport_packet

        # Handle streaming execution if callback provided
        if stream_callback:
            tokens: list[str] = []
            for token in self.stream_generate(compiled_payload, temperature=temperature, timeout=timeout):
                tokens.append(token)
                stream_callback(token)
            full_response = "".join(tokens)
            transport_packet["state"] = "EXECUTION_SUCCESS" if "[!]" not in full_response else "EXECUTION_FAILED"
            transport_packet["response"] = full_response
            return transport_packet

        # Live non-streaming dispatch execution
        try:
            req_data = json.dumps(request_body).encode("utf-8")
            req = urllib.request.Request(
                self.api_endpoint,
                data=req_data,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=timeout) as response:
                resp_bytes = response.read()
                resp_json = json.loads(resp_bytes.decode("utf-8"))
                transport_packet["state"] = "EXECUTION_SUCCESS"
                transport_packet["response"] = resp_json.get("response", resp_json)
                return transport_packet
        except urllib.error.URLError as err:
            transport_packet["state"] = "ENDPOINT_UNAVAILABLE"
            transport_packet["error"] = f"Network/Endpoint unreachable: {err.reason}"
            return transport_packet
        except Exception as err:
            transport_packet["state"] = "EXECUTION_FAILED"
            transport_packet["error"] = str(err)
            return transport_packet


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="iron-inference",
        description="ModelInferenceClient: Dispatch compiled prompts to local LLM engines."
    )
    parser.add_argument("prompt", nargs="?", default="", help="User prompt to dispatch")
    parser.add_argument("--system", default="Role: Operational Specialist. Execute with zero fluff.", help="System contract")
    parser.add_argument("--endpoint", default="http://localhost:11434/api/generate", help="Inference API endpoint")
    parser.add_argument("--model", default="llama3", help="Model name (e.g., llama3, mistral, phi3)")
    parser.add_argument("--temperature", type=float, default=0.15, help="Sampling temperature")
    parser.add_argument("--execute", action="store_true", help="Send live HTTP request to endpoint")
    parser.add_argument("--stream", action="store_true", help="Stream response tokens in real time")
    parser.add_argument("--check-health", action="store_true", help="Probe if model endpoint is active")
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    client = ModelInferenceClient(api_endpoint=args.endpoint, model=args.model, stream=args.stream)

    if args.check_health:
        healthy = client.is_endpoint_healthy()
        state = "ONLINE" if healthy else "OFFLINE"
        print(f"[*] Endpoint {args.endpoint} is {state}")
        return 0 if healthy else 1

    prompt_text = args.prompt.strip()
    if not prompt_text:
        if not sys.stdin.isatty():
            prompt_text = sys.stdin.read().strip()
        else:
            parser.print_help()
            print("\n[!] Error: No prompt text provided.")
            return 1

    payload = {
        "system_instruction": args.system,
        "user_prompt": prompt_text,
    }

    if args.stream and args.execute:
        print(f"[*] Streaming tokens from {args.model} @ {args.endpoint}:")
        sys.stdout.write("\n")
        def _printer(token: str) -> None:
            sys.stdout.write(token)
            sys.stdout.flush()
        res = client.dispatch(payload, temperature=args.temperature, execute=True, stream_callback=_printer)
        sys.stdout.write("\n\n")
        return 0 if res["state"] == "EXECUTION_SUCCESS" else 2

    res = client.dispatch(payload, temperature=args.temperature, execute=args.execute)
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
