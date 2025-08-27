import os
import json
import stat
import tempfile
import threading
import shlex
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Optional, List, Tuple

import tkinter as tk
import ttkbootstrap as ttk
from ttkbootstrap.constants import *
from tkinter import messagebox, simpledialog

# Try to import paramiko, guide the user if missing
try:
    import paramiko
except ImportError as e:
    raise SystemExit(
        "This app requires 'paramiko'. Install with:\n\n    pip install paramiko\n"
    )


APP_TITLE = "SCPMaster"
SERVERS_CONFIG_FILE = Path(__file__).with_name("servers.json")
SETTINGS_CONFIG_FILE = Path(__file__).with_name("settings.json")
DEFAULT_THEME = "journal"


@dataclass
class ServerConfig:
    name: str
    host: str
    port: int = 22
    username: str = ""
    password: str = ""  # Insecure storage; demo purposes only

@dataclass
class SettingsConfig:
    theme: str = DEFAULT_THEME
    font_size: int = 10


def load_server_configs() -> List[ServerConfig]:
    if SERVERS_CONFIG_FILE.exists():
        try:
            data = json.loads(SERVERS_CONFIG_FILE.read_text(encoding="utf-8"))
            return [ServerConfig(**item) for item in data]
        except Exception:
            return []
    return []


def save_server_configs(configs: List[ServerConfig]) -> None:
    SERVERS_CONFIG_FILE.write_text(json.dumps([asdict(c) for c in configs], indent=2), encoding="utf-8")


def load_settings_config() -> SettingsConfig:
    if SETTINGS_CONFIG_FILE.exists():
        try:
            data = json.loads(SETTINGS_CONFIG_FILE.read_text(encoding="utf-8"))
            return SettingsConfig(**data)
        except Exception:
            return SettingsConfig()
    return SettingsConfig()


def save_settings_config(configs: SettingsConfig) -> None:
    SETTINGS_CONFIG_FILE.write_text(json.dumps(asdict(configs), indent=2), encoding="utf-8")


