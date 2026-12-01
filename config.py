from calibre.customize.ui import metadata_plugins
from calibre.utils.config import JSONConfig
from qt.core import QCheckBox, QFormLayout, QLabel, QSpinBox, QWidget


DEFAULT_TIMEOUT = 60
MAX_TIMEOUT = 600
prefs = JSONConfig('plugins/calibre_metadata_merge')
prefs.defaults.update(sources=None, timeouts={}, size=None, column_widths={})


def enabled_sources(capability):
    return [p for p in metadata_plugins([capability]) if p.is_configured()]


class ConfigWidget(QWidget):
    def __init__(self):
        super().__init__()
        layout = QFormLayout(self)
        self.use_enabled = QCheckBox('Use all enabled Calibre metadata sources')
        selection = prefs['sources']
        self.use_enabled.setChecked(selection is None)
        layout.addRow(self.use_enabled)
        note = QLabel('Only enabled and configured Calibre sources are used. Set each source’s timeout in seconds.')
        note.setWordWrap(True)
        layout.addRow(note)
        self.rows = {}
        for name in sorted({p.name for p in metadata_plugins(['identify', 'cover'])}, key=str.casefold):
            selected = QCheckBox(name)
            selected.setChecked(selection is None or name in selection)
            selected.setDisabled(selection is None)
            self.use_enabled.toggled.connect(selected.setDisabled)
            timeout = QSpinBox()
            timeout.setRange(1, MAX_TIMEOUT)
            timeout.setSuffix(' s')
            timeout.setValue(prefs['timeouts'].get(name, DEFAULT_TIMEOUT))
            layout.addRow(selected, timeout)
            self.rows[name] = selected, timeout

    def save(self):
        sources = None if self.use_enabled.isChecked() else [
            name for name, (source, _) in self.rows.items() if source.isChecked()
        ]
        timeouts = {name: timeout.value() for name, (_, timeout) in self.rows.items()
                    if timeout.value() != DEFAULT_TIMEOUT}
        with prefs:
            prefs['sources'] = sources
            prefs['timeouts'] = timeouts
