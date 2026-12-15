"""Choose a backup operation before opening a native file picker."""
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QGridLayout, QLineEdit, QPushButton

from question_tracker.application.backup_service import AUTOMATIC_RETENTION
from question_tracker.ui.dialogs import dialog_layout, divider, heading, hint


class BackupDialog(QDialog):
    def __init__(self, paths, export_database, export_bundle, import_bundle, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Backups and transfer")
        self.setMinimumWidth(550)
        self.operation = None
        layout = dialog_layout(self, "Backups and transfer")
        options = QGridLayout()
        options.setHorizontalSpacing(16)
        options.setVerticalSpacing(12)
        options.setColumnStretch(1, 1)
        for row, (action, detail) in enumerate((
            (export_database, "Save questions, attempts, notes and bookmarks in a SQLite file. PDFs are excluded."),
            (export_bundle, "Save the database and managed PDFs together in a portable ZIP file."),
            (import_bundle, "Replace this library with a portable ZIP file. You’ll be asked to confirm before anything changes."),
        )):
            button = QPushButton(action.text())
            button.setAutoDefault(False)
            button.clicked.connect(lambda checked=False, chosen=action: self._choose(chosen))
            options.addWidget(button, row, 0)
            options.addWidget(hint(detail), row, 1)
        layout.addLayout(options)
        layout.addWidget(divider())
        layout.addWidget(heading("Automatic database backups"))
        layout.addWidget(hint(
            f"On startup, the app saves one database copy per day and keeps the latest {AUTOMATIC_RETENTION}. "
            "Use a portable bundle to include PDFs."
        ))
        self.location = QLineEdit(str(paths.backups_dir))
        self.location.setAccessibleName("Backup folder")
        self.location.setReadOnly(True)
        self.location.setToolTip(self.location.text())
        layout.addWidget(self.location)
        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(self.reject)
        layout.addWidget(close)

    def _choose(self, action):
        self.operation = action
        self.accept()
