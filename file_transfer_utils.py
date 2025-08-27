import os, shlex, tempfile
from pathlib import Path
from ssh_session import SshSftpSession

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