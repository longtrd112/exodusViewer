"""Exodus II file reading via VTK's native reader."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pyvista as pv
from vtkmodules.vtkIOExodus import vtkExodusIIReader


@dataclass
class ExodusData:
    """Parsed contents of an Exodus file at a single timestep.

    Geometry maps (block/side/node) are rebuilt each time the timestep
    changes, since field values on them are time-dependent.
    """
    mesh: pv.MultiBlock
    combined_mesh: pv.DataSet | None = None
    block_names: list[str] = field(default_factory=list)
    sideset_names: list[str] = field(default_factory=list)
    nodeset_names: list[str] = field(default_factory=list)
    block_meshes: dict[str, pv.DataSet] = field(default_factory=dict)
    sideset_meshes: dict[str, pv.DataSet] = field(default_factory=dict)
    nodeset_meshes: dict[str, pv.DataSet] = field(default_factory=dict)
    node_field_values: dict[str, np.ndarray] = field(default_factory=dict)
    block_to_elem_field_values: dict[str, dict[str, np.ndarray]] = field(
        default_factory=dict
    )
    n_time_steps: int = 0
    time_values: list[float] = field(default_factory=list)
    n_nodes: int = 0
    n_elems: int = 0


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
        # Enable sidesets
        n_sidesets = reader.GetNumberOfSideSetArrays()
        for i in range(n_sidesets):
            reader.SetSideSetArrayStatus(reader.GetSideSetArrayName(i), 1)
        # Enable nodesets
        n_nodesets = reader.GetNumberOfNodeSetArrays()
        for i in range(n_nodesets):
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
        self._n_sidesets = n_sidesets
        self._n_nodesets = n_nodesets

        # Static names
        self.block_names = [
            reader.GetElementBlockArrayName(i) for i in range(n_blocks)
        ]
        self.sideset_names = [
            reader.GetSideSetArrayName(i) for i in range(n_sidesets)
        ]
        self.nodeset_names = [
            reader.GetNodeSetArrayName(i) for i in range(n_nodesets)
        ]

        # Time info
        self.n_timesteps = reader.GetNumberOfTimeSteps()
        self.time_values = self._read_time_values()

    def _read_time_values(self) -> list[float]:
        """
        Different VTK builds expose timestep values differently, so try a
        few approaches and fall back to indices if none are available.
        """
        n_timesteps = self.n_timesteps
        if n_timesteps <= 0:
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
                float(self._reader.GetTimeStepValue(i)) for i in range(n_timesteps)
            ]
        except Exception:
            pass

        # Last resort: use indices as the "time" values.
        return [float(i) for i in range(n_timesteps)]

    def load_timestep(self, step: int) -> ExodusData:
        """Load a specific timestep (0-indexed) and return its snapshot."""
        if self.n_timesteps > 0:
            step = max(0, min(step, self.n_timesteps - 1))
            self._reader.SetTimeStep(step)
        self._reader.Update()

        mesh = pv.wrap(self._reader.GetOutput())

        block_meshes: dict[str, pv.DataSet] = {}
        sideset_meshes: dict[str, pv.DataSet] = {}
        nodeset_meshes: dict[str, pv.DataSet] = {}
        if isinstance(mesh, pv.MultiBlock):
            block_meshes = _collect_named_blocks(mesh, "Element Blocks")
            sideset_meshes = _collect_named_blocks(mesh, "Side Sets")
            nodeset_meshes = _collect_named_blocks(mesh, "Node Sets")

        # Record which cell fields each block actually carries.
        block_cell_fields: dict[str, set[str]] = {}
        for name, geom in block_meshes.items():
            block_cell_fields[name] = set(geom.cell_data.keys())

        if isinstance(mesh, pv.MultiBlock):
            combined_mesh = _combine_nonempty(mesh)
        else:
            combined_mesh = mesh

        block_to_elem_field_values = {}
        for block_name, block_mesh in block_meshes.items():
            block_to_elem_field_values[block_name] = {
                k: v for k, v in block_mesh.cell_data.items()
            }

        return ExodusData(
            mesh=mesh,
            combined_mesh=combined_mesh,
            block_names=self.block_names,
            sideset_names=self.sideset_names,
            nodeset_names=self.nodeset_names,
            block_meshes=block_meshes,
            sideset_meshes=sideset_meshes,
            nodeset_meshes=nodeset_meshes,
            node_field_values={
                k: v for k, v in combined_mesh.point_data.items()
            },
            block_to_elem_field_values=block_to_elem_field_values,
            n_time_steps=self.n_timesteps,
            time_values=self.time_values,
            n_nodes=combined_mesh.n_points,
            n_elems=combined_mesh.n_cells,
        )


def _collect_named_blocks(
    parent: pv.MultiBlock, group_name: str
) -> dict[str, pv.DataSet]:
    """
    Find the named group inside the top-level MultiBlock and return a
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


def _combine_nonempty(mesh: pv.MultiBlock) -> pv.DataSet:
    """
    Merge all non-empty leaf datasets of a (possibly nested) MultiBlock
    into a single UnstructuredGrid.

    VTK's Exodus output includes empty group/leaf blocks (e.g. disabled
    set groups). Passing those to combine()/vtkAppendFilter triggers
    'Input port 0 ... has 0 connections' errors, so we filter them out
    first and merge only blocks that actually contain geometry.
    """
    all_blocks: list[pv.DataSet] = []

    def _walk(node) -> None:
        nonlocal all_blocks
        if node is None:
            return
        if isinstance(node, pv.MultiBlock):
            for i in range(node.n_blocks):
                _walk(node[i])
        else:
            if getattr(node, "n_points", 0) > 0:
                all_blocks.append(node)

    _walk(mesh)

    if len(all_blocks) == 0:
        # Nothing to merge; return an empty grid so callers don't crash.
        return pv.UnstructuredGrid()

    first_block, *other_blocks = all_blocks
    merged_block = first_block.cast_to_unstructured_grid() \
        if hasattr(first_block, "cast_to_unstructured_grid") else first_block.copy()
    for block in other_blocks:
        merged_block = merged_block.merge(block, merge_points=False)
    return merged_block
