"""
Device-level configuration and channel mapping.
Maps physical hardware to logical battery channels, and identifies the
physical station (rack) this configuration belongs to (STATION_INFO below).
"""

import os
import re
import sys

# -- ensure the nipxi/ package root is importable ----------------------------
# Needed when this file is run/opened directly (e.g. via an IDE "Run" button):
# Python puts this file's own directory (nipxi/config/) on sys.path in that
# case, not nipxi/ itself, so "from config.settings import Settings" below
# would otherwise fail with "No module named 'config'". main.py and test.py
# already do the equivalent for themselves as real entry points; this file
# is not an entry point, but is resilient to being invoked like one anyway.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config.settings import Settings

# =============================================================================
# Station Identity -- identifies the PHYSICAL RACK this configuration
# describes, not the PC running the software (see docs/architecture.md
# "Station Identity"). Manually set per deployment; never inferred from
# hostname/IP -- a PC can be swapped without changing which rack it
# controls, and vice versa. `station_id` is the short, stable token used
# as the run_id prefix (data/storage.py) and as the multi-rack unique-key
# component alongside `sequence_number` once databases are ever merged
# centrally -- keep it short and immutable once assigned. `hostname`/
# `ip_address` are deliberately NOT stored here -- they remain a live,
# runtime-only diagnostic (socket.gethostname()), never persisted as
# identity, since they describe the PC, not the rack.
# =============================================================================
STATION_INFO = {
    "station_id":   "RACK01",
    "station_name": "FIN-RACK01",
    "location":     "Finland - Line 1",
}

# =============================================================================
# PXI chassis inventory -- single source of truth for every PXI-slot-resident
# device. Confirmed against the real rack (NI-MAX detection), not assumed --
# see the "cards" list in flowcharts/vi plan.md for what was originally
# anticipated, and the per-slot "validation_notes" below for where reality
# differs from that plan.
#
# This dict is the ONLY place a PXI resource string/model is hand-authored.
# SMU_ASSIGNMENTS / DAQ_CONFIG(S) / DMM_CONFIG(S) below are DERIVED from it
# by category, so there is exactly one place to edit when hardware changes,
# not several that could silently drift apart.
#
# Required fields on every entry (per-slot):
#   slot              int, matches the dict key (kept on the entry too so a
#                     single entry is self-contained if ever copied out)
#   resource          NI-MAX resource string, e.g. "PXI1Slot5"
#   model             real NI model string, e.g. "PXIe-4141"
#   nickname          human-readable label reflecting this device's intended
#                     ROLE in NIPXI, not just its model number
#   driver_family     the NI driver package that talks to this device
#                     ("nidcpower" | "nidaqmx" | "nidmm" | "niswitch")
#   category          "smu" | "daq" | "dmm" | "switch" | "temperature" --
#                     used below to derive the per-type config dicts
#   role              one-line description of what this device is for
#   enabled           bool -- whether this device currently participates in
#                     the active NIPXI hardware pipeline (HardwareManager /
#                     Hardware Discovery / test.py device pickers). A card
#                     can be physically present and real (enabled=False just
#                     means "not yet wired into a code path", never "not
#                     real").
#   validation_notes  optional -- discrepancies against the original VI plan,
#                     or anything a reader should not assume without checking
# =============================================================================

