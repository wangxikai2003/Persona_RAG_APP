from __future__ import annotations

import hashlib
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional, Tuple


def _git_root() -> Optional[Path]:
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
            cwd=Path.cwd(),
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return None
        return Path(proc.stdout.strip())
    except (OSError, subprocess.SubprocessError):
        return None


def _git_meta(root: Path) -> Tuple[Optional[str], Optional[bool]]:
    sha: Optional[str] = None
    dirty: Optional[bool] = None
    try:
        head = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
            cwd=str(root),
        )
        if head.returncode == 0:
            sha = head.stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        st = subprocess.run(
            ["git", "status", "--porcelain"],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
            cwd=str(root),
        )
        if st.returncode == 0:
            dirty = bool(st.stdout.strip())
    except (OSError, subprocess.SubprocessError):
        pass
    return sha, dirty


def openapi_canonical_json(openapi_schema: Dict[str, Any]) -> str:
    return json.dumps(openapi_schema, ensure_ascii=True, indent=2, sort_keys=True)


def build_contract_manifest(
    openapi_schema: Dict[str, Any],
    contract_version: str,
) -> Dict[str, Any]:
    content = openapi_canonical_json(openapi_schema)
    sha256 = hashlib.sha256(content.encode("utf-8")).hexdigest()
    root = _git_root()
    git_sha: Optional[str] = None
    git_dirty: Optional[bool] = None
    if root is not None:
        git_sha, git_dirty = _git_meta(root)
    exported_at = datetime.now(timezone.utc).isoformat()
    return {
        "contract_version": contract_version or "unversioned",
        "exported_at": exported_at,
        "git_sha": git_sha,
        "git_dirty": git_dirty,
        "openapi_sha256": sha256,
    }


def manifest_sidecar_path(openapi_path: Path) -> Path:
    return openapi_path.with_name(f"{openapi_path.stem}.manifest.json")
