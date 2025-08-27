import tkinter as tk
import ttkbootstrap as ttk
from tkinter import messagebox
from ttkbootstrap.constants import SUCCESS
from configs import ServerConfig, SettingsConfig
from configs import save_settings_config
from constants import APP_TITLE

class AddServerDialog(ttk.Toplevel):
    def __init__(self, master):
        super().__init__(master)
        self.title("Add Server")
        self.resizable(False, False)
        self.result = None
        self._build()

    def _build(self):
        frm = ttk.Frame(self, padding=10)
        frm.pack(fill="both", expand=True)

        self.vars = {
            "name": tk.StringVar(),
            "host": tk.StringVar(),
            "port": tk.StringVar(value="22"),
            "username": tk.StringVar(),
            "password": tk.StringVar(),
        }

        row = 0
        for label, key in [
            ("Display name", "name"),
            ("Host", "host"),
            ("Port", "port"),
            ("Username", "username"),
            ("Password", "password"),
        ]:
            ttk.Label(frm, text=label).grid(row=row, column=0, sticky="e", padx=6, pady=4)
            ent = ttk.Entry(frm, textvariable=self.vars[key], show="*" if key == "password" else "")
            ent.grid(row=row, column=1, sticky="we", pady=4)
            row += 1
        frm.columnconfigure(1, weight=1)

        btns = ttk.Frame(frm)
        btns.grid(row=row, column=0, columnspan=2, pady=8)
        ttk.Button(btns, text="Cancel", command=self.destroy).pack(side="right", padx=4)
        ttk.Button(btns, text="Add", command=self._ok).pack(side="right", padx=4)

        self.bind("<Return>", lambda e: self._ok())

    def _ok(self):
        try:
            cfg = ServerConfig(
                name=self.vars["name"].get().strip(),
                host=self.vars["host"].get().strip(),
                port=int(self.vars["port"].get().strip() or "22"),
                username=self.vars["username"].get().strip(),
                password=self.vars["password"].get(),
            )
        except Exception as e:
            messagebox.showerror(APP_TITLE, f"Invalid input: {e}")
            return
        if not cfg.name or not cfg.host or not cfg.username:
            messagebox.showerror(APP_TITLE, "Name, host, and username are required.")
            return
        self.result = cfg
        self.destroy()

class Settings(ttk.Toplevel):
    def __init__(self, master, setting):
        super().__init__(master)
        self.setting = setting
        if self.setting == 'theme':
            self.title(f"Settings - Select Theme")
        self.geometry("300x200")
        self._build()
    
    def _build(self):
        if self.setting == 'theme':
            ttk.Label(self, text="Select Theme:", font=("Segoe UI", 10, "bold")).pack(pady=10)

            self.theme_var = ttk.StringVar(value=self.style.theme.name)
            themes = self.master.style.theme_names()

            theme_combo = ttk.Combobox(self, values=themes, textvariable=self.theme_var, state="readonly")
            theme_combo.pack(pady=10)

            ttk.Button(self, text="Apply", command=self._ok, bootstyle=SUCCESS).pack(pady=10)
    
    def _ok(self):
        if self.setting == 'theme':
            cfg = SettingsConfig(
                theme=self.theme_var.get()
            )
        self._apply_settings(self.master, cfg)
        save_settings_config(cfg)
    
    @staticmethod
    def _apply_settings(target, settings_config):
        target.style.theme_use(settings_config.theme)
