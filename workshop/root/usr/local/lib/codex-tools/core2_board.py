"""Identify a 16 MB original Core2 through the ESP32 RAM loader without writing flash."""
from contextlib import contextmanager
import time


def require(ok, message):
    if not ok:
        raise ValueError(message)


class BoardBus:
    """Open-drain I2C through the original ESP32 loader's GPIO register commands.

    These addresses and pin mux fields come from ESP-IDF's esp32 gpio_reg.h
    and io_mux_reg.h. A released pin uses the board pull-up. No command drives
    SCL or SDA high, writes peripheral configuration, or changes the flash.
    """
    GPIO = 0x3ff44000
    SDA = 1 << 21
    SCL = 1 << 22
    PINS = SDA | SCL
    MUX = (0x3ff4907c, 0x3ff49080)
    ROUTE = (GPIO+0x584, GPIO+0x588)
    PINCFG = (GPIO+0xdc, GPIO+0xe0)

    def __init__(self, esp):
        self.esp = esp

    def release(self, mask):
        self.esp.write_reg(self.GPIO+0x28, mask)

    def low(self, mask):
        self.esp.write_reg(self.GPIO+0x24, mask)

    def sample(self, mask):
        return bool(self.esp.read_reg(self.GPIO+0x3c) & mask)

    @contextmanager
    def connected(self):
        esp = self.esp
        pins = (*self.MUX, *self.ROUTE, *self.PINCFG)
        saved = {reg:esp.read_reg(reg) for reg in pins}
        enabled = esp.read_reg(self.GPIO+0x20) & self.PINS
        output = esp.read_reg(self.GPIO+4) & self.PINS
        try:
            self.release(self.PINS)
            esp.write_reg(self.GPIO+0x0c,self.PINS)
            for reg in self.ROUTE:
                esp.write_reg(reg,0x500)  # Software GPIO signal, output enable from GPIO_ENABLE.
            for reg in self.PINCFG:
                esp.write_reg(reg,saved[reg] | 4)  # Open-drain pad.
            for reg in self.MUX:
                esp.write_reg(reg,(saved[reg] & ~0x7380) | 0x2300)  # GPIO function 2, input, pull-up.
            require(self.sample(self.SDA) and self.sample(self.SCL), 'Wake your little handheld and reconnect its data cable.')
            yield self
        finally:
            self.release(self.PINS)
            esp.write_reg(self.GPIO+0x08,output)
            for reg, value in saved.items():
                esp.write_reg(reg,value)
            self.low(enabled)

    def clock_high(self):
        self.release(self.SCL)
        deadline = time.monotonic()+.15
        while not self.sample(self.SCL):
            require(time.monotonic() < deadline, 'The handheld did not answer its board check. Reconnect and try again.')

    def start(self):
        self.release(self.SDA)
        self.clock_high()
        self.low(self.SDA)
        self.low(self.SCL)

    def stop(self):
        self.low(self.SDA)
        self.clock_high()
        self.release(self.SDA)

    def write_byte(self, value):
        for shift in range(7,-1,-1):
            (self.release if value & (1 << shift) else self.low)(self.SDA)
            self.clock_high()
            self.low(self.SCL)
        self.release(self.SDA)
        self.clock_high()
        acknowledged = not self.sample(self.SDA)
        self.low(self.SCL)
        return acknowledged

    def register(self, address, register):
        self.start()
        try:
            if not self.write_byte(address << 1) or not self.write_byte(register):
                return None
            self.start()
            if not self.write_byte((address << 1) | 1):
                return None
            value = 0
            self.release(self.SDA)
            for _ in range(8):
                self.clock_high()
                value = (value << 1) | self.sample(self.SDA)
                self.low(self.SCL)
            self.clock_high()  # NACK the last byte with SDA released.
            self.low(self.SCL)
            return value
        finally:
            self.stop()


def confirm_board(bus):
    # M5Unified's AXP192/AXP2101 chip IDs, original Core2 RTC, and M5GFX's
    # Core2 touch vendor/panel FW revisions. M5GFX distinguishes Tough at 0x2e.
    require(bus.register(0x34,0x03) in (0x03,0x4a)
            and bus.register(0x51,0x00) is not None
            and bus.register(0x2e,0x00) is None
            and bus.register(0x38,0xa8) == 0x11
            and (bus.register(0x38,0xa6) in (0x10,0x12) or bus.register(0x38,0xa3) == 0x64),
            'I could not identify this Core2. Turn on the little handheld, tap its screen and try again.')


def check_chip(esp):
    require(esp.CHIP_NAME == 'ESP32', 'This game needs the original M5Stack Core2.')
    require(not esp.secure_download_mode and not esp.get_secure_boot_enabled() and not esp.get_flash_encryption_enabled(),
            'This handheld uses protected software. Ask your instructor for help.')
    # The original ESP32 ROM does not attach SPI flash on every cold start.
    # esptool caches its first flash ID and shares the cache with the RAM stub.
    if not esp.IS_STUB:
        clk, q, d, hd, cs = esp.get_chip_spi_pads()
        esp.flash_spi_attach((hd << 24) | (cs << 18) | (d << 12) | (q << 6) | clk)
    require((esp.flash_id() >> 16) == 0x18, 'This game needs the 16 MB Core2.')
    return bytes(esp.read_mac())
