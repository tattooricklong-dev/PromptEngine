import subprocess
import json
import sys

def test_compiler_stdout():
    payload = "Automated test prompt\nEXIT\n"
    proc = subprocess.Popen(
        [sys.executable, "consumer_compiler.py"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True
    )
    stdout, stderr = proc.communicate(input=payload)
    
    if proc.returncode != 0:
        print(f"[FAIL] Process exited with code {proc.returncode}")
        print(stderr)
        return False

    # Extract the block between compiled artifact header and boundary line
    marker = "[SUCCESS]: Compiled Artifact:\n"
    if marker not in stdout:
        print("[FAIL] Output artifact marker not found in stream.")
        return False
        
    raw_artifact = stdout.split(marker)[1].split("\n------------------------------------------------------------")[0].strip()
    
    try:
        parsed = json.loads(raw_artifact)
        print("[PASS] Stdout parsed successfully as valid JSON.")
        print(f"[METRIC] Root keys detected: {list(parsed.keys()) if isinstance(parsed, dict) else len(parsed)}")
        return True
    except json.JSONDecodeError as err:
        print(f"[FAIL] Structural breach in stdout: {err}")
        print(f"[RAW STREAM DUMP]:\n{raw_artifact}")
        return False

if __name__ == "__main__":
    success = test_compiler_stdout()
    sys.exit(0 if success else 1)