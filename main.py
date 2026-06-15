"""CLI / file-association entry point."""
import signal
import sys
from pathlib import Path

from PySide6 import QtWidgets

from src.viewer import ExodusViewer


def main() -> int:
    # Let Ctrl+C kill the app from the terminal.
    signal.signal(signal.SIGINT, signal.SIG_DFL)

    app = QtWidgets.QApplication(sys.argv)
    path = sys.argv[1] if len(sys.argv) > 1 else None
    if path is not None and not Path(path).is_file():
        raise FileNotFoundError(path)

    win = ExodusViewer(path)
    win.showMaximized()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
