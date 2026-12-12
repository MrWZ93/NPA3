"""Selection over one Histogram snapshot."""


class HistogramDataManager:
    def __init__(self):
        self.context = None
        self.selected_channel = None

    @property
    def data(self):
        return self.context.data if self.context else None

    @property
    def sampling_rate(self):
        return self.context.sampling_rate if self.context else None

    @property
    def file_path(self):
        return self.context.source_path if self.context else None

    def get_channels(self):
        return list(self.data or {})

    def get_channel_data(self, channel_name=None):
        if self.context is None:
            return None
        if channel_name is not None:
            self.selected_channel = channel_name
        return self.data.get(self.selected_channel)

    def set_data(self, context):
        self.context = context
        self.selected_channel = next(iter(context.data), None)
