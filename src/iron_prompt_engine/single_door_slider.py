# ======================================================================
# B:\PromptEngine\single_door_slider.py
# Single-Door Intake Portal with Hardware Stamp & Clipboard Sink
# Native Standard Libraries Only (Python 3.12)
# ======================================================================

import tkinter as tk
from tkinter import messagebox
import subprocess
import os

class SingleDoorPortal(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Normal Joe: Single-Door Intake Portal")
        self.geometry("750x650")
        self.configure(bg="#1e1e1e")

        # Top Label / Header
        self.header_label = tk.Label(
            self, 
            text="PROMPT ENGINE INTAKE PORTAL", 
            fg="#00ffcc", 
            bg="#1e1e1e", 
            font=("Consolas", 14, "bold")
        )
        self.header_label.pack(pady=10)

        # Intake Text Window
        self.text_frame = tk.Frame(self, bg="#1e1e1e")
        self.text_frame.pack(fill=tk.BOTH, expand=True, padx=15, pady=5)
        
        self.text_box = tk.Text(
            self.text_frame, 
            bg="#2d2d2d", 
            fg="#ffffff", 
            insertbackground="#00ffcc",
            font=("Consolas", 11),
            wrap=tk.WORD
        )
        self.text_box.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        
        self.scrollbar = tk.Scrollbar(self.text_frame, command=self.text_box.yview)
        self.scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.text_box.config(yscrollcommand=self.scrollbar.set)

        # --- HARDWARE STAMP HEADER ---
        self.stamp_frame = tk.Frame(self, bg="#1e1e1e")
        self.stamp_frame.pack(fill=tk.X, padx=15, pady=5)
        
        self.stamp_label = tk.Label(
            self.stamp_frame,
            text="[ R I K ]  ·  [ I T ]  ·  [ T E K ]\nPHONETIC_DEF: /ˈrɪk · ɪt · tɛk/ // R16-BAREMETAL",
            fg="#00ffcc",
            bg="#1e1e1e",
            font=("Consolas", 9, "bold"),
            justify=tk.CENTER
        )
        self.stamp_label.pack(fill=tk.X, pady=5)

        # Potentiometer Slider Frame
        self.slider_frame = tk.Frame(self, bg="#1e1e1e")
        self.slider_frame.pack(fill=tk.X, padx=15, pady=10)

        self.slider_label = tk.Label(
            self.slider_frame, 
            text="Potentiometer Potency: 50% (Grounded OS Primitives)", 
            fg="#cccccc", 
            bg="#1e1e1e", 
            font=("Consolas", 10)
        )
        self.slider_label.pack(anchor=tk.W)

        self.pot_slider = tk.Scale(
            self.slider_frame, 
            from_=0, 
            to=100, 
            orient=tk.HORIZONTAL, 
            bg="#2d2d2d", 
            fg="#00ffcc", 
            highlightbackground="#1e1e1e",
            troughcolor="#3d3d3d",
            command=self.update_slider_label
        )
        self.pot_slider.pack(fill=tk.X, expand=True, pady=5)
        self.pot_slider.set(50)

        # Action / Clipboard Sink Button
        self.action_button = tk.Button(
            self, 
            text="COMPILE & PIPE TO WINDOWS CLIPBOARD", 
            bg="#007acc", 
            fg="#ffffff", 
            font=("Consolas", 11, "bold"),
            command=self.compile_and_clip
        )
        self.action_button.pack(fill=tk.X, padx=15, pady=15)

    def update_slider_label(self, val):
        v = int(val)
        if v == 0:
            desc = "Wide Scaffolding"
        elif v == 50:
            desc = "Grounded OS Primitives"
        elif v == 100:
            desc = "Raw, Unattenuated Rig Shorthand"
        else:
            desc = "Blended State"
        self.slider_label.config(text=f"Potentiometer Potency: {v}% ({desc})")

    def compile_and_clip(self):
        raw_text = self.text_box.get("1.0", tk.END).strip()
        pot_val = self.pot_slider.get()

        # Load system_rules.md if available locally
        system_rules = ""
        rules_path = os.path.join(r"B:\PromptEngine", "system_rules.md")
        if os.path.exists(rules_path):
            with open(rules_path, "r", encoding="utf-8") as f:
                system_rules = f.read()

        # Construct compiled payload package with hardware signature
        payload = f"""/* ========================================================================= */
/* [ R I K ] · [ I T ] · [ T E K ] -- POTENTIOMETER LEVEL: {pot_val}% */
/* ========================================================================= */
---
[SYSTEM RULES REFERENCE]
{system_rules}
---
[INTAKE PAYLOAD]
{raw_text}"""

        # Pipe payload directly to Windows clip.exe via subprocess
        try:
            process = subprocess.Popen(['clip.exe'], stdin=subprocess.PIPE, text=True, encoding='utf-8')
            process.communicate(input=payload)
            messagebox.showinfo("Success", f"Payload stamped at {pot_val}% potency and piped to clipboard!")
        except Exception as e:
            messagebox.showerror("Execution Error", f"Failed to pipe to clipboard: {e}")

def main():
    app = SingleDoorPortal()
    app.mainloop()

if __name__ == '__main__':
    main()
