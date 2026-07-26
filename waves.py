# waves.py
# codigo de chatGPT Noviembre 2025

import logging
from pymodbus.client import ModbusTcpClient

logger = logging.getLogger("obsy.waves")

class WaveshareRelay:
    """
    Control sencillo de un Waveshare Modbus PoE ETH Relay en modo Modbus TCP.
    Asume que los relés están mapeados como coils 0..N-1.
    """

    def __init__(self, host: str, port: int = 502, unit_id: int = 1,
                 timeout: float = 3.0):
        self.host = host
        self.port = port
        self.unit_id = unit_id
        self.client = ModbusTcpClient(host=self.host, port=self.port,
                                      timeout=timeout)

    def connect(self):
        if not self.client.connect():
            logger.error("No se pudo conectar al Waveshare %s:%d", self.host,
                         self.port)
            raise ConnectionError(
                f"No se pudo conectar al Waveshare {self.host}:{self.port}"
            )
        logger.info("Conectado a Waveshare %s:%d", self.host, self.port)

    def close(self):
        self.client.close()

    def _addr(self, channel: int) -> int:
        """
        Canales humanos 1..N → coils 0..N-1.
        """
        if channel < 1:
            raise ValueError("El canal debe ser >= 1")
        return channel - 1

    def set(self, channel: int, state: bool):
        addr = self._addr(channel)
        rq = self.client.write_coil(addr, state, device_id=self.unit_id)
        if rq.isError():
            raise IOError(f"Error escribiendo canal {channel}: {rq}")

    def on(self, channel: int):
        self.set(channel, True)

    def off(self, channel: int):
        self.set(channel, False)

    def read(self, channel: int) -> bool:
        addr = self._addr(channel)
        rr = self.client.read_coils(addr, count=1, device_id=self.unit_id)
        if rr.isError():
            raise IOError(f"Error leyendo canal {channel}: {rr}")
        # rr.bits puede tener más de un bit; usamos el primero
        return bool(rr.bits[0])

    def read_all(self, count: int = 8):
        rr = self.client.read_coils(0, count=count, device_id=self.unit_id)
        if rr.isError():
            raise IOError(f"Error leyendo estado: {rr}")
        return [bool(b) for b in rr.bits[:count]]
