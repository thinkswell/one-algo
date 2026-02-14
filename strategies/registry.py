"""Strategy version registry – save, load, list, compare strategy versions.

Directory layout (under ``STRATEGIES_DIR``):

    data_store/strategies/<strategy_name>/
        versions/
            v1.0.0.json   # {name, version, params, created_at, description}
            v1.1.0.json
        latest.json       # copy of the most-recent version metadata
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import List, Optional, Dict, Any
from datetime import datetime, timezone

import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import STRATEGIES_DIR


def _parse_version(v: str) -> tuple:
    """Parse a semver string '1.2.3' into a comparable tuple (1, 2, 3)."""
    try:
        return tuple(int(p) for p in v.split("."))
    except (ValueError, AttributeError):
        return (0, 0, 0)


class StrategyVersionRegistry:
    """Manages strategy version snapshots on disk.

    Public API
    ----------
    save_version(strategy, description)  -> Path
    load_version(strategy_name, version) -> dict
    list_versions(strategy_name)         -> list[dict]
    get_latest(strategy_name)            -> dict | None
    list_strategies()                    -> list[str]
    delete_version(strategy_name, ver)   -> bool
    compare_versions(name, v1, v2)       -> dict
    """

    def __init__(self, base_dir: Optional[Path] = None) -> None:
        self.base_dir = Path(base_dir) if base_dir else STRATEGIES_DIR
        self.base_dir.mkdir(parents=True, exist_ok=True)

    # ── helpers ───────────────────────────────────────────────────────────

    def _strategy_dir(self, name: str) -> Path:
        return self.base_dir / name

    def _versions_dir(self, name: str) -> Path:
        return self._strategy_dir(name) / "versions"

    def _version_file(self, name: str, version: str) -> Path:
        v = version if version.startswith("v") else f"v{version}"
        return self._versions_dir(name) / f"{v}.json"

    def _latest_file(self, name: str) -> Path:
        return self._strategy_dir(name) / "latest.json"

    @staticmethod
    def _write_json(path: Path, data: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")

    @staticmethod
    def _read_json(path: Path) -> dict:
        return json.loads(path.read_text(encoding="utf-8"))

    # ── public API ────────────────────────────────────────────────────────

    def save_version(self, strategy, description: str = "") -> Path:
        """Persist a strategy's current version to disk.

        Parameters
        ----------
        strategy : Strategy
            A concrete ``Strategy`` instance whose ``to_dict()`` is called.
        description : str, optional
            Free-text description for this version snapshot.

        Returns
        -------
        Path
            Path to the saved version JSON file.

        Raises
        ------
        FileExistsError
            If a file for this name + version already exists.
        """
        meta = strategy.to_dict()  # {name, version, params}
        meta["created_at"] = datetime.now(timezone.utc).isoformat()
        meta["description"] = description

        dest = self._version_file(meta["name"], meta["version"])
        if dest.exists():
            raise FileExistsError(
                f"Version {meta['version']} of '{meta['name']}' already exists at {dest}"
            )

        self._write_json(dest, meta)

        # Update latest.json to point at the newest version
        self._update_latest(meta["name"])

        return dest

    def load_version(self, strategy_name: str, version: str) -> Dict[str, Any]:
        """Load a specific version's metadata dict.

        Raises
        ------
        FileNotFoundError
            If the version file does not exist.
        """
        path = self._version_file(strategy_name, version)
        if not path.exists():
            raise FileNotFoundError(
                f"Version '{version}' of strategy '{strategy_name}' not found at {path}"
            )
        return self._read_json(path)

    def list_versions(self, strategy_name: str) -> List[Dict[str, Any]]:
        """Return all saved versions for a strategy, sorted ascending by semver."""
        versions_dir = self._versions_dir(strategy_name)
        if not versions_dir.exists():
            return []

        results: List[Dict[str, Any]] = []
        for f in versions_dir.glob("v*.json"):
            try:
                data = self._read_json(f)
                results.append(data)
            except (json.JSONDecodeError, OSError) as exc:
                # Skip corrupt files but don't crash
                print(f"[registry] warning: skipping {f} – {exc}")

        results.sort(key=lambda d: _parse_version(d.get("version", "0.0.0")))
        return results

    def get_latest(self, strategy_name: str) -> Optional[Dict[str, Any]]:
        """Return the latest version metadata, or None if no versions exist."""
        latest = self._latest_file(strategy_name)
        if latest.exists():
            try:
                return self._read_json(latest)
            except (json.JSONDecodeError, OSError):
                pass

        # Fallback: derive from list_versions
        versions = self.list_versions(strategy_name)
        return versions[-1] if versions else None

    def list_strategies(self) -> List[str]:
        """Return names of all registered strategies (directories with versions/)."""
        if not self.base_dir.exists():
            return []
        return sorted(
            d.name
            for d in self.base_dir.iterdir()
            if d.is_dir() and (d / "versions").is_dir()
        )

    def delete_version(self, strategy_name: str, version: str) -> bool:
        """Delete a specific version file.  Returns True if deleted, False if not found."""
        path = self._version_file(strategy_name, version)
        if not path.exists():
            return False

        path.unlink()

        # Refresh latest.json (might now point to a different version)
        self._update_latest(strategy_name)

        # If no versions remain, clean up the strategy directory
        versions_dir = self._versions_dir(strategy_name)
        if versions_dir.exists() and not list(versions_dir.glob("v*.json")):
            shutil.rmtree(self._strategy_dir(strategy_name), ignore_errors=True)

        return True

    def compare_versions(
        self, strategy_name: str, version_a: str, version_b: str
    ) -> Dict[str, Any]:
        """Compare two versions of a strategy and return a diff summary.

        Returns a dict with:
            - 'version_a', 'version_b': the raw metadata dicts
            - 'param_changes': {param: {'old': ..., 'new': ...}} for changed params
            - 'params_added': list of params present in B but not A
            - 'params_removed': list of params present in A but not B
        """
        a = self.load_version(strategy_name, version_a)
        b = self.load_version(strategy_name, version_b)

        params_a: dict = a.get("params", {})
        params_b: dict = b.get("params", {})

        all_keys = set(params_a) | set(params_b)
        changed: Dict[str, Dict[str, Any]] = {}
        added: List[str] = []
        removed: List[str] = []

        for key in sorted(all_keys):
            in_a = key in params_a
            in_b = key in params_b
            if in_a and in_b:
                if params_a[key] != params_b[key]:
                    changed[key] = {"old": params_a[key], "new": params_b[key]}
            elif in_b:
                added.append(key)
            else:
                removed.append(key)

        return {
            "version_a": a,
            "version_b": b,
            "param_changes": changed,
            "params_added": added,
            "params_removed": removed,
        }

    # ── internal ──────────────────────────────────────────────────────────

    def _update_latest(self, strategy_name: str) -> None:
        """Recompute latest.json from the versions directory."""
        versions = self.list_versions(strategy_name)
        latest_path = self._latest_file(strategy_name)
        if versions:
            self._write_json(latest_path, versions[-1])
        elif latest_path.exists():
            latest_path.unlink()
