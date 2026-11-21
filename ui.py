from calibre.gui2.actions import InterfaceAction

from calibre_plugins.calibre_metadata_merge.dialog import MetadataMergeDialog


class MetadataMergeAction(InterfaceAction):
    name = 'Metadata Merge'
    action_spec = ('Review metadata from all sources', None, None, None)

    def genesis(self):
        self.qaction.triggered.connect(self.show_dialog)

    def show_dialog(self):
        MetadataMergeDialog(self.gui).exec()