PXI_SLOTS = {
    2: {
        "slot":            2,
        "resource":        "PXI1Slot2",
        "model":           "PXIe-6363",
        "nickname":        "MAIN_DAQ",
        "driver_family":   "nidaqmx",
        "category":        "daq",
        "role":            "Primary DAQ -- battery voltage/current/NTC acquisition "
                            "across all channels (hardware/daq.py::DAQ).",
        "enabled":         True,
        "sample_rate_hz":  1.0,
        "voltage_range_v": 5.0,   # +/-5 V input range
        "validation_notes": "Confirmed match to the original VI plan "
                             "(flowcharts/vi plan.md: '6363 daq').",
    },
    3: {
        "slot":            3,
        "resource":        "PXI1Slot3",
        "model":           "PXI-4065",
        "nickname":        "MAIN_DMM",
        "driver_family":   "nidmm",
        "category":        "dmm",
        "role":            "Independent precision voltage verification, separate "
                            "from the DAQ's own reading (hardware/dmm.py::DMM).",
        "enabled":         True,
        "function":        "DC_VOLTS",
        "range_v":         10.0,
        "validation_notes": "Confirmed match to the original VI plan "
                             "(flowcharts/vi plan.md: '4065 dmm').",
    },
    5: {
        "slot":          5,
        "resource":      "PXI1Slot5",
        "model":         "PXIe-4141",
        "nickname":      "PRIMARY_SMU",
        "driver_family": "nidcpower",
        "category":      "smu",
        "role":          "Primary Source Measure Unit -- drives the active "
                          "charge/discharge cycle for all 8 battery channels "
                          "(hardware/smu.py::SMU). The one SMU HardwareManager "
                          "actually connects and cycles today.",
        "enabled":       True,
        "channels":      list(range(1, 9)),   # all 8 channels multiplexed through this SMU
        "smu_channel":   "0",   # NI-DCPower channel name -- single-channel card, always "0"
        "channels_per_card": 1,   # physical NI-DCPower channel count on this card -- drives
                                  # device_display_name()'s "-Ch<n>" suffix (only shown for
                                  # multi-channel cards, where which channel matters)
        # Rated max current magnitude this card can source/sink per channel --
        # used by utils/validators.py::validate_group_test_config()'s Hardware
        # Capability Validation stage (a test setpoint must never exceed this).
        # CONFIRMED against nidcpower's own simulated model data (not assumed
        # from memory): a simulated PXIe-4141 session rejects any
        # current_level_range above 0.1 A. This mirrors the real card's rated
        # capability (NI-DCPower's simulation targets are model-accurate), but
        # has not been independently cross-checked against the physically
        # installed unit's datasheet -- treat as strongly-supported, not yet
        # "confirmed" in the same sense as a physically measured value.
        "max_current_a": 0.1,
        "validation_notes": "The original VI plan (flowcharts/vi plan.md: '4140 smu') "
                             "anticipated an NI-4140 in this slot/role. Real rack "
                             "hardware is a PXIe-4141 instead -- a functionally "
                             "compatible 4-quadrant precision SMU, not a discrepancy "
                             "that changes the architecture, just the model string. "
                             "NOTE: this card's 4-quadrant (bipolar) capability is not "
                             "used by NIPXI -- charging sources voltage+current, "
                             "discharging sources voltage and SINKS current (never a "
                             "negative source voltage); see docs/architecture.md "
                             "Section 12.6. Bipolar capability is also NOT documented "
                             "for HIGH_POWER_SMU (PXIe-4139) or AUX_SMU_1/AUX_SMU_2 "
                             "(PXI-4130) below -- do not assume it without checking "
                             "their datasheets first.",
    },
    6: {
        "slot":          6,
        "resource":      "PXI1Slot6",
        "model":         "PXIe-4139",
        "nickname":      "HIGH_POWER_SMU",
        "driver_family": "nidcpower",
        "category":      "smu",
        "role":          "High-power/high-current single-channel SMU -- candidate "
                          "for higher-capacity cells or a dedicated high-current "
                          "channel bank. Not yet assigned to any battery channel.",
        "enabled":       True,
        "channels":      [],
        "smu_channel":   "0",   # NI-DCPower channel name -- single-channel card, always "0"
        "channels_per_card": 1,
        # CONFIRMED against nidcpower's own simulated model data: a simulated
        # PXIe-4139 session rejects any current_level_range above 3.0 A. See
        # PRIMARY_SMU's max_current_a comment above for the same caveat
        # (model-accurate simulation, not yet cross-checked against this
        # specific physically installed unit's datasheet).
        "max_current_a": 3.0,
        "validation_notes": "Confirmed match to the original VI plan "
                             "(flowcharts/vi plan.md: '4139 smu'). Present, "
                             "connectable, and individually testable via test.py, "
                             "but not yet wired into BatteryTestSequence's "
                             "single-SMU channel assignment -- multi-SMU channel "
                             "assignment is a future scaling task, not implemented.",
    },
    7: {
        "slot":          7,
        "resource":      "PXI1Slot7",
        "model":         "PXI-4130",
        "nickname":      "AUX_SMU_1",
        "driver_family": "nidcpower",
        "category":      "smu",
        "role":          "Auxiliary 2-channel SMU bank -- candidate for future "
                          "channel-count scaling. TEMPORARILY assigned as Group "
                          "B1's SMU for real-hardware charge validation (see "
                          "BATTERY_GROUPS[\"B1\"][\"smu\"] below) -- revert this "
                          "note once B1 moves back to PRIMARY_SMU or a permanent "
                          "assignment is made.",
        "enabled":       True,
        "channels":      [],
        # NI-DCPower channel name -- PXI-4130 has two channels ("0", "1"); this
        # unit's confirmed hardware wiring uses channel "1". Opening the
        # session scoped to exactly this channel (hardware/smu.py::connect())
        # avoids the "single channel must be specified" NI-DCPower error that
        # an ambiguous multi-channel session raises on any repeated-capability
        # property/method (voltage_level, output_enabled, measure(), etc.).
        "smu_channel":   "1",
        "channels_per_card": 2,   # physical NI-DCPower channel count on this card
        # CONFIRMED against nidcpower's own simulated model data: a simulated
        # PXI-4130 session rejects any current_level_range above 1.0 A per
        # channel. See PRIMARY_SMU's max_current_a comment above for the same
        # caveat.
        "max_current_a": 1.0,
        "validation_notes": "Confirmed match to one of the two identical "
                             "'4130 smu' entries in the original VI plan "
                             "(flowcharts/vi plan.md). Same scaling note as "
                             "HIGH_POWER_SMU above.",
    },
    8: {
        "slot":          8,
        "resource":      "PXI1Slot8",
        "model":         "PXI-4130",
        "nickname":      "AUX_SMU_2",
        "driver_family": "nidcpower",
        "category":      "smu",
        "role":          "Auxiliary 2-channel SMU bank -- candidate for future "
                          "channel-count scaling. Not yet assigned to any battery "
                          "channel.",
        "enabled":       True,
        "channels":      [],
        # NI-DCPower channel name -- confirmed on physical hardware during
        # rack validation: this unit is wired to channel 1, same as AUX_SMU_1.
        "smu_channel":   "1",
        "channels_per_card": 2,   # physical NI-DCPower channel count on this card
        # Same as AUX_SMU_1 -- identical card model (PXI-4130).
        "max_current_a": 1.0,
        "validation_notes": "Confirmed match to the second identical '4130 smu' "
                             "entry in the original VI plan (flowcharts/vi plan.md). "
                             "Same scaling note as AUX_SMU_1 above.",
    },
    11: {
        "slot":          11,
        "resource":      "PXI1Slot11",
        "model":         "PXIe-2569",
        "nickname":      "CHASSIS_RELAY_MATRIX",
        "driver_family": "niswitch",
        "category":      "switch",
        "role":          "PXI-resident electromechanical relay matrix (100 SPST) -- "
                          "driven by hardware/relay_niswitch.py with the same safety "
                          "model as the Numato matrices. Not yet assigned to any "
                          "BATTERY_GROUPS entry.",
        "enabled":       True,
        # Relay count/topology: NI-SWITCH topology "2569/100-SPST" (100
        # independent SPST relays). channel_count must equal the card's
        # reported relay count -- the driver refuses to connect otherwise.
        "channel_count": 100,
        "topology":      "2569/100-SPST",
        "validation_notes": "Driven by hardware/relay_niswitch.py "
                             "(NIPXIe2569RelayMatrix, registered as relay type "
                             "'niswitch'). Requires the python 'niswitch' package "
                             "and the NI-SWITCH driver. Hardware validation: "
                             "Test PXI Relay Matrix -> Functional Validation "
                             "(Relay Range Validation). Logical channel N is "
                             "assumed to be relay N in the card's own relay list "
                             "-- confirm on the rack with the validation's dwell. "
                             "The Numato matrices remain the production relay "
                             "path.",
    },
    # -------------------------------------------------------------------
    # Hardware cleanup (post-Milestone-II Phase 3 review): TEMP_MODULE
    # (slot 15), EXPANSION_DAQ (slot 17), and PRECISION_DAQ (slot 18) are
    # NOT physically installed in this PXI system. Commented out --
    # deliberately not deleted -- so they disappear from Hardware
    # Discovery/Test DAQ/Test Temperature Module's device lists (both
    # already handle an empty category gracefully: "(no ... devices
    # configured)", not a crash) instead of reporting [FAIL] for hardware
    # that was never there. Re-enable by uncommenting if/when this
    # hardware is actually installed -- nothing else needs to change
    # (SMU_ASSIGNMENTS/DAQ_CONFIGS/DMM_CONFIGS below are all *derived*
    # from PXI_SLOTS, so removing an entry here automatically removes it
    # from every downstream dict too). See docs/CONFIGURATION.md
    # "Installed vs. Disabled Hardware" for the current inventory.
    #
    # 15: {
    #     "slot":            15,
    #     "resource":        "PXI1Slot15",
    #     "model":           "PXIe-4353",
    #     "nickname":        "TEMP_MODULE",
    #     "driver_family":   "nidaqmx",   # NI-4353 is an NI-DAQmx universal TC/RTD input module
    #     "category":        "temperature",
    #     "role":            "Per-channel battery temperature acquisition "
    #                         "(thermocouple/RTD). Terminal block TB-4353 (connector "
    #                         "0) attached at this slot.",
    #     "enabled":         False,
    #     "terminal_block":  "TB-4353",
    #     "terminal_block_connector": 0,
    #     "validation_notes": "Not present in the original VI plan equipment list -- "
    #                          "a new finding from the real rack inventory. This is "
    #                          "the most likely real hardware source for the "
    #                          "per-channel temperature readings that "
    #                          "charge_cycle.py/discharge_cycle.py currently stub as "
    #                          "t_c = None (see the 'TODO: get temperature from NTC "
    #                          "channel' comments there). No driver class exists yet "
    #                          "(would be a future NI-DAQmx-based hardware/"
    #                          "temperature.py) -- not wired into any code path today.",
    # },
    # 17: {
    #     "slot":            17,
    #     "resource":        "PXI1Slot17",
    #     "model":           "PXIe-6368",
    #     "nickname":        "EXPANSION_DAQ",
    #     "driver_family":   "nidaqmx",
    #     "category":        "daq",
    #     "role":            "Additional high-speed multifunction DAQ -- candidate "
    #                         "for future channel-count scaling or higher sample "
    #                         "rates. Not wired into HardwareManager today (which "
    #                         "uses MAIN_DAQ only).",
    #     "enabled":         False,
    #     "sample_rate_hz":  1.0,
    #     "voltage_range_v": 5.0,
    #     "validation_notes": "Not present in the original VI plan equipment list -- "
    #                          "a new finding from the real rack inventory.",
    # },
    # 18: {
    #     "slot":            18,
    #     "resource":        "PXI1Slot18",
    #     "model":           "PXIe-6365",
    #     "nickname":        "PRECISION_DAQ",
    #     "driver_family":   "nidaqmx",
    #     "category":        "daq",
    #     "role":            "Additional multifunction DAQ (16-bit precision "
    #                         "variant) -- candidate for future expansion. Not "
    #                         "wired into HardwareManager today (which uses "
    #                         "MAIN_DAQ only).",
    #     "enabled":         False,
    #     "sample_rate_hz":  1.0,
    #     "voltage_range_v": 5.0,
    #     "validation_notes": "Not present in the original VI plan equipment list -- "
    #                          "a new finding from the real rack inventory.",
    # },
}

# =============================================================================
# GPIB instruments -- NOT PXI-slot devices (GPIB0 is a separate NI-488.2
# interface, not a chassis slot), kept in its own section rather than folded
# into PXI_SLOTS for that reason. Detected: an NI-488.2 interface enumerated
# as GPIB0, with no specific instrument model confirmed at that address yet.
# =============================================================================

GPIB_INSTRUMENTS = {
    "GPIB_INSTRUMENT_1": {
        "interface":     "GPIB0",
        "driver_family": "NI-488.2",
        "model":         None,   # unconfirmed -- see validation_notes
        "nickname":      "UNCONFIRMED_GPIB_INSTRUMENT",
        "role":          "Likely candidate for the 'Programmable Electronic Load' "
                          "or 'Programmable Power Supply' documented in "
                          "equipment_Requirement.md -- not confirmed.",
        "enabled":       False,
        "validation_notes": "NI-488.2 / GPIB0 was detected in the rack, but no "
                             "specific instrument model was identified at this "
                             "address. Confirm the connected instrument (e.g. via "
                             "an NI-MAX GPIB scan / *IDN? query) before enabling. "
                             "No driver class exists yet for a GPIB electronic "
                             "load or power supply in this codebase.",
    },
}

# =============================================================================
# Derived per-type config dicts -- built FROM PXI_SLOTS by category, not
# hand-authored, so there is exactly one place (PXI_SLOTS above) to edit when
# hardware changes. Shape/keys match exactly what hardware/smu.py,
# hardware/daq.py, hardware/dmm.py, and test.py already expect -- this
# refactor changes WHERE the data lives, not what any consumer reads.
# =============================================================================

