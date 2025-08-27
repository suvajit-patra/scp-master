import os, stat, paramiko
from pathlib import Path
from typing import Optional, List, Tuple
from configs import ServerConfig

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