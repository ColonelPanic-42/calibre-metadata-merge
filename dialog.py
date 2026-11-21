from qt.core import QDialog, QDialogButtonBox, QLabel, QVBoxLayout


class MetadataMergeDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle('Metadata Merge')
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel('Review metadata from all sources', self))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.resize(420, 140)