def _slots_by_category(category: str) -> dict:
    """PXI_SLOTS entries matching `category`, in PXI_SLOTS' own (slot-number)
    order -- e.g. category="smu" yields PRIMARY_SMU (slot 5) before
    HIGH_POWER_SMU (slot 6), so `next(iter(...))` below always resolves to
    the intended primary device, not an arbitrary one."""
    return {slot: cfg for slot, cfg in PXI_SLOTS.items() if cfg["category"] == category}


# SMU (Source Measure Unit) assignment per channel. Every SMU-category slot
# is listed here (not just the primary) so Hardware Discovery, startup device
# validation, and test.py's device picker can see and individually test every
# physical SMU in the rack. HardwareManager itself still only ever connects
# ONE SMU for the active battery test sequence -- `next(iter(SMU_ASSIGNMENTS
# .values()))`, i.e. PRIMARY_SMU (slot 5) -- multi-SMU channel assignment is
# a future scaling task, not implemented by this config refactor.
SMU_ASSIGNMENTS = {
    cfg["nickname"]: {
        "type":              "PXIe",
        "slot":              cfg["slot"],
        "resource":          cfg["resource"],
        "model":             cfg["model"],
        "channels":          cfg.get("channels", []),
        "smu_channel":       cfg.get("smu_channel", "0"),
        "channels_per_card": cfg.get("channels_per_card", 1),
        # Rated max current -- see PXI_SLOTS[...]["max_current_a"]'s own
        # comment for provenance. Re-shaped through here like every other
        # field above, not a second copy of PXI_SLOTS -- None if the source
        # entry never set it (no capability data available for that card).
        "max_current_a":     cfg.get("max_current_a"),
        # FUTURE remote sense -- None (untouched session default, i.e.
        # LOCAL) unless a PXI_SLOTS entry explicitly sets "sense_mode" to
        # "local"/"remote". No entry sets it today. See hardware/smu.py.
        "sense_mode":        cfg.get("sense_mode"),
    }
    for cfg in _slots_by_category("smu").values()
}

# DAQ cards. DAQ_CONFIG (singular) is the one HardwareManager actually
# connects by default; DAQ_CONFIGS enumerates every DAQ-category slot for
# Hardware Discovery / individual testing via test.py.
DAQ_CONFIGS = {
    cfg["nickname"]: {
        "type":            "PXIe",
        "slot":            cfg["slot"],
        "resource":        cfg["resource"],
        "model":           cfg["model"],
        "sample_rate_hz":  cfg.get("sample_rate_hz", 1.0),
        "voltage_range_v": cfg.get("voltage_range_v", 5.0),
    }
    for cfg in _slots_by_category("daq").values()
}
DAQ_CONFIG = DAQ_CONFIGS["MAIN_DAQ"]

# DMM cards. Same pattern as DAQ above.
DMM_CONFIGS = {
    cfg["nickname"]: {
        "type":     "PXIe",
        "slot":     cfg["slot"],
        "resource": cfg["resource"],
        "model":    cfg["model"],
        "function": cfg.get("function", "DC_VOLTS"),
        "range_v":  cfg.get("range_v", 10.0),
    }
    for cfg in _slots_by_category("dmm").values()
}
DMM_CONFIG = DMM_CONFIGS["MAIN_DMM"]

# =============================================================================
# Battery type/model catalog -- physical battery specs (chemistry, capacity,
# voltage/current/temperature limits), independent of which position a
# battery currently occupies (see BATTERY_GROUPS[group]["positions"] below
# for wiring). This is the foundation for the future
# data/battery_repository.py (see docs/DATABASE_ROADMAP.md Section 2) -- NOT
# wired into safety_monitor.py or charge_cycle.py/discharge_cycle.py yet,
# which still read the single global BAT_VOLTAGE_MAX/MIN/BAT_CURRENT_MAX/
# BAT_TEMP_MAX_C from config/settings.py for every channel regardless of
# what's actually installed there. "battery_type" is instead recorded once
# per GROUP (BATTERY_GROUPS[group]["battery_type"] below), never per position.
#
# IMPORTANT -- these are battery CAPABILITIES and RECOMMENDED operating
# ranges, NOT the operational authority. This dict describes what the
# battery itself can tolerate (e.g. max_charge_current_a is the highest
# current this battery model supports); it says nothing about what any
# specific PMU/SMU, DAQ, or safety configuration can actually deliver or
# permit. A battery may support a value the PMU cannot provide, and a PMU
# may support a value that exceeds the battery's limits.
#
# The value actually used to run a test (the "effective operational limit")
# must always be the most conservative value across ALL applicable limit
# sources -- Battery, PMU, DAQ, Safety, User/Test -- never this dict alone.
# See docs/architecture.md "Operational Limit Resolution" for the worked
# example (Battery 3.0 A / PMU 2.0 A / Safety 1.5 A -> effective 1.5 A) and
# the planned LimitResolver concept (documentation only -- not implemented).
# =============================================================================
# Operator-selectable battery types: HUB and SB. Battery selection is
# explicit and operator-controlled (see test.py's battery-type selection
# prompt, Monitor Battery workflow) -- BATTERY_GROUPS[group]["positions"]
# below deliberately does NOT reference a battery type; it is physical
# wiring information only.
#
# CONFIRMED vs ASSUMED -- read before relying on these for safety enforcement:
#   HUB -- CONFIRMED from a real cell datasheet (2026-08-24 config review;
#   see docs/architecture.md "HUB Battery Configuration Update: Real
#   Datasheet Values" for the full rationale): nominal_voltage_v,
#   voltage_max_v, voltage_min_v, capacity_ah, max_charge_current_a,
#   max_discharge_current_a. Still ASSUMED / NOT CONFIRMED for HUB:
#   chemistry, form_factor (not stated in the given spec), max_temp_c (no
#   temperature rating was given).
#   SB -- entirely ASSUMED / NOT YET CONFIRMED against a real datasheet
#   (marked inline "unconfirmed placeholder"/"unconfirmed"), unchanged by
#   the HUB review above:
#     - nominal_voltage_v, capacity_ah are the only CONFIRMED SB fields
#       (from the original source spec, before HUB's own real datasheet
#       existed)
#     - chemistry, form_factor, voltage_max_v, voltage_min_v,
#       max_charge_current_a, max_discharge_current_a, max_temp_c remain
#       assumed placeholders (0.5C/1C ratios applied to capacity_ah, a
#       standard Li-ion voltage window, a standard Li-ion temperature
#       ceiling) -- not measured/specified. Must be confirmed against a
#       real SB datasheet before being treated as production limits --
#       until then, the global Settings.BAT_* limits (config/settings.py)
#       remain the enforced safety ceiling regardless of what's listed
#       here for SB (see docs/architecture.md "Operational Limit
#       Resolution"). Do not silently treat any "unconfirmed" value as
#       verified.
BATTERY_CONFIGS = {
    # HUB -- updated from the real cell datasheet (2026-08-24 config
    # review). Every "unconfirmed placeholder"/"TEMPORARY" note this dict
    # previously carried for HUB is now resolved to a real, confirmed
    # datasheet figure -- see docs/architecture.md "HUB Battery
    # Configuration Update: Real Datasheet Values" for the full field-by-
    # field rationale, including the specific values NOT used and why.
    #
    # Policy applied throughout (per explicit direction): for every
    # SAFETY-RELATED limit, prefer the datasheet's nominal/recommended
    # operating figure over its absolute-maximum/marketing figure --
    # preferred safe operating value > absolute maximum. Where the
    # datasheet gives a range instead of a single typical value (discharge
    # current), the LOWER (more conservative) bound of that range is used
    # as the enforced ceiling.
    "HUB": {
        "chemistry":               "Li-ion",   # still unconfirmed -- not stated in the given spec;
                                                #    inferred from nominal_voltage_v/operating range as before
        "form_factor":             None,       # still unconfirmed -- not stated in the given spec
        "nominal_voltage_v":       3.6,        # confirmed -- datasheet "Nominal voltage: 3.600 V"
                                                #    (was 3.7, an unconfirmed placeholder)
        "voltage_max_v":           4.2,        # confirmed -- datasheet operating-range ceiling (2.750-4.200 V)
                                                #    AND the datasheet's own recommended charge voltage
                                                #    (4.200 V, 10-45 C) -- a single stated value, not a
                                                #    typical-vs-max pair, so used directly (value unchanged
                                                #    from the prior placeholder, now confirmed not assumed)
        "voltage_min_v":           2.75,       # confirmed -- datasheet operating-range floor (2.750 V).
                                                #    This is the manufacturer's own stated safe minimum
                                                #    (an over-discharge protection boundary), not a stretched
                                                #    "absolute max" figure -- used directly as the safety
                                                #    floor. (was 3.0, an unconfirmed placeholder)
        # confirmed -- datasheet gives "Rated capacity: 3050 mAh" and
        # "Nominal capacity: 3120-3220 mAh" (the typical/average figure,
        # higher than the guaranteed-minimum rated figure). The LOWER,
        # rated figure is used here (was 1.05 Ah/1050 mAh, an unconfirmed
        # placeholder) -- capacity_ah is not read by any current-limit
        # calculation in this codebase today (confirmed by search), so
        # this is a display/record-keeping value, not a live safety
        # ceiling; the conservative figure is still preferred for
        # consistency with every other field in this dict.
        "capacity_ah":             3.05,
        # confirmed -- datasheet "Charge current: 2000 mA typical / 2233 mA
        # maximum". The TYPICAL/recommended figure (2.0 A) is used, NOT the
        # 2233 mA maximum -- this replaces both the original unconfirmed
        # placeholder (0.525 A, an assumed 0.5C default) AND the later
        # TEMPORARY validation-only override (1.5 A, raised specifically to
        # accommodate B1's 1.0 A validation setpoint before this real
        # figure was available -- see docs/architecture.md "B1 Validation
        # Update: 1.0 A / 4.0 V"). B1's current 1.0 A commanded setpoint
        # (BATTERY_GROUPS["B1"]["test_setpoints"]) remains comfortably
        # within this real, confirmed ceiling with no exception needed.
        # Global HUB-typed scope: every group with battery_type="HUB"
        # inherits this ceiling.
        "max_charge_current_a":    2.0,
        # confirmed -- datasheet "Nominal discharge current: 2000-2700 mA",
        # a range, not a single typical value. The LOWER bound (2.0 A) is
        # used as the enforced ceiling, per the "prefer the conservative
        # end" policy above (was 1.05 A, an unconfirmed placeholder assumed
        # at 1C of the old, incorrect capacity_ah).
        "max_discharge_current_a": 2.0,
        # STILL an unconfirmed placeholder -- the provided battery spec
        # does not include a temperature rating. Left unchanged rather than
        # guessed; see docs/architecture.md for this open item. The global
        # Settings.BAT_TEMP_MAX_C (45.0 C) matches this by coincidence, not
        # because it was derived from a confirmed HUB rating.
        "max_temp_c":              45.0,
    },
    "SB": {
        "chemistry":               "Li-ion",   # unconfirmed -- inferred from nominal_voltage_v
        "form_factor":             None,       # unconfirmed
        "nominal_voltage_v":       3.7,        # confirmed
        "voltage_max_v":           4.2,        # unconfirmed placeholder -- assumed standard Li-ion window
        "voltage_min_v":           3.0,        # unconfirmed placeholder -- assumed standard Li-ion window
        "capacity_ah":             0.16,       # confirmed -- 160 mAh
        # TEMPORARY -- raised 0.12 -> 0.6 while B1 was declared "SB" and
        # commanded at 0.5 A (see git history/docs/architecture.md).
        # ORPHANED as of B1's battery_type change to "HUB"
        # (BATTERY_GROUPS["B1"] below) -- B1 no longer reads this entry at
        # all, so this bump is currently dead weight, not an active safety
        # ceiling for anything. Left at 0.6 rather than reverted, since
        # SB may still be assigned to some future group/test; revisit
        # (likely back to 0.08, the original unconfirmed placeholder)
        # whenever SB is next actually used, rather than assuming this
        # value is still meaningful.
        "max_charge_current_a":    0.6,        # ORPHANED (was 0.12, before that 0.08 unconfirmed placeholder) --
                                                # no longer referenced by B1; see comment above
        "max_discharge_current_a": 0.16,       # unconfirmed placeholder -- assumed 1C
        "max_temp_c":              45.0,       # unconfirmed placeholder -- assumed standard Li-ion ceiling
    },
}

