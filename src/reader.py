"""Exodus II file reading via VTK's native reader."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pyvista as pv
from vtkmodules.vtkIOExodus import vtkExodusIIReader


def _collect_named_blocks(
    parent: pv.MultiBlock, group_name: str
) -> dict[str, pv.DataSet]:
    """Find the named group inside the top-level MultiBlock and return a
    {block_name: mesh} mapping for its children.

    Matching is case/space-insensitive to tolerate VTK's naming
    ('Side Sets' vs 'SideSets').
    """
    def _norm(s: str) -> str:
        return (s or "").replace(" ", "").lower()

    target = _norm(group_name)
    result: dict[str, pv.DataSet] = {}

    for i in range(parent.n_blocks):
        name = parent.get_block_name(i)
        if name is None or _norm(name) != target:
            continue
        group = parent[i]
        if not isinstance(group, pv.MultiBlock):
            continue
        for j in range(group.n_blocks):
            child_name = group.get_block_name(j)
            child = group[j]
            if child_name is None or child is None:
                continue
            if getattr(child, "n_points", 0) == 0:
                continue
            result[child_name] = child
        break

    return result


@dataclass
class ExodusData:
    """Parsed contents of an Exodus file at a single timestep.

    Geometry maps (block/side/node) are rebuilt each time the timestep
    changes, since field values on them are time-dependent.
    """
    mesh: pv.MultiBlock
    combined_mesh: pv.DataSet | None = None
    block_names: list[str] = field(default_factory=list)
    side_set_names: list[str] = field(default_factory=list)
    node_set_names: list[str] = field(default_factory=list)
    block_meshes: dict[str, pv.DataSet] = field(default_factory=dict)
    side_set_meshes: dict[str, pv.DataSet] = field(default_factory=dict)
    node_set_meshes: dict[str, pv.DataSet] = field(default_factory=dict)
    point_arrays: list[str] = field(default_factory=list)
    cell_arrays: list[str] = field(default_factory=list)
    block_cell_fields: dict[str, set[str]] = field(default_factory=dict)
    scalar_ranges: dict[str, tuple[float, float]] = field(default_factory=dict)
    n_time_steps: int = 0
    time_values: list[float] = field(default_factory=list)
    n_points: int = 0
    n_cells: int = 0


class ExodusReader:
    """Owns a live vtkExodusIIReader so timesteps can be loaded on demand.

    Construct once per file; call load_timestep(i) to get an ExodusData
    snapshot for that timestep. Static info (names, counts, time values)
    is read once at construction.
    """

    def __init__(self, path: str | Path):
        path = Path(path)
        if not path.is_file():
            raise FileNotFoundError(f"Exodus file not found: {path}")
        self.path = path

        reader = vtkExodusIIReader()
        reader.SetFileName(str(path))
        reader.UpdateInformation()

        # Enable element blocks
        n_blocks = reader.GetNumberOfElementBlockArrays()
        for i in range(n_blocks):
            reader.SetElementBlockArrayStatus(
                reader.GetElementBlockArrayName(i), 1
            )
        # Enable side sets
        n_side_sets = reader.GetNumberOfSideSetArrays()
        for i in range(n_side_sets):
            reader.SetSideSetArrayStatus(reader.GetSideSetArrayName(i), 1)
        # Enable node sets
        n_node_sets = reader.GetNumberOfNodeSetArrays()
        for i in range(n_node_sets):
            reader.SetNodeSetArrayStatus(reader.GetNodeSetArrayName(i), 1)
        # Enable result variables
        for i in range(reader.GetNumberOfPointResultArrays()):
            reader.SetPointResultArrayStatus(
                reader.GetPointResultArrayName(i), 1
            )
        for i in range(reader.GetNumberOfElementResultArrays()):
            reader.SetElementResultArrayStatus(
                reader.GetElementResultArrayName(i), 1
            )

        reader.GenerateObjectIdCellArrayOn()
        reader.GenerateGlobalElementIdArrayOn()
        reader.GenerateGlobalNodeIdArrayOn()

        self._reader = reader
        self._n_blocks = n_blocks
        self._n_side_sets = n_side_sets
        self._n_node_sets = n_node_sets

        # Static names
        self.block_names = [
            reader.GetElementBlockArrayName(i) for i in range(n_blocks)
        ]
        self.side_set_names = [
            reader.GetSideSetArrayName(i) for i in range(n_side_sets)
        ]
        self.node_set_names = [
            reader.GetNodeSetArrayName(i) for i in range(n_node_sets)
        ]

        # Time info
        self.n_time_steps = reader.GetNumberOfTimeSteps()
        self.time_values = self._read_time_values()

    def _read_time_values(self) -> list[float]:
        """Pull actual time values from the reader's pipeline information.

        Different VTK builds expose timestep values differently, so try a
        few approaches and fall back to indices if none are available.
        """
        n = self.n_time_steps
        if n <= 0:
            return []

        # Preferred: the TIME_STEPS information key on the output port.
        try:
            from vtkmodules.vtkCommonExecutionModel import (
                vtkStreamingDemandDrivenPipeline as SDDP,
            )
            info = self._reader.GetOutputInformation(0)
            key = SDDP.TIME_STEPS()
            if info.Has(key):
                count = info.Length(key)
                times = [float(info.Get(key, i)) for i in range(count)]
                if times:
                    return times
        except Exception:
            pass

        # Fallback: per-step getter (exists on some builds).
        try:
            return [
                float(self._reader.GetTimeStepValue(i)) for i in range(n)
            ]
        except Exception:
            pass

        # Last resort: use indices as the "time" values.
        return [float(i) for i in range(n)]

    def load_timestep(self, step: int) -> ExodusData:
        """Load a specific timestep (0-indexed) and return its snapshot."""
        if self.n_time_steps > 0:
            step = max(0, min(step, self.n_time_steps - 1))
            self._reader.SetTimeStep(step)
        self._reader.Update()

        mesh = pv.wrap(self._reader.GetOutput())

        block_meshes: dict[str, pv.DataSet] = {}
        side_set_meshes: dict[str, pv.DataSet] = {}
        node_set_meshes: dict[str, pv.DataSet] = {}
        if isinstance(mesh, pv.MultiBlock):
            block_meshes = _collect_named_blocks(mesh, "Element Blocks")
            side_set_meshes = _collect_named_blocks(mesh, "Side Sets")
            node_set_meshes = _collect_named_blocks(mesh, "Node Sets")

        # Record which cell fields each block actually carries.
        block_cell_fields: dict[str, set[str]] = {}
        for name, geom in block_meshes.items():
            block_cell_fields[name] = set(geom.cell_data.keys())

        if isinstance(mesh, pv.MultiBlock):
            combined = _combine_nonempty(mesh)
        else:
            combined = mesh

        scalar_ranges: dict[str, tuple[float, float]] = {}

        # Point fields: range over the whole combined mesh.
        for key in combined.point_data.keys():
            arr = np.asarray(combined.point_data[key])
            scalar_ranges[f"point:{key}"] = _get_finite_range(arr)

        # Build the cell-field list from the union of all blocks' cell data,
        # because the merged 'combined' mesh can drop cell arrays.
        cell_field_union: set[str] = set()
        for geom in block_meshes.values():
            cell_field_union.update(geom.cell_data.keys())

        # Cell fields: range over only the blocks that carry the field.
        for key in cell_field_union:
            present_vals = []
            for name, geom in block_meshes.items():
                if key in geom.cell_data.keys():
                    present_vals.append(np.asarray(geom.cell_data[key]))
            if present_vals:
                stacked = np.concatenate([v.ravel() for v in present_vals])
                scalar_ranges[f"cell:{key}"] = _get_finite_range(stacked)

        # --- end diagnostic ---
        return ExodusData(
            mesh=mesh,
            combined_mesh=combined,
            block_names=self.block_names,
            side_set_names=self.side_set_names,
            node_set_names=self.node_set_names,
            block_meshes=block_meshes,
            side_set_meshes=side_set_meshes,
            node_set_meshes=node_set_meshes,
            block_cell_fields=block_cell_fields,
            point_arrays=list(combined.point_data.keys()),
            cell_arrays=sorted(cell_field_union),
            scalar_ranges=scalar_ranges,
            n_time_steps=self.n_time_steps,
            time_values=self.time_values,
            n_points=combined.n_points,
            n_cells=combined.n_cells,
        )


def _get_finite_range(arr) -> tuple[float, float]:
    """
    Min/max of an array ignoring NaN/inf.
    Handles multi-component arrays by taking the magnitude range.
    Returns (0, 1) if empty/all-NaN.
    """
    arr = np.asarray(arr, dtype=float)
    if arr.ndim > 1:
        # Multi-component (e.g. displacement vectors): use magnitude
        arr = np.linalg.norm(arr, axis=1)
    finite = arr[np.isfinite(arr)]
    if finite.size == 0:
        return (0.0, 1.0)
    lower_bound = float(finite.min())
    upper_bound = float(finite.max())
    if np.isclose(lower_bound, upper_bound):
        upper_bound = lower_bound + 1.0   # avoid zero-width range
    return (lower_bound, upper_bound)


def _combine_nonempty(mesh: pv.MultiBlock) -> pv.DataSet:
    """Merge all non-empty leaf datasets of a (possibly nested) MultiBlock
    into a single UnstructuredGrid.

    VTK's Exodus output includes empty group/leaf blocks (e.g. disabled
    set groups). Passing those to combine()/vtkAppendFilter triggers
    'Input port 0 ... has 0 connections' errors, so we filter them out
    first and merge only blocks that actually contain geometry.
    """
    leaves: list[pv.DataSet] = []

    def _walk(node) -> None:
        if node is None:
            return
        if isinstance(node, pv.MultiBlock):
            for i in range(node.n_blocks):
                _walk(node[i])
        else:
            if getattr(node, "n_points", 0) > 0:
                leaves.append(node)

    _walk(mesh)

    if not leaves:
        # Nothing to merge; return an empty grid so callers don't crash.
        return pv.UnstructuredGrid()

    first, *rest = leaves
    merged = first.cast_to_unstructured_grid() \
        if hasattr(first, "cast_to_unstructured_grid") else first.copy()
    for block in rest:
        merged = merged.merge(block, merge_points=False)
    return merged


def read_exodus(path: str | Path) -> ExodusData:
    """Convenience: open a file and return its first timestep."""
    return ExodusReader(path).load_timestep(0)
