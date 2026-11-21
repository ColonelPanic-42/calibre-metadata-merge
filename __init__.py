from calibre.customize import InterfaceActionBase


class MetadataMergePlugin(InterfaceActionBase):
    name = 'Metadata Merge'
    description = 'Review metadata from all sources'
    author = 'Metadata Merge contributors'
    version = (0, 0, 1)
    minimum_calibre_version = (9, 18, 0)
    actual_plugin = 'calibre_plugins.calibre_metadata_merge.ui:MetadataMergeAction'
