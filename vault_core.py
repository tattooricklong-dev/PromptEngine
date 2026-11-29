from datetime import datetime, timezone
import json
import os
from pathlib import Path
import tempfile
from typing import Any, Final, List, TypedDict

VAULT_PATH: Final[Path] = Path(r"B:\Active_Workspace\local_vault.json")


class VaultEntry(TypedDict):
    timestamp: str
    tag: str
    category: str
    content: str


def init_vault() -> None:
    """Ensures parent directory exists and initializes a valid vault ledger if missing."""
    VAULT_PATH.parent.mkdir(parents=True, exist_ok=True)
    if not VAULT_PATH.is_file():
        atomic_write({"entries": []})


def atomic_write(data: dict[str, Any]) -> None:
    """Writes JSON payload to a temp file and atomically replaces the target to prevent corruption."""
    VAULT_PATH.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_path = tempfile.mkstemp(dir=VAULT_PATH.parent, prefix="vault_", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        os.replace(temp_path, VAULT_PATH)
    except Exception:
        if os.path.exists(temp_path):
            os.unlink(temp_path)
        raise


def store_anchor(tag: str, content: str, category: str = "GENERAL") -> None:
    """Appends a new state anchor to the vault with atomic write safety."""
    init_vault()
    try:
        with open(VAULT_PATH, "r", encoding="utf-8") as f:
            vault = json.load(f)
    except (json.JSONDecodeError, OSError):
        # Fallback recovery if vault JSON was truncated by a previous crash
        vault = {"entries": []}

    entry: VaultEntry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "tag": tag,
        "category": category,
        "content": content,
    }
    vault.setdefault("entries", []).append(entry)
    atomic_write(vault)
    print(f"[VAULT_COMMITTED]: {tag} [{category}]")


def query_vault(search_term: str) -> list[VaultEntry]:
    """Searches vault entries by tag or content keyword."""
    init_vault()
    try:
        with open(VAULT_PATH, "r", encoding="utf-8") as f:
            vault = json.load(f)
    except (json.JSONDecodeError, OSError):
        return []

    term = search_term.lower()
    return [
        e
        for e in vault.get("entries", [])
        if term in e.get("tag", "").lower() or term in e.get("content", "").lower()
    ]


if __name__ == "__main__":
    init_vault()
    # Test insertion harness
    store_anchor("TCIP_INIT", "Tri-Cameral Invariant Protocol state locked to local disk.", "GOVERNANCE")
    results = query_vault("TCIP")
    print(f"[VERIFIED_RESULTS]: {len(results)} entries matched.")