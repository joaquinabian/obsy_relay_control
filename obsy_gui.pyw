# obsy_gui.pyw

import logging
from logging.handlers import RotatingFileHandler
import socket
import subprocess
from dataclasses import replace

import wx
from obsy_power import DEFAULT_CONFIG, ObsyPower
from obsy_remote import launch_vnc, launch_rdp
from obsy_gui_class import ObsyFrameClass

# >>> NUEVO: para el hilo y la espera del pulso
import threading
import time


def setup_logging():
    logger = logging.getLogger("obsy")   # logger principal de tu proyecto
    logger.setLevel(logging.DEBUG)        # o INFO si quieres menos ruido

    # Evitar añadir handlers duplicados si recargas en intérprete
    if logger.handlers:
        return logger

    # Formato de las líneas de log
    fmt = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S"
    )

    # 1) Handler a consola
    console = logging.StreamHandler()
    console.setLevel(logging.INFO)        # consola quizá solo INFO+
    console.setFormatter(fmt)
    logger.addHandler(console)

    # 2) Handler a fichero rotativo
    file_handler = RotatingFileHandler(
        "obsy.log",          # ruta al log (en el cwd)
        maxBytes=1_000_000,   # ~1 MB por fichero
        backupCount=3         # hasta 3 ficheros de backup
    )
    file_handler.setLevel(logging.DEBUG)  # en fichero guardas todo
    file_handler.setFormatter(fmt)
    logger.addHandler(file_handler)

    return logger