class SshSftpSession:
    """Manages an SSH+SFTP connection via paramiko, or a Local pseudo-session."""
    def __init__(self, config: Optional[ServerConfig] = None, is_local=False):
        self.config = config
        self.is_local = is_local
        self.ssh: Optional[paramiko.SSHClient] = None
        self.sftp: Optional[paramiko.SFTPClient] = None
        self.connected = False

    def connect(self):
        if self.is_local:
            self.connected = True
            return
        if self.connected:
            return
        ssh = paramiko.SSHClient()
        ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        ssh.connect(
            self.config.host,
            port=self.config.port,
            username=self.config.username,
            password=self.config.password or None,
            timeout=15,
            allow_agent=True,
            look_for_keys=True,
        )
        self.ssh = ssh
        self.sftp = ssh.open_sftp()
        self.connected = True

    def close(self):
        if self.sftp:
            self.sftp.close()
        if self.ssh:
            self.ssh.close()
        self.connected = False

    # --- Filesystem ops ---
    def listdir(self, path: str) -> List[Tuple[str, bool, int]]:
        """Return list of (name, is_dir, size) for path; directories first."""
        if self.is_local:
            entries = []
            with os.scandir(path) as it:
                for entry in it:
                    try:
                        is_dir = entry.is_dir(follow_symlinks=False)
                        size = entry.stat(follow_symlinks=False).st_size if not is_dir else 0
                        entries.append((entry.name, is_dir, size))
                    except Exception:
                        continue
        else:
            entries = []
            for attr in self.sftp.listdir_attr(path):
                name = attr.filename
                mode = attr.st_mode
                is_dir = stat.S_ISDIR(mode)
                size = attr.st_size if not is_dir else 0
                entries.append((name, is_dir, size))
        # sort: dirs first, then files; both case-insensitive
        entries.sort(key=lambda x: (not x[1], x[0].lower()))
        return entries

    def exists(self, path: str) -> bool:
        if self.is_local:
            return os.path.exists(path)
        try:
            self.sftp.stat(path)
            return True
        except FileNotFoundError:
            return False

    def is_dir(self, path: str) -> bool:
        if self.is_local:
            return os.path.isdir(path)
        try:
            return stat.S_ISDIR(self.sftp.stat(path).st_mode)
        except FileNotFoundError:
            return False

    def mkdir(self, path: str):
        if self.is_local:
            os.makedirs(path, exist_ok=True)
        else:
            self.sftp.mkdir(path)

    def create_empty_file(self, path: str):
        if self.is_local:
            Path(path).touch()
        else:
            with self.sftp.open(path, "w") as f:
                f.write("")

    def join(self, a: str, b: str) -> str:
        if self.is_local:
            return str(Path(a) / b)
        else:
            # remote path join (assume POSIX remote)
            if a.endswith("/"):
                return a + b
            return a + "/" + b

    def normalize(self, path: str) -> str:
        if self.is_local:
            return str(Path(path).resolve())
        else:
            # best effort
            return path if path != "" else "/"

    def parent(self, path: str) -> str:
        if self.is_local:
            return str(Path(path).parent)
        else:
            # assume POSIX
            if path == "/":
                return "/"
            return "/".join(path.rstrip("/").split("/")[:-1]) or "/"

    def readlink(self, path: str) -> Optional[str]:
        if self.is_local:
            try:
                return os.readlink(path)
            except OSError:
                return None
        else:
            try:
                return self.sftp.readlink(path)
            except IOError:
                return None

    def sftp_get(self, remote_path: str, local_path: str):
        if self.is_local:
            # local copy
            if os.path.isdir(remote_path):
                raise IsADirectoryError("sftp_get expects a file path")
            os.makedirs(os.path.dirname(local_path), exist_ok=True)
            with open(remote_path, "rb") as src, open(local_path, "wb") as dst:
                dst.write(src.read())
        else:
            self.sftp.get(remote_path, local_path)

    def sftp_put(self, local_path: str, remote_path: str):
        if self.is_local:
            os.makedirs(os.path.dirname(remote_path), exist_ok=True)
            with open(local_path, "rb") as src, open(remote_path, "wb") as dst:
                dst.write(src.read())
        else:
            self.sftp.put(local_path, remote_path)

    def exec(self, command: str, get_pty: bool = False, timeout: Optional[int] = None) -> Tuple[int, str, str]:
        if self.is_local:
            # Execute locally
            import subprocess
            try:
                cp = subprocess.run(command, shell=True, capture_output=True, text=True, timeout=timeout)
                return cp.returncode, cp.stdout, cp.stderr
            except Exception as e:
                return 1, "", str(e)
        else:
            chan = self.ssh.get_transport().open_session()
            if get_pty:
                chan.get_pty()
            chan.exec_command(command)
            stdout = chan.makefile("r").read()
            stderr = chan.makefile_stderr("r").read()
            rc = chan.recv_exit_status()
            chan.close()
            return rc, stdout, stderr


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

        self.tree = ttk.Treeview(self, columns=("name", "size"), show="headings", selectmode="extended")
        self.tree.heading("name", text="Name", anchor="w")
        self.tree.heading("size", text="Size", anchor="e")
        self.tree.column("name", width=260, anchor="w")
        self.tree.column("size", width=80, anchor="e")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<Double-Button-1>", self._enter_item)
        self.tree.bind("<Button-3>", self._context_menu)
        # basic DnD: start drag on left button, drop on release over another tree
        self.tree.bind("<ButtonPress-1>", self._start_drag)
        self.tree.bind("<B1-Motion>", self._during_drag)
        self.tree.bind("<ButtonRelease-1>", self._end_drag)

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
        if pane in self.panes:  # self.panes is a list storing all open panes
            # Remove pane from list
            self.panes.remove(pane)
            
            # Destroy the pane widget
            pane.destroy()

            # Optionally, update layout (if using a container like PanedWindow)
            if hasattr(self, "right_container") and self.right_container:
                self.right_container.update_idletasks()

    def _enter_item(self, event=None):
        sel = self.tree.selection()
        if not sel:
            return
        name = self.tree.item(sel[0], "values")[0]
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
            name = self.tree.item(iid, "values")[0]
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
                values=("..", ""),
                tags=("parent",)
            )

        # Insert directory contents
        for name, is_dir, size in entries:
            size_str = "" if is_dir else str(size)
            icon = self.folder_icon if is_dir else self.file_icon
            self.tree.insert(
                "", "end",
                text=f"{icon} {name}",
                values=(name, size_str)
            )

    # --- rudimentary DnD implementation ---
    def _start_drag(self, event):
        row = self.tree.identify_row(event.y)
        if not row:
            self.dragging = False
            return
        if row not in self.tree.selection():
            self.tree.selection_set(row)
        items = self.tree.selection()
        paths, isdirs = [], []
        for iid in items:
            name = self.tree.item(iid, "values")[0]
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
        if self.drag_label is None:
            self.drag_label = tk.Label(self, text=f"Dragging {len(paths)} item(s)", relief="solid")
        self.drag_label.place(x=event.x, y=event.y)

    def _during_drag(self, event):
        if self.dragging and self.drag_label is not None:
            try:
                self.drag_label.place(x=event.x_root - self.winfo_rootx(), y=event.y_root - self.winfo_rooty())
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