# =============================================================================
# Battery groups -- relay routing architecture + position ownership.
#
# Battery groups are NOT a purely logical grouping: each group corresponds to
# a distinct relay routing section, physically one Ethernet relay matrix per
# matrix "family" (e.g. every B-family group below shares MATRIX_NUMATO_202).
# Locked naming: A1-A4, B1-B4, C1-C4. Each group owns its OWN "positions"
# dict -- there is no global battery-position numbering anymore (previously
# BATTERY_CHANNELS + position_start/position_end). B1 (real hardware today)
# owns positions 1-8, keyed by position-within-group (1-based, exactly what
# the operator selects as "Position N"); a disabled/placeholder group owns
# an empty "positions": {} until it is wired.
#
# "positions": {position_in_group: {relay_address, daq_voltage_ch,
# daq_current_ch, daq_ntc_ch, fuse_rating_a, enabled}, ...} -- relay_address
# must be unique only WITHIN this group's own relay_matrix (see
# utils/device_validator.py), never globally: two different physical
# matrices may both legitimately use relay_address=1. config/devices.py::
# group_size(group) returns len(positions) -- the one place "how many
# positions does this group have" is computed, never a separately-tracked
# count that could drift from the dict itself.
# =============================================================================
# "smu"/"dmm"/"daq" are name-keys into SMU_ASSIGNMENTS/DMM_CONFIGS/DAQ_CONFIGS
# below -- same reference-by-name pattern "relay_matrix" already uses against
# ETHERNET_DEVICES, not a second copy of any hardware config. None means "no
# device of this role assigned to this group yet": hardware_for_group() below
# returns None for that role rather than guessing a default, and callers must
# refuse to activate hardware for a role that resolves to None. Only MAIN_DMM/
# MAIN_DAQ physically exist today, so every group with a DMM/DAQ role
# currently shares them -- multiple DMMs/DAQs is a future scaling step, same
# as multiple SMUs.
#
# "battery_type"/"test_setpoints" (added for the Battery Group Test
# Configuration Architecture -- see docs/architecture.md) make each group a
# complete, self-contained operational test definition: hardware assignment
# (above) + which battery this group is wired/qualified for + the actual
# charge/discharge recipe to run. IMPORTANT distinctions:
#
#   - "battery_type" here is the SOLE source of battery type for every real
#     workflow (Monitor Battery, Monitor Battery Scan, Charge/Discharge
#     Battery) -- there is no operator battery-type prompt anywhere; the
#     operator selects a Group (and Position, where applicable) only.
#     utils/validators.py::validate_group_test_config() reads this field
#     directly and raises GroupConfigurationError if it's None (group not
#     yet configured for any battery). See docs/architecture.md Section 40
#     "Architectural Correction: Battery Type Is Never Operator Input".
#   - "test_setpoints" are the CHOSEN operating point for this group's test
#     protocol -- NOT battery limits (those live in BATTERY_CONFIGS above
#     and are never duplicated here). A setpoint may legitimately be well
#     below the battery's own max_charge_current_a/max_discharge_current_a
#     (e.g. a conservative/slow-rate test recipe) -- see the values chosen
#     for Group B1 below, deliberately kept within PRIMARY_SMU's own
#     max_current_a (0.1 A) rather than at SB's actual 0.08/0.16 A limits.
#     validate_group_test_config() enforces setpoint <= BATTERY_CONFIGS
#     limit AND setpoint <= assigned SMU's max_current_a, in that order,
#     before any hardware is touched.
#   - None (both fields, for every placeholder group below) means "not yet
#     configured for any battery/test" -- the same "None = unassigned"
#     convention already used for "relay_matrix"/"smu"/"dmm"/"daq" above.


def _placeholder_group() -> dict:
    """A group with no hardware/battery/position assignment yet -- same
    shape as a real group, every role None, empty positions. Used for every
    group that doesn't have real hardware wired to it today."""
    return {
        "relay_matrix": None, "relay_range": None,
        "smu": None, "dmm": None, "daq": None, "ntc_daq": None,
        "enabled": False, "battery_type": None, "test_setpoints": None,
        "positions": {},
    }


