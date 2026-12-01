from calibre.customize import InterfaceActionBase


class MetadataMergePlugin(InterfaceActionBase):
    name = 'Metadata Merge'
    description = 'Review metadata from all sources'
    author = 'Metadata Merge contributors'
    version = (1, 0, 0)
    minimum_calibre_version = (9, 18, 0)
    actual_plugin = 'calibre_plugins.calibre_metadata_merge.ui:MetadataMergeAction'

    def is_customizable(self):
        return True

    def config_widget(self):
        from .config import ConfigWidget

        return ConfigWidget()

    def save_settings(self, config_widget):
        config_widget.save()
