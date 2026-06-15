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

        # Initial sizes (pixels): 3D view wide, panel ~320px
        splitter.setSizes([900, 320])
        # 3D view absorbs window resizing; panel keeps its width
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
        # Let the Property column grow to fit content (e.g. long block names)
        header = self.info_tree.header()
        header.setSectionResizeMode(
            0, QtWidgets.QHeaderView.ResizeMode.ResizeToContents
        )
        header.setStretchLastSection(True)
        self.info_tree.setTextElideMode(QtCore.Qt.TextElideMode.ElideNone)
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
        rows = [
            ("File", path.name),
            ("Points", f"{d.n_points:,}"),
            ("Cells", f"{d.n_cells:,}"),
            ("Element blocks", str(len(d.block_names))),
            ("Sidesets", str(len(d.side_set_names))),
            ("Nodesets", str(len(d.node_set_names))),
            ("Timesteps", str(d.n_time_steps)),
        ]
        for k, v in rows:
            QtWidgets.QTreeWidgetItem(self.info_tree, [k, v])

        # Element blocks
        blocks_item = QtWidgets.QTreeWidgetItem(self.info_tree, ["Blocks", ""])
        for name in d.block_names:
            child = QtWidgets.QTreeWidgetItem(blocks_item, [name])
            child.setToolTip(0, name)
        blocks_item.setExpanded(True)

        # Sidesets
        side_item = QtWidgets.QTreeWidgetItem(self.info_tree, ["Sidesets", ""])
        for name in d.side_set_names:
            child = QtWidgets.QTreeWidgetItem(side_item, [name])
            child.setToolTip(0, name)
        side_item.setExpanded(True)

        # Nodesets
        node_item = QtWidgets.QTreeWidgetItem(self.info_tree, ["Nodesets", ""])
        for name in d.node_set_names:
            child = QtWidgets.QTreeWidgetItem(node_item, [name])
            child.setToolTip(0, name)
        node_item.setExpanded(True)

        # Tooltip on the file row in case the name is long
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

        self.plotter.add_mesh(
            self._data.mesh,
            scalars=scalars,
            show_edges=self.edges_check.isChecked(),
            cmap="viridis",
            show_scalar_bar=scalars is not None,
        )
        self.plotter.add_axes()
