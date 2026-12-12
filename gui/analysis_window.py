"""Source titles shared by the snapshot analysis windows."""


class AnalysisSourceTitle:
    analysis_title = 'Analysis'

    def set_source_name(self, name):
        """Set the source when initializing a new snapshot."""
        self._source_title = f'{self.analysis_title} - {name}'
        self.setWindowTitle(self._source_title)

    def mark_data_stale(self):
        """Keep the existing data; only flag that the main window has changed."""
        self.setWindowTitle(f'{self._source_title} [Data changed - reopen to refresh]')
