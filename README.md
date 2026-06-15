# Exodus Viewer

An interactive desktop viewer for inspecting Exodus II (`.exo`) finite-element
meshes and their field data. Built on PyVista/VTK with a PySide6 (Qt) interface.

## What it does

Exodus Viewer opens an Exodus mesh in a 3D window and lets you explore its
structure and results — element blocks, sidesets, nodesets, and nodal/element
field values — without leaving your desktop. It is intended as a quick
inspection tool for FEA/FEM models: open a file, look at the mesh, check which
blocks and boundary sets exist, and visualize a field.

## Features

- **Interactive 3D view** with rotate/pan/zoom, edge display toggle, and a
  reset-camera shortcut (`R`).
- **Mesh info panel** listing node and element counts, plus every element
  block, sideset, and nodeset with its per-entity element/face/node counts.
- **Click-to-highlight**: click any block, sideset, or nodeset in the info
  panel to highlight it over a dimmed view of the rest of the mesh. Blocks
  highlight as a colored region, sidesets as colored faces, nodesets as points.
  Click again to clear.
- **Nodal field visualization**: color the mesh by any nodal field using a
  `jet` colormap scaled to the field's finite min/max, with smooth node-to-node
  gradients. NaN values are shown distinctly.
- **Element field visualization**: color by any element (cell) field. Blocks
  that carry the selected field are colored on the `jet` scale; blocks that
  lack it are dimmed grey, so partial-coverage fields read clearly.
- **Timestep scrubbing** for transient results: a slider steps through
  timesteps (showing the time value), re-reading field data at each step while
  preserving your camera position.
- **Windows file association**: register `.exo` files so double-clicking one in
  Explorer opens it directly in the viewer.

## Requirements

- Python 3.10+ (Windows 10/11 for the file-association feature; the viewer
  itself is cross-platform).
- The dependencies below, installed into a virtual environment.

## Setup

This project uses [`uv`](https://github.com/astral-sh/uv) for dependency
management, but plain `pip` works too.

### Using uv

```bash
# From the project root
uv venv
uv sync
```

### Using pip

```bash
python -m venv .venv
# Windows
.venv\Scripts\activate
# macOS/Linux
source .venv/bin/activate
pip install -r requirements.txt
```

## Running

Open the empty viewer and load a file from **File → Open**:

```bash
python main.py
```

Or open a file directly:

```bash
python main.py path/to/mesh.exo
```

## Opening `.exo` files by double-click (Windows)

Register the file association once so Explorer opens `.exo` files in the viewer:

```bash
python register.py
```

This writes a per-user association (no admin rights required) pointing `.exo`
files at the viewer using the project's virtual-environment interpreter. After
registering, double-click any `.exo` file to open it.

The first time, Windows may ask which app to use — choose **Exodus Viewer**, or
confirm the default under **Settings → Apps → Default apps**. Subsequent
double-clicks open the viewer directly.

To remove the association:

```bash
python register --remove
```

> The association stores absolute paths to the project and its virtual
> environment. If you move the project folder or recreate the venv, re-run
> `python register.py` to refresh it.

## Testing

The test suite uses `pytest` and `pytest-qt`, and reads a small committed
Exodus fixture.

```bash
uv add --dev pytest pytest-qt    # or: pip install pytest pytest-qt
uv run pytest -v                 # or: pytest -v
```

Place a small `.exo` test file at `tests/fixtures/small.exo`. Tests covering the
reader and pure helpers run headless; the Qt smoke tests require a display
(they run on a normal desktop and skip gracefully where Qt cannot initialize).

## Supported file types

Exodus II files: `.exo`, `.e`, `.g`, `.exoII`.

## Notes and limitations

- Element/material property fields (e.g. thickness, modulus) are constant per
  element and do not change with the timestep slider; only transient result
  fields vary over time.
- Cold start launches a fresh Python interpreter and imports VTK/Qt, so opening
  a file by double-click may take a few seconds.
- VTK-generated bookkeeping arrays (`ObjectId`, `GlobalNodeId`,
  `GlobalElementId`, `PedigreeNodeId`, `PedigreeElementId`) are hidden from the
  field selector since they are not physical results.
