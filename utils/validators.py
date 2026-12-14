"""Input and configuration validation functions."""

from config import devices as dev_cfg
from config.settings import Settings
from config.system_mode import SystemMode, parse_system_mode
from utils.test_options import resolve_eoc_voltage_source, resolve_ntc_loss_policy
from utils.errors import (
    ConfigurationError,
    GroupConfigurationError,
    HardwareConfigurationError,
    ValidationError,
)


def validate_channel(channel: int, settings: Settings):
    if channel < 1 or channel > settings.BATTERY_POSITIONS:
        raise ValidationError(f"Channel {channel} out of range (1-{settings.BATTERY_POSITIONS})")


def validate_channels(channels: list, settings: Settings):
    for ch in channels:
        validate_channel(ch, settings)


def validate_voltage(voltage_v: float, settings: Settings):
    if not (settings.BAT_VOLTAGE_MIN <= voltage_v <= settings.BAT_VOLTAGE_MAX):
        raise ValidationError(
            f"Voltage {voltage_v:.3f} V out of range "
            f"[{settings.BAT_VOLTAGE_MIN}, {settings.BAT_VOLTAGE_MAX}]"
        )


def validate_current(current_a: float, settings: Settings):
    if abs(current_a) > settings.BAT_CURRENT_MAX:
        raise ValidationError(
            f"Current {current_a:.3f} A exceeds max {settings.BAT_CURRENT_MAX} A"
        )


def validate_settings(settings: Settings):
    """Sanity-check the whole settings object at startup. Raises ValidationError on failure."""
    parse_system_mode(settings.SYSTEM_MODE)  # raises ValidationError if not DEVELOPMENT/VALIDATION/PRODUCTION
    try:
        resolve_ntc_loss_policy({}, settings)
    except ValueError as e:
        raise ValidationError(str(e)) from e

    if settings.BATTERY_POSITIONS <= 0:
        raise ValidationError("BATTERY_POSITIONS must be > 0")
    if settings.BAT_VOLTAGE_MIN >= settings.BAT_VOLTAGE_MAX:
        raise ValidationError(
            f"BAT_VOLTAGE_MIN ({settings.BAT_VOLTAGE_MIN}) must be < "
            f"BAT_VOLTAGE_MAX ({settings.BAT_VOLTAGE_MAX})"
        )
    if settings.CHARGE_CURRENT_A <= 0:
        raise ValidationError(f"CHARGE_CURRENT_A must be > 0, got {settings.CHARGE_CURRENT_A}")
    if settings.DISCHARGE_CURRENT_A <= 0:
        raise ValidationError(f"DISCHARGE_CURRENT_A must be > 0, got {settings.DISCHARGE_CURRENT_A}")
    if settings.SAMPLE_RATE_HZ <= 0:
        raise ValidationError(f"SAMPLE_RATE_HZ must be > 0, got {settings.SAMPLE_RATE_HZ}")


_REQUIRED_TEST_SETPOINTS = (
    "charge_current_a", "charge_voltage_v", "discharge_current_a", "discharge_cutoff_v",
)

# See Stage 5 below and docs/architecture.md "Future Architecture:
# Configurable Charge Modes". _RECOGNIZED names the full vocabulary this
# validator will accept as a well-formed value; _IMPLEMENTED is the subset
# ChargeSequence actually knows how to run today. Enabling a new mode later
# is meant to be "move it from _RECOGNIZED-only into _IMPLEMENTED", not a
# rewrite of this validator.
_RECOGNIZED_CHARGE_MODES = ("CC_CV", "CV")
_IMPLEMENTED_CHARGE_MODES = ("CC_CV",)


