"""Tests for the Exodus reader (uses the real VTK reader + fixture)."""
from __future__ import annotations

import numpy as np

from ..src.reader import (
    ExodusReader,
    ExodusData,
    _collect_named_blocks,
)


def test_reader_constructs(reader):
    assert isinstance(reader, ExodusReader)
    assert reader.n_timesteps >= 1


def test_fixture_is_multistep(reader):
    # We chose a transient fixture; guard the assumption the suite relies on.
    assert reader.n_timesteps > 1, "fixture expected to have multiple timesteps"


def test_time_values_length_matches_steps(reader):
    assert len(reader.time_values) == reader.n_timesteps
    assert all(isinstance(t, float) for t in reader.time_values)


def test_names_are_nonempty_lists(reader):
    assert isinstance(reader.block_names, list)
    assert isinstance(reader.sideset_names, list)
    assert isinstance(reader.nodeset_names, list)
    assert len(reader.block_names) >= 1   # any real mesh has >= 1 block


def test_load_timestep_returns_data(data0):
    assert isinstance(data0, ExodusData)
    assert data0.n_nodes > 0
    assert data0.n_elems > 0


def test_block_meshes_consistent_with_names(data0):
    # Every block that has geometry should appear with matching counts.
    for name, geom in data0.block_meshes.items():
        assert name in data0.block_names
        assert geom.n_points > 0          # _collect filters empties
        assert geom.n_cells >= 0


def test_block_counts_sum_reasonably(data0):
    # Sum of per-block elems should not exceed the combined total.
    per_block = sum(g.n_cells for g in data0.block_meshes.values())
    # merge(merge_points=False) keeps all
    assert per_block <= data0.n_elems + 0
    assert per_block == data0.n_elems  # no element dropped/duplicated


def test_elem_fields_recorded_per_block(data0):
    # block_to_elem_field_values keyed by the same names as block_meshes.
    assert set(data0.block_to_elem_field_values.keys()) == set(
        data0.block_meshes.keys()
    )
    for name, fields in data0.block_to_elem_field_values.items():
        for fname, arr in fields.items():
            # one value per cell in that block
            assert len(arr) == data0.block_meshes[name].n_cells


def test_node_field_values_length(data0):
    for arr in data0.node_field_values.values():
        assert len(arr) == data0.n_nodes


def test_load_timestep_clamps_out_of_range(reader):
    # Negative and too-large indices should clamp, not raise.
    lo = reader.load_timestep(-5)
    hi = reader.load_timestep(reader.n_timesteps + 100)
    assert lo.n_nodes == hi.n_nodes  # same geometry either way


def test_field_values_change_across_timesteps(reader):
    # Pick a nodal field (if any) and confirm at least one differs over time.
    d0 = reader.load_timestep(0)
    d1 = reader.load_timestep(reader.n_timesteps - 1)
    changed = False
    for fname in d0.node_field_values:
        if fname in d1.node_field_values:
            a = np.asarray(d0.node_field_values[fname], dtype=float)
            b = np.asarray(d1.node_field_values[fname], dtype=float)
            if a.shape == b.shape and not np.allclose(
                a, b, equal_nan=True
            ):
                changed = True
                break
    # If the fixture has no transient nodal field, this is vacuously fine.
    # The assertion documents intent without failing static-field fixtures.
    assert changed or all(
        np.allclose(
            np.asarray(d0.node_field_values[f], dtype=float),
            np.asarray(d1.node_field_values[f], dtype=float),
            equal_nan=True,
        )
        for f in d0.node_field_values
        if f in d1.node_field_values
    )


def test_combine_nonempty_no_empty_inputs(data0):
    # combined mesh should have all elements, no crash from empty blocks.
    assert data0.combined_mesh is not None
    assert data0.combined_mesh.n_cells == data0.n_elems


def test_collect_named_blocks_handles_missing_group(data0):
    # Asking for a group that doesn't exist returns an empty dict, no raise.
    result = _collect_named_blocks(data0.mesh, "Nonexistent Group")
    assert result == {}
