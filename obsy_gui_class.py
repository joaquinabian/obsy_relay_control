# obsy_gui_class.py
#
# Clase visual de la GUI.
# La intención es que este fichero contenga prácticamente solo estructura wxPython.
# La funcionalidad se añade en obsy_gui.pyw importando esta clase.

import wx


class LedButton(wx.Panel):
    """Cuadro clicable usado como botón de estado."""

    def __init__(self, parent, size=(30, 24), initial=False):
        super().__init__(parent, size=size)
        self.SetMinSize(size)
        self.SetCursor(wx.Cursor(wx.CURSOR_HAND))
        self._mode = "on" if initial else "off"
        self.Bind(wx.EVT_PAINT, self._on_paint)

    def set_state(self, on: bool):
        self._mode = "on" if on else "off"
        self.Refresh()

    def set_waiting(self):
        self._mode = "waiting"
        self.Refresh()

    def get_state(self) -> bool:
        return self._mode == "on"

    def _on_paint(self, event):
        dc = wx.PaintDC(self)
        w, h = self.GetClientSize()
        if self._mode == "waiting":
            color = wx.Colour(240, 150, 0)
        elif self._mode == "on":
            color = wx.Colour(0, 200, 0)
        else:
            color = wx.Colour(200, 0, 0)
        dc.SetBrush(wx.Brush(color))
        dc.SetPen(wx.Pen(wx.Colour(40, 40, 40), 1))
        dc.DrawRectangle(1, 1, max(1, w - 2), max(1, h - 2))


class ObsyFrameClass(wx.Frame):
    # >>> constantes para el pulso de la Raspi (GPIO3)
    RASPI_KEY = "RasPi"

    def __init__(self, parent=None, title="Obsy Control"):
        super().__init__(parent, title=title, size=(430, 560))

        self.panel = wx.Panel(self)
        self.device_leds = {}

        root = wx.BoxSizer(wx.VERTICAL)

        devices_box = wx.StaticBoxSizer(wx.StaticBox(self.panel, label="Power relays"), wx.VERTICAL)
        devices_grid = wx.FlexGridSizer(rows=0, cols=2, vgap=8, hgap=12)
        devices_grid.AddGrowableCol(0, 1)

        self._add_device_row(devices_grid, "12 V", "Power Obsy")
        self._add_device_row(devices_grid, "mount", "Montura AVX")
        self._add_device_row(devices_grid, "powerbox", "Powerbox")

        devices_box.Add(devices_grid, 0, wx.EXPAND | wx.ALL, 8)
        root.Add(devices_box, 0, wx.EXPAND | wx.ALL, 8)

        raspi_box = wx.StaticBoxSizer(wx.StaticBox(self.panel, label="RasPi"), wx.VERTICAL)
        raspi_grid = wx.FlexGridSizer(rows=0, cols=3, vgap=8, hgap=12)
        raspi_grid.AddGrowableCol(2, 1)

        lbl_raspi = wx.StaticText(self.panel, label="RasPi 5 V")
        self.raspi_led = LedButton(self.panel)
        self.raspi_status = wx.StaticText(self.panel, label="")
        raspi_grid.Add(lbl_raspi, 0, wx.ALIGN_CENTER_VERTICAL)
        raspi_grid.Add(self.raspi_led, 0, wx.ALIGN_CENTER_VERTICAL)
        raspi_grid.Add(self.raspi_status, 0, wx.ALIGN_CENTER_VERTICAL | wx.EXPAND)
        raspi_box.Add(raspi_grid, 0, wx.EXPAND | wx.ALL, 8)

        raspi_buttons = wx.BoxSizer(wx.HORIZONTAL)
        self.btn_raspi_shutdown = wx.Button(self.panel, label="Shutdown RasPi")
        raspi_buttons.Add(self.btn_raspi_shutdown, 1)
        raspi_box.Add(raspi_buttons, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        root.Add(raspi_box, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        mele_box = wx.StaticBoxSizer(wx.StaticBox(self.panel, label="MeLE"), wx.VERTICAL)
        mele_grid = wx.FlexGridSizer(rows=0, cols=3, vgap=8, hgap=12)
        mele_grid.AddGrowableCol(2, 1)

        lbl_mele = wx.StaticText(self.panel, label="MeLE 12 V")
        self.mele_led = LedButton(self.panel)
        self.mele_status = wx.StaticText(self.panel, label="")
        mele_grid.Add(lbl_mele, 0, wx.ALIGN_CENTER_VERTICAL)
        mele_grid.Add(self.mele_led, 0, wx.ALIGN_CENTER_VERTICAL)
        mele_grid.Add(self.mele_status, 0, wx.ALIGN_CENTER_VERTICAL | wx.EXPAND)

        mele_box.Add(mele_grid, 0, wx.EXPAND | wx.ALL, 8)

        mele_buttons = wx.BoxSizer(wx.HORIZONTAL)
        self.btn_mele_shutdown = wx.Button(self.panel, label="Shutdown MeLE")
        mele_buttons.Add(self.btn_mele_shutdown, 1)
        mele_box.Add(mele_buttons, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        root.Add(mele_box, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        remote_box = wx.StaticBoxSizer(wx.StaticBox(self.panel, label="Remote access"), wx.VERTICAL)
        remote_buttons = wx.BoxSizer(wx.HORIZONTAL)
        self.btn_connect_raspi_vnc = wx.Button(self.panel, label="Connect RasPi VNC")
        self.btn_connect_mele_rdp = wx.Button(self.panel, label="Connect MeLE RDP")
        remote_buttons.Add(self.btn_connect_raspi_vnc, 1, wx.RIGHT, 5)
        remote_buttons.Add(self.btn_connect_mele_rdp, 1, wx.LEFT, 5)
        remote_box.Add(remote_buttons, 0, wx.EXPAND | wx.ALL, 8)
        root.Add(remote_box, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        bottom = wx.BoxSizer(wx.HORIZONTAL)
        self.btn_refresh = wx.Button(self.panel, label="Refresh")
        self.btn_shutdown_all = wx.Button(self.panel, label="Shutdown All")
        bottom.Add(self.btn_refresh, 1, wx.RIGHT, 5)
        bottom.Add(self.btn_shutdown_all, 1, wx.LEFT, 5)
        root.Add(bottom, 0, wx.EXPAND | wx.ALL, 8)

        self.panel.SetSizer(root)
        root.Fit(self)
        self.Centre()

    def _add_device_row(self, grid, key, label):
        lbl = wx.StaticText(self.panel, label=label)
        led = LedButton(self.panel)
        grid.Add(lbl, 0, wx.ALIGN_CENTER_VERTICAL | wx.EXPAND)
        grid.Add(led, 0, wx.ALIGN_CENTER_VERTICAL)
        self.device_leds[key] = led