def compose_relay_resource_name(relay_matrix, relay_range=None) -> str:
    """
    Matrix + Relay-Range Ownership -- PHASE 1 (config only; relay_eth.py's
    driver behavior and every workflow are unchanged; see orchestration/
    resource_ownership.py's module docstring for the full picture and what
    is deliberately NOT implemented yet).

    Composes the resource-identity string ownership/topology code uses --
    NEVER the device-lookup key (ETHERNET_DEVICES is still keyed by the
    bare `relay_matrix` name; only this composed string changes). A group
    with no `relay_range` (every group in production today) gets back the
    bare `relay_matrix` string unchanged -- byte-for-byte the same value
    hardware_for_group() has always returned, so existing single-owner-
    per-matrix deployments (B1) are byte-for-byte unaffected.

    A group that DOES declare `relay_range=(lo, hi)` gets
    "<relay_matrix>:<lo>-<hi>" instead -- e.g. "MATRIX_NUMATO_202:1-8" --
    which is what orchestration/resource_ownership.py and resource_graph.py
    parse to detect range overlap between groups sharing one matrix.
    """
    if relay_matrix is None or relay_range is None:
        return relay_matrix
    lo, hi = relay_range
    return f"{relay_matrix}:{lo}-{hi}"


BATTERY_GROUPS = {
    # A-family -- MATRIX_NUMATO_201. Disabled (see docs/architecture.md
    # Section 49 / docs/FAQ.md Section 17): A1's "enabled, relay-only"
    # alternative doesn't actually work given every real workflow's default
    # required_roles=("relay_matrix","smu","dmm","daq"), and "enabled with
    # full hardware" would need unconfirmed second-instrument hardware --
    # so relay_matrix identifies the family, but smu/dmm/daq/ntc_daq stay
    # unassigned and enabled stays False until real hardware exists.
    "A1": {**_placeholder_group(), "relay_matrix": "MATRIX_NUMATO_201"},
    "A2": {**_placeholder_group(), "relay_matrix": "MATRIX_NUMATO_201"},
    "A3": {**_placeholder_group(), "relay_matrix": "MATRIX_NUMATO_201"},
    "A4": {**_placeholder_group(), "relay_matrix": "MATRIX_NUMATO_201"},

    # B-family -- MATRIX_NUMATO_202, the one relay matrix in service today.
    # B1 is the only group with real hardware/positions.
    "B1": {
        "relay_matrix":   "MATRIX_NUMATO_202",
        "enabled":        True,
        # TEMPORARY -- was "PRIMARY_SMU" (PXIe-4141, Slot 5, max_current_a
        # 0.1 A). Reassigned to AUX_SMU_1 (PXI-4130, Slot 7, max_current_a
        # 1.0 A -- see PXI_SLOTS[7] above) for the first real-hardware B1
        # charge validation run. The SMU swap does not change what current
        # is actually commanded, only which physical card sources it.
        # Revert to "PRIMARY_SMU" once validation is done, unless this
        # reassignment is made permanent.
        "smu":            "AUX_SMU_1",
        "dmm":            "MAIN_DMM",
        "daq":            "MAIN_DAQ",
        # battery_type: HUB, not SB -- the battery currently under test on
        # B1 is not an SB cell (SB's declared 160 mAh capacity does not
        # match it); HUB's profile (BATTERY_CONFIGS["HUB"]["capacity_ah"] =
        # 3.05 today; it was 1.05 Ah/1050 mAh when this choice was made)
        # does. Changed from "SB" -- see docs/architecture.md Section 59
        # for the full before/after comparison and validation re-check.
        # HUB's max_charge_current_a was temporarily raised to 1.5 A for
        # this group's 1.0 A validation setpoint below (see docs/
        # architecture.md "B1 Validation Update: 1.0 A / 4.0 V"); it is now
        # the real datasheet figure, 2.0 A (BATTERY_CONFIGS["HUB"]
        # above), so the 1.0 A setpoint needs no exception.
        "battery_type":   "HUB",
        # TEMPORARY -- battery sense-routing deployment, first physical
        # instance (see docs/architecture.md "SenseRouter Deployment:
        # MATRIX_NUMATO_201" and SENSE_ROUTING above). Purely a logical
        # channel number -- never a relay-matrix name or physical relay
        # directly; that mapping lives entirely in SENSE_ROUTING. The DMM
        # itself is still MAIN_DMM (unchanged, "dmm" above); this only
        # controls whether ChargeSequence/DischargeSequence route B1's
        # sense signal through MATRIX_NUMATO_201 before reading it.
        "sense_channel":  1,
        # NTC acquisition migrated off the temporary NI USB-6210 dev DAQ
        # (NTC_DAQ_USB6210, resource "Dev2") to the rack DAQ -- bench
        # validation confirmed Dev1 (MAIN_DAQ) exists, is operational, and
        # is successfully used by the NTC test, on channels ai0-ai7
        # specifically (bench-confirmed wiring -- NOT ai16-ai23; an earlier
        # revision of this migration assumed ai16-ai23 from
        # Settings.DAQ_NTC_CHANNELS/hardware/daq.py's documented-but-never-
        # bench-validated channel plan, which turned out not to match this
        # rack's actual wiring). No "ntc_daq" override left here means
        # hardware_for_group() falls back to this group's own "daq"
        # (MAIN_DAQ) automatically -- see hardware_for_group()'s docstring
        # below. See docs/architecture.md Section 58.
        # TEMPORARY -- VALIDATION ONLY. B1 validation update: 1.0 A / 4.0 V
        # (see docs/architecture.md "B1 Validation Update: 1.0 A / 4.0 V"
        # for the full review, the wiring-resistance analysis behind the
        # expected-behavior note below, and the explicit operator
        # confirmation that temporarily raised HUB's own max_charge_current_a
        # ceiling to 1.5 A to allow this -- since superseded by the real
        # datasheet value, 2.0 A). Supersedes the earlier 0.5 A / 3.7 V first-run
        # recipe. charge_timeout_s/discharge_timeout_s use the
        # config-driven validation-timeout override (docs/architecture.md
        # "Configurable Validation Timeout") -- remove all four
        # VALIDATION-ONLY keys before any production use of this group.
        "test_setpoints": {
            "charge_current_a":    1.0,    # <= AUX_SMU_1 max_current_a (1.0), exactly at capability;
                                            #    <= HUB max_charge_current_a (2.0, real datasheet figure --
                                            #    see BATTERY_CONFIGS["HUB"] above). EXPECTED BEHAVIOR:
                                            #    given the ~0.8 ohm wiring resistance characterized during
                                            #    the 0.5 A/3.7 V run, this commanded current is well above
                                            #    the estimated ~0.4-0.5 A resistance-clamp threshold at a
                                            #    4.0 V target -- do NOT expect a clean 1.0 A CC phase;
                                            #    expect early voltage-clamping similar in character to the
                                            #    original run, but at a higher settled/tapering current and
                                            #    a more realistic (higher) CV target, giving EOC a real
                                            #    chance of being reached within the extended timeout below.
            "charge_voltage_v":    4.0,    # VALIDATION ONLY -- was 3.7. Still <= HUB voltage_max_v (4.2)
                                            #    with margin. More realistic full-charge target for a
                                            #    nominal 3.7 V Li-ion cell than 3.7 V was.
            "discharge_current_a": 0.08,   # unchanged -- <= HUB max_discharge_current_a (2.0, updated to
                                            #    the real datasheet figure -- see BATTERY_CONFIGS["HUB"]
                                            #    above) and <= AUX_SMU_1 max_current_a (1.0)
            "discharge_cutoff_v":  3.0,    # unchanged -- previously exactly == HUB voltage_min_v (3.0,
                                            #    when that was an unconfirmed placeholder). voltage_min_v
                                            #    is now the real, confirmed 2.75 V floor (see
                                            #    BATTERY_CONFIGS["HUB"] above), so this target is now a
                                            #    deliberately conservative 0.25 V ABOVE the real safety
                                            #    floor, not exactly at it -- left unchanged (a more
                                            #    conservative discharge target than strictly required is
                                            #    not a concern; only a target BELOW the real floor would
                                            #    be). See "Discharge Cutoff Policy".
            "charge_timeout_s":    300,    # VALIDATION ONLY, TEMPORARY -- 5 min, down from the prior 8h
                                            #    (28800s) validation value, vs. the 2h (7200s) global
                                            #    default (Settings.CHARGE_TIMEOUT_S). DEVELOPMENT/VALIDATION
                                            #    mode only -- rejected outright in PRODUCTION mode by
                                            #    utils/validators.py::validate_group_test_config() Stage 4,
                                            #    exactly like the 8h value it replaces. Intended to exercise
                                            #    Group -> ALL end-to-end on real hardware without waiting out
                                            #    a full-length cycle: independent per-position run_id
                                            #    creation, NIPXITimeoutError -> FAIL -> group-continues
                                            #    handling, run_summary generation, event logging, and
                                            #    emergency shutdown between slots. See docs/architecture.md
                                            #    "Configurable Validation Timeout" / "Group -> ALL Fault
                                            #    Classification Policy". Restore a production-appropriate
                                            #    value (or remove this override entirely, falling back to
                                            #    Settings.CHARGE_TIMEOUT_S) before any production use of B1.
            "discharge_timeout_s": 600,    # VALIDATION ONLY, TEMPORARY -- 10 min, down from the prior 8h
                                            #    (28800s) validation value. Same rationale/constraints as
                                            #    charge_timeout_s above.
            "cycle_count":         1,      # Cycle Battery (test_control/cycle_sequence.py::CycleSequence)
                                            #    -- how many charge->rest->discharge repetitions one Cycle
                                            #    Battery run performs. Optional -- defaults to 1 if omitted.
            "cycle_rest_s":        60,     # VALIDATION ONLY -- matches Settings.CYCLE_REST_S's default;
                                            #    listed explicitly here (rather than relying on the global
                                            #    fallback alone) so it's visible alongside the other
                                            #    validation-scale timeouts above. Optional per group.
        },
        "positions": {
            # daq_ntc_ch is Dev1/ai0-ai7 -- bench-confirmed real wiring (see
            # the "ntc_daq" comment above), NOT Settings.DAQ_NTC_CHANNELS'
            # ai16-ai23 (that constant, and hardware/daq.py::DAQ's class
            # docstring describing the same layout, are an aspirational
            # channel plan for a future DEDICATED rack DAQ -- a different,
            # not-yet-existing device -- never bench-validated against
            # Dev1's actual wiring; left as-is, not corrected, since they
            # describe that future device, not this one).
            #
            # daq_voltage_ch/daq_current_ch below are INACTIVE placeholders
            # for the current Charge/Discharge architecture: voltage comes
            # from the DMM and current from the SMU (see charge_sequence.py/
            # discharge_sequence.py module docstrings' "Telemetry Source
            # Strategy") -- Dev1 is being used for NTC acquisition only
            # today. daq_voltage_ch's numeric overlap with daq_ntc_ch below
            # (both Dev1/ai0-ai7 per position; daq_current_ch is ai8-ai15
            # and does not overlap) is therefore not a live conflict;
            # do not use this overlap to infer or redesign a future DAQ-
            # voltage/current channel plan -- that is a separate, dedicated
            # rack DAQ, integrated later. See docs/architecture.md Section 58.
            i: {
                "relay_address":  i,
                "daq_voltage_ch": f"Dev1/ai{i - 1}",
                "daq_current_ch": f"Dev1/ai{i + 7}",
                "daq_ntc_ch":     f"Dev1/ai{i - 1}",
                "fuse_rating_a":  2.0,
                "enabled":        True,
            }
            for i in range(1, 9)
        },
    },
    # B2-B4: same matrix family as B1, not yet wired for battery routing --
    # DMM/DAQ are shared (physically exist), no SMU/positions assigned yet.
    "B2": {**_placeholder_group(), "relay_matrix": "MATRIX_NUMATO_202", "dmm": "MAIN_DMM", "daq": "MAIN_DAQ"},
    "B3": {**_placeholder_group(), "relay_matrix": "MATRIX_NUMATO_202"},
    "B4": {**_placeholder_group(), "relay_matrix": "MATRIX_NUMATO_202"},

    # C-family -- MATRIX_NUMATO_203. C1 is intended to be NTC-only (a
    # second development USB DAQ, NTC_DAQ_USB6211 -- not yet added to
    # USB_DAQ_DEVICES, see docs/TODO.md) with no relay/SMU/DMM battery
    # routing; relay_matrix identifies the family now, ntc_daq assignment
    # is separate, still-pending work.
    "C1": {**_placeholder_group(), "relay_matrix": "MATRIX_NUMATO_203"},
    "C2": {**_placeholder_group(), "relay_matrix": "MATRIX_NUMATO_203"},
    "C3": {**_placeholder_group(), "relay_matrix": "MATRIX_NUMATO_203"},
    "C4": {**_placeholder_group(), "relay_matrix": "MATRIX_NUMATO_203"},
}


