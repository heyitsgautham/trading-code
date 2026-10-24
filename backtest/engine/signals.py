"""Signal function loading.

A strategy names its signal as `path/to/file.py::fn`, resolved relative to the
YAML's directory. The function contract:

    fn(df, params) -> {"esig": ndarray(int), "sig": ndarray(int) | None}

df = resampled OHLCV (datetime, open, high, low, close, volume) for ONE symbol,
full history (warmup trimming happens after, so EMAs keep their state).
esig[i] = entry signal on CLOSED bar i (+1 long, -1 short, 0 none) — the engine
fills at bar i+1's open. sig = raw un-filtered signal, needed for flip exits.
"""

import importlib.util
from pathlib import Path
from types import ModuleType

_cache: dict[str, ModuleType] = {}


def load_signal(spec, base_dir):
    rel, fn_name = spec.split("::")
    path = (Path(base_dir) / rel).resolve()
    key = str(path)
    if key not in _cache:
        mod_spec = importlib.util.spec_from_file_location(path.stem, path)
        mod = importlib.util.module_from_spec(mod_spec)
        mod_spec.loader.exec_module(mod)
        _cache[key] = mod
    return getattr(_cache[key], fn_name)
