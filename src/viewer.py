"""Interactive Qt window for inspecting an Exodus mesh."""
from __future__ import annotations

from pathlib import Path

from pyvistaqt import QtInteractor
from PySide6 import QtWidgets, QtCore
from PySide6.QtGui import QAction

from .reader import ExodusData, ExodusReader


class ExodusViewer(QtWidgets.QMainWindow):
    def __init__(self, exo_path: str | Path | None = None):
        super().__init__()
        self.setWindowTitle("Exodus Viewer")

        self._reader: ExodusReader | None = None
        self._data: ExodusData | None = None
        self._timestep: int = 0
        # Current highlight: ("block"|"side"|"node", name) | None
        self._highlight: tuple[str, str] | None = None
        self._pending_fit: bool = False

        # Central layout: 3D view + side info panel, user-resizable
        central = QtWidgets.QWidget()
        self.setCentralWidget(central)
        layout = QtWidgets.QHBoxLayout(central)

        self.splitter = QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal)
        layout.addWidget(self.splitter)

        self.plotter = QtInteractor(self.splitter)
        self.splitter.addWidget(self.plotter.interactor)

        self.info_panel = self._build_info_panel()
        self.splitter.addWidget(self.info_panel)

        self.splitter.setSizes([900, 320])
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 0)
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
        # Both columns size to their content...
        header.setSectionResizeMode(
            0, QtWidgets.QHeaderView.ResizeMode.ResizeToContents
        )
        header.setSectionResizeMode(
            1, QtWidgets.QHeaderView.ResizeMode.ResizeToContents
        )
        header.setStretchLastSection(False)
        # ...and if the total exceeds the panel, scroll horizontally rather
        # than truncating silently.
        self.info_tree.setHorizontalScrollBarPolicy(
            QtCore.Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        # Elide very long values in-cell; full text remains in the tooltip.
        self.info_tree.setTextElideMode(QtCore.Qt.TextElideMode.ElideRight)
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

        # Timestep control
        self.timestep_label = QtWidgets.QLabel("Timestep")
        v.addWidget(self.timestep_label)
        self.timestep_slider = QtWidgets.QSlider(
            QtCore.Qt.Orientation.Horizontal
        )
        self.timestep_slider.setMinimum(0)
        self.timestep_slider.setMaximum(0)
        self.timestep_slider.setEnabled(False)
        self.timestep_slider.valueChanged.connect(self._on_timestep_changed)
        v.addWidget(self.timestep_slider)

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
            self._reader = ExodusReader(path)
            self._timestep = 0
            self._data = self._reader.load_timestep(0)
        except Exception as exc:  # noqa: BLE001
            QtWidgets.QMessageBox.critical(
                self, "Error", f"Failed to read {path}:\n{exc}"
            )
            return

        self.setWindowTitle(f"Exodus Viewer — {Path(path).name}")

        # Configure timestep slider
        n = self._reader.n_time_steps
        self.timestep_slider.blockSignals(True)
        if n > 1:
            self.timestep_slider.setMaximum(n - 1)
            self.timestep_slider.setValue(0)
            self.timestep_slider.setEnabled(True)
        else:
            self.timestep_slider.setMaximum(0)
            self.timestep_slider.setEnabled(False)
        self.timestep_slider.blockSignals(False)
        self._update_timestep_label()

        self._populate_info(Path(path))
        self._populate_arrays()

        self._pending_fit = True
        QtCore.QTimer.singleShot(0, self._maybe_fit)

        self._redraw()
        self.plotter.reset_camera()

    def _fit_info_panel_width(self) -> None:
        """Size the info panel so both tree columns are fully visible,
        capped so an unusually long value can't dominate the window.

        Uses sizeHintForColumn (content-based) rather than columnWidth,
        which can read zero under ResizeToContents before full layout.
        """
        tree = self.info_tree

        # Content width of each column, independent of header resize mode.
        col0 = tree.sizeHintForColumn(0)
        col1 = tree.sizeHintForColumn(1)
        # indentation for the nested (block/set) child rows
        col0 += tree.indentation()

        total = col0 + col1
        total += tree.frameWidth() * 2
        total += tree.verticalScrollBar().sizeHint().width()
        panel_width = total + 24

        lo = self.info_panel.minimumWidth()
        hi = max(lo, int(self.width() * 0.4))
        panel_width = max(lo, min(panel_width, hi))

        view_width = max(200, self.width() - panel_width)
        self.splitter.setSizes([view_width, panel_width])

    def _maybe_fit(self, _attempt: int = 0) -> None:
        """Fit the panel once the window width has stabilized.

        On startup with a file argument, the window passes through several
        widths (pre-show 692 -> maximized 1536). Early ones are too small and
        throttle the panel via the width cap, so we poll until the width
        stops changing, then fit against the final width.
        """
        if not self._pending_fit:
            return

        if _attempt == 0:
            self._last_fit_width = None

        current = self.width()
        last = getattr(self, "_last_fit_width", None)

        if current != last and _attempt < 10:
            self._last_fit_width = current
            QtCore.QTimer.singleShot(
                50, lambda: self._maybe_fit(_attempt + 1)
            )
            return

        self._pending_fit = False
        self._fit_info_panel_width()

    def _on_timestep_changed(self, value: int) -> None:
        if self._reader is None:
            return
        self._timestep = value
        # Preserve camera across timestep changes
        camera = self.plotter.camera_position
        self._data = self._reader.load_timestep(value)
        self._update_timestep_label()
        self._redraw()
        self.plotter.camera_position = camera

    def _update_timestep_label(self) -> None:
        if self._reader is None or self._reader.n_time_steps <= 1:
            self.timestep_label.setText("Timestep (none)")
            return
        i = self._timestep
        times = self._reader.time_values
        if 0 <= i < len(times):
            self.timestep_label.setText(
                f"Timestep {i} / {self._reader.n_time_steps - 1}"
                f"   (t = {times[i]:g})"
            )
        else:
            self.timestep_label.setText(
                f"Timestep {i} / {self._reader.n_time_steps - 1}"
            )

    def _populate_info(self, path: Path) -> None:
        d = self._data
        self.info_tree.clear()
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
        for k, val in rows:
            item = QtWidgets.QTreeWidgetItem(self.info_tree, [k, val])
            item.setToolTip(1, val)

        role = QtCore.Qt.ItemDataRole.UserRole

        # Element blocks (clickable -> highlight), with elem/node counts
        blocks_item = QtWidgets.QTreeWidgetItem(self.info_tree, ["Blocks", ""])
        for name in d.block_names:
            geom = d.block_meshes.get(name)
            n_elem = geom.n_cells if geom is not None else 0
            n_node = geom.n_points if geom is not None else 0
            count = f"{n_elem:,} elem, {n_node:,} node"
            child = QtWidgets.QTreeWidgetItem(blocks_item, [name, count])
            child.setToolTip(0, name)
            child.setToolTip(1, count)
            child.setData(0, role, ("block", name))
        blocks_item.setExpanded(True)

        # Side sets (clickable -> highlight), with face counts
        side_item = QtWidgets.QTreeWidgetItem(
            self.info_tree, ["Side sets", ""])
        for name in d.side_set_names:
            geom = d.side_set_meshes.get(name)
            n_face = geom.n_cells if geom is not None else 0
            n_node = geom.n_points if geom is not None else 0
            count = f"{n_face:,} face, {n_node:,} node"
            child = QtWidgets.QTreeWidgetItem(side_item, [name, count])
            child.setToolTip(0, name)
            child.setToolTip(1, count)
            child.setData(0, role, ("side", name))
        side_item.setExpanded(True)

        # Node sets (clickable -> highlight), with node counts
        node_item = QtWidgets.QTreeWidgetItem(
            self.info_tree, ["Node sets", ""])
        for name in d.node_set_names:
            geom = d.node_set_meshes.get(name)
            n_node = geom.n_points if geom is not None else 0
            count = f"{n_node:,} node"
            child = QtWidgets.QTreeWidgetItem(node_item, [name, count])
            child.setToolTip(0, name)
            child.setToolTip(1, count)
            child.setData(0, role, ("node", name))
        node_item.setExpanded(True)

    def _populate_arrays(self) -> None:
        d = self._data

        # VTK-generated bookkeeping arrays that aren't real result fields.
        skip = {
            "ObjectId",
            "GlobalNodeId",
            "GlobalElementId",
            "PedigreeNodeId",
            "PedigreeElementId",
        }

        self.array_combo.blockSignals(True)
        self.array_combo.clear()
        self.array_combo.addItem("(solid color)")
        for a in d.cell_arrays:
            if a in skip:
                continue
            self.array_combo.addItem(f"cell: {a}")
        for a in d.point_arrays:
            if a in skip:
                continue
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

        base = self._data.combined_mesh
        if base is None:
            base = self._data.mesh

        sel = self.array_combo.currentText()
        scalars = None
        scalar_key = None
        field_kind = None      # "point" or "cell"
        if sel and ":" in sel:
            field_kind = sel.split(":", 1)[0].strip()
            scalars = sel.split(":", 1)[1].strip()
            scalar_key = f"{field_kind}:{scalars}"

        has_highlight = self._highlight is not None

        # ---- Base mesh ----
        if has_highlight:
            self.plotter.add_mesh(
                base,
                color="lightgrey",
                opacity=0.35,
                show_edges=self.edges_check.isChecked(),
                edge_color="grey",
                show_scalar_bar=False,
            )

        elif scalars is not None and field_kind == "cell":
            # Two-pass element-field rendering: blocks carrying the field get
            # jet coloring; blocks without it are dimmed grey. Presence is
            # taken from recorded truth, not from NaN-vs-default guessing.
            clim = self._data.scalar_ranges.get(scalar_key)
            present = [
                name
                for name in self._data.block_names
                if scalars in self._data.block_cell_fields.get(name, set())
            ]
            absent = [
                name
                for name in self._data.block_names
                if name not in present
            ]

            # Dim the blocks without the field first.
            for name in absent:
                geom = self._data.block_meshes.get(name)
                if geom is not None:
                    self.plotter.add_mesh(
                        geom,
                        color="lightgrey",
                        opacity=0.25,
                        show_edges=self.edges_check.isChecked(),
                        edge_color="grey",
                        show_scalar_bar=False,
                    )

            # Color the blocks with the field. Show the scalar bar only once.
            bar_shown = False
            for name in present:
                geom = self._data.block_meshes.get(name)
                if geom is None:
                    continue
                self.plotter.add_mesh(
                    geom,
                    scalars=scalars,
                    cmap="jet",
                    clim=clim,
                    interpolate_before_map=False,  # cell data: flat per elem
                    nan_color="yellow",            # real NaN within the field
                    nan_opacity=1.0,
                    show_edges=self.edges_check.isChecked(),
                    edge_color="black",
                    show_scalar_bar=not bar_shown,
                    scalar_bar_args={
                        "title": "",
                        "n_labels": 5,
                        "fmt": "%.3g",
                        "width": 0.6,
                        "height": 0.08,
                        "position_x": 0.2,
                        "position_y": 0.10,
                        "label_font_size": 12,
                    } if not bar_shown else None,
                )
                bar_shown = True

        elif scalars is not None:
            # Point (nodal) field: single-pass over the combined mesh.
            clim = self._data.scalar_ranges.get(scalar_key)
            self.plotter.add_mesh(
                base,
                scalars=scalars,
                cmap="jet",
                clim=clim,
                interpolate_before_map=True,
                smooth_shading=True,
                nan_color="yellow",
                nan_opacity=1.0,
                show_edges=self.edges_check.isChecked(),
                edge_color="black",
                show_scalar_bar=True,
                scalar_bar_args={
                    "title": "",
                    "n_labels": 5,
                    "fmt": "%.3g",
                    "width": 0.6,
                    "height": 0.08,
                    "position_x": 0.2,
                    "position_y": 0.10,
                    "label_font_size": 12,
                },
            )
        else:
            self.plotter.add_mesh(
                base,
                show_edges=self.edges_check.isChecked(),
                show_scalar_bar=False,
            )

        # ---- Highlight overlay ----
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
