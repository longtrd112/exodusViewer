"""Smoke tests for the Qt viewer (uses pytest-qt's qtbot)."""
from __future__ import annotations

import pytest

from ..src.viewer import ExodusViewer

# Skip the whole module gracefully if Qt/pyvistaqt can't init (e.g. no GL).
pytest.importorskip("pytestqt")
pyvistaqt = pytest.importorskip("pyvistaqt")


@pytest.fixture
def viewer(qtbot, exo_path):
    win = ExodusViewer(str(exo_path))
    qtbot.addWidget(win)
    yield win
    # Explicit, ordered teardown: finalize the VTK render window *before*
    # the Qt widget is destroyed, or wglMakeCurrent fails on an invalid
    # handle during garbage collection.
    try:
        win.plotter.close()
    except Exception:
        pass
    win.close()


def test_viewer_loads_without_error(viewer):
    # Construction + load_file ran (incl. _populate_info, _redraw).
    assert viewer._data is not None
    assert viewer._reader is not None


def test_tree_populated(viewer):
    # Top-level rows: File, Nodes, Elems, Blocks, Sidesets, Nodesets,
    # Timesteps, then the Blocks/Sidesets/Nodesets group rows.
    top_count = viewer.info_tree.topLevelItemCount()
    assert top_count >= 7


def test_combo_lists_fields_with_prefixes(viewer):
    items = [
        viewer.array_combo.itemText(i)
        for i in range(viewer.array_combo.count())
    ]
    assert items[0] == "(solid color)"
    # Every field entry is tagged [node] or [elem].
    for text in items[1:]:
        assert text.startswith("[node] ") or text.startswith("[elem] ")


def test_combo_excludes_bookkeeping_arrays(viewer):
    items = [
        viewer.array_combo.itemText(i)
        for i in range(viewer.array_combo.count())
    ]
    joined = " ".join(items)
    for junk in (
        "ObjectId",
        "GlobalNodeId",
        "GlobalElementId",
        "PedigreeNodeId",
        "PedigreeElementId",
    ):
        assert junk not in joined


def test_selecting_each_field_does_not_raise(viewer, qtbot):
    # Cycling every entry exercises both node and elem redraw paths.
    for i in range(viewer.array_combo.count()):
        viewer.array_combo.setCurrentIndex(i)   # triggers _redraw
    # If we got here, no path raised.
    assert True


def test_highlight_each_entity_does_not_raise(viewer):
    # Walk the tree, click every item that carries a highlight payload.
    from PySide6 import QtCore
    role = QtCore.Qt.ItemDataRole.UserRole
    tree = viewer.info_tree

    def walk(item):
        for c in range(item.childCount()):
            child = item.child(c)
            if child.data(0, role) is not None:
                viewer._on_tree_item_clicked(child, 0)   # highlight on
                viewer._on_tree_item_clicked(child, 0)   # toggle off
            walk(child)

    for i in range(tree.topLevelItemCount()):
        walk(tree.topLevelItem(i))


def test_timestep_slider_configured(viewer):
    # Multi-timestep fixture -> slider enabled with correct max.
    assert viewer.timestep_slider.isEnabled()
    assert viewer.timestep_slider.maximum() == viewer._reader.n_timesteps - 1


def test_timestep_change_redraws(viewer, qtbot):
    # Moving the slider reloads data and redraws without error.
    last = viewer._reader.n_timesteps - 1
    viewer.timestep_slider.setValue(last)
    assert viewer._timestep == last