class ObsyFrame(ObsyFrameClass):
    RASPI_PULSE_MS = 1200  # un poco más de 1 s para ir sobrados con el debounce
    REMOTE_PROBE_TIMEOUT_S = 4

    def __init__(self, parent=None, title="Obsy Control", logger=None):
        super().__init__(parent, title=title)
        self.logger = logger or logging.getLogger("obsy.gui")

        # Configuración real centralizada en obsy_power.DEFAULT_CONFIG.
        # Si cambias IPs, usuario SSH o canales, cambia allí una sola vez.
        self.cfg = replace(DEFAULT_CONFIG)

        try:
            self.pwr = ObsyPower(self.cfg)
        except Exception as e:
            wx.MessageBox(f"No se pudo conectar al Waveshare:\n{e}", "Error",
                          wx.OK | wx.ICON_ERROR)
            self.pwr = None

        self.devices = {
            "12 V": {
                "channel": self.cfg.ch_12v,
                "led": self.device_leds["12 V"],
            },
            "mount": {
                "channel": self.cfg.ch_mount,
                "led": self.device_leds["mount"],
            },
            "powerbox": {
                "channel": self.cfg.ch_powerbox,
                "led": self.device_leds["powerbox"],
            },
        }

        self._mele_shutdown_running = False
        self._mele_shutdown_confirmed = False
        self._raspi_shutdown_running = False
        self._raspi_shutdown_confirmed = False
        self._raspi_vnc_ready = False
        self._mele_ssh_ready = False
        self._remote_probe_running = False
        self._creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)

        # Bindings de los cuadros rojo/verde. Ahora son los botones reales.
        for key, info in self.devices.items():
            led = info["led"]
            led.Bind(wx.EVT_LEFT_DOWN,
                     lambda evt, dev_key=key: self.on_toggle_device(dev_key))

        self.raspi_led.Bind(wx.EVT_LEFT_DOWN, self.on_raspi_led_click)
        self.btn_raspi_shutdown.Bind(wx.EVT_BUTTON, self.on_raspi_shutdown)
        self.mele_led.Bind(wx.EVT_LEFT_DOWN, self.on_mele_led_click)
        self.btn_mele_shutdown.Bind(wx.EVT_BUTTON, self.on_mele_shutdown)
        self.btn_connect_raspi_vnc.Bind(wx.EVT_BUTTON, self.on_connect_raspi_vnc)
        self.btn_connect_mele_rdp.Bind(wx.EVT_BUTTON, self.on_connect_mele_rdp)
        self.btn_refresh.Bind(wx.EVT_BUTTON, lambda evt: self.safe(self.refresh_all))
        self.btn_shutdown_all.Bind(wx.EVT_BUTTON,
                                   lambda evt: self.safe(self._shutdown_all_impl))

        self.Bind(wx.EVT_CLOSE, self.OnClose)
        self.Show()

        self.remote_probe_timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self.on_remote_probe_timer, self.remote_probe_timer)
        self.remote_probe_timer.Start(self.cfg.remote_probe_interval_s * 1000)

        # al arrancar, leer estados reales y pintar leds
        self.safe(self.refresh_all)
        self._set_raspi_status("")
        self._set_mele_status("")
        self._update_remote_buttons(False, False)
        self._start_remote_probe()
        self.logger.info("GUI de control de observatorio iniciada")

    # Ejecuta funciones de forma segura (manejo de errores)
    def safe(self, func, *args, **kwargs):
        if not self.pwr:
            msg = "No hay conexión con el Waveshare."
            if self.logger:
                self.logger.error(msg)
            wx.MessageBox(msg, "Error", wx.OK | wx.ICON_ERROR)
            return
        try:
            func(*args, **kwargs)
        except Exception as e:
            if self.logger:
                # Esto mete mensaje + traceback completo en consola y en log
                self.logger.exception("Error ejecutando %s", func.__name__)
                # Popup para ti en la GUI
            wx.MessageBox(f"Error ejecutando comando:\n{e}",
                          "Error", wx.OK | wx.ICON_ERROR)

    def on_toggle_device(self, dev_key: str):
        self.safe(self._toggle_device_impl, dev_key)

    def _toggle_device_impl(self, dev_key: str):
        info = self.devices.get(dev_key)
        if not info:
            return

        ch = info["channel"]
        if not ch or ch <= 0:
            return

        current = self.pwr.relay.read(ch)
        self.pwr.relay.set(ch, not current)
        new_state = self.pwr.relay.read(ch)
        info["led"].set_state(new_state)
        if self.logger:
            self.logger.info("Toggle %s (canal %d): %s",
                             dev_key, ch, "ON" if new_state else "OFF")
        if dev_key == "12 V" and new_state:
            self._launch_agent_browser()

    def _launch_agent_browser(self):
        try:
            subprocess.Popen(
                self.cfg.agent_browser_bat,
                shell=True,
                creationflags=self._creationflags,
            )
            if self.logger:
                self.logger.info(
                    "Abriendo Agent DVR con %s",
                    self.cfg.agent_browser_bat
                )
        except Exception as e:
            if self.logger:
                self.logger.exception("Error abriendo Agent DVR")
            wx.MessageBox(f"No se pudo abrir Agent DVR:\n{e}",
                          "Agent DVR", wx.OK | wx.ICON_ERROR)

    # >>> Lógica específica de la RasPi
    def on_raspi_led_click(self, event):
        self.safe(self._raspi_led_click_impl)

    def _raspi_led_click_impl(self):
        current = self.pwr.relay.read(self.cfg.ch_raspi_power)

        if not current:
            self.pwr.relay.set(self.cfg.ch_raspi_power, True)
            self._raspi_shutdown_confirmed = False
            self.btn_raspi_shutdown.SetLabel("Shutdown RasPi")
            self.refresh_all()
            self._set_raspi_status("esperando VNC")
            self._start_remote_probe()
            if self.logger:
                self.logger.info("Power On RasPi (canal %d)",
                                 self.cfg.ch_raspi_power)
            return

        if self._raspi_shutdown_running:
            self._set_raspi_status("shutdown/reboot en curso")
            return

        if not self._raspi_shutdown_confirmed:
            self._set_raspi_status("haz Shutdown antes de cortar 5 V")
            wx.MessageBox(
                "Primero ejecuta Shutdown RasPi y espera confirmación.\n\n"
                "No se cortarán los 5 V.",
                "RasPi 5 V",
                wx.OK | wx.ICON_WARNING,
            )
            if self.logger:
                self.logger.warning(
                    "Corte 5 V RasPi bloqueado: shutdown no confirmado"
                )
            return

        self.pwr.relay.set(self.cfg.ch_raspi_power, False)
        self._raspi_shutdown_confirmed = False
        self.btn_raspi_shutdown.SetLabel("Shutdown RasPi")
        self.refresh_all()
        self._set_raspi_status("5 V OFF")
        self._start_remote_probe()
        if self.logger:
            self.logger.info("Power Off RasPi (canal %d)",
                             self.cfg.ch_raspi_power)

    def on_raspi_shutdown(self, event):
        self.safe(self._start_raspi_shutdown_or_reboot)

    def _start_raspi_shutdown_or_reboot(self):
        current = self.pwr.relay.read(self.cfg.ch_raspi_power)
        if not current:
            self._set_raspi_status("5 V OFF")
            wx.MessageBox("Enciende primero los 5 V de la RasPi.",
                          "RasPi", wx.OK | wx.ICON_INFORMATION)
            return

        if self._raspi_shutdown_running:
            return

        if self._raspi_shutdown_confirmed:
            self._start_raspi_reboot()
        else:
            self._start_raspi_shutdown()

    def _start_raspi_shutdown(self):
        self._raspi_shutdown_running = True
        self._raspi_shutdown_confirmed = False
        self._set_raspi_controls_enabled(False)
        self.raspi_led.set_waiting()
        self._set_raspi_status("enviando pulso shutdown...")
        self._pulse_raspi_gpio()

        thread = threading.Thread(target=self._raspi_shutdown_worker,
                                  name="raspi-shutdown", daemon=True)
        thread.start()

    def _start_raspi_reboot(self):
        self._raspi_shutdown_running = True
        self._raspi_shutdown_confirmed = False
        self._set_raspi_controls_enabled(False)
        self.raspi_led.set_waiting()
        self.btn_raspi_shutdown.SetLabel("Shutdown RasPi")
        self._set_raspi_status("enviando pulso reboot...")
        self._pulse_raspi_gpio()

        thread = threading.Thread(target=self._raspi_reboot_worker,
                                  name="raspi-reboot", daemon=True)
        thread.start()

    def _pulse_raspi_gpio(self):
        ch = self.cfg.ch_raspi_shut_reboot
        if not ch or ch <= 0:
            return

        self.pwr.relay.set(ch, True)

        def release():
            self.pwr.relay.set(ch, False)
            if self.logger:
                self.logger.info(
                    "Pulso GPIO3 RasPi en canal %d (%.1f s)",
                    ch, self.RASPI_PULSE_MS / 1000.0
                )

        wx.CallLater(self.RASPI_PULSE_MS, release)

    def _raspi_shutdown_worker(self):
        try:
            wx.CallAfter(self._set_raspi_status, "esperando apagado...")
            time.sleep(self.cfg.raspi_shutdown_timeout_s)
            wx.CallAfter(self._finish_raspi_shutdown)

        except Exception as e:
            wx.CallAfter(self._raspi_shutdown_failed, str(e))

    def _raspi_reboot_worker(self):
        try:
            wx.CallAfter(self._set_raspi_status, "esperando VNC")
            online = self._wait_until_tcp_online(
                self.cfg.raspi_host,
                self.cfg.raspi_vnc_port,
                timeout_s=self.cfg.raspi_boot_timeout_s,
                poll_s=self.cfg.mele_ping_interval_s,
            )

            if not online:
                wx.CallAfter(
                    self._raspi_shutdown_failed,
                    "No se pudo confirmar que VNC de la RasPi esté disponible.",
                )
                return

            wx.CallAfter(self._finish_raspi_reboot)

        except Exception as e:
            wx.CallAfter(self._raspi_shutdown_failed, str(e))

    def _finish_raspi_shutdown(self):
        self._raspi_shutdown_running = False
        self._raspi_shutdown_confirmed = True
        self._set_raspi_controls_enabled(True)
        self.btn_raspi_shutdown.SetLabel("Reboot RasPi")
        self.refresh_all()
        self._set_raspi_status("shutdown completado")
        self._start_remote_probe()
        if self.logger:
            self.logger.info("Shutdown RasPi confirmado")

    def _finish_raspi_reboot(self):
        self._raspi_shutdown_running = False
        self._raspi_shutdown_confirmed = False
        self._set_raspi_controls_enabled(True)
        self.btn_raspi_shutdown.SetLabel("Shutdown RasPi")
        self.refresh_all()
        self._set_raspi_status("")
        self._start_remote_probe()
        if self.logger:
            self.logger.info("Reboot RasPi confirmado")

    def _raspi_shutdown_failed(self, message: str):
        self._raspi_shutdown_running = False
        self._raspi_shutdown_confirmed = False
        self._set_raspi_controls_enabled(True)
        self.btn_raspi_shutdown.SetLabel("Shutdown RasPi")
        self.refresh_all()
        self._set_raspi_status("operación no confirmada")
        self._start_remote_probe()
        if self.logger:
            self.logger.error("Operación RasPi fallida: %s", message)
        wx.MessageBox(message, "RasPi", wx.OK | wx.ICON_WARNING)

    def _set_raspi_controls_enabled(self, enabled: bool):
        self.raspi_led.Enable(enabled)
        self.btn_raspi_shutdown.Enable(enabled)

    def _set_raspi_status(self, text: str):
        self.raspi_status.SetLabel(text)
        self.Layout()

    # >>> Lógica específica del MeLE
    def on_mele_led_click(self, event):
        self.safe(self._mele_led_click_impl)

    def _mele_led_click_impl(self):
        current = self.pwr.relay.read(self.cfg.ch_mele)

        if not current:
            self.pwr.mele_on()
            self._mele_shutdown_confirmed = False
            self.refresh_all()
            self._set_mele_status("esperando SSH")
            self._start_remote_probe()
            if self.logger:
                self.logger.info("Power On MeLE (canal %d)", self.cfg.ch_mele)
            return

        if self._mele_shutdown_running:
            self._set_mele_status("shutdown en curso")
            return

        if not self._mele_shutdown_confirmed:
            self._set_mele_status("haz Shutdown antes de cortar 12 V")
            wx.MessageBox(
                "Primero ejecuta Shutdown MeLE y espera confirmación.\n\n"
                "No se cortarán los 12 V.",
                "MeLE 12 V",
                wx.OK | wx.ICON_WARNING,
            )
            if self.logger:
                self.logger.warning(
                    "Corte 12 V MeLE bloqueado: shutdown no confirmado"
                )
            return

        self.pwr.mele_off()
        self._mele_shutdown_confirmed = False
        self.refresh_all()
        self._set_mele_status("12 V OFF")
        self._start_remote_probe()
        if self.logger:
            self.logger.info("Power Off MeLE (canal %d)", self.cfg.ch_mele)

    def on_mele_shutdown(self, event):
        self.safe(self._start_mele_shutdown)

    def _start_mele_shutdown(self):
        if self._mele_shutdown_running:
            return

        current = self.pwr.relay.read(self.cfg.ch_mele)
        if not current:
            self._set_mele_status("12 V OFF")
            wx.MessageBox("Enciende primero los 12 V del MeLE.",
                          "MeLE Shutdown", wx.OK | wx.ICON_INFORMATION)
            return

        self._mele_shutdown_running = True
        self._mele_shutdown_confirmed = False
        self._set_mele_buttons_enabled(False)
        self.mele_led.set_waiting()
        self._set_mele_status("enviando shutdown por SSH...")

        thread = threading.Thread(target=self._mele_shutdown_worker,
                                  name="mele-shutdown", daemon=True)
        thread.start()

    def _mele_shutdown_worker(self):
        ssh_rc = None
        ssh_stderr = ""

        try:
            ssh_cmd = [
                self.cfg.ssh_exe,
                "-p", str(self.cfg.mele_ssh_port),
                "-o", "BatchMode=yes",
                "-o", "ConnectTimeout=10",
                "-o", "StrictHostKeyChecking=accept-new",
                f"{self.cfg.mele_user}@{self.cfg.mele_host}",
                "shutdown /s /t 0",
            ]

            if self.logger:
                self.logger.info(
                    "Shutdown MeLE: comando SSH a %s@%s:%d",
                    self.cfg.mele_user, self.cfg.mele_host,
                    self.cfg.mele_ssh_port
                )

            try:
                result = subprocess.run(
                    ssh_cmd,
                    capture_output=True,
                    text=True,
                    timeout=20,
                    creationflags=self._creationflags,
                )
                ssh_rc = result.returncode
                ssh_stderr = (result.stderr or "").strip()
                if ssh_rc != 0 and self.logger:
                    self.logger.warning(
                        "Shutdown MeLE: ssh rc=%s stderr=%s",
                        ssh_rc, ssh_stderr
                    )
            except subprocess.TimeoutExpired:
                if self.logger:
                    self.logger.warning(
                        "Shutdown MeLE: timeout esperando retorno de ssh"
                    )
            except FileNotFoundError as e:
                wx.CallAfter(self._mele_shutdown_failed,
                             f"No se encontró ssh.exe: {e}")
                return

            wx.CallAfter(self._set_mele_status,
                         "esperando a que deje de responder...")
            offline = self._wait_until_host_offline(
                self.cfg.mele_host,
                timeout_s=self.cfg.mele_shutdown_timeout_s,
                poll_s=self.cfg.mele_ping_interval_s,
                failures_required=self.cfg.mele_ping_failures_required,
            )

            if not offline:
                msg = (
                    "No se pudo confirmar que el MeLE se apagó. "
                    "No se permitirá cortar los 12 V."
                )
                if ssh_rc not in (None, 0) and ssh_stderr:
                    msg += f"\n\nssh stderr:\n{ssh_stderr}"
                wx.CallAfter(self._mele_shutdown_failed, msg)
                return

            wx.CallAfter(self._finish_mele_shutdown)

        except Exception as e:
            wx.CallAfter(self._mele_shutdown_failed, str(e))

    def _wait_until_host_offline(self, host: str, timeout_s: int,
                                 poll_s: float, failures_required: int) -> bool:
        deadline = time.time() + timeout_s
        failures = 0

        # Pequeño margen inicial para que Windows empiece realmente a caer.
        time.sleep(5)

        while time.time() < deadline:
            if self._ping_host(host):
                failures = 0
            else:
                failures += 1
                if failures >= failures_required:
                    if self.logger:
                        self.logger.info(
                            "Shutdown MeLE: %s fuera de red tras %d fallos de ping",
                            host, failures
                        )
                    return True
            time.sleep(poll_s)

        return False

    def _ping_host(self, host: str) -> bool:
        cmd = [self.cfg.ping_exe, "-n", "1", "-w", "1000", host]
        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=5,
                creationflags=self._creationflags,
            )
            return result.returncode == 0
        except FileNotFoundError:
            raise RuntimeError("No se encontró ping.exe")
        except subprocess.TimeoutExpired:
            return False

    def _finish_mele_shutdown(self):
        self._mele_shutdown_running = False
        self._mele_shutdown_confirmed = True
        self.refresh_all()
        self._set_mele_status("apagado limpio completado")
        self._set_mele_buttons_enabled(True)
        self._start_remote_probe()
        if self.logger:
            self.logger.info("Shutdown MeLE confirmado")

    def _mele_shutdown_failed(self, message: str):
        self._mele_shutdown_confirmed = False
        self._set_mele_status("shutdown no confirmado")
        self._set_mele_buttons_enabled(True)
        self._mele_shutdown_running = False
        self.refresh_all()
        self._start_remote_probe()
        if self.logger:
            self.logger.error("Shutdown MeLE fallido: %s", message)
        wx.MessageBox(message, "Shutdown MeLE", wx.OK | wx.ICON_WARNING)

    def _set_mele_buttons_enabled(self, enabled: bool):
        self.mele_led.Enable(enabled)
        self.btn_mele_shutdown.Enable(enabled)

    def _set_mele_status(self, text: str):
        self.mele_status.SetLabel(text)
        self.Layout()

    # >>> Estado remoto por SSH
    def on_remote_probe_timer(self, event):
        self._start_remote_probe()

    def _start_remote_probe(self):
        if self._remote_probe_running:
            return

        self._remote_probe_running = True
        thread = threading.Thread(target=self._remote_probe_worker,
                                  name="remote-probe", daemon=True)
        thread.start()

    def _remote_probe_worker(self):
        raspi_ready = self._tcp_port_ready(
            self.cfg.raspi_host,
            self.cfg.raspi_vnc_port,
            timeout_s=self.REMOTE_PROBE_TIMEOUT_S,
        )
        mele_ready = self._ssh_ready(
            self.cfg.mele_host,
            self.cfg.mele_user,
            self.cfg.mele_ssh_port,
            timeout_s=self.REMOTE_PROBE_TIMEOUT_S,
        )
        wx.CallAfter(self._finish_remote_probe, raspi_ready, mele_ready)

    def _finish_remote_probe(self, raspi_ready: bool, mele_ready: bool):
        self._remote_probe_running = False
        self._raspi_vnc_ready = raspi_ready
        self._mele_ssh_ready = mele_ready
        self._update_remote_buttons(raspi_ready, mele_ready)
        self._update_remote_status_text(raspi_ready, mele_ready)

    def _update_remote_buttons(self, raspi_ready: bool, mele_ready: bool):
        self.btn_connect_raspi_vnc.Enable(raspi_ready)
        self.btn_connect_mele_rdp.Enable(mele_ready)

    def _update_remote_status_text(self, raspi_ready: bool, mele_ready: bool):
        if not self._raspi_shutdown_running and not self._raspi_shutdown_confirmed:
            if self.raspi_led.get_state():
                self._set_raspi_status("" if raspi_ready else "esperando VNC")

        if not self._mele_shutdown_running and not self._mele_shutdown_confirmed:
            if self.mele_led.get_state():
                self._set_mele_status("" if mele_ready else "esperando SSH")

    def _ssh_ready(self, host: str, user: str, port: int,
                   timeout_s: int = 5) -> bool:
        if not host:
            return False

        target = f"{user}@{host}" if user else host
        cmd = [
            self.cfg.ssh_exe,
            "-p", str(port),
            "-o", "BatchMode=yes",
            "-o", f"ConnectTimeout={timeout_s}",
            "-o", "StrictHostKeyChecking=accept-new",
            target,
            "echo ready",
        ]

        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=timeout_s + 3,
                creationflags=self._creationflags,
            )
            return result.returncode == 0
        except (FileNotFoundError, subprocess.TimeoutExpired):
            return False

    def _tcp_port_ready(self, host: str, port: int, timeout_s: int = 5) -> bool:
        if not host or not port:
            return False

        try:
            with socket.create_connection((host, port), timeout=timeout_s):
                return True
        except OSError:
            return False

    def _wait_until_ssh_offline(self, host: str, user: str, port: int,
                                timeout_s: int, poll_s: float,
                                failures_required: int,
                                log_label: str) -> bool:
        deadline = time.time() + timeout_s
        failures = 0

        time.sleep(3)

        while time.time() < deadline:
            if self._ssh_ready(host, user, port, timeout_s=3):
                failures = 0
            else:
                failures += 1
                if failures >= failures_required:
                    if self.logger:
                        self.logger.info(
                            "%s fuera de SSH tras %d fallos",
                            log_label, failures
                        )
                    return True
            time.sleep(poll_s)

        return False

    def _wait_until_ssh_online(self, host: str, user: str, port: int,
                               timeout_s: int, poll_s: float) -> bool:
        deadline = time.time() + timeout_s

        time.sleep(5)

        while time.time() < deadline:
            if self._ssh_ready(host, user, port, timeout_s=4):
                return True
            time.sleep(poll_s)

        return False

    def _wait_until_tcp_online(self, host: str, port: int, timeout_s: int,
                               poll_s: float) -> bool:
        deadline = time.time() + timeout_s

        time.sleep(5)

        while time.time() < deadline:
            if self._tcp_port_ready(host, port, timeout_s=4):
                return True
            time.sleep(poll_s)

        return False

    # >>> Acceso remoto. No usa safe(), porque no depende del Waveshare.
    def on_connect_raspi_vnc(self, event):
        try:
            launch_vnc(self.cfg.vncviewer_exe, self.cfg.raspi_host)
            if self.logger:
                self.logger.info("Abriendo VNC a RasPi %s", self.cfg.raspi_host)
        except Exception as e:
            if self.logger:
                self.logger.exception("Error abriendo VNC a RasPi")
            wx.MessageBox(f"No se pudo abrir RealVNC Viewer:\n{e}",
                          "Remote access", wx.OK | wx.ICON_ERROR)

    def on_connect_mele_rdp(self, event):
        try:
            launch_rdp(self.cfg.rdp_exe, self.cfg.mele_rdp_target)
            if self.logger:
                self.logger.info("Abriendo RDP a MeLE %s", self.cfg.mele_rdp_target)
        except Exception as e:
            if self.logger:
                self.logger.exception("Error abriendo RDP a MeLE")
            wx.MessageBox(f"No se pudo abrir Remote Desktop Connection:\n{e}",
                          "Remote access", wx.OK | wx.ICON_ERROR)

    def _shutdown_all_impl(self):
        mele_on = self.pwr.relay.read(self.cfg.ch_mele)
        raspi_on = self.pwr.relay.read(self.cfg.ch_raspi_power)

        if mele_on and not self._mele_shutdown_confirmed:
            wx.MessageBox(
                "MeLE está alimentado y no tiene shutdown confirmado.\n\n"
                "No se ejecutará Shutdown All.",
                "Shutdown All",
                wx.OK | wx.ICON_WARNING,
            )
            return

        if raspi_on and not self._raspi_shutdown_confirmed:
            wx.MessageBox(
                "RasPi está alimentada y no tiene shutdown confirmado.\n\n"
                "No se ejecutará Shutdown All.",
                "Shutdown All",
                wx.OK | wx.ICON_WARNING,
            )
            return

        self.pwr.shutdown_all()
        self._mele_shutdown_confirmed = False
        self._raspi_shutdown_confirmed = False
        self.refresh_all()
        self._set_mele_status("shutdown all ejecutado")
        self._set_raspi_status("shutdown all ejecutado")
        self._start_remote_probe()

    def refresh_all(self):
        """Lee todos los canales del Waveshare y actualiza todos los leds."""
        # ajusta el número de canales a los que tengas
        estados = self.pwr.relay.read_all(8)
        for key, info in self.devices.items():
            ch = info["channel"]
            if ch and ch > 0 and ch - 1 < len(estados):
                info["led"].set_state(estados[ch - 1])

        if (self.cfg.ch_mele and self.cfg.ch_mele > 0 and
                self.cfg.ch_mele - 1 < len(estados)):
            mele_on = estados[self.cfg.ch_mele - 1]
            if not mele_on:
                self._mele_shutdown_confirmed = False
            if not self._mele_shutdown_running:
                self.mele_led.set_state(mele_on)

        if (self.cfg.ch_raspi_power and self.cfg.ch_raspi_power > 0 and
                self.cfg.ch_raspi_power - 1 < len(estados)):
            raspi_on = estados[self.cfg.ch_raspi_power - 1]
            if not raspi_on:
                self._raspi_shutdown_confirmed = False
                self.btn_raspi_shutdown.SetLabel("Shutdown RasPi")
            if not self._raspi_shutdown_running:
                self.raspi_led.set_state(raspi_on)

    def OnClose(self, evt):
        if hasattr(self, "remote_probe_timer"):
            self.remote_probe_timer.Stop()
        if self.pwr:
            self.pwr.close()
        self.Destroy()


if __name__ == "__main__":
    logger = setup_logging()
    app = wx.App(False)
    frame = ObsyFrame(logger=logger)   # se lo pasamos al frame
    app.MainLoop()
