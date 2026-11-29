#!/usr/bin/env python3
r"""
engine_gui.py

Two-Chamber Potentiometer Ingress Engine with Auto-Loaded JSON Rule Sets
and Partitioned Bucket Storage (B:\PromptEngine\storage\).
Standard Library Only: ctypes, datetime, json, pathlib, re, sqlite3, subprocess, sys, tkinter, traceback, typing, zlib.
"""

from __future__ import annotations

import ctypes
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tkinter as tk
from tkinter import ttk
import traceback
from typing import Any, cast
import zlib


BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from triad_prefetch_medium import Chamber, RecursivePrefetchMedium, SharedMemoryRing, SignalState

RULES_DIR = BASE_DIR / "rules"
STORAGE_DIR = BASE_DIR / "storage"
BUCKETS_DIR = BASE_DIR / "buckets"
LEDGER_DB = BASE_DIR / "parts_ledger.db"
RING_NAME = "prompt_engine_tcip"
RING_CAPACITY = 64
NONE_OPTION = "None (Base Tier Only)"


def open_parts_ledger(db_path: Path = LEDGER_DB) -> sqlite3.Connection:
    """Opens parts_ledger.db with strict WAL, synchronous=NORMAL, and 15.0s timeout parity."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=15.0)
    try:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA busy_timeout=15000;")
    except BaseException:
        conn.close()
        raise
    return conn


def resolve_effective_intensity(dial_value: int) -> tuple[int, bool]:
    """Enforces the 90% Arbiter ceiling: UI dial >= 10 -> (effective=9, burst_shutter=True)."""
    if isinstance(dial_value, bool):
        raise TypeError("dial_value must be an integer, not bool")
    raw_dial = int(dial_value)
    if raw_dial >= 10:
        return 9, True
    return max(1, raw_dial), False


def estimate_intent_level(raw_text: str, db_path: Path | None = None) -> tuple[int, str]:
    """Deterministically maps prompt structure + ledger history to dial level 1..10."""
    text = raw_text.strip()
    if not text:
        return 1, "empty->1"

    score = 2
    reasons: list[str] = []

    if len(text) >= 180 or text.count("\n") >= 3:
        score += 2
        reasons.append("multi-line")
    if "```" in text or re.search(r"[A-Za-z]:\\|\.(py|ps1|jsonl|db|sql)\b", text):
        score += 3
        reasons.append("code/path")
    if re.search(r"\b(strict|never|zero-dependency|audit|pragma|crc32|struct|wal)\b", text, re.I):
        score += 2
        reasons.append("constraints")
    if re.search(r"\b(schema|json|table|format|output)\b", text, re.I):
        score += 1
        reasons.append("schema")

    # Optional floor from proven golden fragments in parts_ledger.db
    if db_path and db_path.exists():
        try:
            conn = sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True, timeout=15.0)
            try:
                conn.execute("PRAGMA busy_timeout=15000;")
                row = conn.execute(
                    "SELECT MAX(peak_effective) FROM parts_inversion WHERE golden_flag = 1"
                ).fetchone()
                if row and row[0] and score >= 5:
                    score = max(score, min(9, int(row[0])))
            finally:
                conn.close()
        except sqlite3.Error:
            pass

    clamped = max(1, min(10, score))
    return clamped, ",".join(reasons) or "baseline"


def set_windows_clipboard(text: str) -> bool:
    """Bulletproof Windows clipboard write using native clip.exe and Win32 ctypes."""
    success = False

    try:
        subprocess.run(
            ["clip"],
            input=text,
            text=True,
            capture_output=True,
            check=True,
            creationflags=0x08000000,
        )
        success = True
    except Exception:
        pass

    try:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        if user32.OpenClipboard(0):
            user32.EmptyClipboard()
            data = text.encode("utf-16le") + b"\x00\x00"
            handle = kernel32.GlobalAlloc(0x0002, len(data))
            ptr = kernel32.GlobalLock(handle)
            ctypes.memmove(ptr, data, len(data))
            kernel32.GlobalUnlock(handle)
            user32.SetClipboardData(13, handle)
            user32.CloseClipboard()
            success = True
    except Exception:
        pass

    return success


def bind_clipboard_support(widget: tk.Text, readonly: bool = False) -> None:
    def select_all(_event: tk.Event[Any] | None = None) -> str:
        widget.tag_add("sel", "1.0", "end-1c")
        widget.mark_set("insert", "end-1c")
        return "break"

    def copy_sel(_event: tk.Event[Any] | None = None) -> str:
        try:
            text = widget.get("sel.first", "sel.last")
        except tk.TclError:
            text = widget.get("1.0", "end-1c")
        widget.clipboard_clear()
        widget.clipboard_append(text)
        widget.update_idletasks()
        return "break"

    def paste_sel(_event: tk.Event[Any] | None = None) -> str:
        if readonly:
            return "break"
        try:
            text = widget.clipboard_get()
        except tk.TclError:
            return "break"
        try:
            widget.delete("sel.first", "sel.last")
        except tk.TclError:
            pass
        widget.insert("insert", text)
        return "break"

    def cut_sel(_event: tk.Event[Any] | None = None) -> str:
        if readonly:
            return "break"
        copy_sel()
        try:
            widget.delete("sel.first", "sel.last")
        except tk.TclError:
            pass
        return "break"

    menu = tk.Menu(widget, tearoff=0, bg="#18181b", fg="#e4e4e7")
    if not readonly:
        menu.add_command(label="Cut", command=cut_sel)
    menu.add_command(label="Copy", command=copy_sel)
    if not readonly:
        menu.add_command(label="Paste", command=paste_sel)
    menu.add_separator()
    menu.add_command(label="Select All", command=select_all)

    def show_menu(event: tk.Event[Any]) -> str:
        widget.focus_set()
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()
        return "break"

    widget.bind("<Control-a>", select_all)
    widget.bind("<Control-A>", select_all)
    widget.bind("<Control-c>", copy_sel)
    widget.bind("<Control-C>", copy_sel)
    widget.bind("<Control-v>", paste_sel)
    widget.bind("<Control-V>", paste_sel)
    widget.bind("<Control-x>", cut_sel)
    widget.bind("<Control-X>", cut_sel)
    widget.bind("<Button-3>", show_menu)

    if readonly:
        # Keep state="normal" for selection/copy, block typing/backspaces
        def guard_readonly(event: tk.Event[Any]) -> str | None:
            if isinstance(event.state, int) and (event.state & 0x4) and event.keysym.lower() in ("c", "a"):
                return None
            if event.keysym in ("Left", "Right", "Up", "Down", "Home", "End", "Prior", "Next"):
                return None
            return "break"

        widget.bind("<Key>", guard_readonly)


class LocalBucketSink:
    """Self-contained partitioned JSONL bucket router for storage/prompts/<tier>/ and buckets/."""

    def __init__(
        self,
        base_storage_dir: Path = STORAGE_DIR,
        buckets_dir: Path | None = None,
    ) -> None:
        self.base_dir = base_storage_dir
        self.buckets_dir = (
            buckets_dir
            if buckets_dir is not None
            else (BUCKETS_DIR if base_storage_dir == STORAGE_DIR else base_storage_dir.parent / "buckets")
        )
        self.dirs: dict[str, Path] = {
            "joe": self.base_dir / "prompts" / "joe",
            "tech": self.base_dir / "prompts" / "tech",
            "rig": self.base_dir / "prompts" / "rig",
        }
        for folder in self.dirs.values():
            folder.mkdir(parents=True, exist_ok=True)
        self.buckets_dir.mkdir(parents=True, exist_ok=True)

    def write(self, tier: str, level: int, rule_set: str, raw_text: str, compiled_text: str) -> Path:
        tier_key = tier.lower()
        target_dir = self.dirs.get(tier_key, self.dirs["rig"])
        target_file = target_dir / f"prompts_{tier_key}.jsonl"

        crc32_unsigned = zlib.crc32(compiled_text.encode("utf-8")) & 0xFFFFFFFF
        record: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "tier": tier_key,
            "level": level,
            "intensity": level,
            "rule_set": rule_set,
            "raw_chars": len(raw_text),
            "compiled_chars": len(compiled_text),
            "crc32": crc32_unsigned,
            "raw_input": raw_text,
            "compiled_prompt": compiled_text,
            "compiled_output": compiled_text,
        }
        serialized = json.dumps(record, ensure_ascii=False) + "\n"
        with target_file.open("a", encoding="utf-8") as f:
            f.write(serialized)

        bucket_mirror = self.buckets_dir / f"prompts_{tier_key}.jsonl"
        if bucket_mirror.resolve() != target_file.resolve():
            with bucket_mirror.open("a", encoding="utf-8") as bf:
                bf.write(serialized)

        return target_file


class PromptEngineApp(tk.Tk):
    def __init__(self, ring: SharedMemoryRing | None = None) -> None:
        super().__init__()
        self.title("Prompt Engine // Potentiometer + Rules Loader + Bucket Sink")
        self.geometry("880x820")
        self.minsize(720, 660)
        self.configure(bg="#121212")

        self.ring = ring
        self.medium = RecursivePrefetchMedium(invariant_seed="PROMPT-ENGINE-GUI")
        self.rule_sets: dict[str, Path] = {}
        self.bucket_sink = LocalBucketSink()
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self._build_ui()
        self._refresh_rules()
        self.dial: tk.Scale
        cast(Any, self.dial).set(10)
        self._on_dial_change("10")
        self._publish_ring_pulse(Chamber.ARBITER, "boot:engine_gui_ready", 0, "ceiling_9_armed")

    def _publish_ring_pulse(
        self,
        source: Chamber,
        payload_sig: str,
        gradient: int,
        hint: str,
    ) -> None:
        self.medium.pulse(source, payload_sig, gradient, hint)
        if self.ring is not None:
            try:
                self.ring.publish(self.medium)
            except Exception:
                pass

    def _get_tier_metadata(self, level: int) -> tuple[str, str, str, str]:
        if level <= 3:
            return (
                "JOE",
                f"LEVEL {level}: JOE MODE (SAFE & GUIDED)",
                "#00FF66",
                "Simple, conversational assistance. Structures casual queries into clear directives.",
            )
        elif level <= 7:
            return (
                "TECH",
                f"LEVEL {level}: TECH MODE (SYSTEMS BRIDGE)",
                "#FFCC00",
                "Systems bridge. Translates concepts into grounded Windows OS primitives and scripts.",
            )
        else:
            return (
                "RIG",
                f"LEVEL {level}: RIG MODE (HIGH-VOLTAGE NATIVE)",
                "#FF3333",
                "Maximum bandwidth. Unvarnished native thinking with zero conversational padding.",
            )

    def _refresh_rules(self) -> None:
        """Scans rules/ directory for *.json manifests and populates the dropdown."""
        RULES_DIR.mkdir(parents=True, exist_ok=True)
        self.rule_sets.clear()
        options = [NONE_OPTION]

        for json_path in sorted(RULES_DIR.glob("*.json")):
            label = json_path.stem
            try:
                data: Any = json.loads(json_path.read_text(encoding="utf-8-sig"))
                if isinstance(data, dict):
                    data_dict = cast(dict[str, Any], data)
                    if data_dict.get("name"):
                        label = f"{data_dict['name']} ({json_path.name})"
            except Exception:
                label = f"[INVALID JSON] {json_path.name}"

            self.rule_sets[label] = json_path
            options.append(label)

        current = self.rule_var.get()
        self.rule_combo["values"] = options
        if current in options:
            self.rule_var.set(current)
        else:
            self.rule_var.set(NONE_OPTION)

    def _load_selected_rule_block(self) -> str:
        """Parses the selected JSON rule file into a clean directive block."""
        selected = self.rule_var.get()
        if not selected or selected == NONE_OPTION:
            return ""

        path = self.rule_sets.get(selected)
        if not path or not path.exists():
            return ""

        data: Any = json.loads(path.read_text(encoding="utf-8-sig"))
        lines = [f"[RULE SET: {data.get('name', path.stem)} v{data.get('version', '1.0.0')}]"]
        if data.get("description"):
            lines.append(f"SCOPE: {data['description']}")

        rules = data.get("contributes", {}).get("rules", [])
        for idx, rule in enumerate(rules, start=1):
            r_id = rule.get("id", f"rule-{idx}")
            r_desc = rule.get("description", "")
            lines.append(f"{idx}. [{r_id}] {r_desc}")

        return "\n".join(lines)

    def _compile_payload_text(self, level: int, raw_text: str) -> str:
        rule_block = self._load_selected_rule_block()

        if level <= 3:
            sanitized = " ".join(raw_text.split())
            frame = (
                "You are a direct, grounded assistant. Answer accurately, concisely, "
                "and eliminate conversational padding or ungrounded assumptions."
            )
            parts: list[str] = [frame]
            if rule_block:
                parts.append(rule_block)
            parts.append(f"[INTENSITY LEVEL: {level}/10 - JOE MODE]\n[USER TASK]\n{sanitized}")
            return "\n\n".join(parts)

        elif level <= 7:
            sanitized = raw_text.strip()
            frame = (
                "You are a Systems Architect on Windows 11. Translate the user's concept into concrete "
                "operating system execution. Map memory to JSON/SQLite files, triggers to event listeners, "
                "and workflows to working PowerShell or Python scripts. Enforce strict error handling "
                "and memory ceilings."
            )
            parts: list[str] = [frame]
            if rule_block:
                parts.append(rule_block)
            parts.append(f"[INTENSITY LEVEL: {level}/10 - TECH MODE]\n[USER TASK]\n{sanitized}")
            return "\n\n".join(parts)

        else:
            parts: list[str] = []
            if rule_block:
                parts.append(rule_block)
            parts.append(f"[INTENSITY LEVEL: {level}/10 - RIG MODE // HIGH-VOLTAGE NATIVE]\n{raw_text}")
            return "\n\n".join(parts)

    def _build_ui(self) -> None:
        header_frame = tk.Frame(self, bg="#121212", pady=6)
        header_frame.pack(side=tk.TOP, fill=tk.X, padx=20)

        self.title_label = tk.Label(
            header_frame, text="", font=("Consolas", 13, "bold"), bg="#121212", anchor="w"
        )
        self.title_label.pack(fill=tk.X)

        self.sub_label = tk.Label(
            header_frame, text="", font=("Segoe UI", 9), fg="#888888", bg="#121212", anchor="w"
        )
        self.sub_label.pack(fill=tk.X, pady=(2, 0))

        # Rule Set Dropdown Frame
        rule_frame = tk.Frame(self, bg="#1c1c1c", bd=1, relief=tk.SOLID, pady=6, padx=15)
        rule_frame.pack(side=tk.TOP, fill=tk.X, padx=20, pady=(4, 6))

        tk.Label(
            rule_frame,
            text="ACTIVE RULE SET (rules\\*.json):",
            font=("Consolas", 9, "bold"),
            fg="#aaaaaa",
            bg="#1c1c1c",
        ).pack(side=tk.LEFT, padx=(0, 10))

        self.rule_var = tk.StringVar(value=NONE_OPTION)
        self.rule_combo = ttk.Combobox(
            rule_frame,
            textvariable=self.rule_var,
            state="readonly",
            font=("Consolas", 9),
            width=45,
        )
        self.rule_combo.pack(side=tk.LEFT, fill=tk.X, expand=True)

        tk.Button(
            rule_frame,
            text="REFRESH",
            font=("Consolas", 8, "bold"),
            bg="#333333",
            fg="#ffffff",
            relief=tk.FLAT,
            padx=10,
            pady=2,
            cursor="hand2",
            command=self._refresh_rules,
        ).pack(side=tk.RIGHT, padx=(10, 0))

        # Potentiometer Slider Frame
        dial_frame = tk.Frame(self, bg="#1c1c1c", bd=1, relief=tk.SOLID, pady=6, padx=15)
        dial_frame.pack(side=tk.TOP, fill=tk.X, padx=20, pady=(2, 8))

        dial_header = tk.Frame(dial_frame, bg="#1c1c1c")
        dial_header.pack(fill=tk.X)

        tk.Label(
            dial_header,
            text="INTENSITY POTENTIOMETER  [ 1 - 3: JOE  |  4 - 7: TECH  |  8 - 10: RIG ]",
            font=("Consolas", 9, "bold"),
            fg="#aaaaaa",
            bg="#1c1c1c",
        ).pack(side=tk.LEFT)

        tk.Button(
            dial_header,
            text="AUTO-ESTIMATE",
            font=("Consolas", 8, "bold"),
            bg="#333333",
            fg="#ffffff",
            relief=tk.FLAT,
            padx=10,
            pady=2,
            cursor="hand2",
            command=self._apply_estimated_dial,
        ).pack(side=tk.RIGHT, padx=(8, 0))

        self.auto_dial_var = tk.BooleanVar(value=False)
        tk.Checkbutton(
            dial_header,
            text="Auto-Dial",
            variable=self.auto_dial_var,
            font=("Consolas", 8, "bold"),
            bg="#1c1c1c",
            fg="#aaaaaa",
            selectcolor="#121212",
            activebackground="#1c1c1c",
            activeforeground="#ffffff",
        ).pack(side=tk.RIGHT)

        self.dial = tk.Scale(
            dial_frame,
            from_=1,
            to=10,
            orient=tk.HORIZONTAL,
            tickinterval=1,
            resolution=1,
            command=self._on_dial_change,
            bg="#1c1c1c",
            fg="#ffffff",
            font=("Consolas", 8),
            troughcolor="#FF3333",
            activebackground="#ffffff",
            bd=0,
            highlightthickness=0,
            cursor="hand2",
        )
        self.dial.pack(fill=tk.X, pady=(2, 0))

        # Input Chamber
        tk.Label(
            self, text="CHAMBER 1: YOUR RAW INPUT", font=("Consolas", 9, "bold"), fg="#888888", bg="#121212"
        ).pack(side=tk.TOP, anchor="w", padx=20, pady=(4, 2))

        input_frame = tk.Frame(self, bg="#121212")
        input_frame.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=20)

        self.text_input = tk.Text(
            input_frame,
            wrap=tk.WORD,
            font=("Consolas", 10),
            bg="#1a1a1a",
            fg="#f0f0f0",
            insertbackground="#ffffff",
            relief=tk.SOLID,
            bd=1,
            height=6,
            padx=10,
            pady=10,
        )
        self.text_input.pack(fill=tk.BOTH, expand=True)
        bind_clipboard_support(self.text_input, readonly=False)

        # Middle Action Divider
        mid_action_frame = tk.Frame(self, bg="#121212", pady=8)
        mid_action_frame.pack(side=tk.TOP, fill=tk.X, padx=20)

        self.compile_btn = tk.Button(
            mid_action_frame,
            text="▼  COMPILE PROMPT & AUTO-COPY  ▼",
            font=("Consolas", 11, "bold"),
            bg="#FF3333",
            fg="#ffffff",
            activebackground="#ffffff",
            activeforeground="#000000",
            relief=tk.RAISED,
            bd=2,
            padx=20,
            pady=6,
            cursor="hand2",
            command=self._compile_prompt,
        )
        self.compile_btn.pack(side=tk.LEFT)

        self.status_label = tk.Label(
            mid_action_frame,
            text="Select a rule set, type input above, and click Compile.",
            font=("Segoe UI", 9),
            fg="#888888",
            bg="#121212",
        )
        self.status_label.pack(side=tk.LEFT, padx=15)

        # Output Chamber
        tk.Label(
            self,
            text="CHAMBER 2: COMPILED OUTPUT (LIVE ON SCREEN)",
            font=("Consolas", 9, "bold"),
            fg="#00FFCC",
            bg="#121212",
        ).pack(side=tk.TOP, anchor="w", padx=20, pady=(6, 2))

        output_frame = tk.Frame(self, bg="#121212")
        output_frame.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=20)

        self.text_output = tk.Text(
            output_frame,
            wrap=tk.WORD,
            font=("Consolas", 10),
            bg="#0d1117",
            fg="#ffffff",
            insertbackground="#00FFCC",
            relief=tk.SOLID,
            bd=1,
            height=8,
            padx=10,
            pady=10,
        )
        self.text_output.pack(fill=tk.BOTH, expand=True)
        bind_clipboard_support(self.text_output, readonly=True)

        # Bottom Action Bar
        bottom_frame = tk.Frame(self, bg="#1a1a1a", bd=1, relief=tk.SOLID, pady=8, padx=15)
        bottom_frame.pack(side=tk.BOTTOM, fill=tk.X, padx=20, pady=(6, 12))

        self.auto_log_var = tk.BooleanVar(value=True)
        tk.Checkbutton(
            bottom_frame,
            text="Auto-Log",
            variable=self.auto_log_var,
            font=("Consolas", 9, "bold"),
            bg="#1a1a1a",
            fg="#aaaaaa",
            selectcolor="#121212",
            activebackground="#1a1a1a",
            activeforeground="#ffffff",
        ).pack(side=tk.LEFT, padx=(0, 10))

        self.copy_status_label = tk.Label(
            bottom_frame,
            text="Ready.",
            font=("Segoe UI", 9, "bold"),
            fg="#888888",
            bg="#1a1a1a",
        )
        self.copy_status_label.pack(side=tk.LEFT)

        self.copy_btn = tk.Button(
            bottom_frame,
            text="  COPY OUTPUT AGAIN  ",
            font=("Consolas", 10, "bold"),
            bg="#333333",
            fg="#ffffff",
            activebackground="#ffffff",
            activeforeground="#000000",
            relief=tk.RAISED,
            bd=2,
            padx=14,
            pady=6,
            cursor="hand2",
            command=self._copy_output,
        )
        self.copy_btn.pack(side=tk.RIGHT, padx=(8, 0))

        self.save_bucket_btn = tk.Button(
            bottom_frame,
            text="  SAVE TO BUCKET  ",
            font=("Consolas", 10, "bold"),
            bg="#1f4e79",
            fg="#ffffff",
            activebackground="#ffffff",
            activeforeground="#000000",
            relief=tk.RAISED,
            bd=2,
            padx=14,
            pady=6,
            cursor="hand2",
            command=self._save_to_bucket,
        )
        self.save_bucket_btn.pack(side=tk.RIGHT)

    def _on_dial_change(self, value: str) -> None:
        level = int(float(value))
        _, title, color, desc = self._get_tier_metadata(level)

        self.title_label.configure(text=title, fg=color)
        self.sub_label.configure(text=desc)
        self.dial.configure(troughcolor=color)
        self.compile_btn.configure(
            bg=color, fg="#000000" if color in ("#FFCC00", "#00FF66") else "#ffffff"
        )

    def _save_to_bucket(self) -> None:
        output_text = self.text_output.get("1.0", tk.END).strip()
        if not output_text:
            self.copy_status_label.configure(text="[-] Nothing to save yet.", fg="#FF3333")
            return

        raw_text = self.text_input.get("1.0", tk.END).strip()
        level = int(self.dial.get())
        tier, _, _, _ = self._get_tier_metadata(level)
        rule_set = self.rule_var.get()

        try:
            saved_path = self.bucket_sink.write(tier, level, rule_set, raw_text, output_text)
            rel_path = saved_path.relative_to(BASE_DIR)
            self.copy_status_label.configure(
                text=f"[+] Saved to {rel_path}",
                fg="#00FFCC",
            )
        except Exception as err:
            self.copy_status_label.configure(text=f"[-] Bucket save failed: {err}", fg="#FF3333")

    def _apply_estimated_dial(self) -> tuple[int, str]:
        raw_text = self.text_input.get("1.0", tk.END)
        est_level, reasons = estimate_intent_level(raw_text, db_path=LEDGER_DB)
        cast(Any, self.dial).set(est_level)
        self._on_dial_change(str(est_level))
        self.status_label.configure(
            text=f"Auto-estimated Level {est_level}/10 ({reasons}).",
            fg="#00FFCC",
        )
        return est_level, reasons

    def _compile_prompt(self) -> None:
        raw_text = self.text_input.get("1.0", tk.END).strip()
        if not raw_text:
            self.status_label.configure(text="[-] Input chamber is empty.", fg="#FF3333")
            return

        auto_reason_note = ""
        if self.auto_dial_var.get():
            est_level, reasons = estimate_intent_level(raw_text, db_path=LEDGER_DB)
            cast(Any, self.dial).set(est_level)
            self._on_dial_change(str(est_level))
            auto_reason_note = f" [Auto:{reasons}]"

        current_level = int(self.dial.get())
        tier, _, _, _ = self._get_tier_metadata(current_level)

        try:
            compiled = self._compile_payload_text(current_level, raw_text)

            self.text_output.delete("1.0", tk.END)
            self.text_output.insert("1.0", compiled)
            self.text_output.see("1.0")

            copied = set_windows_clipboard(compiled)
            try:
                self.clipboard_clear()
                self.clipboard_append(compiled)
                self.update()
            except Exception:
                pass

            bucket_note = ""
            if self.auto_log_var.get():
                saved_path = self.bucket_sink.write(
                    tier, current_level, self.rule_var.get(), raw_text, compiled
                )
                bucket_note = f" | Logged -> {saved_path.name}"

            if self.medium.slices[Chamber.ARBITER].state == SignalState.LOCKED:
                self._publish_ring_pulse(Chamber.ARBITER, "recover:compile_ok", 10, "unlatched")
            effective_level, burst_shutter = resolve_effective_intensity(current_level)
            shutter_tag = "_shutter:1" if burst_shutter else ""
            self._publish_ring_pulse(
                Chamber.ARCHITECT,
                compiled,
                effective_level * 10,
                f"tier:{tier.lower()}_eff:{effective_level}{shutter_tag}",
            )

            self.status_label.configure(
                text=f"✓ Compiled Level {current_level} ({len(compiled)} chars){auto_reason_note}.",
                fg="#00FF66",
            )
            self.copy_btn.configure(bg="#00AA44", fg="#ffffff")
            self.copy_status_label.configure(
                text=(
                    f"[+] AUTO-COPIED{bucket_note}"
                    if copied
                    else f"[+] Ready above{bucket_note}"
                ),
                fg="#00FF66",
            )
        except Exception as err:
            self._publish_ring_pulse(
                Chamber.ARBITER,
                f"fault:{type(err).__name__}",
                90,
                "compile_fault_halt",
            )
            error_details = traceback.format_exc()
            self.text_output.delete("1.0", tk.END)
            self.text_output.insert("1.0", f"=== ENGINE ERROR DIAGNOSTIC ===\n\n{error_details}")
            self.status_label.configure(text=f"[-] Error: {err}", fg="#FF3333")

    def _copy_output(self) -> None:
        output_text = self.text_output.get("1.0", tk.END).strip()
        if not output_text:
            self.copy_status_label.configure(text="[-] Nothing to copy yet.", fg="#FF3333")
            return

        copied = set_windows_clipboard(output_text)
        try:
            self.clipboard_clear()
            self.clipboard_append(output_text)
            self.update()
        except Exception:
            pass

        self.copy_status_label.configure(
            text="[+] COPIED TO CLIPBOARD!" if copied else "[-] Copy failed.",
            fg="#00FF66" if copied else "#FF3333",
        )


def main() -> int:
    ring: SharedMemoryRing | None = None
    owns_ring = False
    try:
        try:
            ring = SharedMemoryRing(name=RING_NAME, capacity=RING_CAPACITY, create=True)
            owns_ring = True
        except FileExistsError:
            ring = SharedMemoryRing(
                name=RING_NAME,
                capacity=RING_CAPACITY,
                create=False,
                read_only=False,
            )

        app = PromptEngineApp(ring=ring)
        app.mainloop()
        return 0
    finally:
        if ring is not None:
            ring.close(unlink=owns_ring)


if __name__ == "__main__":
    raise SystemExit(main())