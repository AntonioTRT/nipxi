"""
Pre-flight configuration/device validation shared by every entry point
(test.py today, the guided main.py flow later). Offline: no hardware
communication.

Moved from test.py (P0 extraction, no behavior change): the bodies of
test_configuration()/test_device_validation()/preflight_check(), renamed
config_validation_results()/device_validation_results()/run_preflight().
test.py keeps thin functions under the ORIGINAL names (tests patch them), so
its behavior and patch points are unchanged.
"""

from config import devices as dev_cfg
from config.settings import Settings
from test_control.check_result import Status
from test_control.check_result import ok as _ok, warn as _warn, fail as _fail
from utils import menu_status as _menu_status


def config_validation_results():
    """
    Validate config/settings.py and config/devices.py.
    Also runs utils/validators.validate_settings() against real config.
    No hardware communication -- safe offline.
    """
    results = []

    # PXI resource strings are validated below, from config/devices.py
    # (SMU_ASSIGNMENTS/DAQ_CONFIG/DMM_CONFIG) -- that is their single source
    # of truth; config/settings.py no longer duplicates them (see the
    # "SMU / DAQ / DMM configs" block further down).

    # -- Relay COM port --------------------------------------------------------
    ref = "config/settings.py -> RELAY_COM_PORT"
    if not Settings.RELAY_COM_PORT:
        results.append(_fail("Configuration", "RELAY_COM_PORT", ref, "Empty"))
    elif not Settings.RELAY_COM_PORT.startswith("COM"):
        results.append(_warn("Configuration", "RELAY_COM_PORT", ref,
                              f"'{Settings.RELAY_COM_PORT}' may not be a valid COM port"))
    else:
        results.append(_ok("Configuration", "RELAY_COM_PORT", ref, Settings.RELAY_COM_PORT))

    # -- Battery position ownership --------------------------------------------
    ref = "config/devices.py -> BATTERY_GROUPS[...]['positions']"
    required = ["relay_address", "daq_voltage_ch", "daq_current_ch",
                "daq_ntc_ch", "fuse_rating_a"]
    broken = False
    total = 0
    for group, grp in dev_cfg.BATTERY_GROUPS.items():
        for pos, ch in grp.get("positions", {}).items():
            total += 1
            missing = [k for k in required if k not in ch]
            if missing:
                results.append(_fail("Configuration", f"{group}_POS{pos}", ref,
                                     f"Missing keys: {missing}"))
                broken = True
    if not broken:
        results.append(_ok("Configuration", "BATTERY_GROUPS positions", ref,
                           f"{total} position(s) defined across {len(dev_cfg.BATTERY_GROUPS)} groups"))

    # -- SMU / DAQ / DMM configs (config/devices.py is the single source of
    #    truth for these VISA resource strings -- config/settings.py does
    #    not duplicate them) --------------------------------------------------
    for name, cfg in [("SMU_ASSIGNMENTS", next(iter(dev_cfg.SMU_ASSIGNMENTS.values()), {})),
                      ("DAQ_CONFIG",      dev_cfg.DAQ_CONFIG),
                      ("DMM_CONFIG",      dev_cfg.DMM_CONFIG)]:
        ref = f"config/devices.py -> {name}"
        res = cfg.get("resource")
        if not res:
            results.append(_fail("Configuration", name, ref, "Missing 'resource' key"))
        elif not res.startswith("PXI"):
            results.append(_warn("Configuration", name, ref,
                                 f"'{res}' does not look like a PXI resource string"))
        else:
            results.append(_ok("Configuration", name, ref,
                               f"{res} / {cfg.get('model', '?')}"))

    # -- Value sanity via validate_settings() ---------------------------------
    ref = "utils/validators.validate_settings()"
    try:
        from utils.validators import validate_settings
        validate_settings(Settings)
        results.append(_ok("Configuration", "validate_settings", ref, "All checks passed"))
    except Exception as e:
        results.append(_fail("Configuration", "validate_settings", ref, str(e)))

    # -- Voltage / current cross-checks ---------------------------------------
    ref = "config/settings.py -> limits"
    if Settings.CHARGE_VOLTAGE_V > Settings.BAT_VOLTAGE_MAX:
        results.append(_warn("Configuration", "Charge Voltage", ref,
                             f"CHARGE_VOLTAGE_V ({Settings.CHARGE_VOLTAGE_V}) > MAX ({Settings.BAT_VOLTAGE_MAX})"))
    else:
        results.append(_ok("Configuration", "Charge Voltage", ref,
                           f"{Settings.CHARGE_VOLTAGE_V} V <= {Settings.BAT_VOLTAGE_MAX} V"))

    # DISCHARGE_CUTOFF_V is a discharge TARGET (cycle objective), not the
    # safety floor -- BAT_VOLTAGE_MIN is. It is expected and fine for the
    # target to sit below the global floor; DischargeSequence.run() (and,
    # for group-based test_setpoints, the Safety Monitor Simulator's own
    # _discharge_phase_steps()) clamps the effective cutoff to
    # max(target, floor) so the safety limit always wins regardless. See
    # docs/architecture.md Section 30 "Discharge Cutoff Policy" -- this is
    # informational, not a misconfiguration.
    if Settings.DISCHARGE_CUTOFF_V < Settings.BAT_VOLTAGE_MIN:
        results.append(_ok("Configuration", "Discharge Cutoff", ref,
                           f"Target {Settings.DISCHARGE_CUTOFF_V} V < floor "
                           f"{Settings.BAT_VOLTAGE_MIN} V -- floor takes priority "
                           "(effective cutoff clamped to the floor by design)"))
    else:
        results.append(_ok("Configuration", "Discharge Cutoff", ref,
                           f"{Settings.DISCHARGE_CUTOFF_V} V"))

    return results


