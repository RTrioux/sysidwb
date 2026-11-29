# Requirements — SysID Workbench (PyQt6 GUI for system identification on time windows)

**Name: `SysID Workbench`** (command-line launcher `sysidwb`; repo `sysid-workbench`).
System-control / identification oriented. Alternatives: `IdentLab`, `SysIDscope`, `CtrlID`.
Rationale: "SysID" is the standard abbreviation of the field (system identification), "Workbench" signals a tool you work in; short, searchable, domain-free (buildings, power electronics, mechanics…).

---

## 1. Goal

A desktop (PyQt6) application that lets a user:

1. **Import** multivariate, **unsynchronized** time series from files (`.csv`, `.hdf5`),
2. **Visualize** them as stacked plots with synchronized horizontal zoom/pan,
3. **Hand-pick multiple time windows** on the plots,
4. **Trigger system identification** on those windows,
5. **See the identified model's output overlaid on the data**, initialized at the start of each window.

Primary use case: grey-box RC thermal-model identification of a flat from home-automation logs (temperatures, heater powers, outdoor temperature).

## 2. Architecture — 3 pipelines

```
┌────────────┐   raw files    ┌───────────────────┐   chunks    ┌──────────────────┐   model   ┌────────────┐
│  Importer  │ ─────────────► │ 1. Frontend / GUI │ ──────────► │ 2. Pre-processing│ ────────► │ 3. System │ ─► back to GUI
│ (.csv/.h5) │                │  (plots, windows, │             │ (cut/resample/   │             │  Identification│    (overlay)
└────────────┘                │   roles, menus)   │ ◄────────── │  export)         │             └────────────┘
                              └───────────────────┘  session     └──────────────────┘
                                        ▲ save/load identification session (File menu)
```

- **Pipeline 1 — Frontend/GUI**: everything visual + session management. Holds the *raw* data and the *user selections* (windows, signal roles). Never modifies raw data.
- **Pipeline 2 — Pre-processing**: pure functions, no GUI. Takes raw data + windows + settings → produces clean resampled chunks (one per window) and can export them.
- **Pipeline 3 — System Identification**: pure functions/classes, no GUI. Takes pre-processed chunks + method settings → returns a **model object** (callable: `model(x0, u, d, t) -> y`) + metrics. GUI displays it.

Pipelines 2 and 3 must be importable and testable **headless** (no QApplication), so CI can test them without a display.

## 3. Pipeline 1 — Frontend / GUI (PyQt6)

### 3.1 Plots
- User can **V-stack** as many time series as wanted. A new series can be plotted:
  - **inside an existing plot** (same axes, own color), or
  - **stacked below** as a new plot panel.
- Plots are vertically stacked and share the **same horizontal (time) axis**: horizontal zoom/pan is **synchronized across all panels** (vertical zoom per panel is free).
- Use `pyqtgraph` (fast, Qt-native) or matplotlib-Qt backend — pyqtgraph recommended for large series.
- **Unsynchronized input data must be displayed as zero-order-hold (stairs) — no interpolation on screen.**

### 3.2 Time windows
- User can **select / edit / remove** as many time windows as wanted (drag to create; handles to edit; Del or button to remove).
- If **no window is selected, the whole loaded range is the window**.
- **Overlapping windows are merged** into one (union), and windows are kept **non-overlapping**.
- Windows are listed in a dock widget (start/end/duration); clicking a window highlights it on all plots.

### 3.3 Signal roles
- For each imported series the user assigns a role:
  - **output** (y — what the model must reproduce),
  - **input** (u — controlled, e.g. heater power),
  - **disturbance** (d — measured but uncontrolled, e.g. outdoor temperature),
  - or unused.
- Roles are shown with a badge/color in the series list and legend.

### 3.4 Menus
Classic menu bar:
- **File**: Import data (`.csv`, `.hdf5`), Open identification session, Save identification session, Export pre-processed chunks, Exit.
- **Settings**: Pre-processing settings (target timestep, resampling rule, time zone), Identification settings (method, bounds, solver options, which windows to use).
- **View**: add plot panel, reset zoom, toggle window list, etc.

### 3.5 Running an identification
- A "Run identification" action:
  1. sends windows + roles + settings to Pipeline 2 → chunks,
  2. sends chunks to Pipeline 3 → model + metrics (RMSE per output, per window),
  3. GUI **overlays the model output on the relevant plot** (dashed line),
  4. model is **initialized at the beginning of each time window** with the measured state there (windows are non-overlapping, so this is well-defined),
  5. a report dock shows metrics and the model summary (parameters with physical meaning when grey-box).

### 3.6 Sessions
- Save/load an "identification session": raw data reference (or embedded), series roles, windows, preprocessing + identification settings, identified model parameters. Format: JSON (+ optional `.hdf5` for data). Round-trip must be lossless.

## 4. Pipeline 2 — Data pre-processing

Triggered by "Run identification" (or explicitly via File → Export):

1. **Cut**: keep only the selected windows (whole range if none). Windows already merged/non-overlapping.
2. **Resample**: all signals onto a common uniform grid at the user-chosen timestep (default 5 min), **zero-order hold** (no interpolation), per window independently.
3. **Chunk export**: one chunk per window (contiguous, gap-free) — exported as `.csv`/`.hdf5` if the user asks. Chunk = `{t, y, u, d}` arrays + metadata (window bounds, source file, roles).
4. Handle: missing values (NaN policy setting), timezone alignment, duplicate timestamps, unit labels.