def group_size(group: str) -> int:
    """
    Number of positions this group owns -- len(BATTERY_GROUPS[group]
    ["positions"]), never a separately-tracked count that could drift from
    the dict itself. 0 for a disabled/placeholder group (empty positions).
    Raises KeyError if `group` is not a key in BATTERY_GROUPS.
    """
    return len(BATTERY_GROUPS[group].get("positions", {}))


def hardware_for_group(group: str) -> dict:
    """
    Centralized hardware-resolution model: Group -> Relay Matrix -> SMU ->
    DMM -> DAQ (-> NTC DAQ). The single place every workflow (Monitor
    Battery, Monitor Battery Scan, Charge/Discharge/Cycle Battery, NTC
    Group Scan, the future Workflow Simulator) resolves which physical
    devices a group uses -- no workflow should look up SMU_ASSIGNMENTS/
    DMM_CONFIGS/DAQ_CONFIGS/ETHERNET_DEVICES/USB_DAQ_DEVICES directly or
    pick a device positionally (e.g. next(iter(...))).

    Returns a dict with one "<role>_name"/"<role>_cfg" pair per role
    (relay_matrix/smu/dmm/daq/ntc_daq). A role's cfg is None if
    BATTERY_GROUPS[group] has no device assigned for it (e.g. Group C/D
    today) -- this is never silently substituted with another device;
    callers must check for None and refuse to activate hardware for that
    role.

    "ntc_daq" is resolved from BATTERY_GROUPS[group]["ntc_daq"] if set,
    else falls back to the group's own "daq" -- so a group with no
    temporary override simply uses its normal DAQ for NTC too (the eventual
    production shape, once a single rack DAQ serves every role). This
    fallback is what makes migrating off a temporary NTC DAQ override
    (e.g. the NI USB-6210) purely a config change: delete/repoint
    "ntc_daq" and resolution falls back to "daq" automatically.

    Raises KeyError if `group` is not a key in BATTERY_GROUPS.
    """
    grp = BATTERY_GROUPS[group]
    ntc_daq_key = grp.get("ntc_daq") or grp["daq"]
    return {
        "relay_matrix_name": compose_relay_resource_name(grp["relay_matrix"], grp.get("relay_range")),
        "relay_matrix_cfg":  RELAY_MATRIX_CONFIGS.get(grp["relay_matrix"]),
        "smu_name": grp["smu"],
        "smu_cfg":  SMU_ASSIGNMENTS.get(grp["smu"]),
        "dmm_name": grp["dmm"],
        "dmm_cfg":  DMM_CONFIGS.get(grp["dmm"]),
        "daq_name": grp["daq"],
        "daq_cfg":  DAQ_CONFIGS.get(grp["daq"]),
        "ntc_daq_name": ntc_daq_key,
        "ntc_daq_cfg":  _ALL_DAQ_CONFIGS.get(ntc_daq_key),
        # FUTURE PLANNED ARCHITECTURE -- see docs/architecture.md "Future
        # Architecture: Battery Sense Routing" and hardware/sense_router.py.
        # None for every group EXCEPT B1 (which declares "sense_channel": 1
        # below -- see "SenseRouter Deployment: MATRIX_NUMATO_201"); this is
        # purely a logical channel NUMBER, never a relay-matrix name or
        # physical relay -- that mapping lives in SENSE_ROUTING below,
        # resolved by hardware/sense_router.py, not here.
        "sense_channel": grp.get("sense_channel"),
    }


# TEMPORARY -- battery sense-routing deployment, first physical instance
# (see docs/architecture.md "Future Architecture: Battery Sense Routing"
# and "SenseRouter Deployment: MATRIX_NUMATO_201" for the full review).
# Maps B1's logical sense_channel (BATTERY_GROUPS["B1"]["sense_channel"]
# below) to relay 1 on MATRIX_NUMATO_201 -- deliberately NOT
# MATRIX_NUMATO_202 (B1's own battery-position relay matrix), to keep
# sense routing and battery-position control on physically separate
# relay modules with zero shared state. MATRIX_NUMATO_201 was confirmed
# unused for battery-position control by any enabled group before this
# assignment (A1-A4 reference it but are all disabled with no positions)
# -- see the architecture section above for the one known, accepted
# residual risk (it is main.py's legacy-path default relay matrix; do not
# run main.py while a sense-routing session is active).
#
# ConfigDrivenSenseRouter resolves "relay_matrix" through the SAME
# ETHERNET_DEVICES registry (and hardware/relay_factory.py::RelayFactory)
# every other relay-matrix role already uses -- adding a second Numato
# module, a rack-integrated matrix, or a different controller later is a
# config change here, never a code change.
SENSE_ROUTING = {
    1: {"relay_matrix": "MATRIX_NUMATO_201", "relay": 1},
}