def copy_file_or_dir(src: SshSftpSession, dst: SshSftpSession, src_path: str, dst_path: str, prefer_scp=True):
    """
    Copy src_path -> dst_path.
    - If both endpoints are remote and prefer_scp: attempt SCP executed from src to dst (BatchMode yes).
    - If SCP fails or not applicable: stream through local temp using SFTP (file only; dirs via tar stream).
    - For directories, recursively copy via rsync-like tar pipe if possible; else fallback to iterative SFTP.
    """
    # Ensure connections
    src.connect()
    dst.connect()

    def _scp_attempt():
        # Only try if src is remote (we can exec scp there)
        if src.is_local:
            return False, "Source is local"
        # Build scp command; BatchMode to avoid password prompts (fails fast if no key)
        dst_host = dst.config.host if not dst.is_local else "localhost"
        dst_port = dst.config.port if not dst.is_local else 22
        dst_user = dst.config.username if not dst.is_local else os.getlogin()
        remote_dst = f"{dst_user}@{dst_host}:{shlex.quote(dst_path)}" if not dst.is_local else shlex.quote(dst_path)
        # Add -r if directory
        scp_flags = "-r" if (not src.is_local and src.is_dir(src_path)) else ""
        cmd = f"scp -o BatchMode=yes -P {dst_port} {scp_flags} {shlex.quote(src_path)} {remote_dst}"
        rc, out, err = src.exec(cmd, get_pty=False)
        return (rc == 0), f"rc={rc}, out={out}, err={err}"

    def _sftp_stream_copy():
        # Use a temp dir to relay (file or directory)
        tmpdir = Path(tempfile.mkdtemp(prefix="scpmaster_"))
        try:
            if src.is_dir(src_path):
                # archive directory to a temp tarball via local process for remote? Simpler: iterative copy
                _sftp_recursive_pull(src, src_path, tmpdir)
            else:
                local_file = tmpdir / Path(src_path).name
                src.sftp_get(src_path, str(local_file))
            # push
            if src.is_dir(src_path):
                _sftp_recursive_push(dst, tmpdir / Path(src_path).name, dst_path)
            else:
                dst.sftp_put(str(tmpdir / Path(src_path).name), dst_path)
        finally:
            # best effort cleanup
            import shutil
            try:
                shutil.rmtree(tmpdir, ignore_errors=True)
            except Exception:
                pass

    if prefer_scp and (not src.is_local) and (not dst.is_local):
        ok, info = _scp_attempt()
        if ok:
            return
        # If SCP failed, fallback
        # print(f"SCP attempt failed: {info}")
    # Otherwise stream
    _sftp_stream_copy()


def _sftp_recursive_pull(src: SshSftpSession, remote_dir: str, local_parent: Path):
    """Download entire remote_dir into local_parent/dirname"""
    dirname = Path(remote_dir.rstrip("/")).name
    base = local_parent / dirname
    base.mkdir(parents=True, exist_ok=True)
    for name, is_dir, _ in src.listdir(remote_dir):
        if name in (".", ".."):
            continue
        rpath = src.join(remote_dir, name)
        lpath = base / name
        if is_dir:
            _sftp_recursive_pull(src, rpath, base)
        else:
            src.sftp_get(rpath, str(lpath))


def _sftp_recursive_push(dst: SshSftpSession, local_dir: Path, remote_target: str):
    """Upload local_dir (a directory) into remote_target path"""
    # If remote_target exists and is a directory, create subdir named local_dir.name; else use as dir to create
    if dst.exists(remote_target) and dst.is_dir(remote_target):
        remote_dir = dst.join(remote_target, local_dir.name)
    else:
        remote_dir = remote_target
    if not dst.is_local:
        try:
            dst.sftp.stat(remote_dir)
        except FileNotFoundError:
            dst.sftp.mkdir(remote_dir)
    else:
        os.makedirs(remote_dir, exist_ok=True)
    for root, dirs, files in os.walk(local_dir):
        rel = os.path.relpath(root, local_dir)
        rdir = remote_dir if rel == "." else dst.join(remote_dir, rel.replace("\\", "/"))
        if not dst.is_local:
            try:
                dst.sftp.stat(rdir)
            except FileNotFoundError:
                dst.sftp.mkdir(rdir)
        else:
            os.makedirs(rdir, exist_ok=True)
        for fname in files:
            lp = os.path.join(root, fname)
            rp = dst.join(rdir, fname)
            dst.sftp_put(lp, rp)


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
        settings_menu.add_command(label="Change Theme", command=self._open_settings)
        menubar.add_cascade(label="Settings", menu=settings_menu)

        self.server_icon = '🖳 '
        self.local_icon = '🧑‍💻 '

        self.server_configs: List[ServerConfig] = load_server_configs()
        self.settings_config: SettingsConfig = load_settings_config()
        self.style.theme_use(self.settings_config.theme)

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


def main():
    app = SCPMasterApp()
    app.mainloop()


if __name__ == "__main__":
    main()