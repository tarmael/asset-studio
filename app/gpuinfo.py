"""Find the GPU and read its sensors, whichever family it is.

  amd     a discrete Radeon (sysfs: busy %, VRAM, edge/hotspot temp, clock, power, fan; fan is settable
          when the card's sysfs folder is mounted writable)
  amd-apu an AMD APU such as Strix Halo (Ryzen AI Max): same sysfs, but memory is shared system RAM
          (reported as GTT) and there is no fan of its own to control
  nvidia  read through nvidia-smi; the fan is reported but not set (Linux needs a running X server
          and Coolbits for that)
  none    no GPU found; everything still runs, just on the CPU

The AMD card's sysfs folder is looked for at $GPU_SYSFS (the compose file mounts it at /gpu), then in
/sys/class/drm/card*/device. Also: host CPU and RAM use, from /proc (containers see the host's).
"""
import glob, os, shutil, subprocess, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))     # (also imported from scripts/)
import plat

AMD_VENDOR = "0x1002"
# PCI device ids -> names, for cards whose driver doesn't expose product_name
AMD_NAMES = {"0x7340": "Radeon RX 5500 XT / 5500 (Navi 14, gfx1012)", "0x731f": "Radeon RX 5700 / 5700 XT (Navi 10)",
             "0x73bf": "Radeon RX 6800 / 6900 (Navi 21)", "0x73df": "Radeon RX 6700 XT (Navi 22)",
             "0x73ff": "Radeon RX 6600 (Navi 23)", "0x744c": "Radeon RX 7900 (Navi 31)", "0x7480": "Radeon RX 7600 (Navi 33)",
             "0x7550": "Radeon RX 9070 (Navi 48)", "0x1586": "Radeon 8060S (Strix Halo, gfx1151)",
             "0x150e": "Radeon 890M (Strix Point)"}


def _rd(path, default=None):
    try:
        return open(path).read().strip()
    except OSError:
        return default


def _int(path, default=None):
    v = _rd(path)
    try:
        return int(v) if v is not None else default
    except ValueError:
        return default


def windows_cards():
    """[(name, bytes of its own memory)] from the display adapters' registry keys."""
    import winreg
    out, top = [], r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
    try: root = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, top)
    except OSError: return out
    for i in range(winreg.QueryInfoKey(root)[0]):
        try:
            with winreg.OpenKey(root, winreg.EnumKey(root, i)) as k:
                name = winreg.QueryValueEx(k, "DriverDesc")[0]
                try: size = winreg.QueryValueEx(k, "HardwareInformation.qwMemorySize")[0]
                except OSError: size = 0
                if not any(x in name.lower() for x in ("basic", "remote", "virtual", "parsec")): out.append((name, int.from_bytes(size, "little") if isinstance(size, bytes) else int(size)))
        except OSError: pass
    return out


