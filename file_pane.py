import threading
from pathlib import Path
from typing import List
import tkinter as tk
import ttkbootstrap as ttk
from tkinter import messagebox, simpledialog
from ssh_session import SshSftpSession
from clipboard import Clipboard
from file_transfer_utils import copy_file_or_dir
from constants import APP_TITLE

class FilePane(ttk.Frame):
    """Single file manager pane bound to a session and current directory"""
    def __init__(self, master, controller, session: SshSftpSession, display_name: str, clipboard: Clipboard):
        super().__init__(master, padding=4)
        self.controller = controller
        self.session = session
        self.display_name = display_name
        self.clipboard = clipboard
        self.current_path = "/" if not session.is_local else str(Path.home())
        self._build_ui()
        self._load_dir()

    def _build_ui(self):
        top = ttk.Frame(self)
        top.pack(fill="x")

        self.path_var = tk.StringVar(value=self.current_path)
        ttk.Button(top, text="❎", command=lambda: self.controller._close_pane(self)).pack(side="left", pady=5)
        ttk.Label(top, text=self.display_name, font=("Segoe UI", 9, "bold")).pack(side="left", pady=5, padx=5)
        ttk.Entry(top, textvariable=self.path_var).pack(side="left", fill="x", expand=True, padx=6)
        ttk.Button(top, text="➡️", command=self._go_to_path).pack(side="left")
        ttk.Button(top, text="⬆️", command=self._go_up).pack(side="left")

        self.tree = ttk.Treeview(self, columns=("size"), show="tree headings", selectmode="extended")
        self.tree.heading("#0", text="Name", anchor="w")
        self.tree.heading("size", text="Size", anchor="e")
        self.tree.column("#0", width=260, anchor="w")
        self.tree.column("size", width=80, anchor="e")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<Double-Button-1>", self._enter_item)
        self.tree.bind("<Button-3>", self._context_menu)
        # basic DnD: start drag on left button, drop on release over another tree
        self.tree.bind("<ButtonPress-1>", self._on_left_button_press)
        self.tree.bind("<B1-Motion>", self._during_drag)
        self.tree.bind("<ButtonRelease-1>", self._end_drag)

        self.drag_selection = None
        self.drag_label = None
        self.dragging = False
        self.drag_data = None  # (paths, is_dir_flags)

        # context menu
        self.menu = tk.Menu(self, tearoff=0)
        self.menu.add_command(label="Refresh", command=self._load_dir)
        self.menu.add_command(label="Copy current path", command=self._copy_current_path)
        self.menu.add_separator()
        self.menu.add_command(label="New file", command=self._new_file)
        self.menu.add_command(label="New directory", command=self._new_dir)
        self.menu.add_separator()
        self.menu.add_command(label="Copy", command=self._copy_selection)
        self.menu.add_command(label="Paste", command=self._paste_selection)

        # status
        self.status_var = tk.StringVar(value="")
        ttk.Label(self, textvariable=self.status_var, anchor="w").pack(fill="x")

        self.open_folder_icon = '📂'
        self.folder_icon = '📁'
        self.file_icon = '📄'
    
    def _on_left_button_press(self, event):
        # self.after_idle(lambda: self._start_drag(event))
        self.after(10, self._start_drag, event)

    def _set_status(self, msg: str):
        self.status_var.set(msg)
        self.after(4000, lambda: self.status_var.set(""))

    def _go_to_path(self):
        path = self.path_var.get().strip() or "/"
        self.current_path = path
        self._load_dir()

    def _go_up(self):
        self.current_path = self.session.parent(self.current_path)
        self.path_var.set(self.current_path)
        self._load_dir()

    def _close_pane(self, pane):
        if pane in self.panes:
            self.panes.remove(pane)
            pane.destroy()
            if hasattr(self, "right_container") and self.right_container:
                self.right_container.update_idletasks()

    def _enter_item(self, event=None):
        sel = self.tree.selection()
        if not sel:
            return
        name = self.tree.item(sel[0], "tags")[0]
        if name == '..':
            self._go_up()
            return
        target = self.session.join(self.current_path, name)
        if self.session.is_dir(target):
            self.current_path = target
            self.path_var.set(self.current_path)
            self._load_dir()

    def _context_menu(self, event):
        try:
            self.tree.selection_set(self.tree.identify_row(event.y))
        except Exception:
            pass
        self.menu.tk_popup(event.x_root, event.y_root)

    def _copy_current_path(self):
        self.clipboard_clear()
        self.clipboard_append(self.current_path)
        self._set_status("Path copied to clipboard.")

    # Tk clipboard helpers
    def clipboard_clear(self):
        try:
            self.winfo_toplevel().clipboard_clear()
        except Exception:
            pass

    def clipboard_append(self, text):
        try:
            self.winfo_toplevel().clipboard_append(text)
        except Exception:
            pass

    def _new_file(self):
        name = simpledialog.askstring(APP_TITLE, "New file name:")
        if not name:
            return
        path = self.session.join(self.current_path, name)
        try:
            self.session.create_empty_file(path)
            self._load_dir()
        except Exception as e:
            messagebox.showerror(APP_TITLE, f"Failed to create file:\n{e}")

    def _new_dir(self):
        name = simpledialog.askstring(APP_TITLE, "New directory name:")
        if not name:
            return
        path = self.session.join(self.current_path, name)
        try:
            self.session.mkdir(path)
            self._load_dir()
        except Exception as e:
            messagebox.showerror(APP_TITLE, f"Failed to create directory:\n{e}")

    def _copy_selection(self):
        items = self.tree.selection()
        if not items:
            self._set_status("Nothing selected.")
            return
        paths, isdirs = [], []
        for iid in items:
            name = self.tree.item(iid, "tags")[0]
            path = self.session.join(self.current_path, name)
            paths.append(path)
            isdirs.append(self.session.is_dir(path))
        self.clipboard.set(self, paths, isdirs)
        self._set_status(f"Copied {len(paths)} item(s).")

    def _paste_selection(self):
        if not self.clipboard.has_data():
            self._set_status("Clipboard empty.")
            return
        src_pane = self.clipboard.src_pane
        if src_pane is self:
            self._set_status("Source and destination are the same.")
            return
        # Launch copy in thread
        threading.Thread(
            target=self._copy_between_panes,
            args=(src_pane, self, self.clipboard.src_paths, self.current_path, self.clipboard.is_dir_flags),
            daemon=True,
        ).start()

    def _copy_between_panes(self, src_pane, dst_pane, src_paths: List[str], dst_dir: str, is_dirs: List[bool]):
        try:
            for spath, isdir in zip(src_paths, is_dirs):
                basename = spath.rstrip("/").split("/")[-1]
                target = dst_pane.session.join(dst_dir, basename)
                copy_file_or_dir(src_pane.session, dst_pane.session, spath, target, prefer_scp=True)
            self._set_status("Copy complete.")
            dst_pane._load_dir()
        except Exception as e:
            messagebox.showerror(APP_TITLE, f"Copy failed:\n{e}")

    def _load_dir(self):
        try:
            self.session.connect()
            entries = self.session.listdir(self.current_path)
        except Exception as e:
            messagebox.showerror(APP_TITLE, f"Failed to list directory:\n{e}")
            return

        # Clear existing items
        for iid in self.tree.get_children():
            self.tree.delete(iid)

        # Parent directory ("..") indicator with folder icon (if not root)
        if self.current_path not in ("/", str(Path(self.current_path).anchor)):
            self.tree.insert(
                "", "end",
                text=f"{self.open_folder_icon} ..",
                values=(""),
                tags=("parent",)
            )

        # Insert directory contents
        for name, is_dir, size in entries:
            size_str = "" if is_dir else str(size)
            icon = self.folder_icon if is_dir else self.file_icon
            self.tree.insert(
                "", "end",
                text=f"{icon} {name}",
                values=(size_str),
                tags=(name,)
            )

    # --- rudimentary DnD implementation ---
    def _start_drag(self, event):
        row = self.tree.identify_row(event.y)
        if not row:
            self.dragging = False
            return
        # Support multi-select drag
        if len(self.tree.selection()) > 1:
            self.drag_selection = self.tree.selection()

        if self.drag_selection and len(self.drag_selection) > 1 and row in self.drag_selection:
            items = self.drag_selection
        else:
            items = self.tree.selection()
        if not items:
            self.dragging = False
            return
        paths, isdirs = [], []
        for iid in items:
            name = self.tree.item(iid, "tags")[0]
            if name == "..":
                continue
            path = self.session.join(self.current_path, name)
            paths.append(path)
            isdirs.append(self.session.is_dir(path))
        if not paths:
            self.dragging = False
            return
        self.dragging = True
        self.drag_data = (paths, isdirs)
        # Visual drag label
        self.drag_label = tk.Label(self.winfo_toplevel(), text=f"Dragging {len(paths)} item(s)", relief="solid")
        self.drag_label.place(x=event.x_root - self.winfo_toplevel().winfo_rootx(), y=event.y_root - self.winfo_toplevel().winfo_rooty())

    def _during_drag(self, event):
        if self.dragging and self.drag_label is not None:
            try:
                self.drag_label.place(x=event.x_root - self.winfo_toplevel().winfo_rootx(), y=event.y_root - self.winfo_toplevel().winfo_rooty())
            except Exception:
                pass

    def _end_drag(self, event):
        if not self.dragging:
            return
        # Identify drop target pane
        widget = event.widget.winfo_containing(event.x_root, event.y_root)
        drop_pane = None
        # climb up to find FilePane
        while widget is not None:
            if isinstance(widget, FilePane):
                drop_pane = widget
                break
            widget = widget.master
        if drop_pane and drop_pane is not self:
            # Perform copy
            paths, isdirs = self.drag_data
            threading.Thread(
                target=self._copy_between_panes,
                args=(self, drop_pane, paths, drop_pane.current_path, isdirs),
                daemon=True,
            ).start()
        # cleanup
        self.dragging = False
        self.drag_data = None
        if self.drag_label is not None:
            self.drag_label.place_forget()