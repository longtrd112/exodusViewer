"""CLI / file-association entry point."""
import sys

from PySide6 import QtWidgets

from src.viewer import ExodusViewer


def main() -> int:
    app = QtWidgets.QApplication(sys.argv)
    path = sys.argv[1] if len(sys.argv) > 1 else None
    win = ExodusViewer(path)
    print("Showing")
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
