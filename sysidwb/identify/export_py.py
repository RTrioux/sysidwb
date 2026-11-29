"""Standalone Python export: a numpy-only script, no sysidwb dependency.

The generated script embeds the one-step state-space form of the identified
model (exact ZOH discretization for the RC network, the fitted matrices for
ARX) plus the **identification data** (the resampled training windows), and
provides:

- ``f(x, u, d)``        — one ``dt`` step of the model,
- ``simulate(x0, u, d)`` — recursion over a whole window from state ``x0``,
- ``main()``            — re-runs the model on the embedded training windows,
  prints per-window RMSE/bias and writes a comparison CSV
  (measured vs simulated per sample).
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import numpy as np

__all__ = ["discrete_payload", "export_model_python"]


def discrete_payload(model, dt: float | None = None) -> dict:
    """One-step matrices of the model, per method kind."""
    from sysidwb.identify.arx import ARXModel

    if isinstance(model, ARXModel):
        return {
            "kind": "arx", "dt": float(model.dt),
            "A": model.A.tolist(), "Bu": model.Bu.tolist(),
            "Bd": model.Bd.tolist(), "c": model.c.tolist(),
        }
    if dt is None:
        raise ValueError("the RC model needs its identification timestep (dt)")
    F, G = model.discrete(float(dt))
    return {"kind": "rc", "dt": float(dt), "F": F.tolist(), "G": G.tolist()}


def _windows_payload(chunks: list) -> list[dict]:
    """Embedded identification data: one entry per training window."""
    out: list[dict] = []
    for c in chunks:
        out.append(
            {
                "index": c.index,
                "t0": float(c.t[0]),
                "t0_iso": dt.datetime.fromtimestamp(float(c.t[0]), dt.UTC).isoformat(),
                "outputs": list(c.outputs),
                "inputs": list(c.inputs),
                "disturbs": list(c.disturbs),
                "y": np.round(c.y_matrix(), 6).tolist(),
                "u": np.round(c.u_matrix(), 6).tolist(),
                "d": np.round(c.d_matrix(), 6).tolist(),
            }
        )
    return out


def _f_source(kind: str) -> str:
    if kind == "arx":
        return (
            '    x = np.asarray(x, dtype=float)\n'
            '    u = np.ravel(np.asarray(u, dtype=float))\n'
            '    d = np.ravel(np.asarray(d, dtype=float))\n'
            '    return DISCRETE["A"] @ x + DISCRETE["Bu"] @ u '
            '+ DISCRETE["Bd"] @ d + DISCRETE["c"]'
        )
    return (
        '    x = np.asarray(x, dtype=float)\n'
        '    w = np.concatenate([np.ravel(np.asarray(d, dtype=float)),\n'
        '                        np.ravel(np.asarray(u, dtype=float))])\n'
        '    return DISCRETE["F"] @ x + DISCRETE["G"] @ w'
    )


def export_model_python(
    path: str | Path,
    payload: dict,
    model,
    chunks: list | None = None,
    dt: float | None = None,
) -> Path:
    """Write a standalone script reproducing the model with numpy only."""
    chunk_dt = float(chunks[0].dt) if chunks else dt
    discrete = discrete_payload(model, chunk_dt)
    windows = _windows_payload(chunks or [])
    meta = {
        "method": payload.get("method", ""),
        "exported_at": payload.get("exported_at", ""),
        "source": payload.get("source", ""),
        "structure": payload.get("structure", {}),
    }
    span = f"{len(windows)} window(s)" if windows else "no embedded data"
    script = f'''"""Model identified with SysID Workbench — standalone, numpy only.

Method: {meta["method"]} ({discrete["kind"]} one-step form, dt = {discrete["dt"]} s).
Trained on {span} from: {meta["source"] or "unknown source"}.
Exported {meta["exported_at"]}. Self-contained: the model matrices, the
parameters and the identification data are all embedded — numpy is the only
dependency.

- f(x, u, d): one dt step (x: state, u: inputs row, d: disturbances row)
- simulate(x0, u, d): state trajectory over a whole uniform window
- main(): re-runs the model on the embedded training windows, prints
  per-window RMSE/bias and writes a comparison CSV (measured vs simulated).

Run: python {Path(path).name} [out.csv]
"""

from __future__ import annotations

import csv as _csv
import datetime as _dt
import sys as _sys

import numpy as np

META = {meta!r}
PARAMS = {payload.get("params", {})!r}
DISCRETE = {discrete!r}
WINDOWS = {windows!r}


def f(x, u, d):
    """One dt step of the identified model."""
{_f_source(discrete["kind"])}


def simulate(x0, u, d):
    """Recursion from state ``x0`` on the uniform grid (shape (n, nz))."""
    u = np.atleast_2d(np.asarray(u, dtype=float))
    d = np.atleast_2d(np.asarray(d, dtype=float))
    n = u.shape[0]
    x = np.zeros((n, len(np.ravel(x0))))
    x[0] = np.asarray(x0, dtype=float)
    for k in range(n - 1):
        x[k + 1] = f(x[k], u[k], d[k])
    return x


def main(out_csv: str = "model_comparison.csv") -> None:
    """Simulate the embedded training windows; print and store the comparison."""
    print(f"model: {{META['method']}} — {{len(WINDOWS)}} training window(s), "
          f"dt = {{DISCRETE['dt']:g}} s")
    for name, p in PARAMS.items():
        unit = f" {{p['unit']}}" if p["unit"] else ""
        print(f"  {{name}} = {{p['value']:.6g}}{{unit}}")
    if not WINDOWS:
        print("no embedded identification data (export before a fresh fit)")
        return
    rows = []
    for wdw in WINDOWS:
        y = np.asarray(wdw["y"], dtype=float)
        u = np.asarray(wdw["u"], dtype=float)
        d = np.asarray(wdw["d"], dtype=float)
        if d.ndim == 1:
            d = d.reshape(len(y), -1)
        sim = simulate(y[0], u, d)
        for j, name in enumerate(wdw["outputs"]):
            err = sim[:, j] - y[:, j]
            print(f"window {{wdw['index']}} ({{wdw['t0_iso']}}) '{{name}}': "
                  f"RMSE {{float(np.sqrt(np.mean(err ** 2))):.4f}}, "
                  f"bias {{float(np.mean(err)):+.4f}}, n={{len(y)}}")
        for k in range(len(y)):
            stamp = _dt.datetime.fromtimestamp(
                wdw["t0"] + k * DISCRETE["dt"], _dt.UTC
            ).isoformat()
            for j, name in enumerate(wdw["outputs"]):
                rows.append([wdw["index"], stamp, name,
                             y[k, j], sim[k, j], sim[k, j] - y[k, j]])
    with open(out_csv, "w", newline="") as fh:
        writer = _csv.writer(fh)
        writer.writerow(["window", "time", "output", "measured", "simulated", "error"])
        writer.writerows(rows)
    print(f"comparison written to {{out_csv}} ({{len(rows)}} rows)")


if __name__ == "__main__":
    main(_sys.argv[1] if len(_sys.argv) > 1 else "model_comparison.csv")
'''
    path = Path(path)
    path.write_text(script, encoding="utf-8")
    return path
