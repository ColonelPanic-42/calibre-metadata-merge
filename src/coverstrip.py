from qt.core import QIcon, QImage, QListView, QListWidget, QListWidgetItem, QPixmap, QSize, Qt, pyqtSignal


class CoverStrip(QListWidget):
    changed = pyqtSignal()

    def __init__(self, state, current_cover=None, parent=None):
        super().__init__(parent)
        self.state = state
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setFlow(QListView.Flow.LeftToRight)
        self.setWrapping(False)
        self.setMovement(QListView.Movement.Static)
        self.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self.setIconSize(QSize(150, 150))
        self.setGridSize(QSize(180, 195))
        self.setFixedHeight(220)
        self.setToolTip('Choose a cover. Current leaves the library cover unchanged.')
        image = QImage.fromData(current_cover) if current_cover else QImage()
        label = f'Current\n{image.width()}×{image.height()}' if not image.isNull() else 'Current\nNo cover'
        self.add_tile(label, image, None)
        self.setCurrentRow(0)
        self.itemSelectionChanged.connect(self.select_cover)

    def add_tile(self, label, image, cover):
        item = QListWidgetItem(label)
        item.setSizeHint(QSize(170, 190))
        item.setTextAlignment(Qt.AlignmentFlag.AlignHCenter)
        item.setData(Qt.ItemDataRole.UserRole, cover)
        item.setToolTip(label)
        if not image.isNull():
            thumbnail = image.scaled(self.iconSize(), Qt.AspectRatioMode.KeepAspectRatio,
                                     Qt.TransformationMode.SmoothTransformation)
            item.setIcon(QIcon(QPixmap.fromImage(thumbnail)))
        self.addItem(item)

    def add_cover(self, cover):
        image = QImage.fromData(cover.data)
        if image.isNull():
            return False
        self.add_tile(f'{cover.source_name}\n{cover.width}×{cover.height}', image, cover)
        return True

    def remove_covers(self, source_name):
        removed = []
        selected_removed = False
        for row in range(self.count() - 1, 0, -1):
            item = self.item(row)
            cover = item.data(Qt.ItemDataRole.UserRole)
            if cover is None or cover.source_name != source_name:
                continue
            selected_removed = selected_removed or item.isSelected()
            removed.append(cover)
            self.takeItem(row)
        if selected_removed:
            self.setCurrentRow(0)
            self.state.select_cover(None)
            self.changed.emit()
        removed.reverse()
        return removed

    def select_cover(self):
        selected = self.selectedItems()
        self.state.select_cover(selected[0].data(Qt.ItemDataRole.UserRole) if selected else None)
        self.changed.emit()
