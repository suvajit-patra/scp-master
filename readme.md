"""
SCPMaster: A simple Windows-friendly GUI for managing multiple SFTP/SCP servers,
browsing files side-by-side, and dragging & dropping files between them.

Left pane:
  - Shows "Local Machine" and saved server names.
  - "Add Server" button to add host, port, username, password, and display name.
  - Only names are displayed in the list.

Right pane:
  - Each click on a server name opens a new file manager panel side-by-side.
  - Each panel shows a path bar and a file list (directories first), supports navigation.
  - Context menu: Refresh, Copy path, New file, New directory, Copy, Paste.
  - Drag & drop: drag from one panel's file list to another to copy. Tries SCP (server->server);
    if SCP without password is not available, falls back to streaming via local SFTP relay.

Requirements:
  - Python 3.9+
  - paramiko
  - Windows or Linux. On Windows, install via: pip install paramiko
  - No extra GUI packages beyond tkinter (bundled with Python on Windows official installers).

Security note:
  - Credentials are stored in a local JSON file (unencrypted) alongside this script (servers.json).
    Use at your own risk; for production, add a secrets manager or Windows Credential Manager integration.
"""


```
scp_master/
│── main.py                 # Entry point
│── app.py                  # Main application window
│── config.py               # Config load/save (theme, settings)
│── constants.py            # Constants like app name, cofig locations, etc.
│── utils.py                # Add server, Settings (theme selection) dialog boxes
│── file_pane.py            # File manager pane (local/remote)
│── ssh_session.py          # SSH/SFTP session handling
│── file_transfer_utils.py  # Functions for file transfer over network
│── clipboard.py            # Copy/paste functionality across panes
```