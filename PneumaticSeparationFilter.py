import sys
import re
import ast
from dataclasses import dataclass

@dataclass
class SeparationResult:
    chaff_drag_ratio: float       # Area / Mass ratio (The Sail Factor)
    core_density: float           # Invariant density (The Nut Mass)
    clean_stock: str              # Hardened ingot falling out the bottom
    exhaust_slag: list[str]       # Floated conversational chaff
    cleared_for_strike: bool      # Did it drop through or float out?

class PneumaticSeparationFilter:
    def __init__(self, terminal_velocity_threshold: float = 0.55):
        """
        terminal_velocity_threshold:
          Threshold where core mass overcomes aerodynamic drag.
          Below this threshold, the payload is mostly chaff and floats out the top.
        """
        self.vt_threshold = terminal_velocity_threshold

        # High-Drag Lexicon (Conversational chaff / Sail shapes)
        self.chaff_patterns = re.compile(
            r'\b(could you please|can you help me|i would like to|just wondering|'
            r'as an ai|feel free to|let me know if|in order to|basically|'
            r'sort of|kind of|maybe|perhaps|actually|honestly)\b',
            re.IGNORECASE
        )

        # High-Density Anchors (Hard nuts / Structural invariants)
        self.structural_symbols = set("{}[]():=><!+-*/_#@`|")

    def inspect_grain(self, raw_payload: str) -> SeparationResult:
        lines = [line.strip() for line in raw_payload.splitlines() if line.strip()]
        if not lines:
            return SeparationResult(1.0, 0.0, "", ["EMPTY_STREAM"], False)

        chaff_lines = []
        dense_lines = []

        total_tokens = 0
        dense_tokens = 0
        chaff_matches = 0

        for line in lines:
            words = line.split()
            line_token_count = len(words)
            total_tokens += line_token_count

            # 1. Measure Drag (Chaff detection)
            found_chaff = self.chaff_patterns.findall(line)
            chaff_matches += len(found_chaff)

            # 2. Measure Mass (Syntax and Invariant density)
            symbol_count = sum(1 for char in line if char in self.structural_symbols)
            is_code_or_schema = False

            # Test for hard Python AST syntax
            try:
                ast.parse(line)
                is_code_or_schema = True
            except SyntaxError:
                pass

            # 3. Determine if the segment floats or falls
            # A line falls if it has structural symbols, code syntax, or invariant headers
            if is_code_or_schema or symbol_count >= 2 or line.isupper() or line.startswith(("-", "*", "1.", "#")):
                dense_lines.append(line)
                dense_tokens += line_token_count
            elif len(found_chaff) > 0 or line_token_count > 15:
                # Long conversational sentences act like big cupped shells
                chaff_lines.append(line)
            else:
                dense_lines.append(line)
                dense_tokens += line_token_count

        # Compute Ballistics
        mass_score = dense_tokens / max(total_tokens, 1)
        drag_score = chaff_matches / max(total_tokens, 1)
        
        # Terminal Velocity Metric (Mass overcoming Drag)
        terminal_velocity = mass_score - (drag_score * 2.0)

        clean_stock = "\n".join(dense_lines)
        cleared = terminal_velocity >= self.vt_threshold

        return SeparationResult(
            chaff_drag_ratio=round(drag_score, 4),
            core_density=round(mass_score, 4),
            clean_stock=clean_stock,
            exhaust_slag=chaff_lines,
            cleared_for_strike=cleared
        )


# ==========================================================
# BENCH TEST HARNESS
# ==========================================================
if __name__ == "__main__":
    separator = PneumaticSeparationFilter(terminal_velocity_threshold=0.50)

    # Mixed incoming feed: Conversational fluff + Hard JSON / AST instructions
    dirty_feed = """
    Hey, could you please take a look at this and help me out?
    I was honestly just wondering if we could compile this correctly.
    {
        "target": "B:\\PromptEngineGemini",
        "cadence": 10,
        "mode": "BARE_METAL"
    }
    Maybe if you have time, sort of format it nicely.
    def verify_boundary(x: int) -> bool:
        return x <= 16384
    Thanks so much, let me know if that works!
    """

    print(">>> FEEDING DIRTY STOCK INTO VERTICAL PNEUMATIC COLUMN...")
    result = separator.inspect_grain(dirty_feed)

    print(f"\n[+] Core Density (Nut Mass)       : {result.core_density}")
    print(f"[+] Chaff Drag Ratio (Sail Area) : {result.chaff_drag_ratio}")
    print(f"[+] Cleared for Level 10 Strike  : {result.cleared_for_strike}")

    print("\n--- EXHAUST: FLOATED SHELLS (SLAG) ---")
    for slag in result.exhaust_slag:
        print(f" [FLOAT] {slag}")

    print("\n--- DROP TUBE: HARDENED NUTS (CLEAN STOCK) ---")
    print(result.clean_stock)