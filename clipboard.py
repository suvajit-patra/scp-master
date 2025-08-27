from typing import List

class Clipboard:
    """Holds a cross-pane copy buffer"""
    def __init__(self):
        self.src_pane = None
        self.src_paths: List[str] = []
        self.is_dir_flags: List[bool] = []

    def set(self, pane, paths: List[str], is_dirs: List[bool]):
        self.src_pane = pane
        self.src_paths = paths
        self.is_dir_flags = is_dirs

    def clear(self):
        self.src_pane = None
        self.src_paths = []
        self.is_dir_flags = []

    def has_data(self):
        return bool(self.src_paths) and self.src_pane is not None