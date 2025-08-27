import ttkbootstrap as ttk
import tkinter as tk
from tkinter import messagebox
from typing import List
from configs import ServerConfig, SettingsConfig, save_server_configs, load_server_configs, load_settings_config
from file_pane import FilePane
from clipboard import Clipboard
from ssh_session import SshSftpSession
from utils import AddServerDialog, Settings
from constants import APP_TITLE, DEFAULT_THEME

class SCPMasterApp(ttk.Window):
    def __init__(self):
        super().__init__(themename=DEFAULT_THEME)
        self.title(APP_TITLE)
        self.geometry("1200x700")
        self.minsize(900, 500)

        # Create Menu Bar
        menubar = tk.Menu(self)
        self.config(menu=menubar)

        # Add "Settings" menu
        settings_menu = tk.Menu(menubar, tearoff=0)
        settings_menu.add_command(label="Change Theme", command=lambda: self._open_settings('theme'))
        menubar.add_cascade(label="Settings", menu=settings_menu)

        self.server_icon = '🖳'
        self.local_icon = '🧑‍💻'

        self.server_configs: List[ServerConfig] = load_server_configs()
        self.settings_config: SettingsConfig = load_settings_config()
        Settings._apply_settings(self, self.settings_config)

        # Left: server list
        left = ttk.Frame(self, padding=6)
        left.pack(side="left", fill="both")
        ttk.Label(left, text="Servers", font=("Segoe UI", 12, "bold")).pack(anchor="w", pady=3)
        self.server_list = ttk.Treeview(left, show="tree")
        self.server_list.pack(fill="both", expand=True, pady=6)
        self.server_list.bind("<Double-Button-1>", self._open_selected_server)

        btns = ttk.Frame(left)
        btns.pack(fill="x", pady=4)
        ttk.Button(btns, text="+ Add Server", command=self._add_server).pack(side="left")
        ttk.Button(btns, text="Remove", command=self._remove_selected).pack(side="right")

        ttk.Separator(left, orient="horizontal").pack(fill="x", pady=8)
        ttk.Label(left, text="Tip: Double-click a server to open a pane", foreground="#555").pack(anchor="w")

        # Populate list (Local Machine + servers)
        self._refresh_server_list()

        # Right: dynamic panes in a PanedWindow
        self.clipboard = Clipboard()
        self.panes = ttk.Panedwindow(self, orient="horizontal")
        self.panes.pack(side="left", fill="both", expand=True)

        # Start with a Local Machine pane for convenience
        self._open_local_pane()
    
    def _open_settings(self, setting):
        dlg = Settings(self, setting)
        self.wait_window(dlg)

    def _refresh_server_list(self):
        # Clear all items from Treeview
        for item in self.server_list.get_children():
            self.server_list.delete(item)

        # Insert Local Machine
        self.server_list.insert(
            "", "end",
            text=f"{self.local_icon} Local Machine",
            values=("Local Machine",)
        )

        # Insert remote servers from configs
        for cfg in self.server_configs:
            self.server_list.insert(
                "", "end",
                text=f"{self.server_icon} {cfg.name}",
                values=(cfg.name,)
            )

    def _add_server(self):
        dlg = AddServerDialog(self)
        self.wait_window(dlg)
        if dlg.result:
            self.server_configs.append(dlg.result)
            save_server_configs(self.server_configs)
            self._refresh_server_list()

    def _remove_selected(self):
        sel = self.server_list.selection()
        if not sel:
            return

        item_id = sel[0]
        index = self.server_list.index(item_id)

        if index == 0:
            messagebox.showinfo(APP_TITLE, "Cannot remove Local Machine.")
            return

        del self.server_configs[index - 1]
        save_server_configs(self.server_configs)
        self._refresh_server_list()

    def _open_selected_server(self, event=None):
        # Destroy "No servers open" label if it exists
        for child in self.panes.winfo_children():
            if isinstance(child, tk.Label) and child.cget("text") == "No servers open.":
                child.destroy()

        sel = self.server_list.selection()
        if not sel:
            return

        item_id = sel[0]
        index = self.server_list.index(item_id)

        if index == 0:
            self._open_local_pane()
            return

        cfg = self.server_configs[index - 1]
        session = SshSftpSession(cfg, is_local=False)
        pane = FilePane(self.panes, self, session, cfg.name, self.clipboard)

        if hasattr(self, "empty_frame"):
            self.panes.forget(self.empty_frame)
            self.empty_frame.destroy()

        self.panes.add(pane, weight=1)
    
    def _close_pane(self, pane):
         # Remove pane from the PanedWindow
        try:
            self.panes.forget(pane)  # removes the pane from the PanedWindow
        except tk.TclError:
            pass  # in case it's already removed

        # Destroy the pane widget
        pane.destroy()

        # If no panes remain, show "No servers open"
        if not self.panes.panes():
            # Create a frame inside the Panedwindow to hold the label
            self.empty_frame = ttk.Frame(self.panes)
            self.panes.add(self.empty_frame, weight=1)

            # Add the label centered within that frame
            self.no_panes_label = tk.Label(self.empty_frame, text="No servers open")
            self.no_panes_label.place(relx=0.5, rely=0.5, anchor="center")

    def _open_local_pane(self):
        session = SshSftpSession(is_local=True)
        pane = FilePane(self.panes, self, session, "Local Machine", self.clipboard)

        if hasattr(self, "empty_frame"):
            self.panes.forget(self.empty_frame)
            self.empty_frame.destroy()

        self.panes.add(pane, weight=1)