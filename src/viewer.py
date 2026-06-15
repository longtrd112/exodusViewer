"""Interactive Qt window for inspecting an Exodus mesh."""
from __future__ import annotations

import re
from pathlib import Path

import numpy as np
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
        self._highlight: tuple[str, str] | None = None
        self._pending_fit: bool = False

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
        vbox = QtWidgets.QVBoxLayout(panel)

        vbox.addWidget(QtWidgets.QLabel("<b>Mesh Info</b>"))
        self.info_tree = QtWidgets.QTreeWidget()
        self.info_tree.setHeaderLabels(["Property", "Value"])
        header = self.info_tree.header()
        header.setSectionResizeMode(
            0, QtWidgets.QHeaderView.ResizeMode.ResizeToContents
        )
        header.setSectionResizeMode(
            1, QtWidgets.QHeaderView.ResizeMode.ResizeToContents
        )
        header.setStretchLastSection(False)
        # If the total exceeds the panel, scroll horizontally rather than truncating silently.
        self.info_tree.setHorizontalScrollBarPolicy(
            QtCore.Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        # Elide very long values in-cell; full text remains in the tooltip.
        self.info_tree.setTextElideMode(QtCore.Qt.TextElideMode.ElideRight)
        self.info_tree.itemClicked.connect(self._on_tree_item_clicked)
        vbox.addWidget(self.info_tree)

        vbox.addWidget(QtWidgets.QLabel("<b>Color by</b>"))
        self.array_combo = QtWidgets.QComboBox()
        self.array_combo.currentTextChanged.connect(self._on_array_changed)
        vbox.addWidget(self.array_combo)

        self.edges_check = QtWidgets.QCheckBox("Show edges")
        self.edges_check.setChecked(True)
        self.edges_check.stateChanged.connect(self._redraw)
        vbox.addWidget(self.edges_check)

        # Timestep control
        self.timestep_label = QtWidgets.QLabel("Timestep")
        vbox.addWidget(self.timestep_label)
        self.timestep_slider = QtWidgets.QSlider(
            QtCore.Qt.Orientation.Horizontal
        )
        self.timestep_slider.setMinimum(0)
        self.timestep_slider.setMaximum(0)
        self.timestep_slider.setEnabled(False)
        self.timestep_slider.valueChanged.connect(self._on_timestep_changed)
        vbox.addWidget(self.timestep_slider)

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
        n_timesteps = self._reader.n_timesteps
        self.timestep_slider.blockSignals(True)
        if n_timesteps > 1:
            self.timestep_slider.setMaximum(n_timesteps - 1)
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
        """
        Resize the info panel so both tree columns are fully visible,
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

        lower_bound = self.info_panel.minimumWidth()
        upper_bound = max(lower_bound, int(self.width() * 0.4))
        panel_width = max(lower_bound, min(panel_width, upper_bound))

        view_width = max(200, self.width() - panel_width)
        self.splitter.setSizes([view_width, panel_width])

    def _maybe_fit(self, _attempt: int = 0) -> None:
        """
        Fit the panel once the window width has stabilized.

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
        if self._reader is None or self._reader.n_timesteps <= 1:
            self.timestep_label.setText("Timestep (none)")
            return
        timestep = self._timestep
        times = self._reader.time_values
        if 0 <= timestep < len(times):
            self.timestep_label.setText(
                f"Timestep {timestep} / {self._reader.n_timesteps - 1}"
                f"   (t = {times[timestep]:g})"
            )
        else:
            self.timestep_label.setText(
                f"Timestep {timestep} / {self._reader.n_timesteps - 1}"
            )

    def _populate_info(self, path: Path) -> None:
        d = self._data
        self.info_tree.clear()
        self._highlight = None

        rows = [
            ("File", path.name),
            ("Nodes", f"{d.n_nodes:,}"),
            ("Elems", f"{d.n_elems:,}"),
            ("Blocks", str(len(d.block_names))),
            ("Sidesets", str(len(d.sideset_names))),
            ("Nodesets", str(len(d.nodeset_names))),
            ("Timesteps", str(d.n_timesteps)),
        ]
        for k, val in rows:
            item = QtWidgets.QTreeWidgetItem(self.info_tree, [k, val])
            item.setToolTip(1, val)

        role = QtCore.Qt.ItemDataRole.UserRole

        # Block (clickable -> highlight), with elem/node counts
        blocks_item = QtWidgets.QTreeWidgetItem(self.info_tree, ["Blocks", ""])
        for name in d.block_names:
            geom = d.block_meshes.get(name)
            n_elems = geom.n_cells if geom is not None else 0
            n_nodes = geom.n_points if geom is not None else 0
            count = f"{n_elems:,} elems, {n_nodes:,} nodes"
            child = QtWidgets.QTreeWidgetItem(blocks_item, [name, count])
            child.setToolTip(0, name)
            child.setToolTip(1, count)
            child.setData(0, role, ("block", name))
        blocks_item.setExpanded(True)

        # Sidesets (clickable -> highlight), with face counts
        sidesets_item = QtWidgets.QTreeWidgetItem(
            self.info_tree, ["Sidesets", ""]
        )
        for name in d.sideset_names:
            geom = d.sideset_meshes.get(name)
            n_faces = geom.n_cells if geom is not None else 0
            n_nodes = geom.n_points if geom is not None else 0
            count = f"{n_faces:,} faces, {n_nodes:,} nodes"
            child = QtWidgets.QTreeWidgetItem(sidesets_item, [name, count])
            child.setToolTip(0, name)
            child.setToolTip(1, count)
            child.setData(0, role, ("sideset", name))
        sidesets_item.setExpanded(True)

        # Nodesets (clickable -> highlight), with node counts
        nodesets_item = QtWidgets.QTreeWidgetItem(
            self.info_tree, ["Nodesets", ""]
        )
        for name in d.nodeset_names:
            geom = d.nodeset_meshes.get(name)
            n_nodes = geom.n_points if geom is not None else 0
            count = f"{n_nodes:,} nodes"
            child = QtWidgets.QTreeWidgetItem(nodesets_item, [name, count])
            child.setToolTip(0, name)
            child.setToolTip(1, count)
            child.setData(0, role, ("nodeset", name))
        nodesets_item.setExpanded(True)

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
        for field_name in d.node_field_values.keys():
            if field_name not in skip:
                self.array_combo.addItem(f"[node] {field_name}")
        all_elem_fields = set()
        for block_field_values in d.block_to_elem_field_values.values():
            all_elem_fields.update(set(block_field_values.keys()))
        for field_name in all_elem_fields:
            if field_name not in skip:
                self.array_combo.addItem(f"[elem] {field_name}")
        self.array_combo.blockSignals(False)

    def _on_tree_item_clicked(
        self, item: QtWidgets.QTreeWidgetItem, _column: int
    ) -> None:
        role = QtCore.Qt.ItemDataRole.UserRole
        payload = item.data(0, role)
        if payload is None:
            return
        # payload is ("block"|"sideset"|"nodeset", name)
        if self._highlight == payload:
            self._highlight = None  # toggle off if re-clicked
        else:
            self._highlight = payload
        self._redraw()

    def _on_array_changed(self, _text: str) -> None:
        self._redraw()

    def _redraw(self) -> None:
        if self._data is None:
            return
        self.plotter.clear()

        base_mesh = self._data.combined_mesh
        if base_mesh is None:
            base_mesh = self._data.mesh

        current_selection = self.array_combo.currentText()
        field_value_name, field_value_type = None, None  # "node" or "elem"
        if current_selection and \
                (matches := re.search(r'\[(.*?)\]\s*(.*)', current_selection)) is not None:
            field_value_type = matches.group(1)
            field_value_name = matches.group(2)

        has_highlight = self._highlight is not None

        # Selecting block/sideset/nodeset
        if has_highlight:
            self.plotter.add_mesh(
                base_mesh,
                color="lightgrey",
                opacity=0.35,
                show_edges=self.edges_check.isChecked(),
                edge_color="grey",
                show_scalar_bar=False,
            )  # dim all mesh first
            entity, block_name = self._highlight
            if entity == "block":
                geom = self._data.block_meshes.get(block_name)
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
            elif entity == "sideset":
                geom = self._data.sideset_meshes.get(block_name)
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
            elif entity == "nodeset":
                geom = self._data.nodeset_meshes.get(block_name)
                if geom is not None:
                    self.plotter.add_mesh(
                        geom,
                        color="red",
                        render_points_as_spheres=True,
                        point_size=12,
                    )
            else:
                raise ValueError(f"Unknown: {entity}")

        elif field_value_name is not None and field_value_type == "elem":
            block_with_field, block_without_field = [], []
            elem_field_values = []
            for block_name in self._data.block_names:
                if field_value_name in self._data.block_to_elem_field_values.get(block_name, {}):
                    block_with_field.append(block_name)
                    elem_field_values.append(
                        self._data.block_to_elem_field_values[block_name][field_value_name]
                    )
                else:
                    block_without_field.append(block_name)
            # Dim the blocks without the field first.
            for block_name in block_without_field:
                geom = self._data.block_meshes.get(block_name)
                if geom is not None:
                    self.plotter.add_mesh(
                        geom,
                        color="lightgrey",
                        opacity=0.25,
                        show_edges=self.edges_check.isChecked(),
                        edge_color="grey",
                        show_scalar_bar=False,
                    )
            # Plot elem field on other blocks
            bar_shown = False  # show it once
            clim = _get_finite_range(np.hstack(elem_field_values))
            for block_name in block_with_field:
                geom = self._data.block_meshes.get(block_name)
                if geom is None:
                    continue
                self.plotter.add_mesh(
                    geom,
                    scalars=field_value_name,
                    cmap="jet",
                    clim=clim,
                    interpolate_before_map=False,
                    nan_color="yellow",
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

        elif field_value_name is not None and field_value_type == "node":
            clim = _get_finite_range(
                self._data.node_field_values[field_value_name]
            )
            self.plotter.add_mesh(
                base_mesh,
                scalars=field_value_name,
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
                base_mesh,
                show_edges=self.edges_check.isChecked(),
                show_scalar_bar=False,
            )

        self.plotter.add_axes()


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
        return 0.0, 1.0
    lower_bound = float(finite.min())
    upper_bound = float(finite.max())
    if np.isclose(lower_bound, upper_bound):
        upper_bound = lower_bound + (abs(lower_bound) * 0.1 or 1.0)
    return lower_bound, upper_bound
