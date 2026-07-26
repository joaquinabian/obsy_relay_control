# obsy_power.py

import configparser
import logging
from dataclasses import dataclass
from pathlib import Path

from waves import WaveshareRelay

logger = logging.getLogger("obsy.obsy_power")

CONFIG_FILE = Path(__file__).with_name("obsy_config.ini")


@dataclass
class ObsyConfig:
    # Waveshare Modbus TCP
    host: str
    port: int
    unit_id: int

    # Mapeo de canales del relay Waveshare
    ch_12v: int
    ch_mele: int
    ch_mount: int
    ch_powerbox: int
    ch_raspi_power: int
    ch_raspi_shut_reboot: int

    # Acceso al MeLE para apagado limpio por SSH/ping
    mele_host: str
    mele_user: str
    mele_ssh_port: int
    mele_shutdown_timeout_s: int
    mele_ping_interval_s: float
    mele_ping_failures_required: int
    ssh_exe: str
    ping_exe: str

    # Acceso remoto desde el PC de control
    raspi_host: str
    raspi_vnc_port: int
    raspi_user: str
    raspi_ssh_port: int
    raspi_shutdown_timeout_s: int
    raspi_boot_timeout_s: int
    mele_rdp_target: str
    vncviewer_exe: str
    rdp_exe: str
    remote_probe_interval_s: int

    # Programas locales del PC de control
    agent_browser_bat: str


def load_config(path=CONFIG_FILE) -> ObsyConfig:
    """Carga la configuración real desde obsy_config.ini."""
    parser = configparser.ConfigParser()
    loaded = parser.read(path, encoding="utf-8")
    if not loaded:
        raise FileNotFoundError(f"No se encontró el fichero de configuración: {path}")

    waveshare = parser["waveshare"]
    channels = parser["channels"]
    mele = parser["mele"]
    raspi = parser["raspi"]
    remote = parser["remote"]
    agent = parser["agent"]

    return ObsyConfig(
        host=waveshare.get("host"),
        port=waveshare.getint("port"),
        unit_id=waveshare.getint("unit_id"),
        ch_12v=channels.getint("ch_12v"),
        ch_mele=channels.getint("ch_mele"),
        ch_mount=channels.getint("ch_mount"),
        ch_powerbox=channels.getint("ch_powerbox"),
        ch_raspi_power=channels.getint("ch_raspi_power"),
        ch_raspi_shut_reboot=channels.getint("ch_raspi_shut_reboot"),
        mele_host=mele.get("mele_host"),
        mele_user=mele.get("mele_user"),
        mele_ssh_port=mele.getint("mele_ssh_port"),
        mele_shutdown_timeout_s=mele.getint("mele_shutdown_timeout_s"),
        mele_ping_interval_s=mele.getfloat("mele_ping_interval_s"),
        mele_ping_failures_required=mele.getint("mele_ping_failures_required"),
        ssh_exe=mele.get("ssh_exe"),
        ping_exe=mele.get("ping_exe"),
        raspi_host=remote.get("raspi_host"),
        raspi_vnc_port=remote.getint("raspi_vnc_port"),
        raspi_user=raspi.get("raspi_user"),
        raspi_ssh_port=raspi.getint("raspi_ssh_port"),
        raspi_shutdown_timeout_s=raspi.getint("raspi_shutdown_timeout_s"),
        raspi_boot_timeout_s=raspi.getint("raspi_boot_timeout_s"),
        mele_rdp_target=remote.get("mele_rdp_target"),
        vncviewer_exe=remote.get("vncviewer_exe"),
        rdp_exe=remote.get("rdp_exe"),
        remote_probe_interval_s=remote.getint("remote_probe_interval_s"),
        agent_browser_bat=agent.get("agent_browser_bat"),
    )


# Configuración real de la instalación.
# La GUI sigue importando DEFAULT_CONFIG desde aquí, pero los valores reales
# ya no están duplicados en el código: se leen desde obsy_config.ini.
DEFAULT_CONFIG = load_config()


class ObsyPower:
    def __init__(self, cfg: ObsyConfig):
        self.cfg = cfg
        self.relay = WaveshareRelay(cfg.host, cfg.port, unit_id=cfg.unit_id)
        self.relay.connect()

    def close(self):
        self.relay.close()

    # Helpers internos

    def _set_if(self, ch: int, state: bool):
        if ch and ch > 0:
            self.relay.set(ch, state)

    def _read_if(self, ch: int):
        return self.relay.read(ch) if ch and ch > 0 else None

    # Controles públicos

    def mele_on(self):
        self._set_if(self.cfg.ch_mele, True)

    def mele_off(self):
        self._set_if(self.cfg.ch_mele, False)

    def mount_on(self):
        self._set_if(self.cfg.ch_mount, True)

    def mount_off(self):
        self._set_if(self.cfg.ch_mount, False)

    def powerbox_on(self):
        self._set_if(self.cfg.ch_powerbox, True)

    def powerbox_off(self):
        self._set_if(self.cfg.ch_powerbox, False)

    # Ejemplos de macros

    def wake_minimal(self):
        """Enciende solo lo necesario para mantenimiento."""
        self.mele_on()
        self.powerbox_on()

    def wake_observing(self):
        """Secuencia típica para sesión científica completa."""
        self.powerbox_on()
        self.mount_on()
        self.mele_on()

    def shutdown_all(self):
        """Apagar todo lo controlado por el Waveshare."""
        for ch in (
            self.cfg.ch_mele,
            self.cfg.ch_mount,
            self.cfg.ch_powerbox,
            self.cfg.ch_raspi_power,
            self.cfg.ch_12v,
        ):
            if ch and ch > 0:
                self.relay.off(ch)