def device_validation_results():
    """
    Startup device validation (utils/device_validator.py): every configured
    device in config/devices.py can be instantiated, required fields are
    present, no duplicate names/VISA resources/IP addresses/COM ports/relay
    identifiers exist, relay count is consistent (num_channels ==
    channel_count == Settings.RELAY_COUNT), and every relay 'type' is
    registered in RelayFactory.

    Construction only -- no connect() is called, no hardware communication
    is attempted. This runs first in preflight_check(), before the menu (and
    therefore before Hardware Discovery or any other test) is shown.
    """
    from utils.device_validator import validate_devices
    ref = "utils/device_validator.py -> validate_devices(config.devices)"
    errors = validate_devices(dev_cfg)
    if not errors:
        return [_ok("Device Validation", "config/devices.py", ref,
                    "All configured devices passed startup validation")]
    return [_fail("Device Validation", "config/devices.py", ref, e) for e in errors]


#: Operator-facing area names for run_preflight()'s status lines, keyed by
#: TestResult.module. Any other module is shown under its own name.
PREFLIGHT_LABELS = {"Configuration": "Configuration", "Device Validation": "Devices"}


def run_preflight(results):
    """
    Runs before the menu is shown: renders one status line per validation area from
    `results` (Settings-level validation PLUS device-level validation, both run before
    any hardware communication) and returns (results, ok). The CALLER supplies the
    results (test.py::preflight_check() builds them from its own test_configuration()/
    test_device_validation(), which tests patch).
    """

    # One status line per validation area (OK / WARNING / FAIL, only the word
    # colored), followed by the non-PASS details of that area.
    by_module = {}
    for r in results:
        by_module.setdefault(r.module, []).append(r)
    for module, group in by_module.items():
        label = PREFLIGHT_LABELS.get(module, module)
        group_failures = [r for r in group if r.status == Status.FAIL]
        group_warnings = [r for r in group if r.status == Status.WARNING]
        if group_failures:
            word, status = "FAIL", _menu_status.FAILED
        elif group_warnings:
            word, status = "WARNING", _menu_status.PARTIAL
        else:
            word, status = "OK", _menu_status.VERIFIED
        print(_menu_status.status_line(label, word, status))
        for r in group_failures + group_warnings:
            tag = "FAIL" if r.status == Status.FAIL else "WARN"
            print(f"    {_menu_status.style(f'[{tag}]', _menu_status.result_style(r.status))} "
                  f"{r.device}: {r.details.splitlines()[0]}")

    failures = [r for r in results if r.status == Status.FAIL]
    return results, len(failures) == 0


def collect_preflight():
    """
    Same checks as run_preflight(config_validation_results() + device_validation_results())
    but SILENT: returns (results, ok) without printing, for entry points that render the
    outcome themselves (the guided main.py flow).
    """
    results = config_validation_results() + device_validation_results()
    return results, not any(r.status == Status.FAIL for r in results)
