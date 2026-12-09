from qt.core import QCheckBox, QDialog, QDialogButtonBox, QLabel, QScrollArea, QVBoxLayout, QWidget


class SourceSelectionDialog(QDialog):
    def __init__(self, catalog, selected, parent=None):
        super().__init__(parent)
        self.setWindowTitle('Metadata sources')
        layout = QVBoxLayout(self)
        note = QLabel('Choose enabled Calibre sources for this review. Unchecked sources are hidden; '
                      'sources that were never requested start downloading after the current fetch finishes.', self)
        note.setWordWrap(True)
        layout.addWidget(note)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        contents = QWidget(scroll)
        rows = QVBoxLayout(contents)
        self.boxes = {}
        names = sorted(set(catalog.get('identify', ())) | set(catalog.get('cover', ())), key=str.casefold)
        for name in names:
            uses = []
            if name in catalog.get('identify', ()):
                uses.append('metadata')
            if name in catalog.get('cover', ()):
                uses.append('covers')
            capabilities = ', '.join(uses)
            box = QCheckBox(f'{name} ({capabilities})', contents)
            box.setChecked(name in selected)
            rows.addWidget(box)
            self.boxes[name] = box
        rows.addStretch(1)
        scroll.setWidget(contents)
        layout.addWidget(scroll, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.resize(420, min(560, self.screen().availableGeometry().height() - 80))

    def selected_sources(self):
        return {name for name, box in self.boxes.items() if box.isChecked()}