class GPU:
    family, name, dev, hw = "none", "no GPU found", None, None

    def __init__(self, sysfs="/gpu"):
        if shutil.which("nvidia-smi") and self._nv_query("name"):
            self.family = "nvidia"
            self.name = self._nv_query("name")[0]
            return
        if plat.WIN: return self._windows()
        for d in [sysfs] + sorted(glob.glob("/sys/class/drm/card*/device")):
            if _rd(os.path.join(d, "vendor")) == AMD_VENDOR and os.path.exists(os.path.join(d, "gpu_busy_percent")):
                self.dev = d
                break
        if not self.dev:
            return
        hw = glob.glob(os.path.join(self.dev, "hwmon", "hwmon*"))
        self.hw = hw[0] if hw else None
        vram = _int(os.path.join(self.dev, "mem_info_vram_total"), 0)
        # APUs carve out a small VRAM slice (often 512 MB) and use system RAM through GTT;
        # they also have no pwm fan control of their own
        apu = vram < 2 * 2**30 or not (self.hw and os.path.exists(os.path.join(self.hw, "pwm1")))
        self.family = "amd-apu" if apu else "amd"
        dev_id = _rd(os.path.join(self.dev, "device"), "?")
        self.name = _rd(os.path.join(self.dev, "product_name")) or AMD_NAMES.get(dev_id) or \
            f"AMD {'APU' if apu else 'GPU'} {dev_id}"

    # ---------------------------------------------------------------- Windows, other than NVIDIA
    vram = None
    def _windows(self):
        """Name and memory of the largest card from the registry; Windows has no simple way to read its load or temperature."""
        for name, size in sorted(windows_cards(), key=lambda c: c[1]):
            n = name.lower(); amd = "amd" in n or "radeon" in n
            apu = amd and size < 2 * 2**30 or any(x in n for x in ("8050s", "8060s", "890m", "880m"))
            self.name, self.family, self.vram = name, "amd-apu" if apu else "amd" if amd else "other", size + (plat.memory()[0] // 2 if apu else 0)

    # ---------------------------------------------------------------- nvidia
    @staticmethod
    def _nv_query(fields):
        try:
            out = subprocess.run(["nvidia-smi", f"--query-gpu={fields}", "--format=csv,noheader,nounits", "-i", "0"],
                                 capture_output=True, text=True, timeout=5).stdout.strip()
            return [x.strip() for x in out.split(",")] if out else None
        except (OSError, subprocess.SubprocessError):
            return None

    # ---------------------------------------------------------------- common
    @property
    def fan_controllable(self):
        if self.family != "amd" or not self.hw: return False
        p = os.path.join(self.hw, "pwm1_enable")
        return os.path.exists(p) and os.access(p, os.W_OK)

    def set_fan(self, percent):
        """percent None = back to the card's automatic curve. Returns an error string or None."""
        if not self.fan_controllable: return "fan control not available on this GPU"
        try:
            if percent is None:
                open(os.path.join(self.hw, "pwm1_enable"), "w").write("2")
            else:
                mx = _int(os.path.join(self.hw, "pwm1_max"), 255)
                open(os.path.join(self.hw, "pwm1_enable"), "w").write("1")
                open(os.path.join(self.hw, "pwm1"), "w").write(str(round(mx * max(0, min(100, percent)) / 100)))
        except OSError as e:
            return str(e)

    def stats(self):
        out = {"family": self.family, "name": self.name, "fan_control": self.fan_controllable}
        if self.family == "nvidia":
            q = self._nv_query("utilization.gpu,memory.used,memory.total,temperature.gpu,clocks.sm,power.draw,fan.speed")
            if q:
                num = lambda v: float(v) if v.replace(".", "", 1).isdigit() else None
                busy, used, total, temp, clk, pw, fan = map(num, q)
                out.update(busy=busy, vram_gb=round(used / 1024, 2) if used else None,
                           vram_total_gb=round(total / 1024, 2) if total else None,
                           edge_c=temp, clock_mhz=clk, power_w=pw, fan_pwm_percent=fan, fan_mode="auto")
            return out
        if not self.dev:
            if self.vram: out["vram_total_gb"] = round(self.vram / 2**30, 2)
            return out
        d, h = self.dev, self.hw
        out["busy"] = _int(os.path.join(d, "gpu_busy_percent"))
        mem = "gtt" if self.family == "amd-apu" else "vram"     # APU: the shared-RAM pool is what fills up
        used, total = _int(os.path.join(d, f"mem_info_{mem}_used")), _int(os.path.join(d, f"mem_info_{mem}_total"))
        if used is not None and total:
            out.update(vram_gb=round(used / 2**30, 2), vram_total_gb=round(total / 2**30, 2), mem_kind=mem.upper())
        if h:
            for t in sorted(glob.glob(os.path.join(h, "temp*_input"))):
                label = _rd(t.replace("_input", "_label"), "edge")
                key = {"edge": "edge_c", "junction": "hotspot_c", "mem": "mem_c"}.get(label)
                v = _int(t, 0) // 1000
                if key and key not in out and v > 0: out[key] = v       # 0 = sensor asleep / not present
            out["hotspot_crit_c"] = (_int(os.path.join(h, "temp2_crit"), 0) // 1000) or None
            f = _int(os.path.join(h, "freq1_input"))
            if f: out["clock_mhz"] = f // 1000000
            p = _int(os.path.join(h, "power1_average")) or _int(os.path.join(h, "power1_input"))
            if p: out["power_w"] = p // 1000000
            if os.path.exists(os.path.join(h, "pwm1")):
                out["fan_pwm_percent"] = round(100 * _int(os.path.join(h, "pwm1"), 0) / (_int(os.path.join(h, "pwm1_max"), 255) or 255))
                out["fan_mode"] = {"1": "manual", "2": "auto"}.get(_rd(os.path.join(h, "pwm1_enable")), "?")
        return out


# ---------------------------------------------------------------- host
_cpu_prev = [None]


def host_stats():
    out = {}
    try:
        idle, total = plat.cpu_times()
        if _cpu_prev[0]:
            di, dt = idle - _cpu_prev[0][0], total - _cpu_prev[0][1]
            if dt > 0: out["cpu"] = round(100 * (1 - di / dt))
        _cpu_prev[0] = (idle, total)
        out["cpus"] = os.cpu_count()
        ram, free = plat.memory()
        out["ram_total_gb"], out["ram_used_gb"] = round(ram / 2**30, 1), round((ram - free) / 2**30, 1)
    except (OSError, KeyError, ValueError):
        pass
    return out
