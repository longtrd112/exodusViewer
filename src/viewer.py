"""Interactive Qt window for inspecting an Exodus mesh."""
from __future__ import annotations

from pathlib import Path

import pyvista as pv
from pyvistaqt import QtInteractor
from PySide6 import QtWidgets, QtCore
from PySide6.QtGui import QAction

from .reader import ExodusData, read_exodus


class ExodusViewer(QtWidgets.QMainWindow):
    def __init__(self, exo_path: str | Path | None = None):
        super().__init__()
        self.setWindowTitle("Exodus Viewer")
        self.resize(1200, 800)

        self._data: ExodusData | None = None
        # Current highlight: ("side", name) | ("node", name) | None
        self._highlight: tuple[str, str] | None = None

        # Central layout: 3D view + side info panel, user-resizable
        central = QtWidgets.QWidget()
        self.setCentralWidget(central)
        layout = QtWidgets.QHBoxLayout(central)

        splitter = QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal)
        layout.addWidget(splitter)

        self.plotter = QtInteractor(splitter)
        splitter.addWidget(self.plotter.interactor)

        self.info_panel = self._build_info_panel()
        splitter.addWidget(self.info_panel)

        splitter.setSizes([900, 320])
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 0)
        self.info_panel.setMinimumWidth(220)

        self._build_menu()

        if exo_path:
            self.load_file(exo_path)

    def _build_info_panel(self) -> QtWidgets.QWidget:
        panel = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(panel)

        v.addWidget(QtWidgets.QLabel("<b>Mesh Info</b>"))
        self.info_tree = QtWidgets.QTreeWidget()
        self.info_tree.setHeaderLabels(["Property", "Value"])
        header = self.info_tree.header()
        header.setSectionResizeMode(
            0, QtWidgets.QHeaderView.ResizeMode.ResizeToContents
        )
        header.setStretchLastSection(True)
        self.info_tree.setTextElideMode(QtCore.Qt.TextElideMode.ElideNone)
        self.info_tree.itemClicked.connect(self._on_tree_item_clicked)
        v.addWidget(self.info_tree)

        v.addWidget(QtWidgets.QLabel("<b>Color by</b>"))
        self.array_combo = QtWidgets.QComboBox()
        self.array_combo.currentTextChanged.connect(self._on_array_changed)
        v.addWidget(self.array_combo)

        self.edges_check = QtWidgets.QCheckBox("Show edges")
        self.edges_check.setChecked(True)
        self.edges_check.stateChanged.connect(self._redraw)
        v.addWidget(self.edges_check)

        return panel

    def _build_menu(self) -> None:
        open_act = QAction("&Open…", self)
        open_act.setShortcut("Ctrl+O")
        open_act.triggered.connect(self._open_dialog)

        reset_act = QAction("&Reset Camera", self)
        reset_act.setShortcut("R")
        reset_act.triggered.connect(lambda: self.plotter.reset_camera())

        file_menu = self.menuBar().addMenu("&File")
        file_menu.addAction(open_act)
        view_menu = self.menuBar().addMenu("&View")
        view_menu.addAction(reset_act)

    def _open_dialog(self) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Open Exodus File", "",
            "Exodus files (*.exo *.e *.g *.exoII);;All files (*)",
        )
        if path:
            self.load_file(path)

    def load_file(self, path: str | Path) -> None:
        try:
            self._data = read_exodus(path)
        except Exception as exc:  # noqa: BLE001
            QtWidgets.QMessageBox.critical(
                self, "Error", f"Failed to read {path}:\n{exc}"
            )
            return

        self.setWindowTitle(f"Exodus Viewer — {Path(path).name}")
        self._populate_info(Path(path))
        self._populate_arrays()
        self._redraw()
        self.plotter.reset_camera()

    def _populate_info(self, path: Path) -> None:
        d = self._data
        self.info_tree.clear()
        # Reset any highlight from a previously loaded file
        self._highlight = None

        rows = [
            ("File", path.name),
            ("Points", f"{d.n_points:,}"),
            ("Cells", f"{d.n_cells:,}"),
            ("Element blocks", str(len(d.block_names))),
            ("Side sets", str(len(d.side_set_names))),
            ("Node sets", str(len(d.node_set_names))),
            ("Time steps", str(d.n_time_steps)),
        ]
        for k, v in rows:
            QtWidgets.QTreeWidgetItem(self.info_tree, [k, v])

        role = QtCore.Qt.ItemDataRole.UserRole

        # Element blocks (clickable -> highlight)
        blocks_item = QtWidgets.QTreeWidgetItem(self.info_tree, ["Blocks", ""])
        for name in d.block_names:
            child = QtWidgets.QTreeWidgetItem(blocks_item, [name])
            child.setToolTip(0, name)
            child.setData(0, role, ("block", name))
        blocks_item.setExpanded(True)

        # Side sets (clickable -> highlight)
        side_item = QtWidgets.QTreeWidgetItem(self.info_tree, ["Side sets", ""])
        for name in d.side_set_names:
            child = QtWidgets.QTreeWidgetItem(side_item, [name])
            child.setToolTip(0, name)
            child.setData(0, role, ("side", name))
        side_item.setExpanded(True)

        # Node sets (clickable -> highlight)
        node_item = QtWidgets.QTreeWidgetItem(self.info_tree, ["Node sets", ""])
        for name in d.node_set_names:
            child = QtWidgets.QTreeWidgetItem(node_item, [name])
            child.setToolTip(0, name)
            child.setData(0, role, ("node", name))
        node_item.setExpanded(True)

        file_item = self.info_tree.topLevelItem(0)
        if file_item is not None:
            file_item.setToolTip(1, path.name)

    def _populate_arrays(self) -> None:
        d = self._data
        self.array_combo.blockSignals(True)
        self.array_combo.clear()
        self.array_combo.addItem("(solid color)")
        for a in d.cell_arrays:
            self.array_combo.addItem(f"cell: {a}")
        for a in d.point_arrays:
            self.array_combo.addItem(f"point: {a}")
        self.array_combo.blockSignals(False)

    def _on_tree_item_clicked(
        self, item: QtWidgets.QTreeWidgetItem, _column: int
    ) -> None:
        role = QtCore.Qt.ItemDataRole.UserRole
        payload = item.data(0, role)
        if payload is None:
            # Clicked a non-set row (e.g. a group header or stat); ignore.
            return
        # payload is ("side"|"node", name)
        if self._highlight == payload:
            self._highlight = None      # toggle off if re-clicked
        else:
            self._highlight = payload
        self._redraw()

    def _on_array_changed(self, _text: str) -> None:
        self._redraw()

    def _redraw(self) -> None:
        if self._data is None:
            return
        self.plotter.clear()

        sel = self.array_combo.currentText()
        scalars = None
        if sel and ":" in sel:
            scalars = sel.split(":", 1)[1].strip()

        has_highlight = self._highlight is not None

        # Base mesh. When something is highlighted, dim the base to grey so
        # the selection reads clearly and doesn't fight the overlay for pixels.
        if has_highlight:
            self.plotter.add_mesh(
                self._data.mesh,
                color="lightgrey",
                opacity=0.35,
                show_edges=self.edges_check.isChecked(),
                edge_color="grey",
                show_scalar_bar=False,
            )
        else:
            self.plotter.add_mesh(
                self._data.mesh,
                scalars=scalars,
                show_edges=self.edges_check.isChecked(),
                cmap="viridis",
                show_scalar_bar=scalars is not None,
            )

        # Highlight overlay
        if has_highlight:
            kind, name = self._highlight
            if kind == "block":
                geom = self._data.block_meshes.get(name)
                if geom is not None:
                    actor = self.plotter.add_mesh(
                        geom,
                        color="orange",
                        opacity=1.0,
                        show_edges=self.edges_check.isChecked(),
                        edge_color="black",
                    )
                    # Shell blocks are coplanar with the base surface, so they
                    # z-fight just like sidesets. Pull forward in depth.
                    mapper = actor.mapper
                    mapper.SetResolveCoincidentTopologyToPolygonOffset()
                    mapper.SetRelativeCoincidentTopologyPolygonOffsetParameters(
                        -2.0, -2.0
                    )
            elif kind == "side":
                geom = self._data.side_set_meshes.get(name)
                if geom is not None:
                    actor = self.plotter.add_mesh(
                        geom,
                        color="yellow",
                        opacity=1.0,
                        show_edges=True,
                        edge_color="black",
                        line_width=2,
                    )
                    # Pull the highlight forward in the depth buffer so it
                    # consistently wins against the coplanar element faces.
                    mapper = actor.mapper
                    mapper.SetResolveCoincidentTopologyToPolygonOffset()
                    mapper.SetRelativeCoincidentTopologyPolygonOffsetParameters(
                        -2.0, -2.0
                    )
            elif kind == "node":
                geom = self._data.node_set_meshes.get(name)
                if geom is not None:
                    self.plotter.add_mesh(
                        geom,
                        color="red",
                        render_points_as_spheres=True,
                        point_size=12,
                    )

        self.plotter.add_axes()
