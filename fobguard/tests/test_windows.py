"""Windows support, tested on any OS (platform-specific calls are faked)."""
import subprocess

from anankos_fobguard.config import Config, MonitorConfig, load_config
from anankos_fobguard.doctor import Doctor
from anankos_fobguard.hardware import DeviceInfo, parse_windows_pnp
from anankos_fobguard.paths import load_env_file

PNP = r'''[{"DeviceID":"USB\\VID_0BDA&PID_2838\\00000001","Name":"Bulk-In, Interface","Service":"usbccgp","Parent":"USB\\ROOT_HUB30\\4&1"},
{"DeviceID":"USB\\VID_0BDA&PID_2838&MI_00\\6&2A1B3C4D&0&0000","Name":"Bulk-In, Interface (Interface 0)","Service":"WinUSB","Parent":"USB\\VID_0BDA&PID_2838\\00000001"},
{"DeviceID":"USB\\VID_0BDA&PID_2838&MI_01\\6&2A1B3C4D&0&0001","Name":"Bulk-In, Interface (Interface 1)","Service":null,"Parent":"USB\\VID_0BDA&PID_2838\\00000001"},
{"DeviceID":"USB\\VID_0BDA&PID_2838\\00000002","Name":"RTL2832UUSB","Service":"RTL2832UUSB","Parent":"USB\\ROOT_HUB30\\4&1"},
{"DeviceID":"USB\\VID_03EB&PID_800C\\AIRSPYHF1","Name":"AIRSPY HF+","Service":"WinUSB","Parent":"USB\\ROOT_HUB30\\4&1"},
{"DeviceID":"USB\\VID_046D&PID_C52B\\5&1","Name":"Mouse","Service":"HidUsb","Parent":"x"}]'''


def test_windows_pnp_detection_groups_interfaces_and_reads_driver():
    devs = {d.serial: d for d in parse_windows_pnp(PNP)}
    assert set(devs) == {"00000001", "00000002", "AIRSPYHF1"}          # mouse ignored, interfaces merged
    assert devs["00000001"].accessible and devs["00000001"].win_driver == "WinUSB"   # Zadig done (interface 0)
    assert not devs["00000002"].accessible and devs["00000002"].win_driver == "RTL2832UUSB"
    assert devs["AIRSPYHF1"].driver == "airspyhf" and devs["AIRSPYHF1"].accessible
    assert parse_windows_pnp("") == [] and parse_windows_pnp("not json") == []
    one = parse_windows_pnp('{"DeviceID":"USB\\\\VID_0BDA&PID_2838\\\\X1","Service":"WinUSB"}')  # single object
    assert one[0].serial == "X1" and one[0].accessible


def fake_windows(argv, timeout=600):
    if argv[0] == "w32tm":
        return subprocess.CompletedProcess(argv, 0, "Source: time.windows.com,0x9\n", "")
    if argv[0] == "netsh":
        return subprocess.CompletedProcess(argv, 1, "No rules match the specified criteria.", "")
    return subprocess.CompletedProcess(argv, 0, "", "")


def test_windows_doctor_plan(monkeypatch):
    import anankos_fobguard.doctor as dm
    monkeypatch.setattr(dm, "_importable", lambda m: (m == "numpy", "ImportError"))
    cfg = Config()
    cfg.monitors = [MonitorConfig(name="lot-315", source="rtlsdr", device="0")]
    cfg.dashboard.bind = "0.0.0.0"
    devs = [DeviceInfo("RTL2832U (RTL-SDR)", "rtlsdr", "soapy-rtlsdr", "0bda", "2838", "00000002",
                       accessible=False, win_driver="RTL2832UUSB")]
    d = Doctor(cfg, runner=fake_windows, which=lambda n: None, devices=devs, system="Windows")
    checks = {c.id: c for c in d.checks()}
    # whole RTL-SDR stack comes from pip on Windows (pyrtlsdrlib bundles the DLL)
    assert checks["pyrtlsdr"].fix.commands[0][-2:] == ["pyrtlsdr>=0.3,<0.4", "pyrtlsdrlib>=0.0.7"]
    assert checks["tzdata"].status == "missing"
    # the TV-tuner driver can't be swapped silently: clear Zadig steps instead
    z = checks["usb-driver-00000002"]
    assert z.status == "manual" and "Zadig" in z.detail and "0BDA 2838" in z.detail and "RTL2832UUSB" in z.detail
    assert checks["clock"].status == "ok"
    fw = checks["firewall"]
    assert fw.status == "missing" and "profile=private,domain" in fw.fix.commands[0]
    # no Linux-only checks on Windows
    assert not {"librtlsdr", "dvb-driver", "usb-permissions", "rtl-sdr-tools"} & set(checks)


def test_env_file_loading(tmp_path, monkeypatch):
    p = tmp_path / "env"
    p.write_text("\ufeff# comment\nFOBGUARD_X_TOKEN=abc=def\nFOBGUARD_Y=\"quoted\"\n\nbad line\n", encoding="utf-8")
    monkeypatch.delenv("FOBGUARD_X_TOKEN", raising=False)
    monkeypatch.setenv("FOBGUARD_Y", "already-set")
    assert load_env_file(p) == 1
    import os
    assert os.environ["FOBGUARD_X_TOKEN"] == "abc=def"
    assert os.environ["FOBGUARD_Y"] == "already-set"          # never overrides the real environment
    assert load_env_file(tmp_path / "missing") == 0


def test_config_saved_by_notepad_with_bom(tmp_path):
    p = tmp_path / "config.toml"
    p.write_text('\ufeff[site]\nname = "Café Motors – Main Lot"\n', encoding="utf-8")
    assert load_config(p).site.name == "Café Motors – Main Lot"


def test_init_config_uses_programdata_on_windows(tmp_path, monkeypatch):
    import anankos_fobguard.cli as cli
    from pathlib import PureWindowsPath
    monkeypatch.setattr(cli, "IS_WINDOWS", True)
    monkeypatch.setattr(cli, "data_dir", lambda: PureWindowsPath(r"C:\ProgramData\Anankos\FobGuard\data"))
    out = tmp_path / "config.toml"
    assert cli.main(["init-config", str(out)]) == 0
    text = out.read_text(encoding="utf-8")
    assert 'path = "C:/ProgramData/Anankos/FobGuard/data/fobguard.db"' in text
    assert "/var/lib" not in text
    assert load_config(out).storage_path == "C:/ProgramData/Anankos/FobGuard/data/fobguard.db"
