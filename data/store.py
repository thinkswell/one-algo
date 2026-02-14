"""Storage abstraction – start with LocalFileStore (JSON/CSV), swappable to DB later."""

from abc import ABC, abstractmethod
from typing import Any, List, Optional, Union
from pathlib import Path
import json
import logging

import pandas as pd

logger = logging.getLogger(__name__)


class Store(ABC):
    """Abstract storage interface.

    Keys are slash-separated logical names (e.g. ``"backtests/run_001"``).
    The concrete backend decides how to persist them.
    """

    @abstractmethod
    def save(self, key: str, data: Any, format: str = "json") -> Path:
        """Save *data* under *key*.

        Parameters
        ----------
        key : str
            Logical identifier (no extension). Forward-slashes create sub-dirs.
        data : Any
            For ``json`` – any JSON-serialisable object.
            For ``csv``  – a :class:`~pandas.DataFrame` **or** a list of dicts.
        format : str
            ``"json"`` or ``"csv"``.

        Returns
        -------
        Path
            Absolute path to the written file.
        """
        ...

    @abstractmethod
    def load(self, key: str, format: str = "json") -> Any:
        """Load data previously saved under *key*.

        Returns
        -------
        dict | list
            When ``format="json"``.
        pd.DataFrame
            When ``format="csv"``.
        """
        ...

    @abstractmethod
    def list_keys(self, prefix: str = "") -> List[str]:
        """List all keys (without extensions) whose path starts with *prefix*."""
        ...

    @abstractmethod
    def exists(self, key: str) -> bool:
        """Return ``True`` if *key* has been saved (any format)."""
        ...

    @abstractmethod
    def delete(self, key: str) -> bool:
        """Delete the data file for *key*. Return ``True`` if something was removed."""
        ...


class LocalFileStore(Store):
    """File-system based store.

    Keys map to file paths relative to *root_dir*.

    * ``json`` → ``.json`` files  (pretty-printed, UTF-8)
    * ``csv``  → ``.csv`` files   (pandas CSV, UTF-8)
    """

    _SUPPORTED_FORMATS = {"json", "csv"}

    def __init__(self, root_dir: Union[str, Path]) -> None:
        self.root_dir = Path(root_dir).resolve()
        self.root_dir.mkdir(parents=True, exist_ok=True)
        logger.debug("LocalFileStore initialised at %s", self.root_dir)

    # ── helpers ────────────────────────────────────────────────────────────

    def _validate_format(self, format: str) -> None:
        if format not in self._SUPPORTED_FORMATS:
            raise ValueError(
                f"Unsupported format '{format}'. Must be one of {self._SUPPORTED_FORMATS}."
            )

    def _resolve_path(self, key: str, format: str) -> Path:
        """Return the absolute file path for a key + format."""
        return self.root_dir / f"{key}.{format}"

    def _find_existing(self, key: str) -> Optional[Path]:
        """Find the first existing file for *key* across supported formats."""
        for fmt in self._SUPPORTED_FORMATS:
            path = self._resolve_path(key, fmt)
            if path.is_file():
                return path
        return None

    # ── public API ─────────────────────────────────────────────────────────

    def save(self, key: str, data: Any, format: str = "json") -> Path:
        """Persist *data* to disk under *key*.

        Parameters
        ----------
        key : str
            Logical name (e.g. ``"backtests/run_001"``).  Sub-directories are
            created automatically.
        data : Any
            JSON-serialisable object **or** ``pd.DataFrame`` / list-of-dicts for CSV.
        format : str
            ``"json"`` or ``"csv"``.

        Returns
        -------
        Path
            Absolute path of the written file.

        Raises
        ------
        ValueError
            If *format* is not supported.
        TypeError
            If *data* cannot be serialised for the chosen format.
        """
        self._validate_format(format)
        path = self._resolve_path(key, format)
        path.parent.mkdir(parents=True, exist_ok=True)

        if format == "json":
            self._save_json(path, data)
        else:
            self._save_csv(path, data)

        logger.info("Saved %s → %s", key, path)
        return path

    def load(self, key: str, format: str = "json") -> Any:
        """Load data from disk.

        Returns
        -------
        dict | list
            When ``format="json"``.
        pd.DataFrame
            When ``format="csv"``.

        Raises
        ------
        FileNotFoundError
            If no file exists for the given key + format.
        """
        self._validate_format(format)
        path = self._resolve_path(key, format)

        if not path.is_file():
            raise FileNotFoundError(f"No {format} file found for key '{key}' at {path}")

        if format == "json":
            return self._load_json(path)
        return self._load_csv(path)

    def list_keys(self, prefix: str = "") -> List[str]:
        """Return sorted list of keys (no extension) under *prefix*.

        Parameters
        ----------
        prefix : str
            Optional path prefix to filter by (e.g. ``"backtests"``).
        """
        search_dir = self.root_dir / prefix if prefix else self.root_dir

        if not search_dir.is_dir():
            return []

        keys: List[str] = []
        for path in search_dir.rglob("*"):
            if path.is_file() and path.suffix.lstrip(".") in self._SUPPORTED_FORMATS:
                # Build key relative to root_dir, without extension
                relative = path.relative_to(self.root_dir)
                key = str(relative.with_suffix(""))
                keys.append(key)

        return sorted(set(keys))

    def exists(self, key: str) -> bool:
        """Check whether any file exists for *key* (json or csv)."""
        return self._find_existing(key) is not None

    def delete(self, key: str) -> bool:
        """Delete all format variants for *key*. Returns ``True`` if at least one was removed."""
        deleted = False
        for fmt in self._SUPPORTED_FORMATS:
            path = self._resolve_path(key, fmt)
            if path.is_file():
                path.unlink()
                logger.info("Deleted %s", path)
                deleted = True

        # Clean up empty parent directories up to root
        if deleted:
            self._prune_empty_parents(path.parent)

        return deleted

    # ── private serialisation helpers ──────────────────────────────────────

    @staticmethod
    def _save_json(path: Path, data: Any) -> None:
        with path.open("w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, default=str, ensure_ascii=False)

    @staticmethod
    def _load_json(path: Path) -> Any:
        with path.open("r", encoding="utf-8") as fh:
            return json.load(fh)

    @staticmethod
    def _save_csv(path: Path, data: Any) -> None:
        if isinstance(data, pd.DataFrame):
            df = data
        elif isinstance(data, list):
            df = pd.DataFrame(data)
        elif isinstance(data, dict):
            # Single-row dict or column-oriented dict
            df = pd.DataFrame(data) if any(isinstance(v, (list, tuple)) for v in data.values()) else pd.DataFrame([data])
        else:
            raise TypeError(
                f"Cannot save type {type(data).__name__} as CSV. "
                "Expected DataFrame, list of dicts, or dict."
            )
        df.to_csv(path, index=False, encoding="utf-8")

    @staticmethod
    def _load_csv(path: Path) -> pd.DataFrame:
        return pd.read_csv(path, encoding="utf-8")

    def _prune_empty_parents(self, directory: Path) -> None:
        """Remove empty directories up to (but not including) root_dir."""
        while directory != self.root_dir and directory.is_dir():
            try:
                directory.rmdir()  # only succeeds if empty
                logger.debug("Pruned empty directory %s", directory)
                directory = directory.parent
            except OSError:
                break

    def __repr__(self) -> str:
        return f"LocalFileStore(root_dir={self.root_dir!r})"