def validate_group_test_config(group: str) -> dict:
    """
    Five-stage validation pipeline for a Charge/Discharge Battery request,
    run BEFORE any hardware is touched (no HardwareManager constructed, no
    relay closed, no PSU output enabled on any failure):

        Group Configuration -> Battery Limits Validation ->
        Hardware Capability Validation -> Timeout Override Validation ->
        Charge Mode Validation -> (caller proceeds to) Execution

    Battery type is NEVER an operator choice and never a second source of
    truth -- it is read here directly from config/devices.py
    BATTERY_GROUPS[group]["battery_type"], the group's own engineering
    declaration of what it is wired/qualified to test. There is no
    operator-supplied battery_type parameter to cross-check against (see
    docs/architecture.md "Battery Group Test Configuration Architecture" --
    an earlier revision of this function took battery_type as a parameter
    and cross-checked it against the group's declaration; that entire
    concept was removed, not just the check, once battery type stopped
    being operator input at all).

    Returns `{"battery_type": ..., "test_setpoints": ...}` once every
    stage passes -- the caller (test.py) uses `battery_type` to resolve
    `BATTERY_CONFIGS` and threads `test_setpoints` into ChargeSequence/
    DischargeSequence.run() unchanged. Raises, and never silently
    substitutes a safer value:

        GroupConfigurationError    -- group unknown, or a required hardware
                                       role/battery_type/test_setpoints is
                                       missing.
        ConfigurationError         -- a configured setpoint exceeds the
                                       group's own battery's safety limit
                                       (config/devices.py BATTERY_CONFIGS).
        HardwareConfigurationError -- a configured setpoint exceeds the
                                       capability of the SMU assigned to
                                       this group (PXI_SLOTS[...]
                                       ["max_current_a"]).
        GroupConfigurationError    -- (Stage 4) test_setpoints declares a
                                       charge_timeout_s/discharge_timeout_s
                                       validation override while
                                       Settings.SYSTEM_MODE is PRODUCTION.
        ConfigurationError         -- (Stage 4) a declared timeout override
                                       is not a positive number, or exceeds
                                       Settings.MAX_TIMEOUT_OVERRIDE_S.
        GroupConfigurationError    -- (Stage 5) test_setpoints["charge_mode"]
                                       is not a recognized value, or names a
                                       recognized-but-not-yet-implemented
                                       charging strategy (e.g. "CV" today).

    The returned `test_setpoints` is a shallow copy with `charge_mode`
    normalized to its default ("CC_CV") when absent -- the original
    config/devices.py::BATTERY_GROUPS[group]["test_setpoints"] dict is
    never mutated.

    See docs/architecture.md "Battery Group Test Configuration
    Architecture", "Configurable Validation Timeout", and "Future
    Architecture: Configurable Charge Modes" for the full design
    rationale.
    """
    # -- Stage 1: Group Configuration --------------------------------------
    if group not in dev_cfg.BATTERY_GROUPS:
        raise GroupConfigurationError(f"Unknown battery group {group!r}.")
    grp = dev_cfg.BATTERY_GROUPS[group]

    hw = dev_cfg.hardware_for_group(group)
    missing_roles = [role for role in ("relay_matrix", "smu", "dmm")
                      if hw[f"{role}_cfg"] is None]
    if missing_roles:
        raise GroupConfigurationError(
            f"Group {group!r} has no {', '.join(missing_roles)} assigned -- "
            f"see config/devices.py::BATTERY_GROUPS[{group!r}]."
        )

    battery_type = grp.get("battery_type")
    if battery_type is None:
        raise GroupConfigurationError(
            f"Group {group!r} has no battery_type configured -- "
            f"see config/devices.py::BATTERY_GROUPS[{group!r}]."
        )

    test_setpoints = grp.get("test_setpoints")
    if not test_setpoints or any(k not in test_setpoints for k in _REQUIRED_TEST_SETPOINTS):
        raise GroupConfigurationError(
            f"Group {group!r} is missing one or more required test_setpoints "
            f"{_REQUIRED_TEST_SETPOINTS} -- see config/devices.py::"
            f"BATTERY_GROUPS[{group!r}]."
        )

    # Optional decision-strategy keys (utils/test_options.py) -- unknown values are a
    # configuration error, never silently replaced by a default.
    try:
        resolve_eoc_voltage_source(test_setpoints)
        resolve_ntc_loss_policy(test_setpoints, Settings)
    except ValueError as e:
        raise GroupConfigurationError(f"Group {group!r}: test_setpoints: {e}") from e

    # -- Stage 2: Battery Limits Validation ---------------------------------
    # An unknown battery_type (e.g. a typo in BATTERY_GROUPS[group]
    # ["battery_type"]) must never reach a bare BATTERY_CONFIGS[battery_type]
    # KeyError -- that would be an uncaught, operator-unfriendly crash
    # instead of the same ConfigurationError/"no hardware activated" path
    # every other Stage 2 failure takes. See docs/architecture.md "Battery
    # Type Validation".
    if battery_type not in dev_cfg.BATTERY_CONFIGS:
        raise ConfigurationError(
            f"Group {group!r}: battery_type {battery_type!r} is not a known "
            f"BATTERY_CONFIGS entry -- see config/devices.py::BATTERY_GROUPS"
            f"[{group!r}] and config/devices.py::BATTERY_CONFIGS."
        )

    # BATTERY_CONFIGS values are ceilings/floors, never required operating
    # points -- a setpoint below the limit is always fine; a setpoint above
    # it is always a ConfigurationError, never silently clamped.
    battery_cfg = dev_cfg.BATTERY_CONFIGS[battery_type]

    if test_setpoints["charge_current_a"] > battery_cfg["max_charge_current_a"]:
        raise ConfigurationError(
            f"Group {group!r}: configured charge_current_a "
            f"({test_setpoints['charge_current_a']:.3f} A) exceeds {battery_type}'s "
            f"max_charge_current_a ({battery_cfg['max_charge_current_a']:.3f} A)."
        )
    if test_setpoints["charge_voltage_v"] > battery_cfg["voltage_max_v"]:
        raise ConfigurationError(
            f"Group {group!r}: configured charge_voltage_v "
            f"({test_setpoints['charge_voltage_v']:.3f} V) exceeds {battery_type}'s "
            f"voltage_max_v ({battery_cfg['voltage_max_v']:.3f} V)."
        )
    if test_setpoints["discharge_current_a"] > battery_cfg["max_discharge_current_a"]:
        raise ConfigurationError(
            f"Group {group!r}: configured discharge_current_a "
            f"({test_setpoints['discharge_current_a']:.3f} A) exceeds {battery_type}'s "
            f"max_discharge_current_a ({battery_cfg['max_discharge_current_a']:.3f} A)."
        )
    if test_setpoints["discharge_cutoff_v"] < battery_cfg["voltage_min_v"]:
        # The battery safety floor always has priority -- see docs/architecture.md
        # "Discharge Cutoff Policy". DischargeSequence also clamps this
        # defensively at runtime, but this stage catches it up front, before
        # any hardware is touched, rather than relying on that clamp alone.
        raise ConfigurationError(
            f"Group {group!r}: configured discharge_cutoff_v "
            f"({test_setpoints['discharge_cutoff_v']:.3f} V) is below {battery_type}'s "
            f"voltage_min_v safety floor ({battery_cfg['voltage_min_v']:.3f} V)."
        )

    # -- Stage 3: Hardware Capability Validation ----------------------------
    smu_cfg = hw["smu_cfg"]
    smu_max_a = smu_cfg.get("max_current_a")
    if smu_max_a is not None:
        if test_setpoints["charge_current_a"] > smu_max_a:
            raise HardwareConfigurationError(
                f"Group {group!r}: configured charge_current_a "
                f"({test_setpoints['charge_current_a']:.3f} A) exceeds "
                f"{hw['smu_name']}'s rated capability ({smu_max_a:.3f} A)."
            )
        if test_setpoints["discharge_current_a"] > smu_max_a:
            raise HardwareConfigurationError(
                f"Group {group!r}: configured discharge_current_a "
                f"({test_setpoints['discharge_current_a']:.3f} A) exceeds "
                f"{hw['smu_name']}'s rated capability ({smu_max_a:.3f} A)."
            )

    # -- Stage 4: Timeout Override Validation -------------------------------
    # Validation-only escape hatch (see docs/architecture.md "Configurable
    # Validation Timeout"): a group's test_setpoints MAY declare
    # charge_timeout_s/discharge_timeout_s to override
    # Settings.CHARGE_TIMEOUT_S/DISCHARGE_TIMEOUT_S for that group only.
    # Deliberately not a boolean "disable timeout" -- there is always a
    # finite ceiling, and ChargeSequence/DischargeSequence's timeout-check
    # code never special-cases "no timeout" (see hardware/smu.py-style
    # "unknown state = unsafe state" philosophy applied to timing here: an
    # unbounded charge/discharge is itself an unsafe state, even for
    # validation). Rejected outright, not silently ignored, if the group's
    # own config declares this override while the system is in PRODUCTION
    # mode -- an operator must explicitly remove the override before
    # running that group in production, rather than the software silently
    # protecting them from their own leftover validation config.
    for key in ("charge_timeout_s", "discharge_timeout_s"):
        if key not in test_setpoints:
            continue
        if parse_system_mode(Settings.SYSTEM_MODE) == SystemMode.PRODUCTION:
            raise GroupConfigurationError(
                f"Group {group!r}: test_setpoints[{key!r}] is a validation-only "
                f"timeout override and must not be present while "
                f"Settings.SYSTEM_MODE is PRODUCTION -- remove it from "
                f"config/devices.py::BATTERY_GROUPS[{group!r}][\"test_setpoints\"] "
                f"before running this group in production."
            )
        value = test_setpoints[key]
        if not isinstance(value, (int, float)) or isinstance(value, bool) or value <= 0:
            raise ConfigurationError(
                f"Group {group!r}: test_setpoints[{key!r}] must be a positive "
                f"number of seconds if present, got {value!r}."
            )
        if value > Settings.MAX_TIMEOUT_OVERRIDE_S:
            raise ConfigurationError(
                f"Group {group!r}: test_setpoints[{key!r}] ({value:.0f}s) exceeds "
                f"the hard ceiling Settings.MAX_TIMEOUT_OVERRIDE_S "
                f"({Settings.MAX_TIMEOUT_OVERRIDE_S:.0f}s) -- a validation timeout "
                f"override may be large, but must never be effectively unbounded."
            )

    # -- Stage 5: Charge Mode Validation (FUTURE ARCHITECTURE, inert today) -
    # Recognizes (but does not yet act on) an optional test_setpoints
    # "charge_mode" -- see docs/architecture.md "Future Architecture:
    # Configurable Charge Modes". "CC_CV" is the only currently-IMPLEMENTED
    # mode (ChargeSequence never reads this key -- it is the only strategy
    # that exists), and is the default when the key is absent, so every
    # group not explicitly opting in (i.e. every group today) is completely
    # unaffected. "CV" is a RECOGNIZED name (the vocabulary is reserved) but
    # deliberately rejected outright rather than silently accepted-and-
    # ignored: ChargeSequence has no CV-mode dispatch logic yet, so letting
    # a group configure charge_mode="CV" today would mean the config claims
    # one behavior while the software silently does another -- exactly the
    # kind of "unknown state" this codebase's safety philosophy already
    # refuses elsewhere. Enabling CV later is meant to be a small, additive
    # change (add "CV" to _IMPLEMENTED_CHARGE_MODES once ChargeSequence
    # actually supports it), not a redesign of this validator.
    #
    # Returns a SHALLOW COPY of test_setpoints with charge_mode normalized
    # in (defaulted if absent) -- the original config/devices.py::
    # BATTERY_GROUPS[group]["test_setpoints"] dict is never mutated by
    # validation. Every current caller only reads from the returned dict,
    # so this is not an observable behavior change for anything today.
    resolved_test_setpoints = dict(test_setpoints)
    charge_mode = resolved_test_setpoints.setdefault("charge_mode", "CC_CV")
    if charge_mode not in _RECOGNIZED_CHARGE_MODES:
        raise GroupConfigurationError(
            f"Group {group!r}: test_setpoints['charge_mode'] must be one of "
            f"{_RECOGNIZED_CHARGE_MODES}, got {charge_mode!r}."
        )
    if charge_mode not in _IMPLEMENTED_CHARGE_MODES:
        raise GroupConfigurationError(
            f"Group {group!r}: charge_mode {charge_mode!r} is a recognized future "
            f"charging strategy but is not yet implemented in ChargeSequence -- only "
            f"{_IMPLEMENTED_CHARGE_MODES} can be used today. See docs/architecture.md "
            f"'Future Architecture: Configurable Charge Modes'."
        )

    return {"battery_type": battery_type, "test_setpoints": resolved_test_setpoints}
