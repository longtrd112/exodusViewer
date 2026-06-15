"""Exodus II file reading via VTK's native reader."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import pyvista as pv
from vtkmodules.vtkIOExodus import vtkExodusIIReader


@dataclass
class ExodusData:
    """Parsed contents of an Exodus file."""
    mesh: pv.MultiBlock
    block_names: list[str] = field(default_factory=list)
    side_set_names: list[str] = field(default_factory=list)
    node_set_names: list[str] = field(default_factory=list)
    # name -> extracted geometry, for highlighting
    block_meshes: dict[str, pv.DataSet] = field(default_factory=dict)
    side_set_meshes: dict[str, pv.DataSet] = field(default_factory=dict)
    node_set_meshes: dict[str, pv.DataSet] = field(default_factory=dict)
    point_arrays: list[str] = field(default_factory=list)
    cell_arrays: list[str] = field(default_factory=list)
    n_time_steps: int = 0
    time_values: list[float] = field(default_factory=list)
    n_points: int = 0
    n_cells: int = 0

def _collect_named_blocks(
    parent: pv.MultiBlock, group_name: str
) -> dict[str, pv.DataSet]:
    """Find the named group inside the top-level MultiBlock and return a
    {block_name: mesh} mapping for its children.

    VTK's Exodus output nests groups like 'Element Blocks', 'Side Sets',
    and 'Node Sets' as child MultiBlocks, each containing the individual
    named sets. Matching is case/space-insensitive to tolerate VTK's
    naming ('Side Sets' vs 'SideSets').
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
            # Skip empty sets (no points/cells)
            if getattr(child, "n_points", 0) == 0:
                continue
            result[child_name] = child
        break

    return result


def read_exodus(path: str | Path) -> ExodusData:
    """Read an Exodus II file and return structured mesh data.

    Uses vtkExodusIIReader directly so we can enable all blocks,
    sets, and variables before pulling the output through PyVista.
    """
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"Exodus file not found: {path}")

    reader = vtkExodusIIReader()
    reader.SetFileName(str(path))
    reader.UpdateInformation()

    # Enable all element blocks
    n_blocks = reader.GetNumberOfElementBlockArrays()
    for i in range(n_blocks):
        reader.SetElementBlockArrayStatus(
            reader.GetElementBlockArrayName(i), 1
        )

    # Enable all side sets
    n_side_sets = reader.GetNumberOfSideSetArrays()
    for i in range(n_side_sets):
        reader.SetSideSetArrayStatus(
            reader.GetSideSetArrayName(i), 1
        )

    # Enable all node sets
    n_node_sets = reader.GetNumberOfNodeSetArrays()
    for i in range(n_node_sets):
        reader.SetNodeSetArrayStatus(
            reader.GetNodeSetArrayName(i), 1
        )

    # Enable all point/cell result variables
    for i in range(reader.GetNumberOfPointResultArrays()):
        reader.SetPointResultArrayStatus(
            reader.GetPointResultArrayName(i), 1
        )
    for i in range(reader.GetNumberOfElementResultArrays()):
        reader.SetElementResultArrayStatus(
            reader.GetElementResultArrayName(i), 1
        )

    # Make block IDs available as a cell array (useful for coloring)
    reader.GenerateObjectIdCellArrayOn()
    reader.GenerateGlobalElementIdArrayOn()
    reader.GenerateGlobalNodeIdArrayOn()

    reader.Update()

    # Time step info
    n_times = reader.GetNumberOfTimeSteps()
    times: list[float] = []

    mesh = pv.wrap(reader.GetOutput())

    # Collect names
    block_names = [
        reader.GetElementBlockArrayName(i) for i in range(n_blocks)
    ]
    side_set_names = [
        reader.GetSideSetArrayName(i) for i in range(n_side_sets)
    ]
    node_set_names = [
        reader.GetNodeSetArrayName(i) for i in range(n_node_sets)
    ]

    # Build name -> geometry maps for highlighting
    block_meshes: dict[str, pv.DataSet] = {}
    side_set_meshes: dict[str, pv.DataSet] = {}
    node_set_meshes: dict[str, pv.DataSet] = {}
    if isinstance(mesh, pv.MultiBlock):
        block_meshes = _collect_named_blocks(mesh, "Element Blocks")
        side_set_meshes = _collect_named_blocks(mesh, "Side Sets")
        node_set_meshes = _collect_named_blocks(mesh, "Node Sets")

    # Combine to inspect arrays / counts
    combined = mesh.combine() if isinstance(mesh, pv.MultiBlock) else mesh

    return ExodusData(
        mesh=mesh,
        block_names=block_names,
        side_set_names=side_set_names,
        node_set_names=node_set_names,
        block_meshes=block_meshes,
        side_set_meshes=side_set_meshes,
        node_set_meshes=node_set_meshes,
        point_arrays=list(combined.point_data.keys()),
        cell_arrays=list(combined.cell_data.keys()),
        n_time_steps=n_times,
        time_values=times,
        n_points=combined.n_points,
        n_cells=combined.n_cells,
    )
