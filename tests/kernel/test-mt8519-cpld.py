#!/usr/bin/env python3
"""Run the Cannoli CPLD driver through probe, IRQ work and devres teardown.

After applying the kernel patches, run on your computer with a host C compiler:
    python3 tests/kernel/test-mt8519-cpld.py [path/to/linux]
No hardware is required.
"""
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile

root = Path(sys.argv[1] if len(sys.argv) > 1 else "build/linux")
source = (root / "drivers/gpio/gpio-amzncpld.c").read_text()
bindings = (root / "include/dt-bindings/gpio/amzncpld-gpio.h").read_text()
defines = [line for line in bindings.splitlines() if line.startswith("#define AMZ_CPLD_GPIO")]
start = source.index("#define AMZ_CPLD_INTERRUPT_POLLING_INTERVAL_MS")
end = source.index("#ifdef CONFIG_PM_SLEEP", start)

with tempfile.TemporaryDirectory() as tmp:
    driver = Path(tmp) / "driver.h"
    driver.write_text("\n".join(defines) + "\n" + source[start:end])
    fixture = Path(__file__).with_name("mt8519-cpld.c")
    exe = Path(tmp) / "cpld"
    cc = shlex.split(os.getenv("HOSTCC", os.getenv("CC", "cc")))
    subprocess.run([*cc, "-std=gnu11", "-Wall", "-Werror", "-I", tmp, fixture, "-o", exe],
                   check=True)
    sys.exit(subprocess.run([exe], timeout=5).returncode)
