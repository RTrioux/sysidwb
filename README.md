# SysID Workbench (`sysidwb`)

![SysID Workbench: stacked ZOH plots, identification (blue) and testing (red)
time windows, model overlay, report dock](images/illustration.png)

A PyQt6 desktop application for **grey-box system identification on hand-picked time
windows**: import unsynchronized multivariate logs, stack them as plots, select time
windows by dragging, identify a physical model on those windows, and overlay the model
output on the data.

Primary use case: RC thermal-model identification of a flat from home-automation logs
(room temperatures, heater powers, outdoor temperature exported by `influxdb-cli`).

## Quick start

```bash
# from this repository (Python 3.11+)
pip install -e .          # or: pip install --user -e .
sysidwb                   # or: python -m sysidwb

# development
pip install -e .[dev]
pytest                   # headless tests for pipelines 2 & 3 (no display needed)
ruff check sysidwb/
```

Dependencies: PyQt6, pyqtgraph, numpy, pandas, scipy, h5py (PyTables optional for
pandas-HDF5 import).

## Workflow

1. **File → Import data** (`Ctrl+I`): CSV/HDF5/JSON. Every series imports with role
   **unused** and a guessed display unit (editable in the *Unit* column of the
   Signals & roles dock). Assign roles yourself (output y / input u / disturbance d).
2. Series are drawn as **zero-order-hold stairs** (no interpolation), one panel each,
   horizontally synchronized. **The mouse wheel scrolls the stack vertically**
   (never zooms). **Left-drag pans** (middle-drag too).
3. **Time windows**: default interactions without any tool active:
   - drag near a *window edge* (cursor ↔) resizes that boundary live — the
     grab zone is generous (~24 px, on **both sides** of the edge) and every
     panel follows the resize live; dragging **inside** a window pans the
     signals (the window never moves); clicking a window selects it,
     clicking **outside** every window deselects it;
   - **Window-drawing tools** (vertical strip buttons `I` / `T`, menu, or
     right-click): drag on the plots to draw an **identification** (`I`) or
     **testing** (`T`) window; once the window is drawn the tool **returns
     to pan automatically** (as do `Esc` or clicking the tool again). The
     tools also respect window edges — press near an edge (cursor ↔) to
     resize it instead of drawing a new window;
   - `Del` removes the selected window (or cursor — see below); overlapping/touching windows merge
     automatically; edits are undoable (`Ctrl+Z`/`Ctrl+Y`);
   - with no window, the whole loaded range is used;
   - **every window is *identification* or *testing*** (default:
     identification). Testing windows render in **red with dashed edges**
     and show in the window dock's *Kind* column: the fitted model is
     *evaluated* there, never trained on them. Add them with the dock's
     "＋ testing" button, drag them with the select tool like any window,
     and flip a window's kind anytime via right-click (plot region or dock
     row). Windows of the same kind merge on overlap; identification and
     testing windows never merge — they may overlap (a hold-out inside a
     bigger identification window is fine, and the selected region renders
     on top).
4. **Zoom tools** live in the narrow vertical strip docked at the left of
   the plots (also in the View menu and the right-click context menu):
   - *X+* (toggle, `Ctrl++`): drag a rubber band, or single-click to zoom
     2× around the click; *X−*: 2× out around the view center;
   - *Y+ / Y−*: 2× in/out around each panel's vertical center; *FitY*:
     auto-fit Y; *Fit* (`Ctrl+0`): fit X to the data;
   - tool buttons keep their short labels; clicking the active tool again
     (or `Esc`) returns to pan;
   - *Panel+ / Panel−* add/remove stacked panels — a removed panel's series
     go back to "not plotted" (re-assign them in the *Panel* column of the
     Signals & roles dock, which always lists every panel).
   Right-clicking a plot opens the project context menu (run identification,
   add/remove window, zoom tools, cursors, preferences) instead of
   pyqtgraph's menu.
   **Data cursors** (oscilloscope-style): press `C` (or right-click →
   *Add cursor*) to drop a vertical dashed line across **all** panels;
   each panel shows the ZOH value of its plotted series along the line
   (`name: value unit`, colored per series). Drag the line on any panel
   — it moves on every panel and the readouts follow. **Selection is
   unified with windows**: click a cursor (it highlights in the accent
   color, solid) or a window to select it — at most one object is
   selected at a time; `Del` removes the selected object (cursor or
   window); `Esc` or a click on an empty area deselects. Right-click
   also offers *Remove nearest cursor* / *Clear all cursors* (View menu
   too).
