# NIPXI Configuration Reference

This file is the authoritative reference for all configuration parameters.  
Edit `config/settings.py` and `config/devices.py` before running.

---

## config/settings.py

All values are class-level attributes on `Settings`. Access them as `Settings.PARAM` or `self.s.PARAM` inside any class that receives `settings`.

### Project

| Parameter | Default | Type | Description |
|-----------|---------|------|-------------|
| `PROJECT_NAME` | `"NIPXI Battery Test System"` | str | Display name |
| `VERSION` | `"0.1.0"` | str | Software version |

### System mode

See `config/system_mode.py` and `docs/architecture.md` Section 9 for the full design.

| Parameter | Default | Type | Description |
|-----------|---------|------|-------------|
| `SYSTEM_MODE` | `"DEVELOPMENT"` | str | `"DEVELOPMENT"` \| `"VALIDATION"` \| `"PRODUCTION"`. Controls hardware startup strictness, database location, and (future) recovery. Validated at startup -- an unrecognized value is a `ValidationError`. |
| `RECOVERY_ENABLED_OVERRIDE` | `None` | bool \| None | `None` = use the active mode's default (see `config/system_mode.py` `MODE_POLICIES`). Set `True`/`False` to override regardless of mode. No recovery engine exists yet -- see `docs/DATABASE_ROADMAP.md` -- this is only the configuration hook. |

**DEVELOPMENT** (the default): hardware optional, a missing device warns and startup continues. **VALIDATION**: a missing device is reported as an error but the framework still launches. **PRODUCTION**: any missing device aborts startup (`HardwareInitError`) -- this was the *only* behavior before `SYSTEM_MODE` existed.

### Battery positions

Renamed from `NUM_CHANNELS` -- this constant has always meant "how many battery positions exist" (see `docs/architecture.md` Section 19), not a generic DAQ/electrical channel count.

