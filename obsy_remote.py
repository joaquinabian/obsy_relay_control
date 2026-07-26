# obsy_remote.py

import subprocess


def _creationflags():
    return getattr(subprocess, "CREATE_NO_WINDOW", 0)


def launch_vnc(vncviewer_exe: str, host: str):
    """Abre RealVNC Viewer contra la Raspberry Pi."""
    return subprocess.Popen(
        [vncviewer_exe, host],
        creationflags=_creationflags(),
    )


def launch_rdp(rdp_exe: str, target: str):
    """Abre Windows Remote Desktop Connection contra el MeLE."""
    return subprocess.Popen(
        [rdp_exe, f"/v:{target}", "/f"],
        creationflags=_creationflags(),
    )