def group_test_config(group: str) -> dict:
    """
    Companion resolver to hardware_for_group() -- returns this group's
    declared battery_type and test_setpoints (see BATTERY_GROUPS' own
    comments above for what these mean and don't mean). Both may be None
    if the group has no battery/test configured yet.

    This is a plain data accessor, not a validator -- it never raises and
    never checks a setpoint against BATTERY_CONFIGS or hardware capability.
    See utils/validators.py::validate_group_test_config() for that.

    Raises KeyError if `group` is not a key in BATTERY_GROUPS.
    """
    grp = BATTERY_GROUPS[group]
    return {
        "battery_type": grp.get("battery_type"),
        "test_setpoints": grp.get("test_setpoints"),
    }

# Relay matrix -- serial (COM port) -- MAIN_MATRIX / COM13.
#
# Hardware cleanup (post-Milestone-II Phase 3 review): this serial relay
# controller is NOT physically installed/connected -- commented out,
# deliberately not deleted, so it disappears from Hardware Discovery's
# "Relay (Serial)" group and Startup Device Validation's registry instead
# of reporting [FAIL] for hardware that isn't there. Production is, and
# has always been, the Numato Ethernet relay (ETHERNET_DEVICES/
# NUMATO_RELAY_MATRIX_CONFIG below) -- this serial path was diagnostic-only
# even when present (see hardware/relay_serial.py's module docstring).
#
# IMPORTANT -- do not uncomment RELAY_CONFIG alone: RELAY_SERIAL_CONFIGS
# below references RELAY_CONFIG by name unconditionally at import time.
# Both must be restored together, or every entry point that imports
# config.devices (main.py, test.py, everything) fails immediately with
# NameError. See docs/CONFIGURATION.md "Installed vs. Disabled Hardware".
#
# RELAY_CONFIG = {
#     "type":         "serial",
#     "name":         "MAIN_MATRIX",
#     "port":         "COM13",
#     "baud_rate":    9600,
#     "timeout":      2.0,
#     "num_channels": 8,
#     # TODO: replace these with the real protocol strings from your relay controller datasheet
#     "command_open":  "OPEN {ch}\r\n",
#     "command_close": "CLOSE {ch}\r\n",
#     "command_query": "QUERY {ch}\r\n",
# }

# Numato Relay Matrices -- Ethernet (Numato Lab 32 Channel Ethernet Relay Module)
# Set "type": "ethernet" to use NumatoRelayMatrix instead of SerialRelay.
# RelayFactory.create(...) on any entry here will return a NumatoRelayMatrix
# instance ("ethernet" names the transport interface, same as "serial" does --
# the concrete driver is specifically for this Numato hardware, not a generic
# vendor-neutral Ethernet relay). NOT a PXI-slot device -- see PXI_SLOTS[11]
# ("CHASSIS_RELAY_MATRIX") for the PXI-resident relay/switch card that is
# physically present in the rack but not the active relay driver.
# Reference protocol: utils/ethernet_relay_python.py (manufacturer example).
#
# Finalized NIPXI network plan -- static IPs on the link-local Numato subnet,
# DHCP disabled on both devices. 169.254.1.1 wa0s the Numato factory default
# (link-local, both units ship identical) -- no longer used now that each
# unit has its own reserved static address.
#
# Naming convention: each unit is named after its static IP's last octet
# (MATRIX_NUMATO_<octet>) so hardware ID, troubleshooting, rack labeling, and
# maintenance can all key off the same identifier -- no "MAIN"/"AUX" role
# implication, since both units are identical, currently-deployed hardware.
ETHERNET_DEVICES = {
    # Numato Relay Matrix at 169.254.1.201
    "MATRIX_NUMATO_201": {
        "type":          "ethernet",
        "driver":        "RELAY32ETHRL00",
        "name":          "MATRIX_NUMATO_201",
        "ip":            "169.254.1.201",
        "port":          23,                 # Numato Telnet port
        "username":      "admin",            # Telnet login (admin/admin, hardware-side)
        "user":          "admin",            # legacy alias, kept for compat -- same value
        "password":      "admin",
        "timeout":       5.0,
        # Settings.RELAY_COUNT is the single source of truth for relay count --
        # never hardcode 32 here or in any relay test.
        "num_channels":  Settings.RELAY_COUNT,
        "channel_count": Settings.RELAY_COUNT,  # alias -- same value, used by the matrix scan test
    },
    # Numato Relay Matrix at 169.254.1.202
    "MATRIX_NUMATO_202": {
        "type":          "ethernet",
        "driver":        "RELAY32ETHRL00",
        "name":          "MATRIX_NUMATO_202",
        "ip":            "169.254.1.202",
        "port":          23,
        "username":      "admin",
        "user":          "admin",
        "password":      "admin",
        "timeout":       5.0,
        "num_channels":  Settings.RELAY_COUNT,
        "channel_count": Settings.RELAY_COUNT,
    },
    # Numato Relay Matrix at 169.254.1.203
    "MATRIX_NUMATO_203": {
        "type":          "ethernet",
        "driver":        "RELAY32ETHRL00",
        "name":          "MATRIX_NUMATO_203",
        "ip":            "169.254.1.203",
        "port":          23,
        "username":      "admin",
        "user":          "admin",
        "password":      "admin",
        "timeout":       5.0,
        "num_channels":  Settings.RELAY_COUNT,
        "channel_count": Settings.RELAY_COUNT,
    },
}

# =============================================================================
# USB-attached DAQ devices -- NOT PXI-slot devices (no slot number, so these
# cannot live in PXI_SLOTS/be derived into DAQ_CONFIGS), same reasoning as
# ETHERNET_DEVICES/GPIB_INSTRUMENTS above having their own dict. Currently
# holds only the NI USB-6210: a TEMPORARY development stand-in for the
# future rack DAQ, used exclusively for NTC/temperature acquisition (see
# BATTERY_GROUPS[...]["ntc_daq"] and hardware_for_group() below) while the
# rack DAQ is not yet available. hardware/daq.py::DAQ needs no changes to
# support this -- it talks to any device purely through nidaqmx, with no
# PXI-specific assumptions, so a USB-6210 enumerates and reads exactly like
# a PXI DAQ card.
# =============================================================================

USB_DAQ_DEVICES = {
    "NTC_DAQ_USB6210": {
        "type":            "usb",
        "resource":        "Dev2",   # NI-MAX alias placeholder -- confirm/update
                                      # once the USB-6210 is physically attached
        "model":           "USB-6210",
        "nickname":        "NTC_DAQ_USB6210",
        # Must cover the full 0-5V divider swing (see hardware/temperature.py's
        # NTC_EXCITATION_V) with margin -- the USB-6210 supports a +/-10V
        # per-channel range.
        "voltage_range_v": 10.0,
        "role":            "TEMPORARY development NTC/temperature acquisition -- "
                            "stand-in for the future rack DAQ. Scoped to NTC "
                            "channels only (see BATTERY_GROUPS[...]['positions']"
                            "[...]['daq_ntc_ch']), not also voltage/current -- those "
                            "remain on MAIN_DMM/PRIMARY_SMU respectively, unaffected "
                            "by this device.",
        "enabled":         True,
    },
}

# Every DAQ-shaped device this project can resolve a group's DAQ role to,
# regardless of connection type -- PXI-slot-derived (DAQ_CONFIGS) plus
# hand-authored USB devices (USB_DAQ_DEVICES above). Used only by
# hardware_for_group()'s "ntc_daq" resolution; DAQ_CONFIGS itself stays
# purely PXI-slot-derived, unchanged, for every other purpose.
_ALL_DAQ_CONFIGS = {**DAQ_CONFIGS, **USB_DAQ_DEVICES}

# Legacy compatibility -- old role-based names, kept only in case other code
# or external scripts still import these directly.
MAIN_MATRIX_ETH = ETHERNET_DEVICES["MATRIX_NUMATO_201"]
AUX_MATRIX_ETH_1 = ETHERNET_DEVICES["MATRIX_NUMATO_202"]

# Backward-compat alias -- primary Numato unit, previously the sole config dict.
NUMATO_RELAY_MATRIX_CONFIG = ETHERNET_DEVICES["MATRIX_NUMATO_201"]

# Backward-compat alias -- this dict was previously named RELAY_ETH_CONFIG.
RELAY_ETH_CONFIG = NUMATO_RELAY_MATRIX_CONFIG

# =============================================================================
# Device enumeration -- name -> config, same model as SMU_ASSIGNMENTS.
# Used by test.py to let the user pick which instance to test when more than
# one device of a given type is configured. Add entries here as hardware is
# added; nothing else needs to change.
# =============================================================================