| Parameter | Default | Type | Description |
|-----------|---------|------|-------------|
| `BATTERY_POSITIONS` | `8` | int | Total battery positions available |
| `GROUP_SIZE` | `8` | int | Battery positions served by one relay matrix (one `BATTERY_GROUPS` entry) |
| `ACTIVE_CHANNELS` | `[1..8]` | list[int] | Positions to test in a run (rename to `ACTIVE_POSITIONS` deliberately deferred -- would touch `test_control/` files outside this change's scope) |

### Battery limits

These are safety hard limits. The system raises `SafetyViolationError` if any is exceeded.

| Parameter | Default | Type | Description |
|-----------|---------|------|-------------|
| `BAT_VOLTAGE_MAX` | `4.7` | float (V) | Overvoltage cutoff |
| `BAT_VOLTAGE_MIN` | `3.5` | float (V) | Undervoltage cutoff |
| `BAT_CURRENT_MAX` | `1.0` | float (A) | Overcurrent cutoff (absolute value) |
| `BAT_TEMP_MAX_C` | `45.0` | float (degC) | Overtemperature cutoff |
| `BAT_TEMP_MIN_C` | `20.0` | float (degC) | Low-temperature warning (not enforced as e-stop) |

### Charge parameters (CC-CV)

| Parameter | Default | Type | Description |
|-----------|---------|------|-------------|
| `CHARGE_CURRENT_A` | `0.5` | float (A) | Constant-current phase target |
| `CHARGE_VOLTAGE_V` | `4.2` | float (V) | Constant-voltage phase target |
| `CHARGE_CUTOFF_A` | `0.15` | float (A) | End-of-charge: CV taper current threshold. 0.15 A matches the real HUB datasheet termination threshold (150 mA; was 0.05 A, an unconfirmed placeholder -- `docs/architecture.md` Section 75). Single global constant, no per-battery-type equivalent |
| `CHARGE_TIMEOUT_S` | `7200` | int (s) | Maximum charge duration before abort |

**Also consumed by SMU Functional Validation** (`test.py::_functional_smu()`, laboratory-only bench check): `CHARGE_VOLTAGE_V` is reused as the validation voltage, `CHARGE_CURRENT_A` as the current-limit/compliance value, and `BAT_VOLTAGE_MAX` (above) as the SMU's source range -- no separate test-voltage configuration exists or is needed. See README.md Section 8.1b and `docs/architecture.md` Section 12.6.

### Discharge parameters (CC)

**Discharge is a current-sink operation, not a negative-voltage source.** The SMU sinks `DISCHARGE_CURRENT_A` while the battery's own voltage is at (or above) `DISCHARGE_CUTOFF_V` -- it never sources a negative voltage to discharge a cell. See `hardware/smu.py::SMU.set_discharge_mode()`'s docstring ("Configure CC discharge (sink)") and `docs/architecture.md` Section 12.6.

| Parameter | Default | Type | Description |
|-----------|---------|------|-------------|
| `DISCHARGE_CURRENT_A` | `0.5` | float (A) | Constant discharge current (sink) |
| `DISCHARGE_CUTOFF_V` | `3.0` | float (V) | End-of-discharge voltage |
| `DISCHARGE_TIMEOUT_S` | `7200` | int (s) | Maximum discharge duration before abort |

> **Note:** `DISCHARGE_CUTOFF_V` (3.0 V) is a global fallback *target* and is deliberately below `BAT_VOLTAGE_MIN` (3.5 V, the global safety floor). The effective cutoff is clamped to never go below the active floor (`BAT_VOLTAGE_MIN`, or the selected battery's own `voltage_min_v` -- the floor wins); see `docs/architecture.md` Section 30.

### Per-group timeout override (validation only)

`CHARGE_TIMEOUT_S`/`DISCHARGE_TIMEOUT_S` above are process-wide defaults. A
single group's `config/devices.py::BATTERY_GROUPS[group]["test_setpoints"]`
may declare `charge_timeout_s`/`discharge_timeout_s` to use a different,
still-finite ceiling for that group only -- e.g. while validating EOC/EOD
termination on hardware whose actual charge/discharge rate is slower than
the 2-hour default assumes (see `docs/architecture.md` "Configurable
Validation Timeout" for the full design rationale and why this is
deliberately a **value override, never a boolean "disable timeout"**):

```python
"B1": {
    ...
    "test_setpoints": {
        "charge_current_a": 0.15,
        "charge_voltage_v": 3.7,
        "discharge_current_a": 0.15,
        "discharge_cutoff_v": 3.0,
        # VALIDATION ONLY -- remove before production use of this group.
        # See docs/architecture.md "Configurable Validation Timeout".
        "charge_timeout_s": 21600,     # 6h, vs. the 2h global default
        "discharge_timeout_s": 21600,  # 6h
    },
},
```

Both keys are optional -- omitting them (the default for every group today)
reproduces the exact prior behavior. `utils/validators.py::
validate_group_test_config()` rejects: a non-positive or non-numeric value,
a value above `Settings.MAX_TIMEOUT_OVERRIDE_S` (86400s / 24h -- a hard
ceiling; this is never a way to make a run effectively unbounded), and
**the override being present at all while `Settings.SYSTEM_MODE` is
`PRODUCTION`** -- an operator must explicitly remove it before running
that group in production, rather than the software silently protecting
them from a leftover validation setting.
> Verify these two values match your battery chemistry and update as needed.

### Charge mode (future architecture; only `CC_CV` is usable today)

**Illustrative only -- not applied to any real group today.** A group's
`test_setpoints` may optionally declare `charge_mode` (see
`docs/architecture.md` "Future Architecture: Configurable Charge Modes"
for the full design, including why `CV` validates as a recognized name
but is currently rejected outright rather than silently ignored):

```python
# Omitted, or explicit -- both mean exactly today's behavior:
"test_setpoints": {
    "charge_current_a": 0.5,
    "charge_voltage_v": 3.7,
    "discharge_current_a": 0.08,
    "discharge_cutoff_v": 3.0,
    "charge_mode": "CC_CV",   # optional; this is also the default
},
```

```python
# NOT YET USABLE -- ChargeSequence has no CV dispatch logic yet.
# validate_group_test_config() rejects this today with an explicit
# "recognized but not yet implemented" error, on purpose.
"test_setpoints": {
    "charge_current_a": 0.5,
    "charge_voltage_v": 3.7,
    "discharge_current_a": 0.08,
    "discharge_cutoff_v": 3.0,
    "charge_mode": "CV",
},
```

### Optional decision-strategy keys in `test_setpoints`

| Key | Default | Meaning |
|---|---|---|
| `eoc_voltage_source` | `"dmm"` | Voltage compared against `charge_voltage_v` for end-of-charge: `"dmm"` or `"smu"` (the SMU's own measured voltage). Safety, polarity, frozen-signal and logging always use the DMM. Unknown value -> `GroupConfigurationError`. See architecture.md Section 88.2 |
| `ntc_loss_policy` | `Settings.NTC_LOSS_POLICY` | `warn` / `stop_after_n` / `abort` |
| `ntc_loss_max_consecutive` | `Settings.NTC_LOSS_MAX_CONSECUTIVE` | int >= 1 |

No group declares any of them; absent keys keep the behavior from before they existed.

### System mode: Startup Safety Sweep policy

`ModePolicy.block_startup_on_sweep_fault` (`config/system_mode.py`): PRODUCTION = hard stop after the whole sweep; DEVELOPMENT/VALIDATION = report, acknowledge, continue with the affected SMU/relay matrix/group refused. See architecture.md Section 88.1.

`ModePolicy.allow_limited_workflow` (`config/system_mode.py`): True for DEVELOPMENT/VALIDATION, False for PRODUCTION. With zero ready groups the guided `main.py` runs a limited workflow (steps SKIPPED, exit 2) instead of ending FAILED (exit 1). See architecture.md Section 89.2.

### Battery sense routing (LIVE for B1; every other group is wired directly)

**B1 declares `"sense_channel": 1` in `config/devices.py` and `SENSE_ROUTING = {1: {"relay_matrix": "MATRIX_NUMATO_201", "relay": 1}}` is non-empty today (a TEMPORARY deployment, `docs/architecture.md` Section 73).** The example below is illustrative of the shape. See
`docs/architecture.md` "Future Architecture: Battery Sense Routing" for
the full design. A group may optionally declare a logical
`sense_channel` (a top-level group field, not a `test_setpoints` entry --
it is a hardware-wiring fact, not a test parameter):

```python
"B1": {
    "relay_matrix": "MATRIX_NUMATO_202",
    "smu": "AUX_SMU_1",
    "dmm": "MAIN_DMM",
    "daq": "MAIN_DAQ",
    "battery_type": "HUB",
    # Declared by B1 today (routes the DMM through MATRIX_NUMATO_201);
    # omitted by groups whose DMM is wired directly to the sense path.
    "sense_channel": 1,
    "test_setpoints": {...},
    "positions": {...},
},
```

The channel number is mapped to a physical relay matrix + relay via
`config/devices.py::SENSE_ROUTING` (only channel 1 is defined today; the
other entries below are illustrative):

```python
SENSE_ROUTING = {
    1: {"relay_matrix": "MATRIX_NUMATO_201", "relay": 1},
    2: {"relay_matrix": "MATRIX_NUMATO_201", "relay": 2},
    3: {"relay_matrix": "MATRIX_NUMATO_202", "relay": 1},
}
```

A group never names a relay module, IP, or physical relay number
directly -- only the logical channel. `relay_matrix` above reuses the
same `ETHERNET_DEVICES` nickname namespace every other `relay_matrix`
role already uses -- no separate backend registry is needed to add a
second Numato module or a future rack-integrated matrix.

### Runtime safety supervision

Behavior: `docs/architecture.md` Section 85. All values are uncalibrated starting points; none have been tuned on real runs.

| Parameter | Default | Description |
|-----------|---------|-------------|
| `LOOP_WATCHDOG_TIMEOUT_S` | `60.0` | Seconds without a loop `pet()` before the watchdog thread forces the emergency stop. Armed on the first pet. |
| `RELAY_HEARTBEAT_INTERVAL_S` | `10.0` | Interval of the relay readback heartbeat. `0` disables. |
| `STORAGE_MIN_FREE_MB_START` | `500` | Refuse to start a workflow below this free space on the `DATA_DIR` volume. |
| `STORAGE_WARN_FREE_MB` | `300` | Warn once below this. |
| `STORAGE_ABORT_FREE_MB` | `100` | Abort the run (`StorageFailureError`, standard shutdown) below this. |
| `STORAGE_CHECK_INTERVAL_S` | `30.0` | Free-space check interval. |
| `FROZEN_DETECTION_ENABLED` | `True` | Kill switch for frozen-signal detection. |
| `FROZEN_VOLTAGE_SAMPLES` / `FROZEN_VOLTAGE_EPSILON_V` | `60` / `0.0` | Identical-voltage window. Not applied in Monitor Battery or the charge CV hold. |
| `FROZEN_CURRENT_SAMPLES` / `FROZEN_CURRENT_EPSILON_A` | `60` / `0.0` | Identical-current window. |
| `FROZEN_CURRENT_MIN_ACTIVE_A` | `0.01` | Current is only judged when its magnitude is at least this. |
| `FROZEN_NTC_SAMPLES` / `FROZEN_NTC_EPSILON_V` | `300` / `0.0` | Identical NTC-voltage window. |
| `TERMINATION_GRACE_S` | `8.0` | Grace for SIGTERM/SIGHUP/Ctrl+Break before forced hardware shutdown. |
| `CONSOLE_CLOSE_GRACE_S` | `4.0` | Grace for console close/logoff/system shutdown (Windows kills the process shortly after regardless). |
| `RELAY_RANGE_VALIDATION_DWELL_S` | `2.0` | Per-relay closed-state dwell in Relay Range Validation (pre-existing). |

### Hardware audit trail (raw hardware log)

Fully additive and independent of `event_log`/`measurements`; see `docs/architecture.md` ("Hardware Audit Trail"). State-changing commands and every failure are always logged regardless of these flags.

| Parameter | Default | Description |
|-----------|---------|-------------|
| `ENABLE_RAW_HARDWARE_LOGGING` | `True` | Master switch. `False` = `HardwareManager` returns every device unwrapped (zero overhead) |
| `RAW_HW_LOG_MEASUREMENTS` | `True` | Whether successful routine measurement reads (`SMU.measure()`, `DMM.measure_dc_voltage()`, `DAQ.read_channel()`) are logged at all |
| `RAW_HW_MEASUREMENT_SAMPLE_RATE` | `10` | Log 1 in every N successful measurement calls (first always included); `1` = log every call. Never applies to failures or state-changing commands |

### Stabilization and sampling

| Parameter | Default | Type | Description |
|-----------|---------|------|-------------|
| `STABILIZATION_S` | `5.0` | float (s) | Wait **after SMU output enable** before measuring (electrical/output stabilization only). Not relay-related -- relay settling is `RELAY_SETTLE_TIME_S` below |
| `SAMPLE_RATE_HZ` | `1.0` | float (Hz) | DAQ acquisition rate during a cycle (one sampling-loop iteration per second) |
| `RELAY_SETTLE_TIME_S` | `2.0` | float (s) | Single global mandatory dead-time after every relay `open()`/`close()`, enforced centrally in `RelayBase` (`hardware/relay.py`). Must never be 0; callers never add their own relay-settle sleep |
| `CYCLE_REST_S` | `60.0` | float (s) | Rest between the charge and discharge phases of one Cycle Battery repetition (SMU already off, relay already open). Per-group override: `test_setpoints["cycle_rest_s"]` |
| `MAX_TIMEOUT_OVERRIDE_S` | `86400` | int (s) | Hard ceiling (24 h) for a per-group `charge_timeout_s`/`discharge_timeout_s` validation override; rejected above this and rejected entirely in PRODUCTION mode |
| `MONITOR_SCAN_SAMPLES` | `3` | int | DMM samples averaged per voltage reading |
| `MONITOR_SCAN_DWELL_TIME_S` | `30` | int (s) | Total CLOSED-state monitoring dwell per position in Monitor Battery Scan |
| `MONITOR_SCAN_DWELL_SAMPLE_INTERVAL_S` | `5` | int (s) | DMM/DAQ sample period during that dwell (interruptible, cancellation checked every interval) |
| `RELAY_MATRIX_SCAN_DWELL_S` | `5.0` | float (s) | ON-state dwell per relay in `test.py` Relay Matrix Scan only; independent of `RELAY_SETTLE_TIME_S`, which still applies on top |

### Safety

| Parameter | Default | Type | Description |
|-----------|---------|------|-------------|
| `ZERO_CURRENT_THRESHOLD_A` | `0.01` | float (A) | Current considered zero for relay-switch safety |
| `EMERGENCY_OUTPUT_OFF_MAX_ATTEMPTS` | `3` | int | Attempts `hardware/smu.py::SMU.emergency_output_off()` makes before giving up (failure path only; a first-attempt success adds no latency). `docs/architecture.md` Section 60 |
| `EMERGENCY_OUTPUT_OFF_RETRY_DELAY_S` | `0.3` | float (s) | Delay between those retry attempts |
| `NTC_LOSS_POLICY` | `"warn"` | str | What a Charge/Discharge run does when the NTC is lost mid-run: `warn` (keep running), `stop_after_n`, `abort`. Per-group override: `test_setpoints["ntc_loss_policy"]`. See architecture.md Section 88.3 |
| `NTC_LOSS_MAX_CONSECUTIVE` | `10` | int | Consecutive bad NTC samples before `stop_after_n` aborts. Per-group override: `test_setpoints["ntc_loss_max_consecutive"]` |
| `DMM_MEASUREMENT_MAX_CONSECUTIVE_FAILURES` | `3` | int | Consecutive (not cumulative) DMM read failures tolerated in the Charge/Discharge sampling loop before the run aborts; any successful read resets the count |
| `REVERSE_POLARITY_VOLTAGE_THRESHOLD_V` | `-0.5` | float (V) | Pre-output-enable check: a DMM reading at or below this raises `ReversePolarityError` (set below ADC/DMM offset noise on a near-zero cell, not at 0.0 V). `docs/architecture.md` Section 42 |
| `SMU_SENSE_WIRING_TOLERANCE_V` | `0.05` | float (V) | `test.py` SMU "Remote Sense Validation" only (no-load check: remote vs. local reading must agree within this). Validation threshold, unused by any production workflow |
| `SMU_VOLTAGE_READBACK_TOLERANCE_V` | `1e-4` | float (V) | Tolerance for `hardware/smu.py::SMU._verify_config_readback()` when comparing NI-DCPower's `voltage_level` attribute readback to the commanded value after `commit()`. This is an **attribute round-trip bound** (floating-point + instrument coercion to its nearest programmable step), NOT a measurement-accuracy figure -- `voltage_level` is a stored IVI setpoint the driver echoes back, not a new ADC measurement. See docs/architecture.md Section 12.6b. |
| `SMU_CURRENT_READBACK_TOLERANCE_A` | `1e-4` | float (A) | Same as above, for the `current_limit` attribute. |

### Proto Test Execution (Milestone 2 -- infrastructure validation, no battery)

| Parameter | Default | Type | Description |
|-----------|---------|------|-------------|
| `PROTO_TEST_SMU_NAME` | `"AUX_SMU_1"` | str | Which `SMU_ASSIGNMENTS` entry Proto Test Execution sources from (PXI-4130, Slot 7, channel `"1"`). Consulted only by `test.py::run_proto_test_execution()`; `HardwareManager`'s own default (first SMU listed) is unchanged |
| `PROTO_TEST_DWELL_S` | `5` | float (s) | **TEMPORARY** value (shortened for the first physical rack validation run; the comment in `config/settings.py` says to restore `120.0`, ~2 min, once the quick end-to-end check passes). Per-relay dwell time (output stays enabled this long before disabling and advancing). Reuses `CHARGE_VOLTAGE_V`/`CHARGE_CURRENT_A`/`BAT_VOLTAGE_MAX` above as the bench source point/current-limit/voltage-range and `ACTIVE_CHANNELS` above as the relay sequence -- no new duplicate voltage/current/channel-list constants. See `docs/architecture.md` Section 18 and `test_control/proto_test_sequence.py`. |

### PXI hardware (simulation mode only)

| Parameter | Default | Type | Description |
|-----------|---------|------|-------------|
| `PXI_SIMULATE` | `False` | bool | NI simulation mode (no hardware needed) |

Setting `PXI_SIMULATE = True` lets NI drivers run in simulation mode — useful for software development without access to the PXI rack. Results will be dummy values.

> **Changed:** VISA resource strings (`PXI_RESOURCE_DAQ`/`PXI_RESOURCE_DMM`/`PXI_RESOURCE_SMU1`/
> `PXI_RESOURCE_SMU2`) used to live here and were read directly by `HardwareManager`, duplicating
> the same values already in `config/devices.py`'s `SMU_ASSIGNMENTS`/`DAQ_CONFIG`/`DMM_CONFIG`.
> They have been removed from `Settings` -- **`config/devices.py` is now the only place VISA
> resource strings are set** (see the `config/devices.py` section below). Find your actual VISA
> resource strings in **NI-MAX** (Measurement & Automation Explorer), then edit `config/devices.py`.

### Ethernet relay (production)

| Parameter | Default | Type | Description |
|-----------|---------|------|-------------|
| `RELAY_COUNT` | `32` | int | Single source of truth for the Numato relay count. Flows into `NUMATO_RELAY_MATRIX_CONFIG["channel_count"]` in `config/devices.py` -- update here, not in the driver or any relay test, and never hardcode `32` elsewhere. |

### Serial relay (diagnostic only -- NOT production)

| Parameter | Default | Type | Description |
|-----------|---------|------|-------------|
| `RELAY_COM_PORT` | `"COM3"` | str | Windows COM port of the relay controller |
| `RELAY_BAUD_RATE` | `9600` | int | Serial baud rate |
| `RELAY_TIMEOUT_S` | `2.0` | float (s) | Serial read timeout |
| `RELAY_NUM_CHANNELS` | `8` | int | Number of relay channels (serial diagnostic path only) |

### DAQ channel lists

These lists map logical channel indices (0-based) to NI 6363 physical channel names.  
The default assumes a single NI 6363 at `Dev1`. Update if your DAQ resource name differs.

| Parameter | Default range | Description |
|-----------|---------------|-------------|
| `DAQ_VOLTAGE_CHANNELS` | `Dev1/ai0..ai7` | Battery voltage inputs (8 channels) |
| `DAQ_CURRENT_CHANNELS` | `Dev1/ai8..ai15` | Current shunt inputs (8 channels) |
| `DAQ_NTC_CHANNELS` | `Dev1/ai16..ai23` | NTC thermistor inputs (8 channels) |

### Logging

| Parameter | Default | Type | Description |
|-----------|---------|------|-------------|
| `LOG_LEVEL` | `"INFO"` | str | `DEBUG`, `INFO`, `WARNING`, or `ERROR` |
| `LOG_FILE` | `"logs/nipxi.log"` | str | Log file path |

### Data storage

**Mode-separated** (driven by `SYSTEM_MODE` above -- see `docs/DATABASE_ROADMAP.md` Section 1): each mode gets its own subdirectory and database file so DEVELOPMENT experiments can never collide with VALIDATION or PRODUCTION data.

| Parameter | Value (DEVELOPMENT, default) | Value (VALIDATION) | Value (PRODUCTION) | Type | Description |
|-----------|-------------------------------|---------------------|----------------------|------|-------------|
| `DATA_DIR` | `"data_output/development"` | `"data_output/validation"` | `"data_output/production"` | str | Root output directory for the active mode |
| *(no `DATABASE_FILE`)* | -- | -- | -- | -- | There is deliberately no single database constant anymore: a permanent index database (`run_summary`/`station_state`/`run_sequence`) and a monthly telemetry database `nipxi_<YYYY>_<MM>.db` (`measurements`/`event_log`/`raw_hardware_log`) live under `DATA_DIR`, resolved by `data/rotation.py` (`docs/architecture.md` Section 83). The `nipxi_dev.db`-style names in the examples below are the pre-split layout |
| `CSV_DIR` | `"data_output/development/csv"` | `".../csv"` | `".../csv"` | str | Per-channel CSV output directory |
| `REPORT_DIR` | `"data_output/development/reports"` | `".../reports"` | `".../reports"` | str | Generated reports directory |

**`station_state` table** (`data/storage.py::DataStorage`, same `DATABASE_FILE` as `measurements` above): **recovery/current-position only, as of Milestone II Phase 3.** One row per relay processed -- `channel`, `relay`, `state` (`ACTIVE`/`COMPLETED`/`FAILED`/`SAFETY_VIOLATION`/`CANCELLED`, reusing `utils/stop_reason.py::StopReason`), `timestamp`. Written via `DataStorage.record_execution_state()`, read via `DataStorage.get_last_execution_state()` (always the latest row across all run_ids -- used to display, never auto-resume, the previous execution's last known position at startup). The historical SMU/DMM measurement payload columns still exist on this table for backward compatibility with rows written before Phase 3, but new code no longer populates them -- that data now lives in `measurements` (see below), the authoritative historical result store for every test type. Deliberately a separate table from `measurements` -- station/execution position is a different concern from a per-sample result, not part of the `StorageBackend` abstract interface. See `docs/architecture.md` Section 18b.

**`run_summary` table** -- one row per run: `id` (the operator-facing Run Number), `run_id`, `test_type`, `start_time`/`end_time`/`duration_s`, `stop_reason`, `result`, and (nullable, `N/A` for Proto Test) battery-config snapshot and `capacity_ah`/`energy_wh`/`cycle_count`. Also carries Monitor Battery's voltage summary (nullable, `N/A` for every other `test_type`): `start_voltage`/`end_voltage`/`min_voltage`/`max_voltage`/`average_voltage`/`sample_count`. And a hardware-identity snapshot (nullable per role -- `dmm_*` is `NULL` when no DMM was configured): `smu_name`/`smu_resource`/`smu_model`, `dmm_name`/`dmm_resource`/`dmm_model`, `daq_name`/`daq_resource`/`daq_model`, `relay_matrix_name`/`relay_matrix_resource`/`relay_matrix_model` -- which physical instrument (by `config/devices.py` dict key, VISA resource/IP, and model) was actually connected for this run. Written via `DataStorage.start_run_summary()`/`finish_run_summary()`. See `docs/architecture.md` Section 18/20a/22.

**`event_log` table** -- fine-grained, timestamped runtime narrative (relay activated/deactivated, output enabled, measurement acquired, battery/hardware configuration traceability, ...) -- NOT a replacement for logger output; only meaningful runtime transitions are recorded. Includes one entry per connected instrument ("SMU in use: ...", "DMM in use: ...", etc.) before the first relay closes, in addition to the battery-selection sequence. Written via `DataStorage.log_event()`, read via `get_recent_events()`. See `docs/architecture.md` Section 18a/18b/22.

### Inspecting the database manually

**From within `test.py`: MENU item 12, "Database Tools"** -- a submenu (`test.py::test_database_tools()`) that reads the real project database read-only: View Latest Run / View Latest Event Log / View Latest Measurements / View Station State / Database Statistics, plus the original storage-layer and SQLite-foundation regression self-tests (relocated here from their own former top-level MENU entries -- see `docs/architecture.md` Section 23g/23h). No new read path -- built entirely on `DataStorage`'s existing `get_last_run_summary()`/`get_recent_events()`/`get_measurements()`/`get_last_execution_state()`.

**Recommended external tool: [DB Browser for SQLite](https://sqlitebrowser.org/)** (free, GUI) -- open `data_output/<mode>/nipxi_<mode>.db` directly, browse `measurements`/`station_state`/`run_summary`/`event_log` as tables, and run ad hoc SQL from its "Execute SQL" tab. The `sqlite3` CLI works too for quick one-off queries (`sqlite3 data_output/development/nipxi_dev.db`) if you don't want to install anything.

**Example queries:**
```sql
-- run_summary: list all runs, most recent first
SELECT id AS run_number, run_id, test_type, start_time, stop_reason, result
FROM run_summary ORDER BY id DESC;

-- measurements: everything from one run (channel/relay both shown --
-- see docs/architecture.md's discussion of why they're separate columns)
SELECT channel, relay, test_type, phase_detail,
       smu_measured_v, smu_measured_i, dmm_measured_v, in_compliance
FROM measurements WHERE run_id = '<run_id>' ORDER BY id;

-- station_state: current/last recovery position (narrowed, Phase 3 --
-- no measurement columns expected here anymore)
SELECT channel, relay, state, timestamp FROM station_state ORDER BY id DESC LIMIT 1;

-- event_log: the full runtime narrative for one run
SELECT timestamp, level, message FROM event_log WHERE run_id = '<run_id>' ORDER BY id;
```

After a successful Proto Test Execution run, **all four tables** should contain rows for that `run_id` -- `measurements` (one row per relay cycled), `station_state` (one `ACTIVE` row per relay plus one final terminal row), `run_summary` (exactly one row), and `event_log` (several rows per relay). Before Phase 3, only `station_state` was populated -- if you're comparing against an older run, expect that difference.

---

## config/devices.py

Physical device mapping. Update to match your hardware wiring.

### BATTERY_CONFIGS

Battery type/model catalog -- the real battery types (`HUB`, `SB`), physical specs (chemistry, capacity, voltage/current/temperature limits), independent of which position a battery currently occupies. It IS consumed by `SafetyMonitor` (via `set_battery_limits(battery_cfg)`), `ChargeSequence`/`DischargeSequence` and `utils/validators.py::validate_group_test_config()` (setpoint <= battery limit and <= SMU `max_current_a`); the global `BAT_*` settings are only the fallback when no `battery_cfg` is supplied (`docs/architecture.md` Sections 28, 30, 75).

The battery type of a run comes from `BATTERY_GROUPS[group]["battery_type"]`, never from operator input or position wiring (Section 40).

**Confirmed vs. assumed:** `HUB` values are confirmed from a real cell datasheet (Section 75); `SB` values are still mostly assumed placeholders (only `nominal_voltage_v` and `capacity_ah` are confirmed). Do not treat an "unconfirmed" value as verified. Current values (read from `config/devices.py`; the file is authoritative):

| Field | `HUB` | `SB` |
|---|---|---|
| `nominal_voltage_v` | `3.6` (confirmed) | `3.7` (confirmed) |
| `voltage_max_v` | `4.2` (confirmed) | `4.2` (unconfirmed placeholder) |
| `voltage_min_v` | `2.75` (confirmed) | `3.0` (unconfirmed placeholder) |
| `capacity_ah` | `3.05` (confirmed, rated) | `0.16` (confirmed) |
| `max_charge_current_a` | `2.0` (confirmed, typical) | `0.6` (TEMPORARY, orphaned -- no group uses SB today) |
| `max_discharge_current_a` | `2.0` (confirmed, lower bound of range) | `0.16` (unconfirmed placeholder) |
| `max_temp_c` | `45.0` (unconfirmed placeholder) | `45.0` (unconfirmed placeholder) |
| `chemistry` / `form_factor` | `"Li-ion"` / `None` (unconfirmed) | `"Li-ion"` / `None` (unconfirmed) |

### BATTERY_CHANNELS (removed -- positions now live inside each group)

The former global `BATTERY_CHANNELS` dict (flat, global position numbering) no longer exists in `config/devices.py`. Each group in `BATTERY_GROUPS` owns its own `"positions"` dict, keyed by position-within-group (1-based, exactly what the operator selects as "Position N"):

```python
"positions": {
    i: {
        "relay_address":  i,               # unique only WITHIN this group's relay matrix
        "daq_voltage_ch": f"Dev1/ai{i-1}", # INACTIVE placeholder (voltage comes from the DMM)
        "daq_current_ch": f"Dev1/ai{i+7}", # INACTIVE placeholder (current comes from the SMU)
        "daq_ntc_ch":     f"Dev1/ai{i-1}", # NTC thermistor input, B1: Dev1/ai0-ai7 (bench-confirmed)
        "fuse_rating_a":  2.0,
        "enabled":        True,
    } for i in range(1, 9)
}
```

`utils/device_validator.py` validates position ownership per group/matrix (Sections 48, 49, 53). **Important:** verify that `relay_address` matches the physical relay wiring on the BLOSS Hub PCB -- a mismatch connects the wrong battery to the SMU/DMM.

**`enabled` is reused, not duplicated, for NTC scanning:** the DAQ-based NTC channel scan in `test.py::test_sensors()` iterates exactly the positions where `enabled: True` and reads each one's `daq_ntc_ch` -- disabling a position automatically removes it from that scan. See `docs/architecture.md` Section 23a.

### BATTERY_GROUPS

Battery Groups are a relay routing architecture, **not** a purely logical grouping -- each group corresponds to one physical relay matrix (`docs/architecture.md` Sections 19, 49). Locked naming: `A1-A4` (`MATRIX_NUMATO_201`), `B1-B4` (`MATRIX_NUMATO_202`), `C1-C4` (`MATRIX_NUMATO_203`). Only **B1** has real hardware and positions today; every other group is a disabled placeholder (`_placeholder_group()`: all roles `None`, `enabled: False`, empty `positions`).

```python
BATTERY_GROUPS = {
    "A1": {**_placeholder_group(), "relay_matrix": "MATRIX_NUMATO_201"},   # A2-A4 likewise
    "B1": {
        "relay_matrix": "MATRIX_NUMATO_202", "enabled": True,
        "smu": "AUX_SMU_1",        # TEMPORARY (was PRIMARY_SMU) -- see devices.py comment
        "dmm": "MAIN_DMM", "daq": "MAIN_DAQ",
        "battery_type": "HUB",
        "sense_channel": 1,        # logical channel -> SENSE_ROUTING
        "test_setpoints": {...},   # VALIDATION ONLY / TEMPORARY values -- see devices.py
        "positions": {...},        # 8 positions, see above
    },
    "B2": {...placeholder, relay_matrix MATRIX_NUMATO_202...},             # B3-B4 likewise
    "C1": {**_placeholder_group(), "relay_matrix": "MATRIX_NUMATO_203"},   # C2-C4 likewise
}
```

Helpers: `group_size(group)` (= `len(positions)`), `hardware_for_group(group)` (Group -> relay matrix -> SMU -> DMM -> DAQ, plus `ntc_daq`/`sense_channel`), `group_test_config(group)`. Only `enabled=True` groups can be selected in the operator workflows. The current B1 `test_setpoints` are marked `VALIDATION ONLY`/`TEMPORARY` in `config/devices.py` and must be reviewed before any production use.

### PXI_SLOTS -- single source of truth for the PXI chassis

`config/devices.py::PXI_SLOTS` is the one place every PXI-slot resource string/
model is hand-authored, confirmed against the real rack (NI-MAX detection).
`SMU_ASSIGNMENTS`/`DAQ_CONFIG(S)`/`DMM_CONFIG(S)` below are **derived** from it
by `category` -- edit `PXI_SLOTS`, not those dicts, when hardware changes.

```python
PXI_SLOTS = {
    5: {
        "slot": 5, "resource": "PXI1Slot5", "model": "PXIe-4141",
        "nickname": "PRIMARY_SMU", "driver_family": "nidcpower",
        "category": "smu", "role": "...", "enabled": True,
        "channels": list(range(1, 9)),
        "validation_notes": "...",
    },
    # ... one entry per real slot -- see config/devices.py for the full,
    # current inventory (SMUs, DAQs, DMM, plus the PXI-resident relay/switch
    # card; the temperature module entry (slot 15) is commented out)
}
```

Every entry has: `slot`, `resource`, `model`, `nickname` (role-based, not just
the model number), `driver_family`, `category` (`smu`/`daq`/`dmm`/`switch`/
`temperature` -- used to derive the per-type dicts below), `role`, `enabled`,
and `validation_notes` where the real rack differs from what was originally
planned (see `flowcharts/vi plan.md`). **Note:** `enabled` is essentially documentation
today -- Hardware Discovery, `test_daq()`/`test_temperature_module()`, and
`utils/device_validator.py` filter by `category`, not by `enabled`. The one
exception is `config/devices.py::_niswitch_relay_matrix_configs()`, which
only exposes `category="switch"` entries that have `enabled=True`. An entry
actually stops being probed/tested only when it is removed or commented out
of `PXI_SLOTS` entirely (this is how slots 15/17/18 are disabled) -- see
"Installed vs. Disabled Hardware" below.

Not a PXI slot: `GPIB_INSTRUMENTS` documents the separate NI-488.2/GPIB0
interface detected in the rack -- no instrument model confirmed at that
address yet, kept `enabled: False` until one is.

### Installed vs. Disabled Hardware

**Currently installed and validated on the physical rack** (Hardware Bring-Up Milestone 1 / Proto Test Execution, `docs/MILESTONES.md`):

| Nickname | Slot/Address | Model |
|---|---|---|
| `PRIMARY_SMU` | Slot 5 | PXIe-4141 |
| `HIGH_POWER_SMU` | Slot 6 | PXIe-4139 |
| `AUX_SMU_1` | Slot 7, channel `"1"` | PXI-4130 |
| `AUX_SMU_2` | Slot 8, channel `"1"` | PXI-4130 |
| `MAIN_DAQ` | Slot 2 | PXIe-6363 |
| `MAIN_DMM` | Slot 3 | PXI-4065 |
| `MATRIX_NUMATO_201` | 169.254.1.201 | Numato 32-ch Ethernet Relay |
| `MATRIX_NUMATO_202` | 169.254.1.202 | Numato 32-ch Ethernet Relay |
| `CHASSIS_RELAY_MATRIX` | Slot 11 | PXIe-2569 (`enabled=True`; `niswitch` driver implemented; not assigned to any group; `niswitch` package required) |

**Intentionally disabled -- not physically installed** (hardware cleanup pass following the Milestone II Phase 3 review): the `PXI_SLOTS`/`RELAY_CONFIG` entries below are commented out in `config/devices.py`, not deleted, so they disappear entirely from Hardware Discovery/`Test DAQ`/`Test Temperature Module`'s device lists instead of reporting `[FAIL]` for hardware that was never installed:

| Nickname | Slot/Address | Model | Why disabled |
|---|---|---|---|
| `TEMP_MODULE` | Slot 15 | PXIe-4353 | Not physically installed |
| `EXPANSION_DAQ` | Slot 17 | PXIe-6368 | Not physically installed |
| `PRECISION_DAQ` | Slot 18 | PXIe-6365 | Not physically installed |
| `MAIN_MATRIX` (serial relay) | COM13 | Generic serial relay | Not physically installed/connected -- production has always been the Numato Ethernet relay above; this was diagnostic-only even when present |

**To re-enable:** uncomment the corresponding `PXI_SLOTS` entry (or `RELAY_CONFIG`) in `config/devices.py`. **`RELAY_CONFIG` has one hard dependency to restore correctly:** `RELAY_SERIAL_CONFIGS` references `RELAY_CONFIG` by name -- both must be uncommented/restored together (`RELAY_SERIAL_CONFIGS = {RELAY_CONFIG["name"]: RELAY_CONFIG}`), or `import config.devices` fails immediately with `NameError` for every entry point in the application. Nothing else needs to change -- `SMU_ASSIGNMENTS`/`DAQ_CONFIGS`/`DMM_CONFIGS` are all *derived* from `PXI_SLOTS`, so an uncommented entry reappears in every downstream dict automatically.

**Effect on Proto Test Execution / Battery Cycling:** none. `HardwareManager` never constructs `EXPANSION_DAQ`/`PRECISION_DAQ`/`TEMP_MODULE`/the serial relay regardless of whether they're configured -- disabling them only affects the discovery/validation menu surface.

### SMU_ASSIGNMENTS (derived from PXI_SLOTS, category="smu")

Every SMU-category slot is listed (so Hardware Discovery / test.py can see
and individually test each physical SMU); `HardwareManager` still only ever
connects the FIRST entry (`next(iter(SMU_ASSIGNMENTS.values()))`) as the one
SMU actively driving the battery test sequence -- today that resolves to
`PRIMARY_SMU` (`PXI1Slot5`, `PXIe-4141`), since `PXI_SLOTS` lists it before
the other three. The `test.py` Sequence workflows instead resolve the SMU
per group via `hardware_for_group()` (B1 currently -> `AUX_SMU_1`, a
TEMPORARY assignment). Concurrent multi-SMU/multi-group execution is not
wired into the operator entry points.

**`smu_channel` / `channels_per_card`:** every SMU entry also carries the
NI-DCPower channel this instance opens (`smu_channel`, a channel name string
e.g. `"0"`/`"1"`) and the card's physical NI-DCPower channel count
(`channels_per_card` -- `1` for the single-channel `PRIMARY_SMU`/
`HIGH_POWER_SMU`, `2` for the two-channel `AUX_SMU_1`/`AUX_SMU_2` PXI-4130
units). `hardware/smu.py::SMU.connect()` opens its `nidcpower.Session` scoped
to exactly this one channel -- config-driven, never hardcoded in the driver.
This is required for multi-channel cards: an unscoped session on a 2-channel
PXI-4130 raises NI-DCPower error `-1074118522` ("single channel must be
specified") on any repeated-capability property/method, which is exactly
what a real rack bring-up found and this field fixes (see
`docs/architecture.md` Section 12.6a). Confirmed on physical hardware:
`AUX_SMU_1` and `AUX_SMU_2` are both wired to channel `"1"`.

| Nickname | Slot | Model | `smu_channel` | `channels_per_card` |
|---|---|---|---|---|
| `PRIMARY_SMU` | 5 | PXIe-4141 | `"0"` | 1 |
| `HIGH_POWER_SMU` | 6 | PXIe-4139 | `"0"` | 1 |
| `AUX_SMU_1` | 7 | PXI-4130 | `"1"` (confirmed) | 2 |
| `AUX_SMU_2` | 8 | PXI-4130 | `"1"` (confirmed) | 2 |

**`sense_mode` (optional SMU config key):** `SMU_ASSIGNMENTS` entries carry `"sense_mode": cfg.get("sense_mode")`, read from the `PXI_SLOTS` entry. `None` (the default) means the session's sense property is never touched, so NI-DCPower's default -- LOCAL -- applies. `"local"` / `"remote"` makes `hardware/smu.py::SMU._configure_current_source()` apply and verify it; any other value raises `SMUError` at construction. **No production config sets it** (remote sense is not used in production -- `docs/architecture.md` Sections 86-87).

**`max_current_a`:** every SMU entry also carries the card's rated current ceiling (`PRIMARY_SMU` = `0.1` A, `HIGH_POWER_SMU` = `3.0` A, `AUX_SMU_1`/`AUX_SMU_2` = `1.0` A), used by `validate_group_test_config()` to reject setpoints above it. Group B1 is currently assigned `AUX_SMU_1` (a TEMPORARY reassignment in `BATTERY_GROUPS["B1"]["smu"]`).

### DAQ_CONFIG / DAQ_CONFIGS (derived from PXI_SLOTS, category="daq")

`DAQ_CONFIG` (singular) is `DAQ_CONFIGS["MAIN_DAQ"]` -- the one DAQ
`HardwareManager` actually connects. `EXPANSION_DAQ`/`PRECISION_DAQ` (slots
17/18) are not installed and their `PXI_SLOTS` entries are commented out, so
`DAQ_CONFIGS` contains only `MAIN_DAQ` today (see "Installed vs. Disabled
Hardware" above).

**Known limitation:** unlike `SMU_ASSIGNMENTS` (which `HardwareManager`
resolves by slot order, `next(iter(SMU_ASSIGNMENTS.values()))` -- nickname-
agnostic), `DAQ_CONFIG` is looked up by the literal string `"MAIN_DAQ"`.
Renaming `PXI_SLOTS[2]`'s `nickname` away from `"MAIN_DAQ"` raises a
`KeyError` at `import config.devices` time -- before any test or hardware
communication runs, since every entry point imports this module. See
"Hardware Replacement Procedure" below.

### DMM_CONFIG / DMM_CONFIGS (derived from PXI_SLOTS, category="dmm")

`DMM_CONFIG` (singular) is `DMM_CONFIGS["MAIN_DMM"]` -- currently the only
DMM in the rack. Same known limitation as `DAQ_CONFIG` above: it is looked
up by the literal nickname `"MAIN_DMM"`, not resolved by slot order.

### Hardware Replacement Procedure

**Goal:** replace a PXI card by editing only `PXI_SLOTS` (model, resource,
nickname, role, etc.), with no other code or config change required.

**What this already covers (PXI_SLOTS-only, verified):**
- Changing a card's `model`/`resource` while keeping its `nickname` --
  any category (SMU, DMM, DAQ, Temperature Module).
- Changing a **SMU**'s `nickname` (e.g. `PRIMARY_SMU` -> `NEW_SMU`) --
  `HardwareManager` resolves the active SMU by slot order
  (`next(iter(SMU_ASSIGNMENTS.values()))`), never by name.

**What still requires a second, explicit edit today:**
- Changing the **DAQ** or **DMM** `nickname` away from `"MAIN_DAQ"` /
  `"MAIN_DMM"` also requires updating the corresponding lookup in
  `config/devices.py`:
  ```python
  DAQ_CONFIG = DAQ_CONFIGS["MAIN_DAQ"]   # update the key, or switch to
  DMM_CONFIG = DMM_CONFIGS["MAIN_DMM"]   # next(iter(...)) to avoid this entirely
  ```
  Forgetting this raises `KeyError` at `import config.devices` time (i.e.
  the whole application fails to start, not just one test).
- Replacing the DAQ card (or moving it to a different chassis slot) may
  change the NI-MAX device alias NI-MAX assigns it. each `BATTERY_GROUPS[...]["positions"]` entry's
  `daq_voltage_ch`/`daq_current_ch`/`daq_ntc_ch` hardcode this alias as the
  literal `"Dev1"`, independent of `PXI_SLOTS[2]["resource"]` -- this is a
  hardware/software boundary limit (NI-MAX assigns the alias; it cannot be
  derived from a chassis slot string in software) and must be reconfirmed
  against NI-MAX and updated by hand after any DAQ change.

**Not required, but recommended to avoid stale documentation:**
- `utils/constants.py`'s `CARD_*` block duplicates model/slot/nickname
  information as comments/constants. It is not read by any code (verified),
  so it cannot break anything, but it will silently go stale after a
  hardware swap unless updated by hand alongside `PXI_SLOTS`.

### RELAY_CONFIG (serial -- diagnostic only, NOT production; currently commented out)

`RELAY_CONFIG` / `SerialRelay` (COM13) is **commented out** in `config/devices.py` (the serial relay is not installed; `RELAY_SERIAL_CONFIGS = {}`). When it was present it was used only for bench diagnostics via `test.py` and never selected by `main.py` or any operator workflow -- production relay control always goes through `ETHERNET_DEVICES` / `NumatoRelayMatrix` below. To re-enable, restore `RELAY_CONFIG` and `RELAY_SERIAL_CONFIGS = {RELAY_CONFIG["name"]: RELAY_CONFIG}` together (see "Installed vs. Disabled Hardware"). The commented-out entry is `type="serial"`, `name="MAIN_MATRIX"`, `port="COM13"`, `baud_rate=9600`, `timeout=2.0`, `num_channels=8`, with placeholder `command_open/close/query` strings still marked `TODO` in the file. `Settings.RELAY_COM_PORT` (`"COM3"`) and the other `RELAY_*` serial settings are separate legacy defaults.

### ETHERNET_DEVICES / NUMATO_RELAY_MATRIX_CONFIG (Ethernet -- PRODUCTION)

`ETHERNET_DEVICES` holds every Numato Lab 32-Channel Ethernet Relay Module in the finalized NIPXI network plan -- currently `MATRIX_NUMATO_201`, `MATRIX_NUMATO_202` and `MATRIX_NUMATO_203` (the `C` family's matrix; no enabled group uses it today), named after their static IP's last octet for easier hardware ID/troubleshooting/rack labeling. `NUMATO_RELAY_MATRIX_CONFIG` is a backward-compat alias for `ETHERNET_DEVICES["MATRIX_NUMATO_201"]`; `NUMATO_RELAY_MATRIX_CONFIGS` aliases the whole `ETHERNET_DEVICES` dict. The old role-based names `MAIN_MATRIX_ETH`/`AUX_MATRIX_ETH_1` are kept as legacy compat aliases pointing at `MATRIX_NUMATO_201`/`MATRIX_NUMATO_202` respectively, for any code that still imports them directly. `NumatoRelayMatrix` is the production relay control path: `main.py -> HardwareManager -> RelayFactory -> NumatoRelayMatrix -> Numato Relay`. `NumatoRelayMatrix.close(ch)`/`open(ch)` enforce a mandatory all-off -> verify -> activate -> verify safety sequence -- see [architecture.md section 6a](architecture.md#6a-mandatory-relay-safety-sequence).

Validated settings -- static IPs, DHCP disabled (`.201`/`.202` confirmed reachable -- ping, web interface, Telnet login, and relay command/readback all work; `.203` is defined in config with the same shape, its physical presence is not recorded in this document):

```python
ETHERNET_DEVICES = {
    # Numato Relay Matrix at 169.254.1.201
    "MATRIX_NUMATO_201": {
        "type":          "ethernet",
        "driver":        "RELAY32ETHRL00",
        "name":          "MATRIX_NUMATO_201",
        "ip":            "169.254.1.201",  # static -- DHCP disabled
        "port":          23,               # validated -- Numato default Telnet port
        "username":      "admin",          # validated Telnet credentials
        "password":      "admin",          # validated Telnet credentials
        "timeout":       5.0,
        "num_channels":  32,               # physical relay count on the 32-ch module
        "channel_count": 32,
    },
    # Numato Relay Matrix at 169.254.1.202
    "MATRIX_NUMATO_202": {
        "type":          "ethernet",
        "driver":        "RELAY32ETHRL00",
        "name":          "MATRIX_NUMATO_202",
        "ip":            "169.254.1.202",  # static -- DHCP disabled
        "port":          23,
        "username":      "admin",
        "password":      "admin",
        "timeout":       5.0,
        "num_channels":  32,
        "channel_count": 32,
    },
    # "MATRIX_NUMATO_203": same shape, ip 169.254.1.203 (see config/devices.py)
}
```

`169.254.1.1` was the Numato factory default (link-local) on both units before static IPs were assigned -- no longer used in active configuration.

---

## Finding NI resource strings

1. Open **NI-MAX** (Start -> National Instruments -> NI Measurement & Automation Explorer)
2. Expand **Devices and Interfaces**
3. Expand your PXI chassis
4. Right-click each instrument -> **Properties** -> note the **Resource Name** field

Confirmed real rack inventory (see `config/devices.py::PXI_SLOTS` for the
authoritative, current version -- this table is a snapshot, not the source
of truth):

| Slot | Instrument | Resource string | Nickname |
|------|------------|-----------------|----------|
| 2 | PXIe-6363 | `PXI1Slot2` | `MAIN_DAQ` |
| 3 | PXI-4065 | `PXI1Slot3` | `MAIN_DMM` |
| 5 | PXIe-4141 | `PXI1Slot5` | `PRIMARY_SMU` |
| 6 | PXIe-4139 | `PXI1Slot6` | `HIGH_POWER_SMU` |
| 7 | PXI-4130 | `PXI1Slot7` | `AUX_SMU_1` |
| 8 | PXI-4130 | `PXI1Slot8` | `AUX_SMU_2` |
| 11 | PXIe-2569 | `PXI1Slot11` | `CHASSIS_RELAY_MATRIX` (driver `hardware/relay_niswitch.py`, relay type `niswitch`; Numato remains the production relay) |
| 15 | PXIe-4353 + TB-4353/0 | `PXI1Slot15` | `TEMP_MODULE` (NOT INSTALLED -- entry commented out in `config/devices.py`) |
| 17 | PXIe-6368 | `PXI1Slot17` | `EXPANSION_DAQ` (NOT INSTALLED -- commented out) |
| 18 | PXIe-6365 | `PXI1Slot18` | `PRECISION_DAQ` (NOT INSTALLED -- commented out) |
| -- | NI-488.2 | `GPIB0` | unconfirmed instrument -- see `GPIB_INSTRUMENTS` |

Update `config/devices.py::PXI_SLOTS` accordingly -- not `config/settings.py`,
and not `SMU_ASSIGNMENTS`/`DAQ_CONFIG`/`DMM_CONFIG` directly (those are
derived from `PXI_SLOTS`, see above).

---

## Validating configuration

Two separate checks, both gate `test.py`'s menu automatically (`preflight_check()`) and can also be run individually:

```bash
python test.py
# Choose: "Test Configuration"           -- validate_settings(): Settings values (voltages,
#                                            currents, timeouts, RELAY_COUNT, ...)
# Choose: "Startup Device Validation"    -- validate_devices(): config/devices.py (every device
#                                            can be instantiated, required fields present, no
#                                            duplicate names/resources/IPs/COM ports/relay
#                                            identifiers, relay count consistency, factory type)
```

Fix any FAIL items before hardware testing -- `main.py` runs the equivalent of both checks at
startup (`validate_settings()` then `validate_devices_or_raise()`) and exits before touching any
hardware if either fails. See `docs/architecture.md` Section 8.3 and README.md Section 17.2 for
the full list of device-level checks.

Configuration is also validated automatically at startup by `main.py`.