5. **Identification → Run identification** (`F5`): windows are cut and resampled
   (ZOH) on a uniform grid, the model is fitted by output-error minimization in a
   worker thread — a **progress dialog appears immediately** and updates at every
   solver evaluation ("start 2/3 — evaluation 87"), cancel anytime — then the
   simulated output is overlaid **for every window** (dashed amber segments) each
   initialized at its window's start. The report dock shows parameters with
   physical units and per-window/global RMSE and bias. **Testing windows are
   evaluated automatically**: the model (fitted only on identification
   windows) is simulated on each testing window, the overlay covers them too,
   and the report gains a **Validation** tab plus a status-line comparison
   ("identification RMSE X | testing RMSE Y"). All-testing is refused — mark
   at least one identification window.
   **File → Export identified model** (`Ctrl+E`) writes the fitted model as a
   self-describing JSON (structure, parameters with units, settings, windows)
   or as a **standalone Python script** that needs **only numpy**: the
   one-step model (`f(x, u, d)`), a window simulator, the embedded
   identification (training) data and a `main()` that re-runs the model on
   the training windows, prints per-window RMSE/bias and writes a
   measured-vs-simulated comparison CSV. Zero sysidwb dependency.
   **File → Import identified model** loads such a JSON back: the model
   appears in the report and — when data and windows are present — is
   re-simulated on the *current* windows (overlay + recomputed metrics;
   if the binding to the loaded data fails, the parameters are still
   shown and the status line says why).
   Current settings are left untouched; loading a session remains the way
   to restore the full context (roles, windows, settings). Picking a model
   JSON in **File → Import data** (`Ctrl+I`) is also routed to the model
   import, so the two dialogs accept the same files.
   **Identification → Simulate model** (`F6`): re-simulate the
   current/imported model on the current windows — overlay and metrics —
   **without running a new identification**. Playback binds the model to
   the data **by channel name**: exports record which series fed each
   output/input/disturbance port, so roles do not have to be re-assigned
   (a model identified on `temp_salon`/`power_salon`/… simulates as long
   as series with those labels are loaded, whatever their current
   roles). Legacy exports without channel names fall back to the
   current roles positionally. When neither can feed the model, F6 fails
   with an explicit dialog stating what the model expects (e.g. "2
   outputs / 1 input / 1 disturbance") versus what is assigned — never a
   silent empty overlay.
6. **Settings → Preferences**: theme (dark/light), curve line width, window
   edge width, model-overlay color, window color and the curve color cycle —
   persisted to the user config file (`~/.config/sysidwb/preferences.json`),
   with a **Reset to defaults** button. The theme choice survives restarts.
7. **File → Save/Open session** (`Ctrl+S`/`Ctrl+O`): lossless JSON round-trip of
   data (reference or embedded), roles, units, panels, windows, settings and the
   identified model. **Identification → Export chunks** writes the pre-processed
   windows.

## Data formats

| Direction | Format | Notes |
|---|---|---|
| import | **influxdb-cli wide CSV** | `_time` + one `<entity_id>.value` column per signal, sparse/unsynchronized OK (e.g. `data/extract_26_11_influxcli.csv` in the parent repo) |
| import | long/narrow CSV (Home Assistant) | `entity_id,state,last_changed`, auto-detected and pivoted |
| import | HDF5 | pandas `to_hdf(path, key="signals")` (needs PyTables) **or** sysidwb h5py layout |
| import | JSON | `pandas.to_json(orient="table")` |
| export | chunks | one CSV/HDF5 per window, wide format, ZOH grid + `chunks_manifest.json` |
| export | session | `.json` (+ optional `.h5` embedded data) |
| export | model | JSON (structure, params+units, settings, windows) or standalone numpy-only Python (f + embedded training data + comparison main) |
| import | model | exported JSON → report + re-simulation on the current windows |

## Architecture — three pipelines

```
importer ──raw──► GUI (plots, windows, roles, docks) ──windows──► pre-processing
   ▲                    ▲            session save/load                │ chunks
   └──── .csv/.h5/.json ┘◄──────── report/overlay ◄── identification ◄┘
```

- **Pipeline 1 — `sysidwb/gui/`** (PyQt6 + pyqtgraph): everything visual and all
  session state. Never modifies raw data. The main window is a thin conductor;
  behaviour lives in small single-purpose modules: `actions.py` (QAction
  definitions) + `menus.py` (menu/strip assembly), `selection.py` (window XOR
  cursor selection, Del dispatch, cursor lifecycle), `run_controller.py`
  (identification worker + progress), `session_io.py` (session open/save,
  replay), `presentation.py` (the one report+overlay display path shared by
  run/replay/import).
- **Pipeline 2 — `sysidwb/preprocess/`**: pure functions. Cut windows → resample all
  signals on a common uniform grid (ZOH, per window, default 5 min) → `Chunk` objects
  with metadata. Leading NaNs are trimmed by default (policy in settings).
- **Pipeline 3 — `sysidwb/identify/`**: pure functions/classes. Methods register in a
  registry (`identify/registry.py`) and share the fitter
  (`identify/output_error.py`: bounded least squares, seeded multi-start, optional
  priors). Pipelines 2 and 3 are fully headless-testable.

Module layout follows the requirements (one responsibility per module,
dataclasses + protocols, type hints, `ruff` clean); the GUI tests are
split by topic (`test_gui_import/windows/cursors/identify.py` around the
shared `gui_common.py` helpers).

## The grey-box RC model (`greybox-rc-output-error`, default)

One zone per **output** signal, 1R1C per zone:

```
C_i dT_i/dt = Σ_j H_ij (T_j − T_i) + U_i (T_out − T_i) + Σ_k η_k P_k(zone k)
```

- `C_zonei` — capacitance [J/K]
- `U_zonei` — conductance to outdoor (envelope + ventilation) [W/K]
- `H_zonei_zonej` — inter-zone coupling [W/K]
- `eta_inputk` — effective fraction of heater power [–]
- `T_out` = first **disturbance** signal (e.g. outdoor temperature)

A **disturbance is optional**: with none assigned, the `U_i (T_out − T_i)`
term is dropped and the zones are fitted as *adiabatic* (envelope losses
ignored) — handy to test how far a heater-only model explains the data; the
report warns about it.

The linear system with ZOH inputs is discretized **exactly** per window
(block matrix exponential, robust even for the singular adiabatic `A`) and
simulated from the measured state at each
window's first sample. Parameters have physical bounds and the fit is seeded and
deterministic.

> **Identifiability note.** With only measured temperatures and powers, RC models
> have a scale degeneracy: `(C, U, H, η)` scaled by a common factor gives identical
> dynamics. By default the gains of inputs mapped to a **single** zone are
> therefore **fixed at η = 1** (resistive heaters: all electrical power becomes
> heat), which makes `C`, `U` and `H` identifiable. Inputs heating *several*
> zones keep free gains — their split is unknown and must be fitted. Priors
> (Settings → priors in the session JSON) offer a soft alternative.

### Input → zone wiring

The grey-box RC model needs to know which heater heats which room.
**Identification → Model wiring…** opens a checkbox matrix (rows = inputs,
columns = output zones): one input may heat several zones (shared boiler),
each edge carries its own effective gain `eta_inputK_zoneZ`. Without an
explicit map the wiring is **positional** (k-th input heats the k-th output,
`k % n_zones`) — running the grey-box method without a map asks for
confirmation and offers the black-box alternative. The resolved wiring is
shown in the report, saved in the session and exported with the model.

### Black-box method: `arx`

For data-driven identification without any wiring: first-order linear
state-space `x[k+1] = A·x[k] + Bu·u[k] + Bd·d[k] + c` (one state per output),
fitted by **closed-form least squares** (deterministic, no multi-start).
Every input may influence every output — the matrices are learned from data.
Caveats: the fit criterion is one-step prediction (simulated overlays may
drift over long horizons) and the matrices depend on the timestep (re-identify
after changing it). Parameters have no physical meaning.

Planned methods with the same interface: `state-space`, `transfer-function`.

## Reproducibility

Every run logs settings + parameters + metrics to
`~/.local/share/sysidwb/identification_runs.jsonl` (platform app-data dir) and to
`sysidwb.log`. Windows, roles, settings, seed and model parameters round-trip through
the session file.

## Tests

```bash
pytest   # 104 tests, headless
```

Synthetic RC systems with known `C/U/H/η` are recovered within tolerance
(`tests/test_greybox_rc.py`); sessions round-trip losslessly
(`tests/test_session.py`); the GUI is exercised offscreen
(`QT_QPA_PLATFORM=offscreen`, `tests/test_gui.py`). Tests referencing the motivating
dataset are skipped when `../data/extract_26_11_influxcli.csv` is absent.

## Out of scope (v1)

Cloud/sync, streaming acquisition, black-box ML methods, automatic window
suggestion, real-time control output.

## License

MIT — see [LICENSE](LICENSE).