## 5. Pipeline 3 — System identification

- **Method is a setting** (dropdown). At launch, implement at least:
  - **`greybox-rc-output-error` (default)**: physical RC-network model (1R1C per output zone), parameters = U-values, areas, capacitances, ventilation rates; fitted by **output-error minimization** (simulation error, bounded least squares, e.g. `scipy.optimize.least_squares`, multi-start, optional priors), simulated per window with **state initialized at the window's first sample**. Returns a callable model + parameter dict with physical units.
  - *(placeholder for later: `arx`, `state-space`, `transfer-function` — same interface.)*
- Model interface: `model = identify(chunks, settings) -> Model` with `Model.simulate(x0, u, d, t) -> y` and `Model.params`.
- Report per-window and global RMSE / bias per output signal.
- Deterministic and seeded (reproducible fits).

## 6. Data formats

- **Import — primary format inspired by `influxdb_cli` exports** (https://…/influxdb-cli `timeseries.export`):
  - **wide CSV**: first column `_time` = UTC timestamp index, then **one column per signal named `<entity_id>.value`**, values in native units; optionally pre-aligned on a common grid with `--align 5min --interpolation zoh` (ZOH, no interpolation). Example: `data/extract_26_11_influxcli.csv` in the parent repo.
  - **HDF5**: pandas `to_hdf(path, key="signals", format="table")`; **JSON**: `orient="table"`, ISO dates; parquet optional.
  - Also accept **long/narrow CSV** (e.g. Home Assistant recorder export: `entity_id,state,last_changed`) — auto-detected and pivoted to the wide format.
  - Keep the raw, unmodified copy in memory for display (ZOH stairs).
- **Export**: pre-processed chunks (`.csv`/`.hdf5`, same wide format), session (`.json` + optional data `.hdf5`), model params (`.json`).

## 7. Non-functional

- **Stack**: Python 3.11+, PyQt6, pyqtgraph, pandas, numpy, h5py, scipy. No paid licenses. Cross-platform (Linux/Win/macOS).
- Performance: fluid pan/zoom up to ~1M points per series (pyqtgraph downsampling), identification runs in a **worker thread** (QThread) with progress bar; UI stays responsive.
- Headless-testable pipelines 2 and 3 (unit tests with synthetic RC data: recover known U/C within tolerance).
- Undo/redo for window edits; keyboard shortcuts; tooltips; dark/light theme.
- Logging of identification runs (settings + metrics + params) for reproducibility.

## 7bis. Code organization (reviewability / shareability)

The author wants to **review and open-source** the code: break the program into **as many small modules as makes sense — no monolithic files, no boilerplate**.

Suggested layout (package `sysidwb/`):

```
sysidwb/
├── __main__.py            # thin entry: python -m sysidwb
├── app.py                 # QApplication wiring only
├── gui/
│   ├── main_window.py     # menus, docks, actions
│   ├── plot_stack.py      # stacked PlotWidgets + synchronized X axis
│   ├── window_manager.py  # TimeWindow model + merge/edit/remove + undo stack
│   ├── window_view.py     # draggable window items on the plots
│   ├── series_list.py     # imported signals + role badges
│   └── report_dock.py     # identification report / metrics
├── core/
│   ├── series.py          # TimeSeries dataclass (raw, ZOH view)
│   ├── session.py         # session save/load (JSON + hdf5), round-trip
│   ├── importer.py        # csv/hdf5/json + influxdb-cli wide & HA long formats
│   └── windows.py         # window set logic: merge overlaps, default whole range
├── preprocess/
│   ├── cut.py             # keep windows
│   ├── resample.py        # uniform grid, ZOH, per window
│   └── chunk.py           # Chunk dataclass + export
├── identify/
│   ├── base.py            # Model protocol: simulate(x0,u,d,t)->y, params
│   ├── greybox_rc.py      # RC network structure + output-error fit (default)
│   ├── registry.py        # method registry (setting -> class)
│   └── metrics.py         # RMSE/bias per output & window
└── tests/                 # headless tests for core/preprocess/identify + fixtures
```

Rules: one responsibility per module; no module > ~250 lines; dataclasses for data, protocols for interfaces; docstrings on public API; no copy-pasted GUI boilerplate (small factory/helper for actions/menus); type hints; `ruff` clean.

## 8. Out of scope (for v1)

- Cloud/sync, multi-user, streaming acquisition (files only), black-box ML methods, automatic window suggestion, real-time control output.

## 9. Acceptance criteria (v1)

- [ ] Import a `.csv` with 5 unsynchronized series → displayed as ZOH stairs, stacked panels, synchronized h-zoom.
- [ ] Create 3 overlapping windows by dragging → merged into 2 non-overlapping windows; edit/remove works; no selection = whole range.
- [ ] Assign roles (1 output, 2 inputs, 1 disturbance) → "Run identification" fits the default grey-box RC model on the windows, overlays simulated output initialized at each window start, shows RMSE.
- [ ] Session save → close → load → identical state (windows, roles, settings, model).
- [ ] Pre-processed chunks exported per window at chosen timestep, ZOH, no interpolation.
- [ ] Pipelines 2 & 3 pass headless unit tests on a synthetic RC system.