# Empty while RELAY_CONFIG (MAIN_MATRIX, COM13) is commented out above --
# see the "hardware cleanup" note there. Hardware Discovery's "Relay
# (Serial)" group and Startup Device Validation both already handle an
# empty dict here gracefully (report "no devices configured" / skip,
# never crash). Restore to `{RELAY_CONFIG["name"]: RELAY_CONFIG}` only
# when RELAY_CONFIG itself is uncommented again.
RELAY_SERIAL_CONFIGS = {}

# Every Numato Relay Matrix device, name -> config. Hardware Discovery,
# startup device validation, RelayEthernetTest, and every test_relay_*()
# function all iterate this dict -- add a new Numato unit to ETHERNET_DEVICES
# above and every one of those automatically covers it too, with no
# per-device code anywhere.
NUMATO_RELAY_MATRIX_CONFIGS = dict(ETHERNET_DEVICES)

# Backward-compat alias -- this dict was previously named RELAY_ETH_CONFIGS.
RELAY_ETH_CONFIGS = NUMATO_RELAY_MATRIX_CONFIGS


def _niswitch_relay_matrix_configs() -> dict:
    """
    Relay-matrix cfg dicts for every ENABLED PXI_SLOTS entry with
    category="switch" (today: PXI_SLOTS[11], the PXIe-2569, enabled=True).
    Shaped like an ETHERNET_DEVICES entry so RelayFactory/startup validation/
    the startup safety sweep treat it uniformly: "type": "niswitch" selects
    hardware/relay_niswitch.py (NIPXIe2569RelayMatrix). channel_count comes
    from the slot entry and is intentionally NOT defaulted; the driver
    refuses to connect if it differs from the card's reported relay count.
    """
    configs = {}
    for slot_cfg in PXI_SLOTS.values():
        if slot_cfg.get("category") != "switch" or not slot_cfg.get("enabled"):
            continue
        name = slot_cfg.get("nickname")
        count = slot_cfg.get("channel_count")
        configs[name] = {
            "type":          "niswitch",
            "name":          name,
            "resource":      slot_cfg.get("resource"),
            "model":         slot_cfg.get("model"),
            "slot":          slot_cfg.get("slot"),
            "category":      "switch",
            "num_channels":  count,
            "channel_count": count,
        }
        # Optional driver knobs, passed through only when the slot sets them.
        for key in ("topology", "debounce_timeout_ms", "relay_names", "simulate"):
            if key in slot_cfg:
                configs[name][key] = slot_cfg[key]
    return configs


# Vendor-neutral registry of EVERY relay matrix the system can drive,
# regardless of transport (Numato Ethernet today; PXI NI-SWITCH matrices
# such as the PXIe-2569). Generic consumers -- the startup
# safety sweep, startup device validation, BATTERY_GROUPS->matrix
# resolution (hardware_for_group()), SenseRouter -- iterate/look up THIS,
# so a new matrix is a config change, never a code change in any consumer.
# NUMATO_RELAY_MATRIX_CONFIGS above stays Numato-only on purpose: the
# Numato-specific diagnostics in test.py (RelayEthernetTest, Matrix Scan,
# Native Relay Coexistence Probe, ...) exercise native Numato primitives
# and must keep seeing only Numato units.
RELAY_MATRIX_CONFIGS = {**NUMATO_RELAY_MATRIX_CONFIGS, **_niswitch_relay_matrix_configs()}

# =============================================================================
# Operator-facing display names -- config-driven, derived from each device's
# own cfg dict (model/slot/ip/channel), never a hand-authored string per
# device. This is purely a presentation label for menus/logs/test output
# (test.py) -- internal identifiers (PXI_SLOTS/SMU_ASSIGNMENTS/ETHERNET_DEVICES
# nicknames and dict keys, "resource" strings, etc.) are completely unaffected
# and remain exactly as used elsewhere in the codebase today.
#
# Examples this produces from the current inventory:
#   PRIMARY_SMU      (PXIe-4141, slot 5)            -> "NI4141-Slot5"
#   HIGH_POWER_SMU    (PXIe-4139, slot 6)            -> "NI4139-Slot6"
#   AUX_SMU_1        (PXI-4130, slot 7, channel "1") -> "NI4130-Slot7-Ch1"
#   AUX_SMU_2        (PXI-4130, slot 8, channel "1") -> "NI4130-Slot8-Ch1"
#   MAIN_DMM         (PXI-4065, slot 3)              -> "NI4065-Slot3"
#   TEMP_MODULE      (PXIe-4353, slot 15)            -> "NI4353-Slot15"
#   CHASSIS_RELAY_MATRIX (PXIe-2569, slot 11)        -> "RelayMatrix-Slot11"
#   MATRIX_NUMATO_201 (ip 169.254.1.201)             -> "Numato-169.254.1.201"
# =============================================================================

def _model_number(model: str) -> str:
    """Strip the "PXIe-"/"PXI-" family prefix, e.g. "PXIe-4141" -> "4141".
    Falls back to the raw model string if it doesn't match that pattern."""
    return re.sub(r"^PXIe?-", "", model or "")


def device_display_name(cfg: dict) -> str:
    """
    Build an operator-facing hardware-identifying display name from a device
    cfg dict (a PXI_SLOTS entry, or one of SMU_ASSIGNMENTS/DAQ_CONFIGS/
    DMM_CONFIGS/ETHERNET_DEVICES' derived dicts) -- never a hardcoded string
    per device. Presentation only: does not affect any internal identifier
    (dict keys, "resource"/"nickname"/"name" fields) used elsewhere.
    """
    ip = cfg.get("ip")
    if ip:
        return f"Numato-{ip}"

    slot  = cfg.get("slot")
    model = cfg.get("model")

    if slot is None or not model:
        # Not a PXI-slot device with a known model (e.g. GPIB, serial relay) --
        # fall back to whatever identifier the caller already has.
        return cfg.get("nickname") or cfg.get("name") or "UNKNOWN_DEVICE"

    base = f"NI{_model_number(model)}-Slot{slot}"

    if cfg.get("category") == "switch":
        return f"RelayMatrix-Slot{slot}"

    # "channels_per_card" is only ever present on SMU config dicts (PXI_SLOTS
    # entries and SMU_ASSIGNMENTS, which doesn't carry "category") -- checking
    # for the key itself (rather than category == "smu") means this works
    # for both cfg shapes without needing "category" threaded through
    # SMU_ASSIGNMENTS too.
    if cfg.get("channels_per_card", 1) > 1:
        return f"{base}-Ch{cfg.get('smu_channel', '0')}"

    return base


def find_config_name(configs: dict, cfg: dict):
    """
    Reverse-lookup a device's dict key (e.g. "PRIMARY_SMU", "MAIN_DMM") given
    the enumeration dict it came from (SMU_ASSIGNMENTS/DAQ_CONFIGS/DMM_CONFIGS)
    and the resolved cfg dict itself (identity comparison, not equality --
    two distinct entries could otherwise have identical field values). Used
    for hardware traceability logging (see docs/architecture.md "Hardware
    Identity Traceability") so the run_summary/event_log name always matches
    the SAME config/devices.py dict key HardwareManager actually built the
    driver from -- avoids hardcoding a second copy of "MAIN_DMM"/"MAIN_DAQ"
    that could silently drift from the real default if it ever changes.
    Returns None if `cfg` is not (identically) one of `configs`' values.
    """
    for name, candidate in configs.items():
        if candidate is cfg:
            return name
    return None


def hardware_traceability_messages(snapshot: dict) -> list:
    """
    Build one human-readable event_log message per instrument present in
    `snapshot` (a run_summary hardware-identity dict -- smu_name/
    smu_resource/smu_model, dmm_*, daq_*, relay_matrix_* -- see
    data/storage.py's run_summary schema and docs/architecture.md "Hardware
    Identity Traceability"), plus a final confirmation message. A role
    missing from `snapshot` (e.g. no DMM configured for this run) is
    silently skipped, not reported as "N/A" -- an event_log entry implies
    "this instrument was in use", so an absent instrument gets no entry at
    all. Used identically by test_control/proto_test_sequence.py and
    test.py::_run_monitor_battery() so the traceability wording never
    drifts between test types.
    """
    messages = []
    for role, label in (("smu", "SMU"), ("dmm", "DMM"), ("daq", "DAQ"),
                        ("relay_matrix", "Relay matrix")):
        name = snapshot.get(f"{role}_name")
        if not name:
            continue
        model = snapshot.get(f"{role}_model") or "?"
        resource = snapshot.get(f"{role}_resource") or "?"
        messages.append(f"{label} in use: {name} ({model}, {resource})")
    messages.append("Hardware configuration snapshot recorded")
    return messages
