# NIPXI Architecture

## Current reference guide

Sections 1-17 are the original design narrative; sections 18+ are a chronological journal and may contain `SUPERSEDED` notes -- when two sections disagree, the code and the pointers below win.

| Topic | Authoritative (CURRENT) section(s) |
|---|---|
| Operator entry point / execution stack | `test.py` -> Sequence stack (Sections 20, 36, 67, 85.1); `main.py` is LEGACY (Sections 50, 54) |
| Safety / shutdown | Section 85 (layers, `run_guarded()` ordering), 60 (SMU shutdown retry), 74 (shutdown trace), 78 (safest shutdown), 82 (safety fault lifecycle) |
| Relay safety model | Sections 6a, 24, 43-44 (global settle constant), 85.8 |
| SMU | Section 36 (set_charge/discharge_mode, output_enable, measure), 37, 68 (post-isolation zeroing), 12.6b (readback verification); Section 29 is SUPERSEDED |
| DMM / measurement architecture | Section 87 (DMM voltage, SMU current, local sense) |
| Sense routing | Section 73 (SenseRouter deployment), 72 (design); Section 86 (remote sense prep, DISABLED) |
| Storage / database | Section 83 (index/telemetry split, rotation, station identity), 79 (schema/event log), 84 (forensic export), 85.6 |
| Startup safety sweep | Sections 85.1 and 85.8 (`test_control/safety_sweep.py`, runs from `test.py::main()` only) |
| Concurrency | Sections 46, 62-63 (design). `orchestration/concurrent_supervisor.py` exists but is NOT wired into `test.py`/`main.py` and is unvalidated on hardware |

## 1. System Overview

```
                +--------------------------------------------------+
                |              Host PC / Control System            |
                |                                                  |
                |  main.py  (LEGACY workflow, thin orchestration)  |
                |    +-- validate_settings()                       |
                |    +-- setup_logging()                           |
                |    +-- HardwareManager                           |
                |    |     +-- SMU / DAQ / Relay                   |
                |    +-- ResultManager                             |
                |    |     +-- DataStorage  (SQLite + CSV)         |
                |    |     +-- ReportGenerator                     |
                |    +-- TestExecutor                              |
                |          +-- BatteryTestSequence                 |
                |          +-- ChargeCycle       (CC-CV)           |
                |          +-- DischargeCycle    (CC)              |
                |          +-- SafetyMonitor     (real-time)       |
                +-------------------+------------------------------+
                                    |
                     NI-VISA / nidaqmx / nidcpower / nidmm
                                    |
                +-------------------v------------------------------+
                |     PXI Chassis (config/devices.py::PXI_SLOTS)    |
                |   Slot 2:  PXIe-6363  MAIN_DAQ         (active) |
                |   Slot 3:  PXI-4065   MAIN_DMM         (active) |
                |   Slot 5:  PXIe-4141  PRIMARY_SMU      (active) |
                |   Slot 6:  PXIe-4139  HIGH_POWER_SMU            |
                |   Slot 7:  PXI-4130   AUX_SMU_1                 |
                |   Slot 8:  PXI-4130   AUX_SMU_2                 |
                |   Slot 11: PXIe-2569  CHASSIS_RELAY_MATRIX (drv) |
                |   Slot 15: PXIe-4353  TEMP_MODULE (disabled)     |
                |   Slot 17: PXIe-6368  EXPANSION_DAQ (disabled)   |
                |   Slot 18: PXIe-6365  PRECISION_DAQ (disabled)   |
                |   GPIB0:   NI-488.2   unconfirmed instrument    |
                |   See Section 14 for the full inventory table.  |
                |   15/17/18: not installed (commented out)        |
                +---+----------------+----------------------------+
                    |                |
          pyserial or TCP        NI-VISA
                    |
       +------------v-----------------------------+
       |  Relay Matrix (RelayBase)                |
       |                                          |
       |  Ethernet: NumatoRelayMatrix (Numato 32-ch)  |  <- PRODUCTION
       |  Serial:   none configured (COM13)       |  <- disabled, not installed
       |                                          |
       |  32 channels, interlocked (one at a time)|
       +------------+-----------------------------+
                    |  wire connections
       +------------v-----------------------------------------+
       |                  BLOSS Hub PCB (Rev A)               |
       |  8x Li-ion battery connectors                        |
       |  8x 2 A polyfuses                                    |
       |  8x 10k NTC thermistors (3.3 V divider)             |
       |  8x Kelvin sense outputs (voltage accuracy)          |
       +------------------------------------------------------+
```

**Operator path vs. legacy path.** The real operator/production entry point is `test.py` (startup safety sweep, reverse-polarity check, `BatteryOperationSequence` stack, traceability) -> `HardwareManager` -> Sequence classes (Sections 20, 36, 67, 85). The `main.py` -> `TestExecutor` tree drawn above is the LEGACY workflow (no startup safety sweep, no polarity verification; see Sections 50 and 54) and is not the recommended operational path. The serial relay (`RELAY_CONFIG`, COM13) is commented out in `config/devices.py`; the Numato Ethernet matrix is the only production relay. Slots 15/17/18 are commented out in `config/devices.py` (not installed, disabled).

---

## 2. Module Dependency Map

```
main.py  (thin orchestration -- LEGACY workflow; operator entry point is test.py)
  +-- config/settings.py
  +-- config/devices.py
  +-- data/logger.py                    setup_logging()
  +-- utils/validators.py               validate_settings()          -- Settings-level
  +-- utils/device_validator.py         validate_devices_or_raise()  -- config/devices.py-level
  +-- test_control/hardware_manager.py  HardwareManager
  +-- test_control/result_manager.py    ResultManager
  +-- test_control/test_executor.py     TestExecutor

test_control/hardware_manager.py
  +-- config/devices.py                 SMU_ASSIGNMENTS / DAQ_CONFIG / DMM_CONFIG (default cfgs --
  |                                      all three are DERIVED from PXI_SLOTS, see Section 14)
  +-- hardware/smu.py                   SMU(cfg)
  +-- hardware/daq.py                   DAQ(cfg)
  +-- hardware/dmm.py                   DMM(cfg)         -- optional, off by default
  +-- hardware/relay_factory.py         RelayFactory.create(cfg)

test_control/test_executor.py
  +-- test_control/battery_test.py      BatteryTestSequence
  +-- test_control/charge_cycle.py      ChargeCycle
  +-- test_control/discharge_cycle.py   DischargeCycle
  +-- test_control/safety_monitor.py    SafetyMonitor

test_control/result_manager.py
  +-- data/storage.py                   DataStorage (StorageBackend)
  +-- data/report.py                    ReportGenerator

hardware/relay_factory.py
  +-- hardware/relay.py                 RelayBase (ABC)
  +-- hardware/relay_serial.py          SerialRelay
  +-- hardware/relay_eth.py             NumatoRelayMatrix

utils/device_validator.py
  +-- hardware/smu.py, daq.py, dmm.py   construction-only checks (never connect())
  +-- hardware/relay_factory.py         RelayFactory.create() + RelayFactory.supported_types()

test.py
  +-- hardware/smu.py, daq.py, dmm.py   test_smu()/test_dmm()/test_daq() AND
  |                                      test_hardware_discovery()'s _identify_*() helpers both
  |                                      call the SAME driver classes -- connect()/identify() has
  |                                      exactly one implementation per device type, not two.
  +-- hardware/relay_factory.py         test_hardware_discovery(), test_relay_ethernet_test(),
                                          and every test_relay_*() function all go through
                                          RelayFactory.create(cfg) -- never a bare NumatoRelayMatrix()/
                                          SerialRelay() constructor call, never raw socket/pyserial/
                                          nidcpower/nidmm/nidaqmx calls outside hardware/.
```

All hardware classes inherit `hardware/base.py::HardwareBase`.  
All exceptions inherit `utils/errors.py::NIPXIError`.

**config/devices.py is the single source of truth for every device's resource string / address.** `config/settings.py` no longer duplicates PXI slot numbers (the removed `PXI_RESOURCE_DAQ`/`PXI_RESOURCE_DMM`/`PXI_RESOURCE_SMU1`/`PXI_RESOURCE_SMU2` constants) -- `HardwareManager` used to read those instead of `config/devices.py`'s `SMU_ASSIGNMENTS`/`DAQ_CONFIG`, silently diverging from it if the two were ever edited independently. `HardwareManager.__init__()` now defaults `smu_cfg`/`daq_cfg` from `config/devices.py` directly. See Section 8 for the full pipeline and the reasoning for why relay has a `Factory` class but SMU/DAQ/DMM construct directly from a config dict instead.

---

## 3. Control Flow

> **Scope note:** the flow below describes the LEGACY `main.py` -> `TestExecutor` workflow (it still reads `DAQ.read_all_batteries()`, which is a stub). The production operator path is `test.py` -> startup safety sweep -> `hardware_for_group()` -> `ChargeSequence`/`DischargeSequence`/`MonitorBatterySequence`/`CycleSequence` via `BatteryOperationSequence.run_guarded()`; see Sections 20, 36, 67 and 85.

<!-- NOTE: A visual VI flowchart does not yet exist.
     Create flowcharts/vi_flowchart.md to document the full sequence visually. -->

**Startup:**

```
main.py
  validate_settings(Settings)          -- fail-fast on bad Settings values
  validate_devices_or_raise(dev_cfg)   -- fail-fast on bad config/devices.py (Section 8)
                                           -- construction-only, no hardware I/O yet
  setup_logging(Settings)
  [TODO] PXIRack.enumerate()      -- verify expected cards are present
  HardwareManager(Settings, relay_cfg=NUMATO_RELAY_MATRIX_CONFIG).connect_all()
     -- constructs SMU(smu_cfg)/DAQ(daq_cfg) from config/devices.py, then
        SMU.connect(), DAQ.connect(), RelayFactory.create(relay_cfg).connect()
  BatteryTestSequence.run(channels)
```

Relay path (both entry points): `HardwareManager -> RelayFactory -> NumatoRelayMatrix -> Numato Relay`. `test.py` is the production/operator entry point; `main.py` is the legacy workflow.
Validated Numato settings: `MATRIX_NUMATO_201` IP `169.254.1.201`, `MATRIX_NUMATO_202` IP `169.254.1.202`
(both static, DHCP disabled), port `23`, user/password `admin`/`admin` on both. (`MAIN_MATRIX_ETH`/
`AUX_MATRIX_ETH_1` are legacy compat aliases for these two, kept for old code that still imports them.)
The serial relay (`RELAY_CONFIG`, COM13) is diagnostic-only and is currently commented out in `config/devices.py` (not installed); it is never used by `main.py`.

Before `main.py` reaches this point at all, the test framework's own gate
(`test.py`'s `preflight_check()`) already runs both `validate_settings()` and
`validate_devices_or_raise()`-equivalent checks and blocks the menu on
failure -- see Section 8 ("Test execution order").

**Per-channel test sequence:**

```
For channel N in active_channels:
  1. DAQ.verify_zero_current(N)
     -- must read < ZERO_CURRENT_THRESHOLD_A (0.01 A) before relay switch
     -- if not, wait or abort

  2. relay.close(N)
     -- SafetyMonitor.is_safe_to_switch_relay() called first
     -- NumatoRelayMatrix.close(N) internally runs the mandatory safety
        sequence (see section 6a) -- N is never activated directly

  3. time.sleep(STABILIZATION_S)
     -- allow voltage to settle after relay closes

  4. ChargeCycle.run(channel=N, data_collector=storage)
     Loop:
       sample = DAQ.read_all_batteries()[N]
       status = safety.check(V, I, T)
       if not status.safe: emergency_stop(); raise SafetyViolationError
       storage.record(N, sample)
       if V >= CHARGE_VOLTAGE_V and I <= CHARGE_CUTOFF_A: break  (CC-CV taper)
       if elapsed > CHARGE_TIMEOUT_S: return False  (timeout)

  5. SMU.output_disable()
     DAQ.verify_zero_current(N)

  6. DischargeCycle.run(channel=N, data_collector=storage)
     Loop:
       sample = DAQ.read_all_batteries()[N]
       status = safety.check(V, I, T)
       if not status.safe: emergency_stop(); raise SafetyViolationError
       storage.record(N, sample)
       if V <= DISCHARGE_CUTOFF_V: break  (end of discharge)
       if elapsed > DISCHARGE_TIMEOUT_S: return False

  7. SMU.output_disable()
     relay.open(N)

Report generation (TODO)
```

**Emergency stop sequence:**

```
SafetyMonitor.emergency_stop(smu, relay, reason)
  smu.output_disable()     -- cut SMU output first
  relay.open_all()         -- disconnect all batteries (force-off + verify)
  log.error(reason)
```

**Relay verification faults are safety faults, not warnings:**

```
BatteryTestSequence.run()
  try: relay.close(ch) / charge / discharge
  except (SafetyViolationError, RelayError) as e:
      -- RelayError includes RelayStateVerificationError (readback mismatch,
         multiple relays active, unexpected relay state, comms timeout)
      safety.emergency_stop(smu, relay, str(e))
      raise   -- never falls through to relay.open(ch) or the next channel

TestExecutor.run()
  except (SafetyViolationError, RelayError) as e:
      result.aborted = True   -- whole run stops, no partial continuation
```

No warning-only mode exists for a relay verification failure anywhere in the stack.

---

## 4. Safety Rules

| Rule | Limit | Source |
|------|-------|--------|
| Overvoltage | V > `BAT_VOLTAGE_MAX` (4.7 V) | `safety_monitor.py` |
| Undervoltage | V < `BAT_VOLTAGE_MIN` (3.5 V) | `safety_monitor.py` |
| Overcurrent | |I| > `BAT_CURRENT_MAX` (1.0 A) | `safety_monitor.py` |
| Overtemperature | T > `BAT_TEMP_MAX_C` (45 degC) | `safety_monitor.py` |
| Relay switch | |I| > `ZERO_CURRENT_THRESHOLD_A` (0.01 A) | `safety_monitor.py` |

Temperature check is skipped when `temp_c=None` (NTC not yet connected).

Run-level supervision rules (enforced by the sequence loop, outside `SafetyMonitor.check()`; see Section 85):

| Rule | Limit | Source |
|------|-------|--------|
| Loop stall | no `pet()` for `LOOP_WATCHDOG_TIMEOUT_S` (60 s) | `utils/watchdog.py` |
| Relay link / state | `closed_channels()` every `RELAY_HEARTBEAT_INTERVAL_S` (10 s) must equal `[active relay]` | `_relay_heartbeat()` |
| Free space | start < 500 MB refused; < 300 MB warn; < 100 MB abort | `storage_guard.py` |
| Frozen signal | identical current/voltage (60) or NTC (300) samples | `frozen_signal.py` |

---

## 5. Data Flow

```
DAQ.read_all_batteries()
       |
       v
  {voltage_v, current_a, ntc_v}  (raw readings)
       |
       +-- hardware/temperature.py::ntc_voltage_to_celsius()
       |       -> temp_c
       |
       v
  DataStorage.record(channel, sample)
       |
       +---> SQLite: measurements table (nipxi.db)
       |
       +---> CSV: <run_id>_ch<N>.csv  (one per channel per run)
       |
       v
  data/report.py (TODO)
       |
       v
  reports/  (summary, capacity Ah, V/I vs time plots)
```

**SQLite schema:**

```sql
CREATE TABLE measurements (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id      TEXT    NOT NULL,    -- "YYYYMMDD_HHMMSS"
    channel     INTEGER NOT NULL,    -- 1-8
    timestamp   TEXT    NOT NULL,    -- ISO 8601
    elapsed_s   REAL,
    phase       TEXT,                -- "charge" or "discharge"
    voltage_v   REAL,
    current_a   REAL,
    temp_c      REAL
);
```

---

## 6. Relay Architecture

The relay system uses a factory/strategy pattern. All callers work against `RelayBase`; the factory decides which concrete class to instantiate based on `cfg["type"]`. `config/devices.py` is the single source of truth for device discovery -- relays, SMUs, DMMs, and DAQs are all enumerated the same `name -> config` way, so the test framework and `main.py` never need code changes to pick up a new device.

**Production is the Numato Relay Matrix** (`NUMATO_RELAY_MATRIX_CONFIG` / `NumatoRelayMatrix` -- `EthernetRelay` is kept as a backward-compat alias for the class, and `RELAY_ETH_CONFIG`/`RELAY_ETH_CONFIGS` as aliases for the config dicts). Serial (`RELAY_CONFIG` / `SerialRelay`, COM13) is diagnostic-only and is currently commented out in `config/devices.py` (not installed; `RELAY_SERIAL_CONFIGS = {}`).

```
config/devices.py
  NUMATO_RELAY_MATRIX_CONFIG    (type="ethernet")   <- PRODUCTION
  RELAY_CONFIG        (type="serial")     <- diagnostic only, COM13 -- COMMENTED OUT (not installed)
       |
       v
hardware/relay_factory.py
  RelayFactory.create(cfg)
       |
       +-- type="ethernet" -> hardware/relay_eth.py::NumatoRelayMatrix   (production)
       +-- type="serial"   -> hardware/relay_serial.py::SerialRelay  (diagnostic)
       |
       v
hardware/relay.py::RelayBase
  connect() / disconnect()
  open(ch) / close(ch)
  open_all() / close_all()
  query(ch) -> bool
```

**Ethernet relay protocol (Numato Lab 32-Channel Ethernet Relay Module):**

```
TCP:23 -> login prompt -> username\r\n -> Password prompt -> password\r\n
       -> "successfully" -> ">"
       -> "relay on N\r\n"           (energize relay N, wait for ">")
       -> "relay off N\r\n"          (de-energize relay N, wait for ">")
       -> "relay read N\r\n"         -> "on\r\n>" or "off\r\n>"
       -> "relay writeall 00000000\r\n" -> force every relay off
       -> "relay readall\r\n"        -> hex bitmask of every relay's state
```

Channel addressing: 1->0, 2->1, ..., 10->9, 11->A, ..., 32->V (Numato 0-based, A-V for 10+).

No custom protocol is invented -- the driver is built directly on Numato's own command set (module docs / readall-writeall reference linked in `hardware/relay_eth.py`'s module docstring). `RELAY_COUNT` in `config/settings.py` (default 32) is the single source of truth for relay count and flows into `NUMATO_RELAY_MATRIX_CONFIG["channel_count"]`; it is never hardcoded in the driver or in any relay test.

**Two API layers, both in `hardware/relay_eth.py::NumatoRelayMatrix`:**

- **Native primitives** (Numato's own 0-based numbering): `write(relay_number, state)` / `read_relay(relay_number)` / `write_all(mask)` / `read_all() -> mask` / `verify_single(relay_number, expected_state)` / `verify_all(expected_mask)` / `reset()`. `verify_single` uses `relay read N` (individual verification); `verify_all` uses `relay readall` (bulk verification -- detects unexpected states and multiple relays active in one round trip).
- **Public `RelayBase` API** (1-based, matches `BATTERY_CHANNELS`): `connect()/disconnect()`, `open(ch)/close(ch)`, `query(ch)/read(ch)`, `open_all()/close_all()`. `open()`/`close()` are the *only* methods that ever change relay state and are built entirely on the native primitives above.

**Telnet layer:** every command waits for `">"` and is checked for an `"invalid"` firmware rejection (command acknowledgement validation); every native read/write is wrapped in one automatic reconnect-and-retry on connection loss or timeout (bounded to a single attempt -- safe because every Numato command is idempotent and every safety-critical write is independently re-verified by hardware readback regardless); `connect()` issues one `relay readall` immediately after login as a connection-verification handshake.

### 6a. Mandatory relay safety sequence

`close(N)`/`open(N)` never activate/deactivate the requested relay directly. Both route through the same write -> read-back -> verify -> continue sequence (never write -> assume success):

```
1. Turn OFF all relays            write_all(0)          -> "relay writeall 00000000"
2. Read back, verify ALL OFF      verify_all(0)          -> "relay readall"
      -> mismatch: raise RelayStateVerificationError, STOP
3. Turn ON the requested relay    write(n, True)         -> "relay on N"      [close() only]
4. Individual verification        verify_single(n, ON)   -> "relay read N"
      -> mismatch: raise RelayStateVerificationError, STOP
5. Bulk verification              verify_all(1<<n)       -> "relay readall"
      -> mismatch (any OTHER relay active): raise RelayStateVerificationError, STOP
6. Continue only if both verifications succeeded
```

`open(N)`'s target state is all-off, so step 2 is also its final verification. `close()` deliberately verifies twice -- individually (per the spec's individual-verification requirement) and in bulk (the only way to catch an unrelated relay unexpectedly energized).

Every step logs: requested relay, command sent, raw readback, decoded mask, decoded active channels, and PASS/FAIL (`hardware/relay_eth.py::_parse_readall_response()` / `_force_all_off_and_verify()`).

**Failure policy -- these are safety faults, never warnings:** `RelayStateVerificationError`, Telnet/TCP timeout, communication failure, readback mismatch, multiple relays active, unexpected relay state, invalid state transition. Each raises and propagates: `BatteryTestSequence.run()` and `TestExecutor.run()` both catch `RelayError` (which `RelayStateVerificationError` subclasses), trigger `SafetyMonitor.emergency_stop()`, and abort the run -- no continuation past a verification failure anywhere in the stack.

`NumatoRelayMatrix.close_all()` raises `RelayError` rather than energizing every channel: under this interlock, only one relay may ever be active at a time.

**Developer note:** do not call `_send_raw`/`_send_and_capture`/raw `relay on|off|writeall` commands from outside `hardware/relay_eth.py`. Any future relay driver must preserve the same write -> read-back -> verify guarantee before being used in production.

### 6b. Relay validation tests

Two functions validate the two layers above, both `RELAY_COUNT`-driven (never hardcoded) and both stopping immediately on the first failure. Both are Functional Validation (Section 8.2b) -- reached from "Test Numato Relay Matrix (Ethernet)" -> Functional Validation in the menu, not separate top-level menu items:

```
"RelayEthernetTest" (native layer, 0-based):
  for relay_index in range(RELAY_COUNT):
      write_all(0) / verify all OFF / write(relay_index, True) / verify relay_index ON, rest OFF
      write_all(0) / verify all OFF

"Relay Safety Self-Test" (public 1-based layer):
  for relay N = 1 .. num_channels:
      OFF ALL / VERIFY OFF / ON N / VERIFY N only
  then: OFF ALL / VERIFY OFF
```

Both report Relay Number / Expected State / Actual State / Cause on the first failure and stop -- neither continues past it. Both temporarily re-enable `hardware/relay_eth.py`'s per-command logging so RAW/MASK/ACTIVE lines are visible, e.g. `RAW: 00000001  MASK: 0x00000001  ACTIVE: [1]`.

**Confirmed against the physical Numato unit**: a live run of the matrix scan (all 32 channels, ON -> READ -> OFF) and Hardware Discovery both passed end-to-end, including login/authentication, the `relay readall` hex-bitmask parsing, and per-channel verification -- see Section 6c below for the authentication root cause this uncovered and fixed.

### 6c. Authentication debugging (root cause confirmed and fixed)

**Symptom:** the framework reported "Authentication failed" connecting to the Numato Relay Matrix, while a manual Telnet session to the same IP/port/credentials succeeded. Ping, the web UI, and manual Telnet login were all independently confirmed working, narrowing the problem to `hardware/relay_eth.py::NumatoRelayMatrix._login()` itself.

**Root cause (confirmed by a live run against the physical unit):** the firmware sends a Telnet IAC option-negotiation request ("IAC DO 45", RFC 854) mid-handshake. A real Telnet client (used for the successful manual login) always auto-answers this kind of request; the previous implementation had zero IAC handling and never replied. This is exactly the "manual Telnet works, raw socket doesn't" symptom class.

**Fix:** `_handle_iac()` scans every inbound chunk for IAC sequences, strips them from the text stream (so prompt matching only ever sees visible banner/prompt bytes), and answers with a blanket decline (IAC DONT/WONT) -- the same safe default a plain terminal-mode client negotiates to. Confirmed in the live transcript: the server proceeded normally immediately after receiving the decline.

**Secondary finding, same investigation:** the real login prompt is "User Name: ", not "login:" -- the previous exact-match implementation (copied from Numato's own reference script) only happened to still work because the word "login" incidentally appears in the banner's instructional sentence ("Enter your user name and password to login"), which is fragile. `_login()` now matches case-insensitively against a set of known-plausible prompt words (`_read_until_any()`: "login"/"username"/"user name" for the login prompt, "password" for the password prompt) and treats the ">" command prompt as the authoritative success signal, both confirmed correct in the live transcript.

**Diagnostics added, always available:** every login step is logged at DEBUG level -- raw RX chunks, detected prompts, TX sent (username and password, in cleartext, since these are lab default credentials -- see the caveat in `_login()`'s docstring if credentials are ever changed to something sensitive), IAC negotiation replies, final response, and PASS/FAIL classification. `test.py`'s `_numato_relay_debug_logging()` context manager re-enables this output (test.py silences all logging by default) and wraps every relay-touching test menu item, so this transcript is always available, not just during dedicated relay tests. `_classify_relay_error()` was also fixed to never collapse a failure down to a bare "Authentication failed" -- the full underlying diagnostic is always appended.

### 6d. Emergency Shutdown Strategy

**Design principle:** an unknown relay state is an unsafe state. When in doubt, force all relays OFF and verify. FAIL SAFE, never fail-and-leave-energized.

This is enforced in layers, from the moment the application starts to the moment it exits:

**1. Startup safe-state enforcement.** `HardwareManager.connect_all()` calls `relay.open_all()` (force OFF + verify) immediately after the relay connects, before `connect_all()` returns -- the framework never starts operating from an unknown relay state. If this fails, startup aborts via the same rollback path as any other `connect()` failure (`HardwareInitError`, already-connected devices are disconnected). Guarantee: **program starts with all relays OFF, or does not start.**

**2. Runtime failure behavior (driver level, `hardware/relay_eth.py::NumatoRelayMatrix`).** Every relay state change already goes through the mandatory all-off -> verify -> activate -> verify sequence (Section 6a). On top of that, any of the following triggers an immediate, best-effort `_emergency_all_off()` (force every relay off, verify, log the outcome) BEFORE the exception propagates -- see the module docstring's "Emergency Shutdown Strategy" section for the full list and `_emergency_all_off()`'s implementation:
   - `RelayStateVerificationError` (a commanded relay didn't reach the expected state, or the bank doesn't match expectations)
   - `RelayError` / communication failure that survives the one permitted automatic reconnect-and-retry
   - Telnet timeout, readback failure, parser failure, unexpected firmware response (all surface as `RelayError`/`NIPXITimeoutError`, covered by the same paths above)

   If the emergency shutdown itself also fails (typically: no working connection at all, so there is no way to force anything from software), that is logged as **CRITICAL** with explicit "hardware may still be energized -- physically disconnect power" wording -- never silently swallowed. Either way, the ORIGINAL exception is still what propagates; the emergency outcome is appended to its message.

**3. Emergency stop (test-workflow level).** `test_control/safety_monitor.py::SafetyMonitor.emergency_stop()` -- called by `BatteryTestSequence.run()` on any `SafetyViolationError` or `RelayError` (which `RelayStateVerificationError` subclasses) -- disables the SMU output, then calls `relay.open_all()`, and always runs BEFORE any storage bookkeeping (Section 85.2). By the time this can still raise, the driver has already made its own internal emergency attempt (layer 2), so a failure here is logged as **CRITICAL**, not a warning.

**4. Application exit protection.** `HardwareManager.disconnect_all()` is the primary shutdown path: disable SMU output -> `relay.open_all()` (force OFF + verify; failure logged CRITICAL, same reasoning as layer 3) -> disconnect every device. It is called from:
   - `main.py`'s `finally:` block (runs on normal completion, `KeyboardInterrupt`, and any other exception -- Python's `finally` always executes), itself wrapped so a shutdown failure is logged critically instead of silently masking whatever was propagating;
   - `test.py`'s `run_main_test()` `finally:` block, same reasoning;
   - `HardwareManager.__exit__` for any caller using it as a context manager.

   A second, independent safety net is registered via `atexit.register()` in `HardwareManager.__init__()` (`_atexit_relay_shutdown()`): it no-ops if the relay was already safely disconnected (the normal case), but catches process-exit paths that bypass the `try/finally` above (an exception during interpreter shutdown, `os._exit()` called elsewhere, etc). `atexit` does NOT run on SIGTERM or a Windows console close; those are covered by layer 4b. **Known limitation:** nothing in userspace can catch `SIGKILL` / a hard process kill -- this is a fundamental OS-level limitation, not a gap in this implementation.

**4b. Process termination handlers** (`utils/termination.py`, installed once at the top of `main()` in `main.py` and `test.py`). SIGTERM, SIGHUP (POSIX), Ctrl+Break, console close, logoff and system shutdown cancel every live `CancellationToken`, wait up to `TERMINATION_GRACE_S` (8 s; `CONSOLE_CLOSE_GRACE_S` = 4 s for close/logoff/shutdown) for every registered `HardwareManager` to report `is_safe()`, and otherwise force `emergency_shutdown()` (SMU off, then relay open) before `os._exit`. Details in Section 85.7.

The PXIe-2569 driver has the same driver-level reflex as the Numato (`NIPXIe2569RelayMatrix._emergency_all_open()`, layer 2).

**5. Relay cleanup manager -- where this is centralized.** `HardwareManager` is the single place responsible for making hardware safe on both ends of the application lifecycle (`connect_all()` for startup, `disconnect_all()` + the `atexit` hook for shutdown) -- not scattered across `main.py`, `test.py`, and the battery-test workflow independently. Those callers all route through the same `HardwareManager`/`NumatoRelayMatrix` methods; `SafetyMonitor.emergency_stop()` is the one exception, and it also just calls `relay.open_all()`, the same underlying operation.

**Guarantees confirmed by this design:**

| Guarantee | Enforced by |
|-----------|-------------|
| Program starts with all relays OFF | `HardwareManager.connect_all()` (layer 1) |
| Relay changes always go through safety verification | `NumatoRelayMatrix.open()`/`close()` (Section 6a) |
| Any relay failure forces all relays OFF | `NumatoRelayMatrix._emergency_all_off()` (layer 2) |
| Any safety violation forces all relays OFF | `SafetyMonitor.emergency_stop()` (layer 3) |
| Any unhandled exception attempts to force all relays OFF | `main.py`/`test.py` `finally:` blocks -> `HardwareManager.disconnect_all()` (layer 4) |
| Application exit attempts to force all relays OFF | `disconnect_all()` (primary) + `atexit` hook (backstop) (layer 4) |
| Never *intentionally* leaves relays energized after termination | All of the above; hard process kill, BSOD and power loss are the cases no userspace code can intercept |

---

## 7. StorageBackend Interface (MiniSQL path)

```
data/storage.py
  StorageBackend (ABC)
    open() / close()
    record(channel, sample)
    query(run_id, channel) -> list[dict]
    __enter__ / __exit__

  DataStorage(StorageBackend)     <- current implementation (SQLite + CSV)

  MiniSQLStorage(StorageBackend)  <- future implementation (implement when ready)
```

Callers (`ChargeCycle`, `DischargeCycle`, `BatteryTestSequence`) receive a `StorageBackend`
by dependency injection and call only `record()`. Swapping from SQLite to MiniSQL requires
one line change in `main.py` (the instantiation), no changes in business logic.

---

## 8. Hardware Abstraction Pipeline & Hardware Discovery

```
config/devices.py
     |
     v
Factory                    (RelayFactory for relay -- 2 implementations to dispatch;
     |                       direct construction SMU(cfg)/DAQ(cfg)/DMM(cfg) -- 1 each, no dispatch needed)
     v
HardwareManager             connect_all() / disconnect_all() / health_check()
     |
     v
Device Drivers               hardware/smu.py, daq.py, dmm.py, relay_eth.py, relay_serial.py
     |
     v
Hardware Discovery Test       test_hardware_discovery() -- connectivity + identification only
     |
     v
Functional Hardware Tests     test_smu / test_dmm / test_daq / test_relay_* -- deeper per-device checks
     |
     v
Battery Test Workflows        BatteryTestSequence / TestExecutor -- charge/discharge cycling
```

### 8.1 Why relay has a Factory and SMU/DAQ/DMM do not

Relay has two real implementations (`SerialRelay`, `NumatoRelayMatrix`) selected by `cfg["type"]` at runtime -- `RelayFactory.create(cfg)` genuinely dispatches between them. SMU, DAQ, and DMM each have exactly one driver class today, so `SMU(cfg)`/`DAQ(cfg)`/`DMM(cfg)` direct construction from a `config/devices.py` dict already completes the "config -> Factory -> driver" step with no dispatch to perform. This is intentional, not a missing abstraction -- adding a second SMU/DAQ/DMM implementation is the point at which a factory becomes justified for that type too (follow the `RelayFactory` pattern then).

### 8.2 Hardware Discovery (`test_hardware_discovery()` in test.py)

A hardware **presence** test -- not a measurement test, not a battery-workflow test, not an instrument-accuracy test. For every device configured it validates: the device exists in config, was discovered, its driver loaded, its communication channel opened, the instrument responds, identification succeeds, and (new) the identity the instrument itself reports is compared against the configured model. Config-driven only, and specifically **grouped by category from `config/devices.py::PXI_SLOTS`** (`smu`/`dmm`/`daq`/`temperature`), plus the non-PXI-slot Numato/serial relay dicts and `GPIB_INSTRUMENTS` -- no resource string, IP, COM port, or relay count is hardcoded anywhere in it. See Section 14 for what `PXI_SLOTS` actually contains.

Printed output is grouped exactly by category, e.g.:

```
DMM Devices
-----------
Slot 3
PXI-4065
MAIN_DMM

SMU Devices
-----------
Slot 5
PXIe-4141
PRIMARY_SMU
...
```

followed by each device's PASS/WARNING/FAIL result (via the standard `TestResult.print_detail()` pass `run_section()` already does for every test). A device whose identity string doesn't match its configured model is reported **WARNING**, not silently accepted, via `_compare_identity()` -- a genuinely wrong/swapped card is caught, without flagging harmless formatting differences (e.g. `"PXIe-4141"` vs `"NI PXIe-4141"`) as false positives.

Categories with no identity query are reported **N/A**/WARNING, never faked as a real check:
- `switch` (`CHASSIS_RELAY_MATRIX`, PXIe-2569, slot 11) -- Identity Validation reports WARNING/N/A (no identity query exists for this card); Functional Validation runs Relay Range Validation through the `niswitch` driver (Section 14.4).
- `GPIB_INSTRUMENTS` -- no confirmed instrument model at that address yet.

It uses the SAME production driver classes as `HardwareManager` and the deeper `test_smu()`/`test_dmm()`/`test_daq()`/`test_temperature_module()` tests -- every `_identify_*()` helper is exactly `driver = DriverClass(cfg); driver.connect(); driver.identify(); driver.disconnect()`, never a direct `nidcpower`/`nidmm`/`nidaqmx`/`pyserial` call. `_identify_temperature()` deliberately reuses `hardware.daq.DAQ` rather than inventing a new driver class -- NI-4353 is an NI-DAQmx-family device, so the same generic device-enumeration + self-test call works, with no channel acquisition attempted. `test_relay_ethernet_test()` and Hardware Discovery's Ethernet-relay check both go through `RelayFactory.create(NUMATO_RELAY_MATRIX_CONFIG)`, i.e. the same `NumatoRelayMatrix` instance type. A failure on one device never stops discovery of the rest (each `_identify_*()` catches its own exceptions and returns a result), and a full PASS/WARNING/FAIL summary is always produced (`print_summary()`).

### 8.2a Device Selection Workflow -- Identity vs Functional Validation

**The current bring-up goal is hardware identification and readiness validation, not functional testing** -- confidence that the correct devices are detected, reachable, and ready, before any lab visit. `test_smu()`, `test_dmm()`, `test_daq()`, `test_temperature_module()`, `test_relay_numato()`, and `test_pxi_relay_matrix()` all follow the same pattern via one shared helper, `test.py::_run_hardware_category(label, devices, identify_fn, functional_fn=None)`:

```
Step 1: list every configured device of THIS category (from PXI_SLOTS, or the
        Numato Relay Matrix dict):

    SMU

    [1] PRIMARY_SMU
    [2] HIGH_POWER_SMU
    [3] AUX_SMU_1
    [4] AUX_SMU_2
    0. Back

    Select device:

Step 2: second-level menu, for the ONE device just selected:

    PRIMARY_SMU

    [1] Identity Validation
    [2] Functional Validation (future)
    [0] Back
```

**Identity Validation** always calls `identify_fn(name, cfg)` -- the SAME function Hardware Discovery itself uses, so the two paths can never disagree. It opens a driver session, verifies the configured resource exists, verifies communication, reads device identity/model/serial where supported, verifies the detected model matches `config/devices.py`, and confirms the device is ready for the next validation stage -- and it never enables an output, sources voltage/current, closes a relay, or performs any other state-changing action (Section 10, Instrument Verification Philosophy, still applies in full).

**Functional Validation** calls `functional_fn(name, cfg)` if the category has one implemented (`_functional_dmm()` -- a real DC voltage measurement; `_functional_daq()` -- a real deep channel read; `_functional_relay_numato()` -- a submenu of the existing relay-energizing tests, Section 8.2b); otherwise the menu reports "Functional Validation not yet implemented for this hardware category" rather than faking a PASS (SMU sourcing and the Temperature Module's TC/RTD read have no implementation yet; the PXI Relay Matrix has no driver at all).

**Selecting one device never touches any other device, of that category or any other.** Selecting `PRIMARY_SMU` runs Identity/Functional Validation against `PRIMARY_SMU` only -- `HIGH_POWER_SMU`/`AUX_SMU_1`/`AUX_SMU_2` are untouched.

`_run_hardware_category()` is the one shared abstraction this workflow introduces, reusing existing pieces (`identify_fn`/`functional_fn`, `TestResult`/`_ok`/`_warn`/`_fail` from the existing result model) -- not a second inventory framework or a parallel config source. It replaces the earlier `_discover_and_select()` picker, which combined a live reachability scan with running the full (identity + functional) test body in one step -- that mixing of identity and functional concerns is exactly what this workflow now separates.

### 8.2b Functional Validation (existing tests, relocated not deleted)

Functional Validation is intentionally a separate, later phase from Identity Validation (see Section 8.2a) -- but existing, already-implemented functional tests are kept, not deleted, and reached from their category's Functional Validation option instead of being separate top-level menu items:

- **SMU -> Functional Validation** (`_functional_smu()`): laboratory-only, operator physically present with a handheld DMM on the SMU output. Verifies the SMU can source DC voltage correctly via `hardware/smu.py::SMU.source_dc_voltage_point()` -- COMMAND (configure DC voltage output + enable) -> READBACK (`query_in_compliance()` + the SMU's own voltage measurement) -> VERIFY (not in compliance) -> always disable output again in a `finally` block, regardless of outcome. Sequence: safe state -> 0 V (baseline) -> charge validation voltage -> 0 V (return to baseline) -> output OFF. This sequence is deliberately **positive-voltage only** -- it mirrors how the SMU is actually used in NIPXI (charging: source voltage + source current; discharging: source voltage + **sink** current, never a negative source voltage -- see Section 12.6), not a generic bipolar power-supply validation. This is also deliberately NOT the battery charge/discharge path itself -- no relay, no battery channel; `set_charge_mode()`/`set_discharge_mode()` are implemented (Section 36) but are not used by this bench check. See Section 12.6 for the safety-sequence detail and where the validation voltage/current/range values come from (`config/settings.py`'s existing Charge/Battery-limit constants).
- **DMM -> Functional Validation** (`_functional_dmm()`): laboratory-only, operator connects a known external DC source. A real DC voltage measurement (`DMM.measure_dc_voltage()`), verified finite and within the configured range, with the "Measured Voltage" displayed to the operator. Deliberately minimal first implementation: no current measurement, no calibration validation, no accuracy certification, no automated metrology limits -- answers only "can the DMM successfully perform a voltage measurement?".
- **DAQ -> Functional Validation** (`_functional_daq()`): a real deep channel read via `hardware/daq.py::DAQ.read_channel()`, verified finite and within the configured ADC range. `test.py` itself only calls `daq.read_channel(test_ch)` -- no `nidaqmx` import or `Task()` construction remains in `test.py`; see Section 8 (Hardware Abstraction Pipeline) for the architecture this now completes.
- **Numato Relay Matrix -> Functional Validation** (`_functional_relay_numato()`): a submenu of `test_relay_numato_matrix()` (relay-1 quick check), `test_relay_matrix_scan()` (full channel scan), `test_relay_ethernet_test()` (native-primitive test), and `test_relay_safety_selftest()` (mandatory-sequence self-test) -- each of these four functions still accepts no arguments for standalone/scripted use, and now also accepts an optional preselected `(name, cfg)` so the submenu can route to them without prompting for the device twice.

`test_relay_serial()` (bench-only serial relay) and the GPIB/MiniSQL stubs (`test_electronic_load()`, `test_minisql()`) are no longer in the operator-facing `MENU` list -- out of scope for the current NIPXI bring-up stage (Section 4/17 of README.md) -- but their code is unchanged and still importable directly from `test.py`.

### 8.3 Startup device validation (`utils/device_validator.py`)

Runs before any hardware communication -- `main.py` calls `validate_devices_or_raise(dev_cfg)` right after `validate_settings()`, and `test.py`'s `preflight_check()` runs the equivalent check before showing the menu. Construction-only (never `connect()`); collects every problem before reporting rather than stopping at the first one. See Section 3 ("Startup") and README.md Section 17.2 for the full list of checks.

### 8.4 Adding a new instrument

A new instance of an existing type (second SMU/DAQ/DMM/temperature module) in an existing PXI slot: add an entry to `config/devices.py`'s `PXI_SLOTS` (with a unique nickname, `category`, `driver_family`, `role`, `enabled` flag) -- `SMU_ASSIGNMENTS`/`DAQ_CONFIGS`/`DMM_CONFIGS` are derived from it automatically (see Section 14.2), so Hardware Discovery, the device-selection workflow (Section 8.2a), device validation, and preflight all pick it up with no further code change.

A genuinely new device type: `hardware/<type>.py` (a `HardwareBase` subclass, constructed from a config dict, with `connect()`/`disconnect()`/`identify()`), a `<TYPE>_CONFIG`/`<TYPE>_CONFIGS` pair in `config/devices.py`, a registry entry in `utils/device_validator.py::_build_registry()`, and either a `_PXI_CATEGORY_TARGETS` entry (PXI-slot devices) or a `_NON_PXI_TARGETS` entry (Ethernet/serial-style devices) in `test.py`, plus a `test_<type>()` menu function built on `_run_hardware_category()` (Section 8.2a) to expose it as its own hardware category. See README.md Section 17.3 for the full walkthrough.

### 8.5 Test execution order

```
1. Startup Validation        validate_settings() + validate_devices_or_raise()
2. Hardware Discovery         connectivity + identification, every configured device
3. RelayEthernetTest           native relay primitives, validated before any relay use elsewhere
4. Functional Hardware Tests   test_smu / test_dmm / test_daq / test_relay_* / Safety Self-Test
5. Battery Test Workflows       BatteryTestSequence / TestExecutor (Run Main Test / main.py)
```

---

## 9. System Modes

**Problem this solves:** `HardwareManager` used to try to initialize every production
device unconditionally, which made laptop software development (no PXI chassis
attached) fail on things like `DAQ 'PXI1Slot2' not found` even when the work at hand
had nothing to do with the DAQ. `config/system_mode.py` formalizes three operating
modes so hardware strictness (and, going forward, database location and recovery) is
driven by ONE setting instead of scattered assumptions.

### 9.1 The three modes

| Mode | Purpose | Hardware startup behavior |
|------|---------|---------------------------|
| `DEVELOPMENT` | Daily software work, laptop development, UI/architecture/database work, simulation | Hardware optional. A missing device is logged as a **warning** and startup continues. |
| `VALIDATION` | Hardware integration, driver validation, system testing | Real hardware preferred. A missing device is logged as an **error** ("test failure"), but the framework still launches. |
| `PRODUCTION` | Real battery cycling | Strict. Any missing/unreachable device **aborts startup** (rollback + `HardwareInitError`), exactly as `HardwareManager.connect_all()` already did before this change. |

Set via `config/settings.py`: `SYSTEM_MODE = "DEVELOPMENT"` (the default). Validated at
startup by `utils/validators.py::validate_settings()` (an unrecognized value is a
`ValidationError`, same as any other bad Settings value). Resolved to its `ModePolicy`
via `config.system_mode.get_mode_policy(settings)`.

### 9.2 What is -- and is NOT -- relaxed by mode

`HardwareManager.connect_all()` dispatches to `_connect_all_strict()` (PRODUCTION,
unchanged from before this feature) or `_connect_all_lenient()`
(DEVELOPMENT/VALIDATION, new). In the lenient path, each device connects
independently; a connection failure is recorded in `self.hardware_status` and logged
at the mode's `hardware_failure_log_level`, but does not stop startup or roll back
devices that already connected.

**This only ever applies to a device that is missing/unreachable.** It does NOT
relax the Emergency Shutdown Strategy (Section 6d): if the relay driver *does*
connect but its startup force-off/verify cannot be confirmed, that is always fatal --
in every mode, including DEVELOPMENT -- because at that point real hardware is
attached and in an unknown state, which is exactly what "unknown relay state = unsafe
state" exists to prevent. Missing hardware is tolerated; unverifiable hardware never is.

### 9.3 Database location per mode

Also driven by `SYSTEM_MODE` (see `config/settings.py` and `docs/DATABASE_ROADMAP.md`
Section 1 for the full reasoning, including why the output root is `data_output/` and
not `data/`):

| Mode | Database |
|------|----------|
| DEVELOPMENT | `data_output/development/nipxi_dev.db` |
| VALIDATION | `data_output/validation/nipxi_validation.db` |
| PRODUCTION | `data_output/production/nipxi.db` |

### 9.4 Recovery hook (not implemented)

`config.system_mode.is_recovery_enabled(settings)` resolves whether cycle/state
recovery should run -- DEVELOPMENT off, VALIDATION off-by-default-but-overridable,
PRODUCTION on, overridable via `Settings.RECOVERY_ENABLED_OVERRIDE`. No recovery engine
exists yet; this is only the configuration surface it will read once built. See
`docs/DATABASE_ROADMAP.md` Section 4.

### 9.5 Simulation extension points (not wired in)

`hardware/simulated.py` defines `SimulatedSMU`/`SimulatedDAQ`/`SimulatedRelay`/
`SimulatedBattery` as foundations for eventually letting `DEVELOPMENT` mode
(`ModePolicy.allow_simulated_devices`) run without any physical hardware at all, not
just tolerate its absence. None of them are constructed by `HardwareManager` or
`RelayFactory` today -- see the module's docstring for exactly how that wiring is
expected to work once it's built.

---

## 10. Instrument Verification Philosophy

**Never COMMAND and assume success. Always COMMAND -> READ BACK -> VERIFY -> PASS.**
A test that merely calls an API and reports PASS because nothing raised gives false
confidence -- an instrument can answer "what model are you" (a bare identity query)
even while its actual measurement or sourcing hardware is faulty. This is the same
principle the Numato Relay Matrix's mandatory safety sequence already enforces
(Section 6a: never activate a relay without forcing and verifying a baseline first,
never trust a command send on its own) applied to every other instrument driver.

| Device | Command | Readback | Verify | Where |
|--------|---------|----------|--------|-------|
| Relay | `relay on/off <n>` | `relay read <n>` + `relay readall` | Commanded state matches, all others unaffected | `hardware/relay_eth.py` (Section 6a) -- unchanged, this is what the others now mirror |
| SMU | Instrument built-in self-test | Self-test result code + message | Code indicates success, else raise `SMUError` | `hardware/smu.py::SMU.identify()` |
| DMM | Instrument built-in self-test | Self-test result code + message | Code indicates success, else raise `DMMError` | `hardware/dmm.py::DMM.identify()` |
| DMM | Configure + trigger a DC volts measurement | The measured value | Finite (not NaN/inf) and within the configured range (+5% overrange margin) | `hardware/dmm.py::DMM.measure_dc_voltage()` |
| DAQ | Instrument built-in self-test | `self_test_device()` (nidaqmx raises on failure) | No exception raised | `hardware/daq.py::DAQ.identify()` |
| DAQ | Configure + read one analog channel | The read value | Finite and within the configured `voltage_range_v` (+5% overrange margin) | `hardware/daq.py::DAQ.read_channel()` |

**What `identify()` deliberately does NOT verify, and why:** its self-test is a
genuine hardware health check (not a bare string query) but does not exercise
sourcing/measurement. SMU sourcing (`set_charge_mode`, `set_discharge_mode`,
`output_enable`, `measure`) was a placeholder when this section was written;
it is now implemented in `hardware/smu.py` (Section 36) with its own
COMMAND -> READBACK -> VERIFY steps, exercised by the Charge/Discharge
sequences and SMU Functional Validation rather than by `identify()`.

**Consequence for Hardware Discovery (Section 8.2):** because `identify()` itself now
performs a real self-test for SMU/DMM (and already did for DAQ), Hardware Discovery's
"the instrument responds correctly" / "instrument identification succeeds" criteria
are satisfied by a real verification for every device type, not just the relay --
with no changes needed in `test_hardware_discovery()` itself, since it already just
calls `driver.identify()` for every device.

## 11. Operational Limit Resolution (Future Architecture -- LimitResolver)

**`BATTERY_CONFIGS` (`config/devices.py`) is not the sole authority for operating
limits.** It describes battery *capabilities* and *recommended* operating ranges --
what a given battery model can tolerate. It is deliberately not treated as the final
word on what a test is allowed to do, because a battery's rated capability can exceed
what the rest of the system can safely provide, and vice versa:

- A battery may support a charge current the PMU (SMU) cannot actually source.
- A PMU may be capable of sourcing more current than the battery, DAQ, or the
  station's safety configuration should ever allow.

**Rule: the effective operational limit is always the most conservative value across
every applicable limit source.** For any given quantity (voltage, current,
temperature, power), the system must compute the intersection of:

- Battery Limits (`BATTERY_CONFIGS`) -- what the cell is rated for
- PMU Limits -- what the SMU hardware can actually source/sink
- DAQ Limits -- what the acquisition hardware can accurately measure
- Safety Limits (`config/settings.py` `BAT_*` constants today) -- station-level
  safety policy, which may be tighter than any single device's rating
- User/Test Limits -- whatever a specific test explicitly requests

...and use the smallest (safest) value. Worked example, exactly as specified:

```
Battery: Max charge current             = 3.0 A
PMU:     Max current capability         = 2.0 A
Safety configuration: Max allowed current = 1.5 A
--------------------------------------------------
Effective charge current limit          = 1.5 A   (never 3.0 A)
```

The same rule applies uniformly to Voltage, Current, Temperature, and Power --
whichever source is most restrictive for a given quantity wins, never the battery's
nameplate rating and never the PMU's raw hardware capability in isolation.

**Planned: `LimitResolver`.** A future component (name/shape not finalized) whose sole
job is:

```
effective_limits = LimitResolver.resolve(
    battery_limits, pmu_limits, daq_limits, safety_limits, test_limits
)
```

producing the single set of Effective Operational Limits that
`charge_cycle.py`/`discharge_cycle.py` (and the future battery cycling engine) would
actually enforce, replacing today's direct reads of `config/settings.py`'s global
`BAT_*` constants in `safety_monitor.py`. **This section is documentation only --
no `LimitResolver` class or module exists yet.** `BATTERY_CONFIGS` and `battery_type`
(Section on device config in `docs/CONFIGURATION.md`) are the first input this
resolver will eventually consume; PMU/DAQ hardware-capability limits and a
first-class Safety Limits config are not yet modeled as data today and would need to
be defined before `LimitResolver` itself can be implemented.

**First real consumer of existing configuration for a bench check:** SMU Functional
Validation (`test.py::_functional_smu()`, Section 12.6) reuses
`Settings.CHARGE_VOLTAGE_V` as its bench validation voltage, `Settings.
CHARGE_CURRENT_A` as the current-limit/compliance value, and `Settings.
BAT_VOLTAGE_MAX` as the SMU's source range -- deliberately reusing the same
charge-parameter and battery-limit constants this section's `BATTERY_CONFIGS`
philosophy already governs, rather than introducing a second, independent set of
test voltages. This is a bench sanity check (no battery/relay involved), not an
"operational limit" in the `LimitResolver` sense above, but it draws from the same
single source of truth. It deliberately sources only the charge-phase (positive)
voltage -- see Section 12.6 for why discharge's current-sink behavior is out of
scope for this check.

## 12. PMU Safety Philosophy

**"PMU" in this project is the `SMU` class (`hardware/smu.py`) -- there is no separate
PMU/PSU hardware or config.** Everything in this section governs `hardware/smu.py`
and its callers.

**Core principle -- unknown PMU state = unsafe state**, exactly mirroring the Relay's
Emergency Shutdown Strategy (Section 6d): when in doubt, disable PMU output and verify
it. This rule takes precedence over continuing a test.

### 12.1 PMU Failure Handling (non-negotiable)

If **any** error occurs during battery charging or discharging, the PMU must
immediately transition to a safe state:

```
PMU Output OFF -> Verify Output OFF -> Raise Exception -> Abort Operation
```

Triggering conditions include (non-exhaustive): communication failure, timeout,
verification failure, safety violation, unexpected measurement, invalid state
transition, recovery conflict, charge/discharge control error, and any unhandled
exception. The framework must never leave a PMU actively sourcing or sinking current
after an error condition of any kind -- including exceptions that were not explicitly
anticipated by the calling code.

Implementation: `hardware/smu.py::SMU.emergency_output_off(reason) -> bool` is the
single, public, non-recursive PMU fail-safe reflex (COMMAND `output_disable()` ->
READBACK+VERIFY `verify_output_disabled()` -> log CRITICAL and return `False` on any
failure, else `True`; never raises itself). Callers:

- `test_control/charge_cycle.py` / `discharge_cycle.py`: the sampling loop is wrapped
  in `try/finally`, so `emergency_output_off()` runs exactly once on every exit path
  -- normal completion, timeout, a raised `SafetyViolationError`, or any other
  unhandled exception propagating out of the loop (e.g. a DAQ read failure). Before
  this change, only the anticipated exit paths called `output_disable()`, and it was
  never verified -- an unhandled exception mid-loop left the PMU state untouched.
- `test_control/safety_monitor.py::emergency_stop()`: calls
  `smu.emergency_output_off(reason)` instead of a bare `output_disable()` call, and
  escalates a failed verification to CRITICAL logging (PMU may still be actively
  sourcing/sinking current).

### 12.2 PMU Startup Safe State

At system startup, the PMU output must be forced OFF and verified **before any
battery operation is allowed** -- the system must never assume a PMU starts in a safe
state. `test_control/hardware_manager.py` calls
`smu.emergency_output_off("startup safety check")` immediately after the SMU
connects, in both `_connect_all_strict()` (PRODUCTION) and `_connect_all_lenient()`
(DEVELOPMENT/VALIDATION). This check is unconditional in every mode: an SMU that
connects but cannot be verified OFF always aborts startup (`HardwareInitError`),
exactly mirroring the relay's startup force-off/verify rule (Section 9) -- only a
genuinely *missing* SMU is tolerated in DEVELOPMENT/VALIDATION, never an unverifiable
one.

### 12.3 PMU Shutdown Safe State

Every shutdown path disables and verifies PMU output:

- Normal application shutdown -- `HardwareManager.disconnect_all()` calls
  `smu.emergency_output_off("normal shutdown")` before disconnecting the session.
- Emergency shutdown / safety violation -- `SafetyMonitor.emergency_stop()`
  (Section 12.1).
- Battery test abort -- any exception path through `charge_cycle.py`/
  `discharge_cycle.py`'s `try/finally` (Section 12.1).
- Process-exit safety net -- `HardwareManager._atexit_smu_shutdown()`, registered via
  `atexit.register()` alongside the existing `_atexit_relay_shutdown()`
  (Section 6d), catching process-exit paths that bypass a `try/finally` around
  `disconnect_all()`.

### 12.4 Design goal

The future battery cycling engine must never be capable of continuing after a PMU
fault, and must never leave a battery connected to an actively sourcing/sinking PMU
after an error. The safest state is always: **PMU Output OFF, verified.**

### 12.5 DAQ -- explicitly out of scope for now

The DAQ is currently used only for measurements and does **not** get equivalent
shutdown/fail-safe behavior in this pass -- DAQ handling is intentionally left
unchanged. Future DAQ safety behavior (if any) should be reviewed once the final DAQ
architecture (multi-channel measurement ownership, calibration, etc.) is established,
not retrofitted onto the current DAQ driver (`read_all_batteries()`/`verify_zero_current()` remain stubs).

### 12.6 SMU Functional Validation sourcing (bench-only, not battery charge/discharge)

**Charging/discharging architecture, and why this validation is positive-voltage
only:**

```
Charging:     source voltage,  source current
Discharging:  source voltage,  SINK current   (SMU acts as a current sink)
```

NIPXI never relies on negative-voltage sourcing to implement discharge -- the SMU
sinks current at a positive voltage, exactly as `hardware/smu.py::
set_discharge_mode()`'s docstring already states ("Configure CC discharge (sink)").
An earlier version of this validation sourced a negative voltage point to
demonstrate bipolar capability; that was corrected because it does not reflect
this project's actual application and is not guaranteed to be representative of
every configured SMU model in `PXI_SLOTS` (only `PRIMARY_SMU`/PXIe-4141 is
documented in this codebase as 4-quadrant -- see `PXI_SLOTS[5]`'s
`validation_notes`; `HIGH_POWER_SMU`/PXIe-4139 and `AUX_SMU_1`/`AUX_SMU_2`/PXI-4130
have no polarity capability documented here). The validation below therefore
exercises only the polarity the real charge path will actually use.

`hardware/smu.py::SMU.source_dc_voltage_point(voltage_v, current_limit_a,
voltage_range_v)` is the first real PMU sourcing capability implemented in this
codebase -- but it is deliberately scoped to laboratory Functional Validation
(`test.py::_functional_smu()`, Section 8.2b), not the battery charge/discharge
path (`set_charge_mode()`/`set_discharge_mode()`/`output_enable()` are
implemented separately -- Section 36; Section 12.1's PMU failure handling and
this section's principles apply identically to both). The method itself is polarity-agnostic
(it sources whatever `voltage_v` it is given) -- the positive-only constraint is
enforced by the caller (`test.py::_functional_smu()`), not by the driver.

Same "unknown PMU state = unsafe state" principle as the rest of this section,
applied to a single bench voltage point:

```
COMMAND    configure DC_VOLTAGE output at voltage_v, current_limit_a
           compliance, voltage_range_v range -> enable output -> commit()
READBACK   query_in_compliance() + the SMU's own voltage measurement
           (session.measure(MeasurementTypes.VOLTAGE))
VERIFY     not in current-limit compliance (a compliance hit means a short
           or unexpected load, not a successful source point) -> else raise
SMUError
ALWAYS     output_disable() runs in a `finally` block -- on PASS, FAIL, or
           an exception of any kind, before the method returns or the
           exception propagates
```

`test.py::_functional_smu()`'s sequence is: safe state (forced off + verified)
-> 0 V (baseline) -> charge validation voltage (`Settings.CHARGE_VOLTAGE_V`) ->
0 V (return to baseline) -> output OFF (forced + verified again). It wraps this
with the same fail-safe reflex used everywhere else in this section:
`emergency_output_off()` is called once before the first sourcing step (start
from a verified safe state, mirroring Section 12.2's startup check) and once
more in its own `finally` block after the last step, on FAIL, or on operator
cancellation (Ctrl+C / blank input at a prompt) -- the operator can never be
left with an energized output. No cancellation checkpoint/token is used here
(unlike the relay scan loops, Section 13) -- this is a short, discrete 3-step
sequence with an explicit per-step operator prompt, not a long-running loop, so
a plain `try/except (KeyboardInterrupt, EOFError)` around each `input()` call,
combined with the `finally` block's `emergency_output_off()`, gives the same
safety guarantee with less machinery.

The **measured** voltage from the SMU's own readback (`session.measure(VOLTAGE)`,
the physical output) is reported to the operator as **informational context
only** -- there is no project-configured measurement tolerance to verify it
against, so no PASS/FAIL decision is made on it. The operator's handheld DMM
is the actual verification instrument for this step, per the laboratory
bring-up workflow (README.md Section 8.1a/8.1b). This is a distinct question
from **configuration** verification (Section 12.6b below), which IS a
PASS/FAIL gate: "did the instrument accept 4.200 V as its setpoint" is
verified programmatically; "did the physical output settle to exactly
4.200 V" is not, and never should be equality-checked (a real battery load
makes the two diverge by design -- see 12.6b).

**Not covered by this bench voltage-sourcing check:** discharge's current-sink
behavior. `set_discharge_mode()` is implemented in `hardware/smu.py` (a
current sink at positive voltage, Section 36); its no-load validation is recorded
in Section 36, not here.

### 12.6b SMU configuration verification (`_verify_config_readback`)

Added during SMU/PSU hardening after Hardware Bring-Up Milestone 1, applying
the same COMMAND -> READBACK -> VERIFY -> fail-on-mismatch philosophy already
proven in `hardware/relay_eth.py` (`verify_single()`/`verify_all()`) to the
SMU driver. `source_dc_voltage_point()` now reads back `voltage_level`,
`current_limit`, and `output_enabled` from the NI-DCPower session after
`commit()` and compares each to what was just commanded
(`SMU._verify_config_readback()`), raising `SMUStateVerificationError`
(`utils/errors.py`, mirrors `RelayStateVerificationError`) on any mismatch --
execution stops rather than proceeding with an unverified configuration. The
`finally` teardown now also calls `verify_output_disabled()` after
`output_disable()` (previously command-only at that call site), logging
CRITICAL rather than raising if it fails to confirm OFF -- consistent with
`emergency_output_off()`'s existing "never let a safety teardown mask the
original exception" rule.

**Tolerance rationale (`config/settings.py`
`SMU_VOLTAGE_READBACK_TOLERANCE_V`/`SMU_CURRENT_READBACK_TOLERANCE_A`, both
`1e-4`):** `voltage_level`/`current_limit` are NI-DCPower **attribute**
properties -- reading them back returns the driver's stored IVI setpoint
(an IEEE-754 double round-tripped through `commit()`), not a new ADC
measurement. The only legitimate discrepancy sources are floating-point
round-trip and instrument coercion to its nearest programmable step, both
far smaller than any electrical accuracy spec -- so the tolerance is
deliberately tight (an attribute round-trip bound), not a percentage-of-range
"measurement accuracy" figure. A wider tolerance here would risk silently
accepting a real failure (wrong channel, stale attribute, a value the
instrument silently rejected/clamped). `output_enabled` is a bool -- exact
match, no tolerance. This is separate from, and must never be confused
with, the physical-measurement tolerance discussed above (12.6), which
does not exist by design.

**Contract for real battery charge/discharge sourcing** (`set_charge_mode()`/
`set_discharge_mode()`/`output_enable()`/`measure()` are now implemented in
`hardware/smu.py`, Section 36; this is the pattern they follow) --

- Mode-setting methods read back and verify their own commanded attributes
  via `_verify_config_readback()` (through `_configure_current_source()`),
  exactly like `source_dc_voltage_point()`, raising `SMUStateVerificationError`
  on mismatch; `output_enable()` verifies via `query_output_state()` and raises
  `SMUError` if output is not confirmed ON.
- `measure()` must return real `session.measure(VOLTAGE)`/`session.measure(CURRENT)`
  values (plus `output_enabled`/`query_in_compliance()` state) -- never
  cached Python values, matching `DMM.measure_dc_voltage()`/
  `DAQ.read_channel()`'s existing real-readback pattern.
- **Limit enforcement stays entirely in `test_control/safety_monitor.py::check()`**,
  fed by real measured values (the legacy `charge_cycle.py`/`discharge_cycle.py`
  read `DAQ.read_all_batteries()`, itself still a stub; `ChargeSequence`/
  `DischargeSequence` use the DMM voltage + `SMU.measure()` current, Section 87)
  -- `hardware/smu.py` must NOT duplicate any
  `BAT_VOLTAGE_MAX`/`CHARGE_CURRENT_A`/`DISCHARGE_CURRENT_A` limit logic;
  its responsibility ends at configure/verify-configure/measure/safe-state.
- **Never assert measured voltage/current equals the commanded setpoint.**
  `Configured Voltage = 4.200 V` / `Measured Battery Voltage = 3.700 V` mid-CC-charge
  is normal and expected, not a fault -- the only thing that must ever be
  equality/tolerance-checked against a commanded value is the SMU's own
  **configuration** readback (12.6b above), never the resulting physical
  battery measurement, which is validated only against limits (battery and
  SMU), never against the setpoint.

### 12.6a NI-DCPower channel selection (`smu_channel`)

Root-caused during the first real PXIe rack bring-up (Hardware Bring-Up
Milestone 1, `docs/MILESTONES.md`): `AUX_SMU_1`/`AUX_SMU_2` (PXI-4130, a
2-channel card) failed SMU Functional Validation with NI-DCPower error
`-1074118522` ("the requested function only allows a single channel to be
specified"), while Identity Validation on the same device passed. The cause
was `SMU.connect()` opening `nidcpower.Session(resource_name=self.resource)`
with no channel specified -- for a 2-channel card this implicitly opens
**both** channels as one ambiguous session. `identify()` never surfaced the
problem because `self_test()`/`instrument_model` are session-level (not
channel-repeated-capability) calls; the error only appears the moment a
channel-scoped property (`voltage_level`, `output_enabled`, `measure()`,
etc.) is set in `source_dc_voltage_point()`. `PRIMARY_SMU`/`HIGH_POWER_SMU`
(4141/4139, single-channel cards) never hit this, since a bare resource
string resolves to exactly one channel on those cards.

Fix: every `PXI_SLOTS` SMU entry carries two new config-driven fields --
`smu_channel` (the NI-DCPower channel name string this instance operates on,
e.g. `"0"`/`"1"`) and `channels_per_card` (the card's physical NI-DCPower
channel count -- `1` for 4141/4139, `2` for the 4130 units). `SMU.connect()`
now opens `nidcpower.Session(resource_name=self.resource, channels=self._channel,
options=options)`, scoping the session to exactly one channel every time --
never hardcoded in the driver, always read from config. This is what makes
the identical driver code work for both single- and multi-channel cards.
Confirmed on physical hardware: both `AUX_SMU_1` and `AUX_SMU_2` are wired to
channel `"1"`. `config/devices.py::device_display_name()` also surfaces this
in the operator-facing label (e.g. `NI4130-Slot7-Ch1`) precisely because
which channel is active is safety/bring-up relevant, not just cosmetic.

## 13. Safe Cancellation Architecture

Lets an operator stop a running test safely, via Ctrl+C, without relying on an
uncontrolled `KeyboardInterrupt` landing on an arbitrary line. This section
describes the implementation exactly as it exists today -- Emergency Abort (a
separate, faster, operator-typed-`ABORT` mechanism) was designed but explicitly
**not implemented**; only Safe Cancellation exists in code.

### 13.1 Components

| Component | File | Role |
|---|---|---|
| `CancellationToken` | `utils/cancellation.py` | Single-severity flag, safe to set from any thread. `request_cancel(reason)` (idempotent), `.requested`/`.reason`, `.check()` (raises if requested). Live tokens are tracked in a WeakSet so `cancel_all_tokens(reason)` can cancel every running operation. |
| `check_cancellation(token)` | `utils/cancellation.py` | No-op if `token is None`; otherwise `token.check()`. Every checkpoint call site uses this, not `token.check()` directly, so callers that omit a token need no special-casing. |
| `OperationCancelledError` | `utils/errors.py` | `NIPXIError` subclass raised at a checkpoint. Not a fault -- a deliberate, expected operator action. |
| `StopReason` | `utils/stop_reason.py` | `COMPLETED` / `FAILED` / `SAFETY_VIOLATION` / `TIMEOUT` (wired in the Sequence stack: `BatteryOperationSequence.run_guarded()` catches `NIPXITimeoutError` -> `StopReason.TIMEOUT`, `result="TIMEOUT"`) / `CANCELLED`. |

Cancellation is cooperative and checkpoint-based. `request_cancel()` has two producers: the per-operation SIGINT handler (`install_sigint_handler`, installed per cancellable operation in `main.py`/`test.py`; the first Ctrl+C cancels, later presses are ignored) and `utils/termination.py` via `cancel_all_tokens()` (SIGTERM, SIGHUP, Ctrl+Break, console close, logoff, system shutdown). Besides the main thread there are three other threads: the loop watchdog (`utils/watchdog.py`), a termination thread spawned by SIGTERM/SIGHUP, and the Windows console-control-handler thread. There are no stdin listeners and no keyboard polling. See Sections 85.3 and 85.7.

### 13.2 Cancellation Flow

```
  Operator presses Ctrl+C
           |
           v
  SIGINT handler (installed by main.py / test.py)
           |  does NOT raise KeyboardInterrupt into running code --
           |  only sets a flag
           v
  token.request_cancel("Ctrl+C")            [idempotent -- first reason wins]
           |
           v
  ... hardware keeps running until the NEXT checkpoint ...
           |
           v
  check_cancellation(token)  at a safe checkpoint
           |
           v
  OperationCancelledError raised
           |
           v
  ChargeCycle/DischargeCycle's own `finally:` (if inside a sampling loop)
           |  smu.emergency_output_off(reason)
           |  -> PMU output OFF, verified (or CRITICAL logged if not)
           v
  propagates to BatteryTestSequence.run()
           |
           v
  except OperationCancelledError:
      safety.safe_cancel_shutdown(smu, relay, reason)
           |  smu.emergency_output_off(reason)   -- idempotent 2nd call if already off
           |  relay.open_all()                    -- relay OPEN ALL, verified by real
           |                                          hardware readback (relay readall)
           v
  raise   (original OperationCancelledError re-raised, unmodified)
           |
           v
  TestExecutor.run() absorbs it:
      result.stop_reason = CANCELLED
      result.aborted     = True
      (does NOT re-raise -- caller always gets a normal TestRunResult back)
           |
           v
  main.py / test.py:
      result.stop_reason == CANCELLED
      -> logged as "cancelled by operator", never as a failure
      -> main.py: sys.exit(3)  (distinct from 0=success, 1=init error, 2=test issues)
           |
           v
  outer  finally: hw.disconnect_all()   -- always runs regardless (confirmed:
                                            SystemExit does not skip `finally`)
```

### 13.3 Safe Checkpoints

Checkpoints are placed **only between atomic hardware operations**, never
inside one (never inside a relay activate/verify sequence, never inside a PMU
verify sequence) -- interrupting mid-sequence would leave hardware state less
certain, not safer.

| Location | Checkpoint placement |
|---|---|
| `ChargeCycle.run()` | Before `set_charge_mode()`/`output_enable()` (skips entirely if already cancelled -- PMU never energized) **and** top of the sampling `while` loop |
| `DischargeCycle.run()` | Same shape |
| `BatteryTestSequence.run()` | First line inside the per-channel `try:` block, before `relay.close(ch)` -- deliberately *inside* the `try` so a checkpoint firing here funnels through the same `except OperationCancelledError` handler as a cancellation detected deeper inside charge/discharge |
| `test.py::_run_relay_matrix_scan()` | Before each channel's ON/READ/OFF triplet |
| `test.py::test_relay_ethernet_test()` | Before each relay index's 6-command native-primitive sequence |
| `test.py::test_relay_safety_selftest()` | **Not yet wired** -- known inconsistency, see Section 13.7 |

### 13.4 StopReason Model

`stop_reason` and "how much completed" (`channel_results`) are deliberately
independent fields on `TestRunResult`, not folded into one value -- a run can
be `CANCELLED` after 2 of 8 channels passed.

```
StopReason
  |-- COMPLETED         normal exit, no exception
  |-- FAILED            RelayError, HardwareInitError, or any other
  |                      unanticipated exception
  |-- SAFETY_VIOLATION  SafetyViolationError (SafetyMonitor detected a
  |                      limit breach -- correct system behavior, not a bug)
  |-- TIMEOUT           wired in the Sequence stack -- ChargeSequence/
  |                      DischargeSequence raise NIPXITimeoutError, which
  |                      BatteryOperationSequence.run_guarded() classifies
  |                      as StopReason.TIMEOUT (result="TIMEOUT"). The LEGACY
  |                      ChargeCycle/DischargeCycle path still returns False
  |                      and BatteryTestSequence.run() discards that value
  \-- CANCELLED         OperationCancelledError (operator action, never
                         reported as FAILED)
```

`TestRunResult.summary()` reports `stop_reason` directly whenever it is not
`COMPLETED` (e.g. `status=CANCELLED`), instead of the older generic
`ABORTED`/`PARTIAL` wording, so a cancelled run is never visually
indistinguishable from a genuine failure in logs.

**Known limitation (pre-existing, not introduced by this feature):**
`TestExecutor._run_sequence()` still marks every requested channel as fully
completed once `BatteryTestSequence.run()` returns without raising, so the
`"PARTIAL"` branch of `summary()` is presently unreachable, and `stop_reason`
does not yet reach the persisted database/report (`ResultManager`/
`ReportGenerator` operate purely off per-sample DB records today, not the
in-memory `TestRunResult`).

### 13.5 Relay Immediate Fault Response

Before this feature, `BatteryTestSequence.run()` only forced the relay open
immediately for `SafetyViolationError`/`RelayError` -- any other exception
(e.g. `DAQError`, a raw `KeyboardInterrupt` under the old handling, or any
unanticipated failure) fell through uncaught, leaving the relay closed until
the outer `HardwareManager.disconnect_all()` eventually ran at process
teardown. The PMU never had this gap (`ChargeCycle`/`DischargeCycle`'s own
`try/finally` already forced it off on any exception type).

This is now closed with a new `except Exception` clause in
`BatteryTestSequence.run()`, positioned after the specific
`OperationCancelledError`/`SafetyViolationError`/`RelayError` clauses (so
none of those are accidentally caught by the broader one):

```python
except Exception as e:
    self.log.error("Unexpected error on channel %d: %s", ch, e, exc_info=True)
    self.safety.emergency_stop(self.smu, self.relay, str(e))
    raise
```

Any exception during a channel's charge/discharge now reaches PMU-off +
relay-open-all, both verified, at the fault location -- not just at final
process teardown.

**Known adjacent gap (pre-existing, not fixed by this change):** a `continue`
(not an exception) after charge, triggered when
`is_safe_to_switch_relay()` returns `False`, still bypasses both the
`else: self.relay.open(ch)` clause and `emergency_stop()` -- currently
unreachable because `DAQ.read_all_batteries()` is still a stub that always
reports zero current, but will become live once real DAQ acquisition exists.

### 13.6 Timeout Audit Results (re-confirmed during this review)

| Path | Bound | Where configured |
|---|---|---|
| Numato relay TCP (`hardware/relay_eth.py`) | ~5.0s per command (default) | `cfg["timeout"]` in `config/devices.py` |
| nidcpower (SMU) | **Unconfigured** | No explicit timeout set anywhere in `hardware/smu.py` |
| nidmm (DMM) | **Unconfigured** | No explicit timeout set anywhere in `hardware/dmm.py` |
| nidaqmx (DAQ) `read_channel()` | **Unconfigured** | No explicit timeout set anywhere in `hardware/daq.py` -- now a real blocking call (`task.read()`) |
| nidaqmx (DAQ) `read_all_batteries()` | N/A today | Still a stub -- no real blocking call exists yet |
| Charge/discharge sampling loop | ~1s (`SAMPLE_RATE_HZ = 1.0`) | `config/settings.py` |
| Pre-loop stabilization sleep | ~5.0s, single unchunked `time.sleep()` | `STABILIZATION_S` in `config/settings.py` |

Worst-case cancellation latency inside a charge/discharge cycle today is
therefore approximately **STABILIZATION_S + one sample interval (~6s)** if
cancellation lands right as a cycle's stabilization sleep begins; typically
much faster (~1s) once sampling has started. The SMU/DMM timeout gap is
unchanged from the prior hardware-safety audit and remains a prerequisite
finding for real-hardware validation, not something this feature fixes.

### 13.7 Current Known Risks

- The SIGINT handler is installed before `HardwareManager.connect_all()` in `main.py` and the `test.py` Monitor workflows. The other `test.py` workflows have not been audited for the same ordering (S-14, Section 85.9). A Ctrl+C during connect elsewhere is still a raw `KeyboardInterrupt` that bypasses per-device rollback; the process-level termination handlers (SIGTERM, console close) and the `atexit` nets cover the process-exit part.
- `test.py::test_relay_safety_selftest()` has no cancellation checkpoint,
  unlike its two structural siblings -- an inconsistency against the
  project-wide "same behavior everywhere" goal.
- `safe_cancel_shutdown()` and the innermost `ChargeCycle`/`DischargeCycle`
  `finally` both call `smu.emergency_output_off()` when cancellation fires
  mid-cycle -- harmless and idempotent in software, but the real-hardware
  behavior of a repeated `output_enabled = False` write has not been
  empirically validated.
- `stop_reason` is not yet persisted to the database or the generated report
  -- it exists only on the in-memory `TestRunResult` for the duration of one
  process run.
- The pre-loop `STABILIZATION_S` sleep is not chunked, so cancellation
  latency can reach ~6s in the worst case (see 13.6).

### 13.8 Emergency Abort -- explicitly not implemented

A separate, faster, escalating "Emergency Abort" mechanism (operator types
`ABORT`, skips graceful per-channel completion) was designed in an earlier
architecture discussion but **deliberately deferred**. No `ABORT` command, no
listener thread, and no `EMERGENCY_ABORT` stop reason exist in this codebase
today -- only Safe Cancellation, as described above.

## 14. PXI Rack Inventory & Hardware Architecture

The real PXI rack inventory (confirmed via NI-MAX detection, not assumed) is
fully described in `config/devices.py::PXI_SLOTS` -- this section is the
narrative summary; `PXI_SLOTS` and `docs/CONFIGURATION.md` are the
authoritative, detailed references.

### 14.1 Current inventory

| Slot | Model | Nickname | Category | Driver family | Status |
|---|---|---|---|---|---|
| 2 | PXIe-6363 | `MAIN_DAQ` | daq | nidaqmx | Active -- the one DAQ `HardwareManager` connects |
| 3 | PXI-4065 | `MAIN_DMM` | dmm | nidmm | Active -- only DMM in the rack |
| 5 | PXIe-4141 | `PRIMARY_SMU` | smu | nidcpower | Active -- the one SMU `HardwareManager` connects and cycles |
| 6 | PXIe-4139 | `HIGH_POWER_SMU` | smu | nidcpower | Present, individually testable, not assigned to a channel |
| 7 | PXI-4130 | `AUX_SMU_1` | smu | nidcpower | Present, individually testable, not assigned to a channel |
| 8 | PXI-4130 | `AUX_SMU_2` | smu | nidcpower | Present, individually testable, not assigned to a channel |
| 11 | PXIe-2569 | `CHASSIS_RELAY_MATRIX` | switch | niswitch | Driver implemented (`relay_niswitch.py`), enabled, **not assigned to any group, never run on the real card** -- see 14.4 |
| 15 | PXIe-4353 + TB-4353/0 | `TEMP_MODULE` | temperature | nidaqmx | **Not installed / disabled** (entry commented out in `config/devices.py`) -- see 14.5 |
| 17 | PXIe-6368 | `EXPANSION_DAQ` | daq | nidaqmx | **Not installed / disabled** (entry commented out in `config/devices.py`) |
| 18 | PXIe-6365 | `PRECISION_DAQ` | daq | nidaqmx | **Not installed / disabled** (entry commented out in `config/devices.py`) |
| GPIB0 | unconfirmed | `UNCONFIRMED_GPIB_INSTRUMENT` | -- | NI-488.2 | Interface detected, no instrument model confirmed -- see 14.6 |

Every entry also carries a `role` (one-line intended purpose) and
`validation_notes` (discrepancies against the original plan in
`flowcharts/vi plan.md`, or anything not to assume without checking) -- read
those directly in `config/devices.py` rather than duplicating them here,
since duplicating free-text notes across two files is exactly the kind of
drift this whole refactor exists to prevent.

### 14.2 Single source of truth: `PXI_SLOTS`

`PXI_SLOTS` is the only place a PXI resource string or model is
hand-authored. `SMU_ASSIGNMENTS`, `DAQ_CONFIG`/`DAQ_CONFIGS`, and
`DMM_CONFIG`/`DMM_CONFIGS` are **derived** from it by filtering on
`category`, not hand-duplicated:

```python
def _slots_by_category(category):
    return {slot: cfg for slot, cfg in PXI_SLOTS.items() if cfg["category"] == category}

SMU_ASSIGNMENTS = {cfg["nickname"]: {...} for cfg in _slots_by_category("smu").values()}
DAQ_CONFIGS     = {cfg["nickname"]: {...} for cfg in _slots_by_category("daq").values()}
DAQ_CONFIG      = DAQ_CONFIGS["MAIN_DAQ"]
DMM_CONFIGS     = {cfg["nickname"]: {...} for cfg in _slots_by_category("dmm").values()}
DMM_CONFIG      = DMM_CONFIGS["MAIN_DMM"]
```

`HardwareManager` still only ever connects ONE SMU (`next(iter(SMU_ASSIGNMENTS.values()))`, which resolves to `PRIMARY_SMU` because `PXI_SLOTS` lists slot 5 before slots 6/7/8; the `test.py` Sequence workflows instead pass the group's own SMU from `hardware_for_group()`, e.g. B1 -> `AUX_SMU_1`) and ONE DAQ (`DAQ_CONFIG`) for the active battery test sequence -- multi-device channel assignment (actually driving `HIGH_POWER_SMU`/`AUX_SMU_1`/`AUX_SMU_2`/`EXPANSION_DAQ`/`PRECISION_DAQ` for real charge/discharge) is a future scaling task, not implemented by this refactor.

Note: the slot 15/17/18 entries are commented out in `config/devices.py` (hardware not installed), so `EXPANSION_DAQ`/`PRECISION_DAQ`/`TEMP_MODULE` do not appear in any derived dict today; the 14.1 rows and the 14.2/14.5 text describe them as the intended roles if the entries are re-enabled.

`GPIB_INSTRUMENTS` is a separate dict (not derived from `PXI_SLOTS`, since GPIB0 is not a chassis slot) documenting the detected NI-488.2 interface.

### 14.3 Nicknames

Nicknames reflect intended system role, not just the model number (`PRIMARY_SMU`, `MAIN_DMM`, `TEMP_MODULE`), per the same principle already established for the Numato relays (`MATRIX_NUMATO_201`, `MATRIX_NUMATO_202` -- named after their static IP's last octet for easier hardware ID) and battery channels (`BAT_1`..`BAT_8`). Every driver-facing config dict is now keyed by nickname, not an arbitrary label like the old `"SMU1"` -- this changed a real call site: `test.py`'s Configuration Validation used to hardcode `dev_cfg.SMU_ASSIGNMENTS.get("SMU1", {})`, which silently returned `{}` after the rename; fixed to `next(iter(dev_cfg.SMU_ASSIGNMENTS.values()), {})`, matching how `HardwareManager` already picks the primary device.

### 14.4 Current relay architecture

**Numato Lab 32-Channel Ethernet Relay Module remains the production relay** (`NUMATO_RELAY_MATRIX_CONFIG` / `hardware/relay_eth.py::NumatoRelayMatrix`, Section 6) -- confirmed reachable and validated end-to-end against physical hardware (Section 6b/6c).

`PXIe-2569` (slot 11, 100 independent SPST electromechanical relays) has a driver: `hardware/relay_niswitch.py::NIPXIe2569RelayMatrix`, registered in `RelayFactory` as type `"niswitch"`. It follows the same safety model as the Numato driver (all-open -> verify -> close -> verify only-target -> settle; same exceptions; `RelayBase` enforces the settle delay) and passes the same relay conformance suite against a faked `niswitch` session. `PXI_SLOTS[11]` is `enabled=True` and its config is exposed through `RELAY_MATRIX_CONFIGS` (vendor-neutral registry used by the startup safety sweep, startup validation, group-to-matrix resolution and Relay Range Validation; `NUMATO_RELAY_MATRIX_CONFIGS` stays Numato-only for the Numato-native diagnostics). **It is not assigned to any `BATTERY_GROUPS` entry, has never run against the real card, and the `niswitch` Python package is not installed on the development PC.** Open bench items: logical-channel-N to relay-N mapping, and whether `get_relay_position` reports physical or only commanded state. See Section 85.8.

### 14.5 Temperature module

`PXIe-4353` (slot 15, + terminal block `TB-4353` connector 0; **not installed -- the `PXI_SLOTS[15]` entry is commented out in `config/devices.py`**) is an NI-DAQmx-family universal thermocouple/RTD input module. Not present in the original VI plan -- a new finding from the real rack inventory, and the most likely real hardware source for the per-channel temperature reading (`t_c`) that `charge_cycle.py`/`discharge_cycle.py` currently stub as `None`. `test.py::test_temperature_module()` / `_identify_temperature()` deliberately reuse `hardware.daq.DAQ` for connect/identify (NI-4353 enumerates and self-tests the same way any other NI-DAQmx device does) -- no thermocouple/RTD channel is configured or read anywhere; that would need a new driver and is explicitly not implemented.

### 14.6 GPIB

An NI-488.2 interface (`GPIB0`) was detected in the rack with no specific instrument confirmed at that address. `equipment_Requirement.md` documents an intended "Programmable Electronic Load" and "Programmable Power Supply" -- GPIB0 is the most likely connection point for one of those, but this is unconfirmed. `test.py::test_electronic_load()` reports this honestly (`GPIB_INSTRUMENTS`'s `validation_notes`) rather than a generic "not configured" stub. No GPIB driver class exists in this codebase.

## 15. Testing Architecture Summary

Consolidates the testing-related sections above into one map of guarantees:

| Concern | Where enforced | Guarantee |
|---|---|---|
| Hardware Discovery | Section 8.2 | Every configured device (by category, from `PXI_SLOTS`) gets a real connect+identify(+model-compare) check, never faked for categories with no driver |
| Device verification | Section 8.2 | COMMAND -> READBACK -> VERIFY -> PASS for every device type (Section 10) -- never "the API call didn't throw" |
| Device selection workflow | Section 8.2a | Reachability scan shown BEFORE selection, not after -- no blind picks |
| Category-specific testing | Section 8.2a | `test_smu()`/`test_dmm()`/`test_daq()`/`test_temperature_module()`/relay tests each only ever construct/connect devices of their OWN category |
| User-selected device testing | Section 8.2a | The functional test step operates on exactly the one device chosen -- verified directly, not assumed |
| No automatic testing of unrelated hardware | Section 8.2a | Selecting a DMM never connects an SMU, DAQ, or relay, and vice versa |

## 16. State Model

The canonical vocabulary for why a run (or a single channel within one) stopped -- defined in `utils/stop_reason.py::StopReason`, deliberately kept independent from "how much completed" (`channel_results`/`success`), since a run can be `CANCELLED` after 2 of 8 channels passed.

| State | Meaning | Triggered by |
|---|---|---|
| `COMPLETED` | Ran to natural completion | Normal exit, no exception |
| `FAILED` | Stopped due to an unexpected error | `RelayError`, `HardwareInitError`, or any other unanticipated exception |
| `SAFETY_VIOLATION` | Stopped because `SafetyMonitor` detected a limit breach | `SafetyViolationError` -- correct, intentional safety behavior, not a defect |
| `TIMEOUT` | A charge/discharge run hit its configured deadline | **Wired** in the Sequence stack: `NIPXITimeoutError` is caught in `BatteryOperationSequence.run_guarded()` (`test_control/battery_operation_sequence.py`) and recorded as `StopReason.TIMEOUT` / `result="TIMEOUT"`. Not wired in the LEGACY `main.py` path -- `ChargeCycle`/`DischargeCycle` return `False` on timeout and `BatteryTestSequence.run()` discards that value (see Section 13.4) |
| `CANCELLED` | Operator requested a graceful stop (Ctrl+C) | `OperationCancelledError` -- never reported as `FAILED` |

`TestRunResult.stop_reason` is set exactly once per run, in `TestExecutor.run()`'s exception handling (Section 13.2's flow diagram shows the `CANCELLED` path end-to-end). `TestRunResult.summary()` prints `stop_reason` directly whenever it is not `COMPLETED`, so a log line reads `status=CANCELLED` or `status=SAFETY_VIOLATION`, never a generic `ABORTED` that would conflate the two.

**Known limitation (LEGACY `TestExecutor` path only):** `stop_reason` does not reach the persisted database or generated report there -- `ResultManager`/`ReportGenerator` operate purely off per-sample DB records, not the in-memory `TestRunResult` (see Section 13.4 and Section 17). The Sequence stack persists `stop_reason`/`result` in `run_summary` (`data/storage.py`).

## 17. Known Risks

Consolidated from the cancellation-architecture review (Section 13.7) and the standalone hardware-safety audit performed before real-hardware validation. Organized by category; nothing here has been fixed by a documentation pass -- these are open items, tracked in `docs/TODO.md`.

**Hardware timeout characterization (blocking-call bounds):**
- NI-DCPower (SMU) sessions have **no explicit timeout configured** anywhere in `hardware/smu.py` -- behavior relies entirely on the driver's own default, which is unconfirmed. This is also the upper bound on cancellation latency for any SMU call (Section 13.6).
- NI-DMM sessions have the same gap -- no explicit timeout configured in `hardware/dmm.py`.
- NI-DAQmx (DAQ) `read_channel()` is now a real blocking call (`task.read()`) with **no explicit timeout configured** anywhere in `hardware/daq.py` -- same unconfirmed-driver-default gap as SMU/DMM above. `read_all_batteries()` is still a stub, nothing to characterize there yet.
- The Numato relay TCP/Telnet path IS bounded (~5.0s per command, `cfg["timeout"]`) -- the one instrument type with a confirmed, configured timeout.

**PMU behavior under communication loss:** if the VISA/PXI link to the SMU is down, `emergency_output_off()` cannot force the hardware off -- `output_disable()` raises, is caught, logged CRITICAL ("PMU may still be actively sourcing/sinking current"), and returns `False` rather than pretending success. There is no hardware-level fail-safe confirmed for this scenario -- unverified against the real NI-4141/4139/4130 cards.

**PMU behavior under power loss:** entirely a hardware question, not something software can characterize. Two specific unknowns, neither confirmed against a datasheet or bench test: (1) whether the SMU cards' output stage fails open (de-energizes) when the card itself loses power, and (2) whether the Numato relay module (typically its own separate power supply) and the PXI chassis share a power source with the host PC, which determines whether "PC power loss" implies "PMU/relay power loss" too. This is the least-characterized risk in the system.

**Electrical verification limitations:**
- PMU output verification (`verify_output_disabled()`) trusts the NI-DCPower driver's *self-reported* `session.output_enabled` state -- not an independent electrical measurement, unlike the relay's genuinely separate readback command (`relay readall`, a different query over the same Telnet channel but a distinct command/response, not just a cached property read).
- `output_enable()`/`set_charge_mode()`/`set_discharge_mode()`/`measure()` are implemented (Section 36; this bullet originally called them stubs). Remaining risk: PMU safety logic and `emergency_output_off()` under real current flow are characterized only by the bench runs recorded in Sections 70/74/78, not independently at the electrical level (see the previous bullet).
- Terminal close, logoff, system shutdown, Ctrl+Break and SIGTERM are handled by `utils/termination.py` (Section 85.7; verified with fake hardware only, never with real console events). **Not covered:** Task-Manager kill (`SIGKILL`), BSOD, PC power loss and native driver crashes -- inherent to a userspace application.

**Cancellation-specific risks** (see Section 13.7 for full detail, repeated here for a single consolidated risk list): the `HardwareManager.connect_all()` SIGINT/teardown gap, `test_relay_safety_selftest()`'s missing cancellation checkpoint, the harmless-but-real duplicate `emergency_output_off()` call on a mid-cycle cancellation, and the unchunked `STABILIZATION_S` sleep's ~6s worst-case cancellation latency.

## 18. Proto Test Execution (Milestone 2)

**Objective:** exercise the real production architecture end-to-end -- `main.py`-equivalent orchestration, `HardwareManager`, relay control, SMU control, DMM measurement, SQLite persistence, state display, safe shutdown, and Ctrl+C cancellation -- using already-validated hardware (Milestone 1), with **no battery connected**. This is infrastructure validation, not battery validation: it proves the layers work together correctly, not that a battery test passes.

**Entry point:** `test.py::run_proto_test_execution()` (MENU item "Proto Test Execution"), built the same way `run_main_test()` already is -- constructs `HardwareManager` (with `dmm_cfg` explicitly passed, since Proto Test Execution requires the DMM unlike the default battery path), a `CancellationToken` with the same SIGINT-handler pattern, and a `DataStorage` instance directly (not via `ResultManager`, since Proto Test Execution's persistence need -- station/execution state, not per-sample battery measurements -- doesn't match `ResultManager`'s report-generation responsibility). No Proto-Test-specific logic lives in `main.py`.

**Sequence:** `test_control/proto_test_sequence.py::ProtoTestSequence` -- a second member of the same "sequence" family as `BatteryTestSequence` (same constructor shape, same `try/except OperationCancelledError/SafetyViolationError/RelayError/Exception` structure, same `safety.emergency_stop()`/`safety.safe_cancel_shutdown()` calls on failure/cancellation), not a parallel framework. Per relay N:

1. `relay.close(N)` -- unchanged, reuses `hardware/relay_eth.py`'s full mandatory force-all-off -> verify -> activate -> verify-single -> verify-all sequence.
2. `smu.source_dc_voltage_point(voltage_v=Settings.CHARGE_VOLTAGE_V, current_limit_a=Settings.CHARGE_CURRENT_A, voltage_range_v=Settings.BAT_VOLTAGE_MAX, hold_s=dwell_s, during_hold=<DMM read>)` -- reuses the fully-verified configure -> readback -> verify -> enable sequence from SMU Verification Hardening (Section 12.6b) completely unchanged. Two new, backward-compatible optional parameters were added to make this call possible without touching any existing verification logic:
   - `hold_s` (default `0.0`): keeps output enabled for `hold_s` seconds after the SMU's own measurement, before the method's existing `finally` block disables and verifies OFF. Default preserves the exact prior timing for every existing caller (`test.py`'s SMU Functional Validation).
   - `during_hold` (default `None`): an opaque callback invoked once, immediately after the SMU's own measurement and before the `hold_s` sleep -- lets `ProtoTestSequence` take a DMM reading while output is genuinely still active, without `hardware/smu.py` knowing anything about the DMM. Its return value is passed back as `"during_hold_result"`.
3. `storage.record_execution_state(...)` (new `DataStorage` methods, `data/storage.py`) -- persists relay number, timestamp, SMU commanded/readback/measured values, and the DMM reading, to a new `station_state` table (kept separate from `measurements` -- a different concern: station/execution position, not a per-sample battery reading. This is the `station_state` table anticipated but not built in `docs/DATABASE_ROADMAP.md` Section 4 / `docs/TODO.md`'s cycle-recovery item).
4. `relay.open(N)` on success, advance to relay N+1.

**State persistence and recovery display:** at startup, `run_proto_test_execution()` calls `storage.get_last_execution_state()` (reads the last `station_state` row across all prior run_ids -- deliberately not scoped to the new run's own run_id, since the point is showing what the *previous* run left off at) and prints it (relay/state/timestamp) to the operator. Per this milestone's explicit scope, there is **no automatic resume** -- display only. On any abnormal exit (safety violation, relay fault, unexpected exception, operator cancellation), `ProtoTestSequence` writes one additional `station_state` row recording the abnormal `state` (reusing `utils/stop_reason.py`'s `StopReason` constants -- `FAILED`/`SAFETY_VIOLATION`/`CANCELLED` -- rather than inventing a second vocabulary) before the safety shutdown runs, so the next startup's display reflects the correct last-known position. A final `COMPLETED` row is written if every relay cycles successfully.

**Reused unchanged:** `HardwareManager` (connect/disconnect/atexit safety nets), `SafetyMonitor.emergency_stop()`/`safe_cancel_shutdown()`, `CancellationToken`/`check_cancellation()`, `hardware/relay_eth.py::NumatoRelayMatrix`, `hardware/smu.py::SMU.source_dc_voltage_point()`'s entire verification logic, `hardware/dmm.py::DMM.measure_dc_voltage()`, `data/storage.py::DataStorage`'s existing `measurements` table/CSV output (untouched), and `test.py`'s centralized "return to Main Menu" dispatch (Section 8.2a) and `device_display_name()` labeling.

**Physical rack validation: PASSED** -- see `docs/MILESTONES.md` Milestone 2 for the full record (hardware used, results, the first-relay startup transient and its root cause, validation status). Summary: all 8 relays cycled successfully against `AUX_SMU_1` (PXI-4130, Slot 7, channel `"1"`) -> `MAIN_DMM` (NI-4065, Slot 3), no battery/load connected. `Settings.PROTO_TEST_SMU_NAME` (default `"AUX_SMU_1"`) was added so `run_proto_test_execution()` targets a specific SMU by name instead of `HardwareManager`'s positional `next(iter(SMU_ASSIGNMENTS...))` default (which always resolves to `PRIMARY_SMU`) -- scoped to this one function; `HardwareManager`'s own default and `main.py` are untouched. Console progress (`print()`, relay/phase/measurements) was also added to `ProtoTestSequence`, since `test.py` never configures a logging handler for this workflow.

**Known, documented, not-yet-fixed gap:** no explicit settling delay exists between NI-DCPower `session.initiate()` (`hardware/smu.py::source_dc_voltage_point()`) and the first `session.measure(VOLTAGE)` call taken immediately afterward. This produced a one-time measurement transient on the very first relay of the rack validation run (the session's first-ever `commit()`/`initiate()` cycle) -- see `docs/MILESTONES.md` Milestone 2 for the full root-cause analysis. Deliberately left undocumented-but-unfixed pending Battery Integration, where real load/settling dynamics should inform the right fix rather than one tuned against an unloaded bench condition.

**Not yet done / explicitly out of scope for this milestone:** automatic resume from a previous execution position; any battery-limit logic (deliberately absent from `ProtoTestSequence` -- `SafetyMonitor` remains the sole owner of limit/abort decisions, per SMU Verification Hardening's separation-of-responsibilities decision).

## 18a. Execution UI Architecture (Milestone II, Phase 2)

**`test_control/execution_screen.py`** is the canonical runtime UI for every execution view in this project -- Proto Test Execution today, and future Battery Charge/Discharge/cycle execution, the Historical Results Viewer, and `UI Preview Test`, all build an `ExecutionFrame` and pass it to the one shared `render_execution_frame()`. No caller prints its own execution screen; that is the entire reason this module exists.

**Why `ExecutionFrame` exists:** before this, `ProtoTestSequence` hand-rolled its own inline `print()` calls for operator visibility. A second UI implementation would have appeared the moment Battery Charge/Discharge needed a screen too, and the two would have drifted the first time either one's formatting changed independently. `ExecutionFrame` is the one place "what does an execution screen show" is defined -- every caller only ever answers "what are the values right now," never "how do I print them."

**Why both `from_live()` and `from_database()` were built together, from the first version of this module:** `ExecutionFrame.from_live()` builds a frame from in-memory hardware readings during a real run; `ExecutionFrame.from_database()` builds the *identical* frame shape from historical rows (`run_summary`/`measurements`/`event_log`, via `data/storage.py::DataStorage`) for `UI Preview Test` and the Historical Results Viewer. Building one constructor now and the other later is exactly the mechanism by which a live screen and a replayed screen quietly drift apart -- every field the renderer can show had to be reachable from both a live run and a historical read before either constructor shipped, not added to one at a time.

**How runtime and replay share the same renderer:** `render_execution_frame(frame)` never inspects how `frame` was built -- it only reads field values and substitutes `"N/A"` for any that are `None`. This is verified structurally, not just by convention: `execution_screen.py` has zero imports beyond Python's own `dataclasses` module -- no `hardware.*`, no `HardwareManager`, nothing that could touch real instruments. `from_database()`'s "no hardware access" guarantee for `UI Preview Test` follows from this directly, not from a runtime check.

### 18b. Proto Test migration to the Milestone II infrastructure (Phase 3)

`test_control/proto_test_sequence.py::ProtoTestSequence` was migrated to write through the Milestone II storage/UI infrastructure -- **this was an architecture migration only.** The following are byte-for-byte unchanged from the pre-Phase-3 version: `relay.close(N)`/`relay.open(N)` call sites and arguments, `smu.source_dc_voltage_point(voltage_v, current_limit_a, voltage_range_v, hold_s, during_hold)`'s call site and every argument, the `_read_dmm()` callback's actual `dmm.measure_dc_voltage()` call, `check_cancellation(token)`'s placement, and every `safety.emergency_stop()`/`safety.safe_cancel_shutdown()` call site and the exception types that trigger them. The physical validation path (relay sequencing, SMU sourcing, DMM measurement, dwell timing, safety behavior) is electrically identical to the version already validated on the physical rack (`docs/MILESTONES.md` Milestone 2).

What changed, all storage/UI-layer only:
- The full measurement result (SMU commanded/readback/measured, DMM measured, compliance, output state) now goes to `storage.record_measurement(test_type="proto", channel=relay_n, relay=relay_n, ...)` -- `measurements`, not `station_state`.
- `storage.record_execution_state(channel=relay_n, relay=relay_n, state=...)` is now called with only recovery-relevant fields, on every exit path (the `ACTIVE` row per relay, plus `CANCELLED`/`SAFETY_VIOLATION`/`FAILED`/`COMPLETED` on the corresponding exit -- unchanged in *when* these are written, only *what* they carry).
- `storage.start_run_summary(test_type="proto")` at the start of `run()`, and `storage.finish_run_summary(stop_reason=..., result=...)` on every exit path (success and every failure/cancellation branch) -- new; a `run_summary` row now exists for every Proto Test run, closing the "browse history without scanning telemetry" gap.
- Every previous inline `print()` phase-transition message became a `storage.log_event(...)` call (same message content, now durable in `event_log` instead of ephemeral console-only text), plus one `render_execution_frame(ExecutionFrame.from_live(...))` call per relay (at the point real measurement data exists) -- replacing the ad hoc console formatting with the shared Phase 2 renderer. No secondary renderer was introduced.

**`state` vs. `phase_detail` in a historical frame:** `from_database()` populates `state` from `run_summary.stop_reason` (the same `StopReason` vocabulary -- `COMPLETED`/`FAILED`/`SAFETY_VIOLATION`/`CANCELLED` -- `station_state.state` already uses for a live run) and `phase_detail` from the last `measurements` row's `phase_detail` column. These deliberately stay two different concepts with two different lifetimes: a completed historical run has no "ACTIVE"/"DWELLING" moment left to replay, only its final outcome (`state`) and whatever phase was in effect when the last measurement was actually taken (`phase_detail`). A live frame's `state`/`phase_detail` can show the fine-grained in-progress values a replay never can -- this is an accepted, intentional difference between live monitoring and historical playback, not a bug.

**`recent_measurements`/`recent_events` are required fields, not an add-on:** both are populated from day one by both constructors -- `from_live()` from whatever in-memory buffer the calling sequence maintains, `from_database()` from `DataStorage.get_measurements()`/`get_recent_events()` -- so the same data source powers the Runtime Screen, `UI Preview Test`, and the Historical Results Viewer identically.

**Post-first-hardware-validation redesign (see Section 55):** `recent_measurements` is now a bounded window (`RECENT_MEASUREMENTS_DISPLAY_LIMIT`, default 5), paired with a separate single-row `initial_measurement` field so the very first sample stays visible for the whole run; `elapsed_s` was added for an "Elapsed Time" line and a lightweight running indicator; and `render_execution_frame()` clears the screen before each frame instead of scrolling. See Section 55 for the full rationale and why this reaches Charge/Discharge/Monitor Battery/Monitor Battery Scan (and a future CycleSequence) without per-subclass duplication.

## 19. Battery Definitions, Groups, and Positions (Milestone II)

**Battery types (`config/devices.py::BATTERY_CONFIGS`):** the operator-facing battery catalog is now the two real battery types -- `HUB` (1050 mAh, 3.7 V nominal) and `SB` (160 mAh, 3.7 V nominal). The previous placeholder `GENERIC_LIION_18650` entry was removed; voltage/current/temperature limit fields on each entry not yet confirmed against a datasheet are marked with an inline `# unconfirmed placeholder` comment rather than silently presented as verified.

**Confirmed vs. assumed values:** only `nominal_voltage_v` (3.7 V) and `capacity_ah` (`HUB` = 1.05 Ah/1050 mAh, `SB` = 0.16 Ah/160 mAh) come from the actual battery spec. `chemistry`, `form_factor`, `voltage_max_v`, `voltage_min_v`, `max_charge_current_a`, `max_discharge_current_a`, and `max_temp_c` are all assumptions -- a standard Li-ion voltage window and 0.5C/1C charge/discharge ratios applied to the confirmed capacity, not measured or specified values -- and remain marked `# unconfirmed placeholder`/`# unconfirmed` inline in `config/devices.py` until validated against a real datasheet. These assumed values must not be silently treated as production limits; `Settings.BAT_*` in `config/settings.py` remains the actually-enforced safety ceiling in the meantime (see "Operational Limit Resolution" below).

> **SUPERSEDED for `HUB` (see Section 75):** `HUB` is now datasheet-confirmed in `config/devices.py` (`capacity_ah` 3.05, `max_charge_current_a` 2.0, `max_discharge_current_a` 2.0, `voltage_min_v` 2.75). The 1050 mAh / 3.7 V / 0.5C-1C text above describes the original placeholder state.

**Battery type selection is explicit and operator-controlled, never inferred.** `BATTERY_CHANNELS` is physical wiring information only (`id`, `relay_address`, `daq_voltage_ch`, `daq_current_ch`, `daq_ntc_ch`, `fuse_rating_a`, `enabled`) -- it has no `battery_type` field and never did after this change. The operator picks a battery type from a menu (`test.py::_select_battery_type()`) independently of which position is wired up; nothing in this codebase infers "which battery" from "which channel."

**Battery Groups are a relay routing architecture, not a purely logical grouping.** `config/devices.py::BATTERY_GROUPS` maps each group of `Settings.GROUP_SIZE` (8) battery positions to one physical relay matrix:

| Group | Positions | Relay matrix | Status |
|---|---|---|---|
| A | 1-8   | `MATRIX_NUMATO_201` | enabled -- real hardware today |
| B | 9-16  | `MATRIX_NUMATO_202` | disabled -- pre-wired, no matrix installed yet |
| C | 17-24 | none | disabled -- future |
| D | 25-32 | none | disabled -- future |

Every future relay expansion is expected to arrive in additional groups of 8 positions, each backed by its own relay matrix entry in `BATTERY_GROUPS` -- this is the intended, documented scaling path, not a one-off for Group A.

Two helpers resolve between a group-relative position and the global position number `BATTERY_CHANNELS` is keyed by: `resolve_group_position(group, position_in_group) -> global_position` and `group_for_position(global_position) -> group_name`. `utils/device_validator.py::_check_battery_groups()` validates at startup that every `BATTERY_CHANNELS` key is covered by exactly one `BATTERY_GROUPS` range (replacing the removed `_check_battery_types()`, which validated the now-deleted `battery_type` field).

**Operator workflow order is always Battery Type -> Battery Group -> Battery Position**, and a position is always displayed and entered relative to its group (e.g. "Group A Position 3"), never as a raw global number ("Position 11") -- see Section 20 below for where this is implemented.

**`BATTERY_POSITIONS`/`GROUP_SIZE` (renamed from `NUM_CHANNELS`, `config/settings.py`):** `NUM_CHANNELS` read as a generic DAQ/electrical term but has only ever meant "how many battery positions exist" (confirmed by its only two real call sites: `test.py`'s `BATTERY_CHANNELS` count-check and `utils/validators.py`'s range validation, neither DAQ-channel-related). `BATTERY_POSITIONS = 8` replaces it directly; `GROUP_SIZE = 8` is new, expressing that one relay matrix serves `GROUP_SIZE` positions. `Settings.ACTIVE_CHANNELS` (the list every real sequence -- `BatteryTestSequence`, `ProtoTestSequence`, `TestExecutor` -- actually iterates) was deliberately left unrenamed: doing so would touch `test_control/` files outside this change's scope. A `ACTIVE_CHANNELS` -> `ACTIVE_POSITIONS` rename is recommended future cleanup, not performed here.

## 20. Monitor Battery (Milestone II)

**Objective:** the first real mode of the new battery-centric Run Main Test menu -- read-only battery monitoring, **no charging, no discharging**. Reuses the same Milestone II infrastructure Proto Test Execution already validated (`measurements`/`run_summary`/`event_log`/`station_state`, `ExecutionFrame`/`render_execution_frame()`) rather than any new storage design.

**Run Main Test is now a submenu**, not a single legacy action: `1. Monitor Battery` / `2. Charge Battery` / `3. Discharge Battery` / `4. Cycle Battery`. **SUPERSEDED:** at the time of this section only Monitor Battery was implemented; Charge Battery and Discharge Battery (Section 36) and Cycle Battery (Section 67) are now implemented in `test.py::run_main_test()`. The previous `run_main_test()` body (`TestExecutor`/`ResultManager`, the same path `main.py` uses) was retired from this menu entry -- `main.py`'s legacy workflow is untouched.

**Workflow (`test.py::_run_monitor_battery()`):** Select Battery Type (`_select_battery_type()`) -> Select Battery Group (`_select_battery_group()`, only enabled groups selectable) -> Select Battery Position (`_select_battery_position()`, relative to the chosen group) -> Confirmation Screen (`_confirm_monitor_battery()`) -> Configuration Snapshot Logged -> Relay Close -> Start Monitoring.

**Confirmation screen** displays Mode, Battery Type, Capacity, Group, Position (as "Group X Position N"), Max/Min Voltage, Max Charge/Discharge Current, and Max Temperature, then prompts `Continue? (Y/N)`. Declining (`N` or anything else) exits without constructing `HardwareManager`, opening `DataStorage`, or touching any hardware -- verified by a mocked smoke test asserting `HardwareManager` is never called on decline.

**Configuration traceability (critical, mandatory):** once the operator accepts the confirmation screen, and **before** the relay closes / monitoring starts / any measurement is acquired, `_run_monitor_battery()` calls `storage.start_run_summary(test_type="monitor", battery_type=..., battery_voltage_max_v=..., battery_voltage_min_v=..., battery_charge_current_limit_a=..., battery_discharge_current_limit_a=..., capacity_ah=...)` (populating the `run_summary` battery-config snapshot columns added in Milestone II Phase 1) followed by a fixed sequence of `event_log` entries, all tied to the run's `run_id`:

1. "Run started"
2. "Mode selected: Monitor"
3. "Battery selected: `<type>`"
4. "Battery capacity: `<n>` mAh"
5. "Group selected: `<group>`"
6. "Position selected: `<n>` (Group `<group>` Position `<n>`)"
7. "Configuration snapshot recorded"

Only after all seven are written does `MonitorBatterySequence` get constructed and `sequence.run()` called. This ordering is verified by a mocked smoke test (`storage`/`HardwareManager`/`MonitorBatterySequence` all mocked) that asserts every traceability `log_event` call precedes the sequence's relay-close/monitoring call. Because these are ordinary `event_log`/`run_summary` rows, the full configuration a run was executed under is already visible via the Historical Results Viewer, `UI Preview Test`, and `ReportGenerator` -- no new read path was needed.

**`test_control/monitor_battery_sequence.py::MonitorBatterySequence`** mirrors `ProtoTestSequence`'s structure deliberately (same constructor shape, same `try/except OperationCancelledError/SafetyViolationError/RelayError/Exception` handling, same `safety.emergency_stop()`/`safety.safe_cancel_shutdown()` calls) rather than a parallel design. Per monitoring session:

1. `relay.close(relay_address)` -- unchanged, reuses `hardware/relay_eth.py`'s full mandatory force-all-off -> verify -> activate -> verify-single -> verify-all sequence.
2. A loop: `dmm.measure_dc_voltage()` (see "Temporary DMM-based monitoring" below -- `current_a`/`temp_c` are `None`), `storage.record_measurement(test_type="monitor", channel=..., relay=..., voltage_v=..., current_a=..., temp_c=...)`, then `ExecutionFrame.from_live()`/`render_execution_frame()` (the live-refreshed voltage display, updated once per loop iteration), then a fixed sample interval sleep -- repeated until the operator cancels.
3. **Cancellation (Ctrl+C) is the expected, normal way a monitoring session ends** -- there is no bounded "success" exit the way Proto Test's fixed relay cycle has one. `OperationCancelledError` is handled as a deliberate operator action (`run_summary.result = "STOPPED_BY_OPERATOR"`, `stop_reason = StopReason.CANCELLED`), not a failure.

**No new `measurements` columns were needed.** `battery_voltage`/`battery_current`/`battery_temp` (the three new `ExecutionFrame` fields added for this mode, Section 18a) reuse the **original**, pre-Milestone-II `voltage_v`/`current_a`/`temp_c` measurement columns -- the same ones `charge_cycle.py`/`discharge_cycle.py` already write -- populated via `record_measurement()`'s existing `**fields` mechanism. These are kept as distinct `ExecutionFrame` fields from `smu_voltage`/`smu_current`/`dmm_voltage` because Monitor Battery never sources through the SMU -- overloading the SMU/DMM-named fields would have mislabeled a plain reading of the battery itself as an SMU measurement.

### 20a. Temporary DMM-based monitoring (current implementation)

**Why the DAQ path was replaced with the DMM:** the original design read battery voltage/current per battery position via `hardware/daq.py::DAQ.read_channel()` against `BATTERY_CHANNELS[i]["daq_voltage_ch"]`/`daq_current_ch"]`. During real-hardware validation this failed due to channel/device configuration issues (the NI-MAX alias/wiring for these channels is not yet confirmed -- see `docs/CONFIGURATION.md`'s `BATTERY_CHANNELS` note and `docs/TODO.md`). Rather than block Milestone II architecture validation on that hardware bring-up work, `MonitorBatterySequence` was changed to take one **DMM** voltage reading per loop iteration (`hardware/dmm.py::DMM.measure_dc_voltage()`, the same fully-verified call `ProtoTestSequence` already uses) -- the DMM is already validated and available, and basic voltage-only monitoring is sufficient to prove the storage/UI/traceability architecture end-to-end on real hardware.

**This is explicitly temporary and documented as such** (module docstring TODO in `test_control/monitor_battery_sequence.py`, and this section):

> Temporary implementation: Monitor Battery currently acquires voltage from the DMM. Future charging/discharging workflows must migrate battery telemetry acquisition to the final DAQ-based architecture once channel mapping and hardware integration are completed.

**Consequences of the DMM being the source:**
- `current_a` and `temp_c` are always `None` in every `measurements`/`ExecutionFrame` row this mode writes -- the DMM measures voltage only. This is a temporary, documented limitation, distinct from the pre-existing NTC-temperature TODO `charge_cycle.py`/`discharge_cycle.py` already carry.
- Only one DMM exists in this configuration (`config/devices.py::DMM_CONFIG`, `MAIN_DMM`) -- monitoring is effectively single-instrument, not per-battery-position, regardless of which Group/Position the operator selected. The relay is still switched to the selected position exactly as before; only the voltage read itself is not (yet) sourced from that position's own dedicated channel.
- `test.py::_run_monitor_battery()` now passes `dmm_cfg=dev_cfg.DMM_CONFIG` into `HardwareManager(...)` (same pattern `run_proto_test_execution()` already uses) so `hw.dmm` is actually constructed/connected; `MonitorBatterySequence`'s constructor parameter is `dmm`, not `daq`.
- An `event_log` entry (`"Monitoring source: DMM"`) is written once, right after the relay-activation event log for each session, so the acquisition source is explicit in the historical record -- not just in code comments.

**Future DAQ-based battery telemetry architecture (not yet implemented):** once `BATTERY_CHANNELS[i]["daq_voltage_ch"]`/`daq_current_ch"]`/`daq_ntc_ch"]` are confirmed against real NI-MAX aliases and wiring, Monitor Battery (and Charge/Discharge/Cycle Battery when built) should read from the DAQ per selected battery position again -- giving independent, simultaneous per-position voltage/current/temperature acquisition instead of sharing one DMM across the whole rack. This migration only touches `MonitorBatterySequence`'s acquisition call (`dmm.measure_dc_voltage()` -> `daq.read_channel(...)` per channel) -- the storage/traceability/`ExecutionFrame` architecture around it does not change.

**Run summary voltage statistics:** `run_summary` gained six new columns (additive migration, `data/storage.py::_RUN_SUMMARY_MIGRATION_COLUMNS`) populated by `MonitorBatterySequence` on every exit path via `finish_run_summary(...)`: `start_voltage`, `end_voltage`, `min_voltage`, `max_voltage`, `average_voltage`, `sample_count`. These are tracked in-memory across the loop (`monitor_battery_sequence.py::_VoltageStats`, plain accumulation, no new storage mechanism) and are `NULL` for every non-Monitor `test_type` row.

**SMU involvement:** although Monitor Battery never sources or sinks current, `MonitorBatterySequence` still takes an `smu` reference and still calls `safety.emergency_stop()`/`safety.safe_cancel_shutdown()` (both require an SMU argument) on every exit path -- a cheap, idempotent no-op in this mode, kept so every mode shares one safety-shutdown entry point rather than a Monitor-specific relay-only shutdown path.

**Not yet done / explicitly out of scope for this milestone (historical -- Charge/Discharge/Cycle Battery were implemented later, Sections 36/67; NTC reads in Sections 51/58):** Charge Battery, Discharge Battery, Cycle Battery (menu placeholders only); NTC temperature reads (still `None`, same pre-existing gap as the charge/discharge cycle modules); migrating Monitor Battery from the temporary DMM source to the final per-position DAQ architecture (see 20a above); any battery-limit enforcement logic in `MonitorBatterySequence` itself (`SafetyMonitor` remains the sole owner of limit/abort decisions, unchanged from every other sequence).

## 21. Relay Functional Validation -- Group-Scoped Matrix Scan

**Objective:** let relay validation be scoped to one group's channel range on the currently selected relay matrix device, or the full configured population, rather than always scanning every channel -- future-proof for additional relay matrices as Groups B/C/D come online. Group A = channels 1-8, Group B = 9-16, Group C = 17-24, Group D = 25-32 (`config/devices.py::BATTERY_GROUPS`' `position_start`/`position_end`).

**Menu:** `test.py::_functional_relay_numato()`'s "Matrix Scan" option routes through `_test_relay_matrix_scan_scoped()`, which calls `_select_relay_scope()` first -- `1. All Groups` / `2. Group A` / `3. Group B` / `4. Group C` / `5. Group D`.

**Bug found and fixed (initial implementation):** `_select_relay_scope()` originally gated the scope resolution on `BATTERY_GROUPS[group]["enabled"]` and fell back to "All Groups" (scanning all 32 channels) whenever it was `False` -- which is every group except A today. Selecting "Group B", "Group C", or "Group D" therefore silently scanned channels 1-32 instead of the requested 8-channel range, with only an easy-to-miss one-line print explaining why. Root cause: `enabled` means "no battery relay matrix has been deployed/wired for this group yet for actual battery testing" -- a battery-wiring concern that only matters to `_select_battery_group()`/Monitor Battery. Relay Functional Validation tests raw relay hardware on whichever device is *already selected*, completely independent of whether a battery is wired to those channels -- channels 9-32 are just as real and safely testable on a 32-channel Numato matrix as channels 1-8, even before any battery relay matrix exists for Group B/C/D. `_select_relay_scope()` no longer checks `enabled` at all -- it resolves purely from `BATTERY_GROUPS[group]["position_start"/"position_end"]`, for any group key that exists in the dict.

**Before/after (mocked, `MATRIX_NUMATO_201` selected, 32-channel device):**

| Scope selected | Before (buggy) | After (fixed) |
|---|---|---|
| All Groups | 1-32 | 1-32 |
| Group A | 1-8 | 1-8 |
| Group B | **1-32** (bug) | 9-16 |
| Group C | **1-32** (bug) | 17-24 |
| Group D | **1-32** (bug) | 25-32 |

**Off-by-one / 1-based vs. 0-based addressing:** reviewed and confirmed correct, unaffected by this fix. `test_relay_matrix_scan()`/`_run_relay_matrix_scan()`'s scan loop (`for ch in range(channel_start, channel_end + 1)`) calls only `hardware/relay_eth.py::NumatoRelayMatrix`'s public 1-based API (`relay.close(ch)`/`relay.read(ch)`/`relay.open(ch)`), which itself converts to the Numato device's native 0-based addressing internally (`close()`'s `relay0 = channel - 1`) -- e.g. requesting channel 9 (Group B's first relay) correctly activates native relay index 8. This conversion lives entirely inside the driver and was never touched by the group-scoping feature or this fix.

**Visibility (added by this fix):** `test_relay_matrix_scan()` gained a `scope_label` parameter; when set (i.e. whenever the scope-selection menu was used), it prints an explicit, unmissable banner before the scan starts, for every choice including "All Groups" -- not just non-default ones:
```
INFO Relay validation scope: Group B
INFO Relays under test: 9-16
```
Standalone callers (`scope_label=None`, no scope selection happened) print no banner, matching prior unscoped behavior exactly.

**Implementation:** `test_relay_matrix_scan()`/`_run_relay_matrix_scan()` retain the `channel_start`/`channel_end` parameters added for group-scoping (both 1-based, inclusive, clipped to the selected device's configured channel count), defaulting to the full range when omitted. `_select_relay_scope()` now returns `(label, channel_start, channel_end)` instead of just the bounds, so the caller can print the scope banner above.

**ON-state dwell for physical inspection (added later):** per-channel
sequence in `_run_relay_matrix_scan()` is now `relay.close(ch)` (ON) ->
`relay.read(ch)` (READ) -> **5.0s dwell** (`Settings.
RELAY_MATRIX_SCAN_DWELL_S`, `config/settings.py`) -> `relay.open(ch)`
(OFF), instead of turning the relay back off immediately after the read.
This is a Matrix-Scan-only constant, separate from and in addition to
`Settings.RELAY_SETTLE_TIME_S` (still `2.0` s, still enforced
unconditionally by `RelayBase.open()`/`close()` on every relay action --
unchanged by this addition). The dwell gives an operator on the physical
rack time to observe relay activation, verify LEDs, verify physical
routing/measurements/wiring, and confirm correct relay selection before
the relay is deactivated. `relay.log` (`nipxi.hw.<device>`, visible via
this test's existing `_numato_relay_debug_logging()` wrapper) now logs
"activated" / "dwell starting" / "dwell complete -- deactivating" /
"deactivated" for each channel. No other relay workflow (Monitor Battery,
Monitor Battery Scan, ChargeSequence, DischargeSequence,
`RelayEthernetTest`) reads or is affected by this constant.

## 22. Hardware Identity Traceability (Milestone II)

**Objective:** a historical run in `run_summary`/`event_log` should be able to answer "which physical instruments were used?", "which hardware configuration produced these measurements?", and "what test bench configuration existed when the run executed?" -- not just electrical values and battery configuration. Before this extension, device identity (SMU/DMM/DAQ/relay-matrix model, resource string, IP) was only ever printed to the console (`test.py`'s `"Selected Hardware"` block) and lost the moment the session ended; nothing in `measurements`, `run_summary`, `event_log`, or `station_state` recorded which instrument produced a given row.

**Reviewed instrument categories (`config/devices.py`):** `PXI_SLOTS` is the single source of truth for every PXI-slot device (`SMU_ASSIGNMENTS`/`DAQ_CONFIGS`/`DMM_CONFIGS` are all derived from it), plus `ETHERNET_DEVICES` for the Numato relay matrices. `HardwareManager` connects exactly one SMU, one DAQ, one relay matrix (always), and one DMM (optional) per run -- never the whole rack inventory at once -- so "which instrument was used for this run" is naturally a single answer per role, not a multi-valued set. `TEMP_MODULE` (temperature) has no driver wired in yet (`docs/TODO.md`) and is never connected by `HardwareManager`, so there is nothing to capture for it today; the schema below is additive, so a `temp_module_name`/`_resource`/`_model` triplet can be added the same way once it is.

**Identity fields chosen, per instrument:** `name` (the `config/devices.py` dict key HardwareManager actually built the driver from -- e.g. `"PRIMARY_SMU"`, `"AUX_SMU_1"`, `"MAIN_DMM"`, `"MATRIX_NUMATO_201"`), `resource` (the NI-MAX VISA resource string for PXI devices, or `"ip:port"` for the Ethernet relay matrix), and `model` (the real instrument model string for PXI devices, or the driver identifier -- e.g. `"RELAY32ETHRL00"` -- for the relay matrix). These three fields together are sufficient to answer every question in the Goal without modeling anything not already present in `config/devices.py`.

**Schema (additive, `data/storage.py`):** `run_summary` gains twelve nullable `TEXT` columns -- `smu_name`/`smu_resource`/`smu_model`, `dmm_name`/`dmm_resource`/`dmm_model`, `daq_name`/`daq_resource`/`daq_model`, `relay_matrix_name`/`relay_matrix_resource`/`relay_matrix_model` -- added to `CREATE_RUN_SUMMARY_SQL`/`_RUN_SUMMARY_COLUMNS` and to `_RUN_SUMMARY_MIGRATION_COLUMNS` (the existing additive-migration list, already wired into `DataStorage.open()`) so a pre-existing database gets these columns via `ALTER TABLE ... ADD COLUMN` without touching any existing row. `dmm_*` stays `NULL` for a run with no DMM configured -- absence is not an error. No new table was created.

**Traceability pattern -- identical to the battery-configuration snapshot:** hardware identity is written via the same two-part mechanism already established for battery configuration (Section 20's "Configuration traceability"):
1. A durable snapshot passed as `**fields` into `start_run_summary()` -- `start_run_summary()`'s existing generic mechanism (any key in `_RUN_SUMMARY_COLUMNS` is accepted and stored) required **no code change** to accept the twelve new fields; only the schema/column-list changed.
2. One `event_log` entry per connected instrument, plus a final confirmation entry, written **before** the first relay closes:
   - `"SMU in use: <name> (<model>, <resource>)"`
   - `"DMM in use: <name> (<model>, <resource>)"` (omitted entirely if no DMM is configured for this run -- an event_log entry implies "this instrument was in use")
   - `"DAQ in use: <name> (<model>, <resource>)"`
   - `"Relay matrix in use: <name> (<model>, <resource>)"`
   - `"Hardware configuration snapshot recorded"`

**Shared, reused logic (no duplicate sources of truth):**
- `config/devices.py::find_config_name(configs, cfg)` -- reverse-looks-up a device's dict key from its resolved cfg dict via identity comparison (`is`, not `==`), so `dmm_name`/`daq_name` are always derived from the *same* `config/devices.py` dict `HardwareManager` was actually constructed with, never a second hardcoded literal (e.g. `"MAIN_DMM"`) that could silently drift.
- `config/devices.py::hardware_traceability_messages(snapshot)` -- builds the event_log message list from a hardware-identity snapshot dict; used identically by `test_control/proto_test_sequence.py::ProtoTestSequence.run()` and `test.py::_run_monitor_battery()` so the wording can never drift between test types.
- `test.py::_hardware_snapshot_fields(smu_name, smu_cfg, dmm_name, dmm_cfg, daq_name, daq_cfg, relay_cfg)` -- builds the `run_summary` snapshot dict from the exact cfg dicts passed into `HardwareManager(...)`, shared by `run_proto_test_execution()` and `_run_monitor_battery()`.

**`ProtoTestSequence.run()` gained one new, optional, backward-compatible parameter:** `hardware_snapshot: dict = None`. `test.py` builds it and passes it in; `ProtoTestSequence` merges it into its own `start_run_summary(test_type="proto", **(hardware_snapshot or {}))` call (which it already made) and logs the hardware `event_log` entries immediately after, before the per-relay loop begins. Passing `None` (the old call signature) reproduces the exact prior behavior -- every hardware column stays `NULL`, as it always was. `MonitorBatterySequence` needed no equivalent change -- its `start_run_summary()` call already lives in `test.py::_run_monitor_battery()` itself, so the snapshot fields were added directly to that existing call's `**fields`.

**Why `daq_cfg`/`smu_cfg` are now passed explicitly to `HardwareManager(...)` in both workflows:** previously, `_run_monitor_battery()` omitted `smu_cfg`/`daq_cfg` (relying on `HardwareManager`'s internal `next(iter(SMU_ASSIGNMENTS.values()))`/`DAQ_CONFIG` defaults) and `run_proto_test_execution()` omitted `daq_cfg` (relying on the `DAQ_CONFIG` default). Both now resolve the same values themselves and pass them in explicitly -- identical behavior, same actual hardware connected -- purely so the hardware-identity snapshot is guaranteed to describe the *exact* cfg dict `HardwareManager` built its driver from, not a value independently re-derived that could theoretically diverge from an internal default if it ever changed.

**Historical analysis this enables:** `SELECT smu_name, dmm_name, relay_matrix_name FROM run_summary WHERE run_id = ?` answers "which instruments were used for this run"; joining `measurements`/`event_log` on `run_id` against that `run_summary` row answers "which hardware configuration produced these measurements"; the full row (battery snapshot + hardware snapshot + timing) answers "what test bench configuration existed when the run executed" -- all without a new table, via the Historical Results Viewer, `UI Preview Test`, or `ReportGenerator`, exactly as the battery-configuration snapshot already does.

**Future multi-group/multi-instrument alignment:** `relay_matrix_name`/`relay_matrix_resource` already vary per run based on whichever `relay_cfg` was actually connected -- when Group B/`MATRIX_NUMATO_202` (or a second SMU/DAQ for a future group) comes online, no schema change is needed; only the caller's cfg-resolution logic (already group-aware via `BATTERY_GROUPS`) needs to pass the correct `relay_cfg`/`smu_cfg`/`daq_cfg` into `HardwareManager`/`_hardware_snapshot_fields()`, which already exist as the single point of resolution.

**Not yet done / explicitly out of scope:** `TEMP_MODULE` identity (no driver wired in yet -- nothing to capture); Charge/Discharge/Cycle Battery hardware traceability (menu placeholders at that time; since implemented, Sections 36/67); a queryable multi-instrument-per-run model (not needed today, since exactly one of each role is ever connected per run).

## 23. Menu Restructuring Review (post `docs/EXECUTION_TREE_REVIEW.md` annotations)

Following a full execution-tree review of `test.py` (`docs/EXECUTION_TREE_REVIEW.md`), nine annotated architectural questions were reviewed and acted on. Each is documented below with the decision made and the rationale.

### 23a. NTC Sensor Acquisition -- DAQ Architecture

**Decision: implemented.** `test_sensors()` gained a new Test 6: a real DAQ-based NTC channel scan, iterating every `config/devices.py::BATTERY_CHANNELS` entry whose existing `enabled` flag is `True` and reading its existing `daq_ntc_ch` field via `hardware/daq.py::DAQ.read_channel()`, converting each reading with the existing `ntc_voltage_to_celsius()`. No new configuration variable was introduced -- `enabled`/`daq_ntc_ch` already existed per position (added during the Monitor Battery/hardware-traceability work) and are reused directly, satisfying "config-driven, no hardcoded channel list" without a duplicate source of truth. Tests 1-5 (pure NTC-thermistor math, no hardware) are unchanged -- this is additive, not a replacement, so the menu item still completes cleanly on a laptop with no DAQ attached (Test 6 reports a clean per-channel FAIL with reason in that case, never raises).

This IS the future DAQ acquisition architecture: temperature monitoring is expected to come entirely through this per-position DAQ NTC channel path, not through a separate module -- see 23b below.

### 23b. Test Temperature Module -- Retired as a Standalone Menu Entry

**Decision: retired from the top-level `MENU`, function kept.** The PXIe-4353 Temperature Module (`TEMP_MODULE`) has never had a thermocouple/RTD channel driver and none is planned now that 23a's DAQ path covers per-position battery temperature. `test_temperature_module()`/`_identify_temperature()` are NOT deleted -- `test_hardware_discovery()` (MENU item 4) still reports `TEMP_MODULE`'s presence/identity via `_identify_temperature()` unchanged, and the standalone function remains callable directly for one-off bring-up diagnosis. Only its own top-level `MENU` slot was removed, since it duplicated ground Hardware Discovery already covers and offered no Functional Validation (none is planned).

### 23c. Numato Relay Matrix -- Timing/Delay Review (no code change)

**Reviewed, no inconsistency found requiring a fix.** There is no hardcoded `time.sleep()`/dwell/settle timer anywhere in `test_relay_numato_matrix()`, `test_relay_matrix_scan()`, `test_relay_ethernet_test()`, or `test_relay_safety_selftest()` (confirmed by exhaustive search) -- the perceived difference in "wait time between switching" across these four tests is entirely a function of how many Telnet round trips each one issues per channel, which is intentional:

- **`test_relay_matrix_scan()`/`test_relay_safety_selftest()`** use the public 1-based `close()`/`open()` API, which by design (`hardware/relay_eth.py`'s mandatory safety sequence) re-runs force-all-off + verify-all-off + activate + verify-single + verify-all on **every single relay operation, for every channel** -- the most Telnet round trips per channel, and deliberately so: "never touch a relay without first forcing a known, verified all-off baseline" is a safety requirement, not an accidental inefficiency.
- **`test_relay_ethernet_test()`** uses the native 0-based primitives (`write()`/`write_all()`/`verify_all()`) directly, bypassing `close()`'s extra individual-verification step -- fewer round trips per channel, because this test's entire purpose is validating the native command layer independent of the safety wrapper above it.
- **`test_relay_numato_matrix()`** ("Relay 1 quick check") only ever touches one channel, so its total wall-clock time is naturally the shortest regardless of which API layer it uses.

**Recommendation: do not standardize.** Collapsing these to one uniform round-trip count would either weaken the safety-wrapper test's mandatory baseline-first behavior, or stop the native-primitive test from exercising the layer it exists to validate. The four tests intentionally exercise four different things (one channel via the safety wrapper, every channel via the safety wrapper, every channel via native primitives, and a scoped subset via the safety wrapper) -- differing speed is the correct, expected signature of that, not an inconsistency. No code was changed for this item.

### 23d. Test PXI Relay Matrix -- niswitch driver reuse

The Numato validation suite is hardware-agnostic wherever it goes through `RelayFactory.create(cfg)` and `RelayBase`:
`test_relay_matrix_scan()`, `test_relay_safety_selftest()` and `test_relay_range_validation()` run unchanged against
`NIPXIe2569RelayMatrix`. Only `test_relay_ethernet_test()` (native 0-based Numato primitives) is Numato-specific and does not
apply to the 2569. The "Test PXI Relay Matrix" menu entry (`test_pxi_relay_matrix()` -> `_run_hardware_category()`) reports
Identity Validation as WARNING/N/A (no identity query exists for the card) and runs Relay Range Validation as its Functional
Validation, using `RELAY_MATRIX_CONFIGS`. If the slot is not enabled as a relay matrix, Functional Validation reports N/A and
never touches hardware. Not yet run against the real card; see Section 14.4.

### 23e. Safety Monitor Workflow Simulator -- Development Reference Implementation

**Decision: implemented, and later enhanced into a full step-by-step operational walkthrough tool.** `test_safety_monitor()` (MENU item 11, "Test Safety Monitor (workflow simulator)") keeps its original 7 pure-logic unit tests (Part 1, unchanged) and, in Part 2, presents an interactive workflow-selection menu (`_select_safety_simulation_workflow()`: `1. Monitor Battery` / `2. Charge Battery` / `3. Discharge Battery` / `4. Cycle Battery` / `0. Skip`). Once a workflow is selected, `_run_workflow_walkthrough()` walks its full **operational sequence** step by step, pausing for the operator (Enter to continue) between every step -- not just the safety decisions, but every action a real implementation performs, in order: load configuration, resolve group/position/relay routing, close the relay, configure/enable the PSU, acquire a measurement, run the **real** `SafetyMonitor.check()`/`is_safe_to_switch_relay()` logic, update `ExecutionFrame`, store the measurement, evaluate phase transitions, and so on.

**This IS the development reference implementation for Monitor/Charge/Discharge/Cycle Battery.** A future developer implementing Charge/Discharge/Cycle Battery for real should be able to read `_charge_phase_steps()`/`_discharge_phase_steps()`/`_cycle_battery_walkthrough_steps()` (or run the simulator interactively) and map each displayed step directly onto production code -- the step lists themselves are written as that blueprint, not just illustrative filler. `_monitor_battery_walkthrough_steps()` mirrors the *already-implemented* `_run_monitor_battery()`/`MonitorBatterySequence.run()` exactly, so it also serves as a working example of "simulator step" <-> "real code" correspondence.

**Per-step display (`_render_and_check_step()`):**
```
------------------------------------------------------------
Workflow     : <workflow name>
Current Phase: <phase>
Current Step : <n>/<total>
Description  : <operational action, e.g. "Close relay 3">
------------------------------------------------------------
Voltage      : <simulated V, or N/A for a non-measurement step>
Current      : <simulated A, or N/A>
Temperature  : <simulated degC, or N/A>
Safety Evaluation: <the exact SafetyMonitor call and result, or "N/A" if this step performs no check>
Decision     : CONTINUE | ABORT -- <reason>
Next Action  : <what happens next>
[Note        : <e.g. "Development-only simulation -- NOT written to ...">]
```
A step that only describes an operational action (load config, resolve routing, update `ExecutionFrame`, evaluate a transition, ...) passes no voltage/current/temperature and neither check flag -- it still renders the full block (`N/A` fields, `Decision: CONTINUE`), since the walkthrough's point is showing the **entire** sequence, not only the steps that happen to run a safety check.

**Four workflows, one engine, no parallel framework:** every step is a plain dict (`phase`/`description`/`voltage_v`/`current_a`/`temp_c`/`run_safety_check`/`relay_switch_check`/`next_action`/`note`) consumed by the single `_run_workflow_walkthrough()` engine -- adding a fifth workflow or more steps to an existing one means adding dict entries, never a second engine.

- **Monitor Battery** (`_monitor_battery_walkthrough_steps()`, 16 steps) -- load config -> resolve group/position/relay routing -> close relay -> two full monitoring samples (acquire -> safety check -> update frame -> store) -> operator-requested stop -> open relay. Mirrors the real, already-implemented workflow. Expected: PASS.
- **Charge Battery** (`_charge_phase_steps()`, 16 steps) -- load config -> resolve relay routing -> close relay -> configure PSU limits -> enable output -> CC charge (acquire/check/update/store) -> evaluate CC/CV transition -> CV taper (acquire/check) -> evaluate cutoff -> disable PSU -> open relay. Reuses `Settings.CHARGE_VOLTAGE_V`/`CHARGE_CURRENT_A`/`CHARGE_CUTOFF_A` -- no new hardcoded constants. Expected: PASS.
- **Discharge Battery** (`_discharge_phase_steps()`, 14 steps) -- the discharge-shaped equivalent: close relay -> configure PSU sink limits -> enable sink -> CC discharge (acquire/check/update/store) -> continue discharge -> evaluate cutoff -> disable sink -> open relay. Reuses `Settings.DISCHARGE_CURRENT_A`. Expected: PASS.
- **Cycle Battery** (`_cycle_battery_walkthrough_steps()`, 31 steps) -- a full charge phase (`_charge_phase_steps(cycle_number=1)`) + a `TRANSITION` step (`cycle_count += 1`) + a discharge phase with `inject_fault=True`. Demonstrates charge -> transition -> discharge -> fault -> abort in one continuous walkthrough, reusing the charge/discharge step builders rather than a third copy of the sequence. Expected (and verified): **correctly aborts** at the discharge phase's "Run SafetyMonitor checks" step on the injected overtemperature reading -- reported as PASS ("correctly aborted"), since aborting on an unsafe reading is the desired behavior, not a failure.

**A real Settings inconsistency was surfaced while building the Discharge steps**: `Settings.DISCHARGE_CUTOFF_V` (3.0 V) is itself below `Settings.BAT_VOLTAGE_MIN` (3.5 V, the value `SafetyMonitor.check()` actually enforces) -- already tracked in `docs/TODO.md`. Using `DISCHARGE_CUTOFF_V` directly would make every discharge walkthrough always abort on Undervoltage, misrepresenting the tool as broken. The cutoff step instead stops at `max(DISCHARGE_CUTOFF_V, BAT_VOLTAGE_MIN) + 0.05` -- documented inline as a workaround, not a silent fix of the underlying Settings values (still tracked separately).

**Development-only, verified by inspection:** no step, at any point, imports or calls `HardwareManager`, `DataStorage`, `RelayFactory`, or any `hardware/*.py` driver -- every "Close relay"/"Configure PSU"/"Store measurement" step is a console message plus (where applicable) a call into the real `SafetyMonitor`, never an actual relay/instrument/database operation. Steps that would, in the real workflow, write to `measurements`/`event_log`/`run_summary`/`station_state` (e.g. "Store measurement") carry an explicit `note` stating this is a development-only simulation and nothing is written -- confirmed by grepping the entire simulator code path for any storage/hardware import, which returns nothing.

This is the first concrete deliverable of the "development and validation tool" planned ahead of deploying Charge/Discharge logic to real hardware -- the dict-driven step-list design is deliberately structured so a future iteration can add more injected-fault scenarios, or wire the same simulated values through to `ExecutionFrame`/`render_execution_frame()` for a full mock execution screen (see Section 23i's UI Test), without inventing a second simulator framework.

### 23f. Test Configuration -- Removed from MENU

**Decision: removed the standalone MENU entry; function unchanged.** `test_configuration()` already runs automatically inside `preflight_check()` before the menu is ever shown -- the standalone MENU entry only ever repeated that same check on demand. Per explicit review direction, the top-level entry was removed; `test_configuration()` itself is untouched and `preflight_check()`'s call to it is unaffected (config validation still gates startup exactly as before).

### 23g. Database Tools (replaces "Test SQLite (foundation)" + "Test Database Layer")

**Decision: implemented.** The two standalone top-level entries were consolidated into one new MENU item, **Database Tools** (`test_database_tools()`), with a 7-option submenu (same style as `_functional_relay_numato()`'s options-list pattern -- no new submenu framework):

1. View Latest Run (`run_summary`)
2. View Latest Event Log (`event_log`)
3. View Latest Measurements (`measurements`)
4. View Station State -- last execution (`station_state`)
5. Database Statistics -- row counts per table + file size
6. Run Storage Layer Self-Test -- the original `test_database()`, unchanged, temp DB
7. Run SQLite Foundation Self-Test -- the original `test_sqlite()`, unchanged, temp DB

Options 1-5 are new: read-only inspection of the **real** project database (`Settings.DATABASE_FILE` -- the same file Monitor Battery/Proto Test Execution actually write to), built entirely on `DataStorage`'s existing read methods (`get_last_run_summary()`/`get_recent_events()`/`get_measurements()`/`get_last_execution_state()`) -- no new read path, no new storage mechanism. A helper, `_open_real_storage_readonly()`, opens `DataStorage` against the real database file and returns `None` (printing a clear message) if the file doesn't exist yet, rather than creating one -- a "view" must never mutate the real database as a side effect of looking at it. Options 6-7 are the original functions, unchanged, simply relocated into this submenu instead of their own top-level slots (see 23h).

### 23h. Test Database Layer -- Merged into Database Tools

**Decision: implemented as part of 23g.** `test_database()` is no longer a standalone top-level MENU entry -- it is submenu option 6 under Database Tools, called with the exact same function, unchanged. This directly answers the review question: yes, it should be (and now is) a submenu within the consolidated database-tools area rather than a standalone entry.

### 23i. UI Test (replaces "Run All Tests")

**Decision: implemented.** "Run All Tests" (the `fn=None` MENU entry that aggregated every other menu item into one combined summary) was replaced with **UI Test** (`test_ui_preview()`), a hardware-and-database-free preview environment. Every option builds a demo `ExecutionFrame` via `ExecutionFrame.from_live()` with hardcoded, clearly-labeled sample values, then renders it through the exact same `render_execution_frame()` Proto Test Execution/Monitor Battery use live -- this previews the real renderer against static data, it is never a second UI implementation:

1. Proto Test Execution screen (demo data)
2. Monitor Battery screen (demo data)
3. Charge/Discharge/Cycle Battery screens -- reported as "not yet implemented" when this section was written (Charge and Discharge demo screens were added later, Section 41; the Cycle demo screen and a Historical Results viewer remain not implemented in `test.py::test_ui_preview()`)
4. Historical Results Viewer style screens -- reported as "not yet implemented" (no Historical Results Viewer has been built yet; faking one would misrepresent a feature that doesn't exist)

No `HardwareManager`, no `DataStorage`, no relay, no SMU/DMM/DAQ import anywhere in this code path -- verified by inspection and by the mocked smoke test that ran every MENU entry with `input()` returning `"0"`/a chosen index.

**Trade-off, called out explicitly:** removing "Run All Tests" also removes the one-button "run every menu item and summarize" regression convenience this project's session-verification workflow has used throughout Milestone II. `_dispatch_menu_choice()`'s `fn is None` aggregation branch was removed alongside it (no MENU entry has `fn=None` anymore) rather than left as unreachable dead code -- consistent with `docs/EXECUTION_TREE_REVIEW.md`'s "Remove candidates" finding about not leaving unreachable code behind. If a "run everything and summarize" capability is wanted again in the future, `run_section()`/`print_summary()` (still used by every individual MENU entry) remain available to rebuild it.

### 23j. Updated Final Menu Structure

```
1.  Run Main Test
2.  Proto Test Execution (infrastructure validation, no battery)
3.  Startup Device Validation (config/devices.py -- no hardware I/O)
4.  Hardware Discovery (connectivity + identification, config-driven)
5.  Test SMU (PSU)
6.  Test DMM
7.  Test DAQ
8.  Test Numato Relay Matrix (Ethernet)
9.  Test PXI Relay Matrix
10. Test Sensors (NTC)                          -- now includes a DAQ-based NTC scan (Test 6)
11. Test Safety Monitor (workflow simulator)     -- now includes 4 workflow simulations
12. Database Tools                               -- NEW, replaces items 14+15 below
13. UI Test (demo screens -- no hardware, no database)  -- replaces "Run All Tests"
0.  Exit
```

Removed from the top level: **Test Temperature Module** (retired -- 23b; function still callable, still covered by Hardware Discovery), **Test Configuration** (removed -- 23f; function still called by `preflight_check()`), **Test SQLite (foundation)** and **Test Database Layer** (merged into Database Tools -- 23g/23h), **Run All Tests** (replaced by UI Test -- 23i).

## 24. Relay Safety Verification Pattern

**Root cause (from the relay architecture compliance review, `docs/RELAY_SAFETY_COMPLIANCE_REVIEW.md`):** every real relay path in the codebase converged on one shared function, `hardware/relay_eth.py::NumatoRelayMatrix._force_all_off_and_verify()`, for "force everything off, then verify" -- but that function went straight to forcing off without ever first reading and recording the relay bank's pre-existing state. The consequence: if the bank was already in an unexpected state (a relay left active from an earlier fault, a stale session, a hidden routing issue) when an operation began, that fact was silently corrected by the force-off step and never surfaced anywhere -- diagnostically invisible, even though the eventual outcome (all relays confirmed off) was the same either way.

**The agreed pattern:**
```
Read All -> Verify Current Status -> Force All OFF -> Verify All OFF -> Action -> Verify Action
```

**Fix -- solved centrally, in the one function every real path already shares:**

- `NumatoRelayMatrix.check_current_relay_state(context: str = "")` (new) -- implements steps 1-2. Calls `read_all()` (which now also records the result on `self.last_known_mask`, a new instance attribute -- "store the queried state if useful," per the same principle later applied to the PSU pattern in Section 25) and logs a WARNING naming exactly which channels were unexpectedly active if the mask is non-zero, or an INFO confirming the bank was already all-off. Never raises, never changes relay state -- a diagnostic checkpoint, not a gate. A failed read is logged and the caller proceeds to force-off regardless (fail-safe: the force-off-and-verify step that always follows is the real safety net, not this read).
- `NumatoRelayMatrix._force_all_off_and_verify()` (existing, modified) -- now calls `check_current_relay_state()` first, then performs the unchanged `write_all(0)`/`verify_all(0)` (steps 3-5).

**Why this brings every real path into compliance simultaneously, with zero per-caller changes:** `open()`, `close()`, and `open_all()` all call `_force_all_off_and_verify()` internally -- and every real relay usage path in the codebase calls one of those three:

| Path | How it reaches `_force_all_off_and_verify()` |
|---|---|
| `MonitorBatterySequence.run()` | `relay.close(relay_address)` |
| `ProtoTestSequence.run()` | `relay.close(relay_n)` / `relay.open(relay_n)` |
| Legacy `BatteryTestSequence.run()` | `relay.close(ch)` / `relay.open(ch)` |
| `HardwareManager` startup/shutdown/`atexit` | `relay.open_all()` |
| `SafetyMonitor.emergency_stop()`/`safe_cancel_shutdown()` | `relay_matrix.open_all()` |
| `test.py` "Relay 1 quick check" | `relay.close(1)` / `relay.open(1)` |
| `test.py` Matrix Scan (group-scoped) | `relay.close(ch)` / `relay.open(ch)` / `relay.open_all()` (on cancel) |
| `test.py` Safety Self-Test | `relay.close(ch)` / `relay.open(ch)` / `relay.open_all()` |

**The one deliberate exception: `test.py::test_relay_ethernet_test()` (RelayEthernetTest).** This test exercises the native command layer (`write_all()`/`write()`/`verify_all()`) directly, by design, to validate that layer independently of the `close()`/`open()` safety wrapper -- it does not call `_force_all_off_and_verify()`. To ensure this path is not left bypassing steps 1-2 (per requirement 6, "verify no new relay path bypasses the shared safety sequence"), it now calls the same shared `relay.check_current_relay_state(context=...)` explicitly, once per relay index, immediately before its own native `write_all(0)` -- reusing the identical logic, not a duplicate implementation.

**Verified (mocked socket, no real hardware):** a `close(1)` call against a bank with relay 3 already active issues, in order: `relay readall` (read all -- reports mask=0x04, logs a WARNING naming channel 3) -> `relay writeall 00` (force off) -> `relay readall` (verify off) -> `relay on 0` (action) -> `relay read 0` (individual verify) -> `relay readall` (bulk verify) -- the full 8-step pattern, confirmed command-by-command.

**Compliance status:** every real, production/validation-reachable relay path -- previously "Partially Compliant" (steps 3-8 only) per `docs/RELAY_SAFETY_COMPLIANCE_REVIEW.md` -- is now **Fully Compliant** with the agreed 6-stage pattern. The three non-production/scaffolded abstractions flagged in that review (`hardware/relay_serial.py::SerialRelay`, `hardware/simulated.py::SimulatedRelay`, `hardware/relay_matrix.py::RelayMatrix`) were **not** modified -- they remain unreachable via current configuration (`RELAY_SERIAL_CONFIGS == {}`, `SimulatedRelay` not wired into `RelayFactory`, `RelayMatrix` unreferenced dead code) and were out of scope for this fix, which targeted the shared production mechanism specifically.

## 25. PSU Safety Verification Pattern

Extends the same philosophy (fix the one shared mechanism, not each caller) to PSU/SMU output control.

**The agreed pattern, enable side:**
```
Query PSU State -> Verify Current State -> Force Output OFF -> Query PSU State ->
Verify Output OFF -> Configure PSU -> Enable Output -> Query PSU State -> Verify Output ON
```
**Shutdown side:**
```
Disable Output -> Query PSU State -> Verify Output OFF
```

**What already existed (`hardware/smu.py::SMU`, before this change):** `output_disable()` (COMMAND), `verify_output_disabled()` (READBACK+VERIFY, fail-safe: treats "disconnected" as safe/True and a failed query as unsafe/False), and `emergency_output_off(reason)` (the existing public, non-raising Disable -> Query -> Verify shutdown reflex -- already implements the shutdown-side pattern above exactly, unchanged by this work). `source_dc_voltage_point()` (the only output-enabling method at the time of this section -- `output_enable()`/`set_charge_mode()`/`set_discharge_mode()` were TODO placeholders then and were implemented later, Section 36) already did Configure -> Enable -> Query+Verify ON (via `_verify_config_readback("output_enabled", True, readback_output_enabled)`) and Disable -> Query -> Verify OFF in its `finally` teardown -- but, like the relay driver before Section 24's fix, it went straight to configuring/enabling on every call with no pre-check that the PSU was actually starting from a verified-off baseline.

**New (mirroring Section 24's relay methods exactly):**

- `SMU.query_output_state() -> bool | None` -- pure READBACK of `session.output_enabled`, no safety-gate fail-safe assumption (distinct from `verify_output_disabled()`, whose "assume unsafe on failure" default is correct for a safety gate but wrong for a diagnostic record). Returns `None` (not `True`/`False`) when the state genuinely isn't known -- no session, or the query failed. Stores the result on `self.last_known_output_state` (new instance attribute -- "store the queried PSU state internally," e.g. exactly the `output_enabled`/`psu_output_state` naming the requirements suggested).
- `SMU.check_current_output_state(context: str = "") -> bool | None` -- steps 1-2: calls `query_output_state()`, logs a WARNING if output is unexpectedly already enabled, INFO if already confirmed off, WARNING if the query itself failed. Never raises. Mirrors `check_current_relay_state()` exactly.
- `SMU.force_output_off_and_verify(context: str = "") -> bool` -- steps 1-2 + 3-4-5 together: calls `check_current_output_state()`, then `output_disable()` + `verify_output_disabled()` (existing, unchanged). Returns `True`/`False`, never raises -- same non-raising contract as `verify_output_disabled()`/`emergency_output_off()`; callers decide whether `False` is fatal for their own workflow.
- `source_dc_voltage_point()` (modified) -- now calls `force_output_off_and_verify(context="source_dc_voltage_point pre-check")` as its very first action (before the session is configured at all), raising `SMUError` immediately if a safe baseline cannot be verified. This one change covers every real caller today: test.py's SMU Functional Validation and `ProtoTestSequence` (Proto Test Execution) both go through this single method, the same "fix centrally" principle used for the relay driver.

**Verified (mocked NI-DCPower session, no real hardware):** a `source_dc_voltage_point()` call against a session already reporting `output_enabled=True` triggers the pre-check WARNING ("PSU output NOT off before this operation"), forces off + verifies, then proceeds through configure -> enable -> verify-ON exactly as before, with `self.last_known_output_state` correctly tracking `True` (already-on, detected) then `True` again (re-enabled, confirmed) across the call. A second run starting from a genuinely-off session confirms the normal (no pre-existing fault) path and the `finally` teardown still leave the session `output_enabled == False` afterward, unchanged from before this work.

**Compliance status:** the one real PSU-output-enabling path in the codebase (`source_dc_voltage_point()`, and therefore SMU Functional Validation and Proto Test Execution) now implements the full agreed pattern. `output_enable()`/`set_charge_mode()`/`set_discharge_mode()` are now implemented (Section 36): `_configure_current_source()` (shared by charge/discharge mode) calls `force_output_off_and_verify()` first, mirroring `source_dc_voltage_point()`, so this pattern extends to them.

## 26. PSU/Relay Cross-Validation (Future)

**Evaluated per Part 3 of the PSU/relay safety review -- deliberately NOT implemented yet, extension points only.**

**The problem this would catch:** an instrument's *reported* state (`session.output_enabled`, or a relay's `readall` bitmask) is a claim from the instrument's own firmware/driver, not an independent physical measurement. It is possible (firmware bug, stuck relay contact, a session attribute that silently didn't commit) for the reported state to disagree with reality:
- PSU reports ON, but a DMM (or the SMU's own `session.measure()` ADC readback) shows ~0 V.
- PSU reports OFF, but voltage is still physically present.
- (Analogously, though considered lower-priority for now -- see below -- a relay reports a channel closed but the routed signal doesn't reflect it.)

**Why PSU, not relay, is the priority extension point:** the relay driver's `readall`/`read` commands are already a direct, positive hardware confirmation of the switch contact itself -- there is no intermediate "reported vs. physical" gap the way there is for a PSU, where `output_enabled` is an internal instrument attribute that may not perfectly track the actual analog output under all fault conditions. This is why `cross_validate_output_state()` (below) was added to `SMU`, and no relay equivalent was added -- not an oversight, a judgment that the relay side's existing `verify_single()`/`verify_all()` readback IS already close to this kind of cross-validation (it reads the bank's actual reported switch state, which is the same signal the switch operation itself commanded), whereas the PSU's `output_enabled` flag and the battery's actual voltage are two genuinely independent signals today.

**Extension point added:** `SMU.cross_validate_output_state(measured_v: float = None, measured_i: float = None)` -- a stub method that currently only raises `NotImplementedError` with a message pointing back to this section. It is never called anywhere in the codebase today. It exists so that when cross-validation IS built, there is one obvious place to put it (comparing `self.last_known_output_state`/`query_output_state()` against a caller-supplied external measurement) rather than requiring a redesign of `SMU`, `source_dc_voltage_point()`, or the PSU safety sequence in Section 25.

**Where a future implementation would plug in, without redesigning anything above:**
- Inside `source_dc_voltage_point()`, after the existing runtime measurement (`measured_v`/`measured_i`, already captured from `session.measure()`) -- call `cross_validate_output_state(measured_v=measured_v, measured_i=measured_i)` there instead of only logging them as "informational context," once a real accuracy tolerance/threshold is decided.
- In `test_control/proto_test_sequence.py::ProtoTestSequence`, which already takes an independent DMM reading (`during_hold`) while the SMU's own output is active -- that DMM value is exactly the kind of external measurement `cross_validate_output_state()` is meant to accept once wired in.
- In a future Charge/Discharge Battery implementation, alongside `force_output_off_and_verify()`/`output_enable()`, using either the DMM (if present) or the SMU's own ADC readback as the independent signal.

**Explicitly not done:** no threshold/tolerance was chosen, no DMM wiring was added, and `cross_validate_output_state()` is not called from anywhere -- this section documents where the hook belongs, per the review's explicit instruction not to implement external validation yet.

**Related, but not a substitute for this section:** Section 68 ("Post-Isolation SMU Setpoint Zeroing") adds a root-cause-agnostic defense-in-depth step motivated by a real-hardware observation that looks exactly like the "PSU reports OFF, but voltage is still physically present" scenario described above. It does not implement `cross_validate_output_state()` or answer whether that scenario is actually occurring -- it remains open here.

## 27. Interruptible Wait Mechanism

**Root cause (from `docs/TIMING_ANALYSIS.md`, the timing/delay/settling-time review):** several real dwells in this codebase held hardware energized for their full configured duration with **no cancellation checkpoint at all** inside the wait itself:

- `hardware/smu.py::SMU.source_dc_voltage_point()`'s `hold_s` sleep -- PSU output enabled/sourcing for the entire dwell. Used by `ProtoTestSequence`, where `hold_s` = `Settings.PROTO_TEST_DWELL_S`, a value explicitly marked `TEMPORARY -- shortened for the first physical rack validation run. Restore to 120.0 (~2 min) once the quick end-to-end check passes` -- at that restored value, an operator's Ctrl+C during a dwell could go unnoticed for up to ~2 minutes. **This was the single highest-priority finding of the timing review.**
- `test_control/charge_cycle.py::ChargeCycle.run()`/`discharge_cycle.py::DischargeCycle.run()`'s pre-loop `STABILIZATION_S` (5.0s) sleep -- PSU output already enabled at that point, and (see the latent bug below) this sleep was OUTSIDE the `try/finally` that guards `emergency_output_off()`.

A related, smaller gap: `ChargeCycle`/`DischargeCycle`'s per-sample `time.sleep(dt)` and `MonitorBatterySequence.run()`'s `time.sleep(sample_interval_s)` already had a cancellation checkpoint at the top of the *next* loop iteration, bounding worst-case latency to roughly one sample period (~1s / ~2s respectively) -- acceptable, but inconsistent with a fully interruptible wait now that one exists.

**Fix -- one reusable primitive, `utils/cancellation.py::interruptible_sleep(duration_s, token=None, poll_interval_s=0.2)`:**

- `token=None` (the default): sleeps the full `duration_s` via a single `time.sleep()` call -- **byte-for-byte identical to before this function existed.** Every existing caller that doesn't pass a token sees zero behavior change.
- `token` given: checks `check_cancellation(token)` before the first sleep slice (so a cancellation already requested before the wait even begins is caught immediately, never sleeping at all) and again before every subsequent slice, sleeping in increments of at most `poll_interval_s` (default `0.2`s, matching the polling granularity `hardware/relay_eth.py::_recv_until()` already uses internally) until either `duration_s` has fully elapsed -- **identical total wait time to a plain `time.sleep(duration_s)`, verified** -- or a cancellation is detected, raising `OperationCancelledError` immediately and bounding worst-case latency to ~`poll_interval_s` instead of the full duration.
- `duration_s <= 0`: returns immediately, matching `time.sleep()`'s own behavior -- every caller passing `hold_s=0.0` (the default, e.g. SMU Functional Validation) is unaffected.

**Where it was wired in (every real dwell identified by the timing review):**

| Location | Before | After |
|---|---|---|
| `SMU.source_dc_voltage_point()` | `time.sleep(hold_s)`, no `token` parameter existed | `interruptible_sleep(hold_s, token=token)` -- new `token=None` parameter added to the method signature; `ProtoTestSequence.run()` now passes its own `token` through |
| `ChargeCycle.run()` | `time.sleep(self.s.STABILIZATION_S)` | `interruptible_sleep(self.s.STABILIZATION_S, token=token)` |
| `ChargeCycle.run()`'s sampling loop | `time.sleep(dt)` | `interruptible_sleep(dt, token=token)` |
| `DischargeCycle.run()` | Same two spots as `ChargeCycle` | Same fix, identical shape |
| `MonitorBatterySequence.run()` | `time.sleep(sample_interval_s)` | `interruptible_sleep(sample_interval_s, token=token)` |

**A real latent bug was found and fixed while wiring this in, in `ChargeCycle`/`DischargeCycle`:** the `STABILIZATION_S` sleep was located OUTSIDE the `try/finally` block that calls `smu.emergency_output_off()`. This was harmless before this change (a plain `time.sleep()` cannot raise), but the moment it became interruptible, a cancellation during stabilization would have raised `OperationCancelledError` *before* the `try` block was ever entered -- skipping the PMU shutdown entirely and leaving output energized. Fixed by moving the `try/finally` to start immediately after `output_enable()`, so it now wraps the stabilization wait *and* the sampling loop. Verified: a mocked `ChargeCycle.run()` cancelled 0.1s into a 5.0s `STABILIZATION_S` window raises `OperationCancelledError` after ~0.2s (not 5.0s) and `smu.emergency_output_off()` is confirmed called.

**`SMU.source_dc_voltage_point()`'s exception handling was also updated** to add `except OperationCancelledError: raise` (mirroring the existing `except SMUStateVerificationError: raise` clause) *before* the generic `except Exception as e: raise SMUError(...)` -- without this, a cancellation raised by `interruptible_sleep()` inside the method would have been silently wrapped into a generic `SMUError`, indistinguishable from a real fault to `ProtoTestSequence.run()`'s `except OperationCancelledError` handler. The `finally` block (disable + verify output OFF) still runs on every exit path, including a mid-hold cancellation.

**Reusability for future Charge/Discharge/Cycle Battery workflows:** `interruptible_sleep()` is a pure timing primitive with no hardware dependency -- it lives in `utils/cancellation.py` alongside `CancellationToken`/`check_cancellation()`, not inside any driver or sequence class, specifically so a future `ChargeBatterySequence`/`DischargeBatterySequence`/`CycleBatterySequence` (or an extension of the existing `ChargeCycle`/`DischargeCycle`) can call it exactly the same way `ProtoTestSequence`/`MonitorBatterySequence` do today, with no new pattern to invent. As documented in `test_control/proto_test_sequence.py`'s own module docstring and the Safety Monitor Simulator (`docs/architecture.md` Section 23e, the designated development-reference blueprint for these future workflows), any real Charge/Discharge dwell should be built on `interruptible_sleep()` from the start.

**Explicitly not changed:** `hardware/relay_eth.py::_recv_until()`'s internal 0.2s socket-timeout poll loop was deliberately left untouched -- it waits for a single atomic Telnet command/response, and per this project's established rule (`utils/cancellation.py`'s own module docstring: "Checkpoints must only ever be placed BETWEEN atomic hardware operations -- never inside a relay activate/verify sequence"), making a mid-command wait interruptible would risk leaving relay state less certain, not safer. `CHARGE_TIMEOUT_S`/`DISCHARGE_TIMEOUT_S` (the 7200s max-runtime ceilings) are unaffected -- they are a loop-exit *condition*, not a sleep, and were already checked every iteration.

**Verified:** `interruptible_sleep()` unit-tested in isolation (no-token behavior identical to `time.sleep()`; token-present-but-never-cancelled preserves full duration; token-cancelled-mid-wait raises in ~`poll_interval_s`, not the full duration). Each of the three real call sites re-tested with a mocked cancellation firing mid-dwell: `source_dc_voltage_point(hold_s=10.0)` cancelled after ~0.2s (not 10s), output still confirmed OFF via the `finally` block; `ChargeCycle.run()` cancelled 0.1s into a 5.0s `STABILIZATION_S` window, `emergency_output_off()` confirmed called; `MonitorBatterySequence.run()` cancelled ~0.3s into a 2.0s `sample_interval_s` window, safe-cancel shutdown confirmed. A normal (non-cancelled) `hold_s=0.6` run confirmed to take the full ~0.6s, not less -- normal timing behavior is unchanged. Full non-hardware MENU regression (13 entries) re-run with no failures.

## 28. BATTERY_CONFIGS -> SafetyMonitor Integration

**Root cause (from `docs/SAFETY_MONITOR_BATTERY_LIMITS_REVIEW.md`):** `config/devices.py::BATTERY_CONFIGS` (per-battery-type `voltage_max_v`/`voltage_min_v`/`max_charge_current_a`/`max_discharge_current_a`/`max_temp_c` for HUB and SB) existed and battery selection already flowed through the UI, but `SafetyMonitor.check()` and `ChargeCycle`/`DischargeCycle` only ever read the global `Settings.BAT_*`/`CHARGE_*`/`DISCHARGE_*` constants -- `SafetyMonitor` was battery-type-blind. Quantified impact: SB could be commanded/charged at ~6.25x-12.5x its configured charge/discharge current limits before the global ceiling (sized for HUB) would trip; HUB had ~1.9x headroom versus its own configured charge limit.

**Fix -- additive, backward-compatible, following the same optional-parameter pattern as every other safety fix in this project (Relay/PSU Safety Verification Patterns, Interruptible Wait Mechanism):**

- `SafetyMonitor.__init__(settings, battery_cfg: dict = None)` and a new `set_battery_limits(battery_cfg: dict = None)` method store an optional active `BATTERY_CONFIGS[...]` entry.
- Four private resolvers -- `_voltage_max()`, `_voltage_min()`, `_temp_max()`, `_current_max(mode: str = None)` -- prefer the corresponding `battery_cfg` field when a battery is set, else fall back to `Settings.BAT_VOLTAGE_MAX`/`BAT_VOLTAGE_MIN`/`BAT_TEMP_MAX_C`/`BAT_CURRENT_MAX` unchanged. `_current_max()` additionally takes a `mode` ("charge"/"discharge") to pick `max_charge_current_a` vs `max_discharge_current_a`; if `mode` is omitted while a `battery_cfg` is active, it resolves to the `min()` of both fields, so an unspecified mode is never accidentally more permissive than either real limit.
- `SafetyMonitor.check(voltage_v, current_a, temp_c, mode: str = None)` gained the `mode` parameter (default `None`, zero effect when no `battery_cfg` is set) and now calls the four resolvers instead of reading `self.s.BAT_*` directly.
- `is_safe_to_switch_relay()` and `emergency_stop()`/`safe_cancel_shutdown()` are **unchanged** -- the near-zero-current relay-switch guard is a universal safety rule, not battery-capacity-dependent, and the e-stop/cancel sequences reference no limits at all.
- `ChargeCycle.run(channel, data_collector, token=None, battery_cfg: dict = None)` and `DischargeCycle.run(..., battery_cfg: dict = None)`: when `battery_cfg` is given, the commanded PSU setpoint is now resolved from it (`battery_cfg["max_charge_current_a"]`/`["voltage_max_v"]` for charge; `["max_discharge_current_a"]`/`["voltage_min_v"]` for discharge) instead of `Settings.CHARGE_CURRENT_A`/`CHARGE_VOLTAGE_V`/`DISCHARGE_CURRENT_A`/`DISCHARGE_CUTOFF_V`; each cycle calls `self.safety.set_battery_limits(battery_cfg)` once at the start of `run()` and passes `mode="charge"`/`mode="discharge"` into every `self.safety.check(...)` call; the end-of-charge/end-of-discharge threshold comparisons (`v >= ...`/`v <= ...`) now use the resolved voltage instead of the hardcoded `Settings` constant. `battery_cfg=None` (the default) is byte-for-byte the prior behavior.
- `BatteryTestSequence.run(channels=None, token=None, battery_cfg: dict = None)` threads `battery_cfg` through to both `self.charge.run()`/`self.discharge.run()` for completeness, even though this legacy sequence is no longer reachable from the live MENU (Section 23).

**Deliberate scope boundary -- `Settings.CHARGE_CUTOFF_A` stays global:** the CV-taper tail-current detection threshold has no `BATTERY_CONFIGS` equivalent field. Inventing one was not requested and was not needed to close the quantified gap (the commanded CC current and CV voltage -- the values that actually determine how hard a cell is driven -- are now battery-specific; the tail-current *detection* threshold is a measurement-noise-floor concern, not a per-battery protection limit). This is a reasoned boundary, not an oversight.

**Safety Monitor Simulator updated (`test.py`, Section 23e's designated blueprint):** a new `_select_safety_simulation_battery()` menu (listing each `BATTERY_CONFIGS` entry with capacity/max-charge/max-discharge, plus a skip option) runs after workflow selection in `test_safety_monitor()`; the resolved `battery_cfg` is applied via `monitor.set_battery_limits(battery_cfg)` and forwarded into `_charge_phase_steps()`/`_discharge_phase_steps()`/`_cycle_battery_walkthrough_steps()`, which now derive their simulated setpoints from `battery_cfg` instead of hardcoded `Settings.CHARGE_*`/`DISCHARGE_*`/`BAT_TEMP_MAX_C` constants when a battery is selected (falling back to the prior global-constant simulation when skipped). `_render_and_check_step()`/`_run_workflow_walkthrough()` gained a `mode` field so the simulated `SafetyMonitor.check()` calls exercise the same charge/discharge-aware resolution as the real cycles. Side benefit: the Discharge simulation's pre-existing `max(DISCHARGE_CUTOFF_V, BAT_VOLTAGE_MIN)+margin` workaround (needed only because global `DISCHARGE_CUTOFF_V` (3.0 V) sat below global `BAT_VOLTAGE_MIN` (3.5 V) -- tracked in `docs/TODO.md`) is no longer needed for a selected battery, since `battery_cfg["voltage_min_v"]` (3.0 V for both HUB/SB) is now what's actually enforced, exactly matching `DISCHARGE_CUTOFF_V` with no gap.

**Verified:** direct unit checks confirm SB now trips Overcurrent above its own 0.08 A (charge) / 0.16 A (discharge) limits while passing just below them, and HUB trips above its own 0.525 A charge limit while passing at 0.5 A -- neither was previously distinguishable from the shared global 1.0 A ceiling. `battery_cfg=None` reproduces the exact prior global-Settings-only pass/fail behavior. All four Safety Monitor Simulator workflows (Monitor/Charge/Discharge/Cycle) re-run for both HUB and SB and for "skip battery selection" -- all PASS, including the Cycle walkthrough's expected overtemperature abort. Full non-hardware regression (`test_sqlite`, Part 1 SafetyMonitor unit tests) re-run with no failures.

---

## 29. SMU Implementation Status -- Re-Verified From Source

> **SUPERSEDED by Section 36 (current implementation).** This section originally recorded that `set_charge_mode()`, `set_discharge_mode()`, `output_enable()` and `measure()` in `hardware/smu.py` were stubs. They are now real `nidcpower` implementations; the stub descriptions were removed. Current status, verified against `hardware/smu.py`:

| Method | Status (current source) |
|---|---|
| `set_charge_mode(current_a, voltage_limit_v)` | Implemented via `_configure_current_source()` -- forced-off baseline, DC_CURRENT config, `commit()`, `_verify_config_readback()` |
| `set_discharge_mode(current_a, voltage_limit_v)` | Implemented via the same path with the current negated (a current SINK at positive voltage) |
| `output_enable()` | Implemented -- `commit()` + `initiate()`, verified ON via `query_output_state()`, raises `SMUError` otherwise |
| `output_disable()` | Implemented (aborts the session, `output_enabled = False`); every shutdown path depends on it |
| `measure()` | Implemented -- `session.measure(VOLTAGE/CURRENT)`, finite check, returns `{"voltage_v", "current_a"}` |

Validation history: no-load validation in `nidcpower` simulate mode (Section 36); real-hardware B1 runs are recorded in Sections 70 and 78. `SMU.cross_validate_output_state()` remains an unimplemented extension point (Section 26).

## 30. Discharge Cutoff Policy (Target vs. Safety Floor)

**Do not treat `Settings.DISCHARGE_CUTOFF_V` and `Settings.BAT_VOLTAGE_MIN` (or a battery's `voltage_min_v`) as conflicting values.** They answer two different questions:

- **Discharge target = cycle objective.** `DISCHARGE_CUTOFF_V` (global) / a battery's own target, if one is ever introduced, is *where a discharge cycle intends to stop* -- a protocol choice.
- **Battery minimum voltage = absolute safety limit.** `BAT_VOLTAGE_MIN` (global) / `BATTERY_CONFIGS[type]["voltage_min_v"]` (per battery) is the floor the cell must never be driven below, regardless of what any cycle's target says.

**The battery safety limit always has priority.** `DischargeCycle.run()` (`test_control/discharge_cycle.py`) now resolves both values and clamps:

```python
target_v = self.s.DISCHARGE_CUTOFF_V   # cycle objective, not the safety floor
floor_v = self.s.BAT_VOLTAGE_MIN        # absolute safety floor
if battery_cfg is not None:
    floor_v = battery_cfg.get("voltage_min_v", floor_v)
    target_v = battery_cfg.get("voltage_min_v", target_v)
cutoff_v = max(target_v, floor_v)       # floor always wins
```

The system must never discharge below the active floor. This clamp is a defensive measure, not the primary safety mechanism -- `SafetyMonitor.check(..., mode="discharge")` remains the authoritative abort path on every sample regardless of where the cutoff/target sits; the clamp exists so the EOD-detection target itself can never be configured to sit below the floor in the first place.

**Why the historical "contradiction" (`DISCHARGE_CUTOFF_V`=3.0 V < `BAT_VOLTAGE_MIN`=3.5 V) was never actually a bug in the battery-aware path:** once a battery type is selected, `battery_cfg["voltage_min_v"]` (3.0 V for both HUB and SB today) supplies *both* the target and the floor identically, so `cutoff_v` already equalled the enforced safety limit exactly. The apparent contradiction only existed in the global-Settings-only fallback (no `battery_cfg`), which the new clamp now also resolves correctly: `max(3.0, 3.5) = 3.5` -- the more conservative value wins, rather than silently using the un-conservative 3.0 V target as if it were also the floor.

**Battery type must remain explicitly selected -- never inferred.** This is unchanged, existing, correct behavior, re-confirmed here as a formal policy rather than an implicit convention: `config/devices.py::BATTERY_CHANNELS` carries no `battery_type` field (wiring-only), and nothing in the codebase infers battery type from group, position, channel, or relay address. `test.py::_select_battery_type()` is the sole source of `battery_cfg`, and it must remain an explicit operator choice for any future Charge/Discharge/Cycle workflow, exactly as Monitor Battery already established. Limits always come from `BATTERY_CONFIGS[selected_type]`, never guessed from wiring.

**`config/settings.py` comments updated** to state this policy inline at `DISCHARGE_CUTOFF_V`/`BAT_VOLTAGE_MIN`'s definitions, and `test.py::test_configuration()`'s cross-check (Configuration self-test) no longer reports `DISCHARGE_CUTOFF_V < BAT_VOLTAGE_MIN` as a WARN/misconfiguration -- it now reports it as informational (`_ok`), explaining that the floor takes priority by design. The Safety Monitor Simulator's discharge fallback (`test.py::_discharge_phase_steps()`, no-`battery_cfg` branch) was updated from an ad hoc `max(DISCHARGE_CUTOFF_V, BAT_VOLTAGE_MIN) + 0.05` margin workaround to the exact same `max(DISCHARGE_CUTOFF_V, BAT_VOLTAGE_MIN)` clamp `DischargeCycle.run()` now applies for real, so the simulator (Section 23e's designated development reference) continues to mirror real behavior precisely, per its own stated purpose.

## 31. Telemetry Source Strategy (DMM Now, DAQ Future)

**Current official policy:** ChargeSequence/DischargeSequence (and Cycle Sequence) development must use the **DMM** as the telemetry source, mirroring Monitor Battery (Section 20a) -- not `DAQ.read_all_batteries()`. This is a deliberate decision, not an oversight, and it must not be silently reversed by a future implementer reaching for "the more correct" DAQ path.

**Why:** as of this review, `DAQ.read_all_batteries()`/`verify_zero_current()` remain unimplemented stubs (`hardware/daq.py`, confirmed from source -- see Section 8.2b/Section 29's sibling verification), per-position DAQ channel routing (`BATTERY_CHANNELS[i]["daq_voltage_ch"]`/`daq_current_ch"]`) is not approved/finalized against real NI-MAX wiring (Section 20a, `docs/TODO.md`), and Monitor Battery already established a working, validated precedent for using the DMM as a stand-in voltage source rather than blocking on DAQ mapping work.

**Consequence for Charge/Discharge/Cycle development:** this work must not be blocked by DAQ mapping/wiring confirmation. Build ChargeSequence/DischargeSequence against the DMM (single shared instrument per group, exactly as `MonitorBatterySequence` already does), accepting the same known limitation Monitor Battery carries today -- `current_a` is not available from the DMM (voltage-only), so a real Charge/Discharge implementation will need its own plan for current telemetry (candidates: the SMU's own runtime measurement -- `measure()` is now implemented, Section 36 -- rather than waiting on `DAQ.read_all_batteries()`).

**Future state, unchanged from the existing roadmap:** DAQ remains the intended final per-position telemetry architecture (voltage + current + NTC temperature, `BATTERY_CHANNELS[i]`'s three channel fields) once channel mapping is confirmed against real wiring. Migrating Monitor Battery and any Charge/Discharge/Cycle implementation built in the interim onto DAQ is tracked as a `[MUST]`-tagged, but explicitly *not currently blocking*, item in `docs/TODO.md`.

## 32. SMU Functional Validation (No Load) -- New Milestone

> **Status:** the four SMU methods this milestone refers to are now implemented (Section 36) and were no-load validated in `nidcpower` simulate mode there. The "not yet implemented / current fixed-zero stub" wording below describes the pre-implementation plan.

**Purpose:** validate SMU hardware capability -- once `set_charge_mode()`/`set_discharge_mode()`/`output_enable()`/`measure()` are implemented for real (done, Section 36; originally tracked in Section 29) -- before building Charge/Discharge Sequence on top of them. This is a software/hardware integration validation step, deliberately performed **without a battery and without a load**, exactly as Proto Test Execution (Section 18) validated the relay/PSU/DMM pipeline with no battery before Monitor Battery was built.

**Validation scope:**
- `set_charge_mode()` / `set_discharge_mode()` -- configuration accepted and read back correctly (mirroring `_verify_config_readback()`'s existing pattern in `source_dc_voltage_point()`).
- `output_enable()` -- output state transitions to ON, verified via readback (`query_output_state()`), not assumed.
- `output_disable()` -- already proven; re-exercised as part of this milestone's full sequence for completeness.
- `measure()` -- returns a real ADC reading (voltage/current), not the current fixed-zero stub.
- State verification -- the same COMMAND->READBACK->VERIFY discipline used everywhere else in this codebase (Sections 10, 12.6b, 25).
- Safety shutdown behavior -- `emergency_output_off()`/`force_output_off_and_verify()` still correctly recover to a safe state after these new methods are exercised.

**What CAN be validated with no load:**
- Mode configuration (CC-CV parameters, CC-sink parameters accepted by the session without error).
- Output state transitions (OFF -> ON -> OFF, each verified by readback).
- Readback behavior (commanded vs. echoed configuration attributes matching, within the existing attribute-round-trip tolerance).
- Safety shutdown behavior (the PSU Safety Verification Pattern, Section 25, still holds with the new methods in the loop).
- Command verification (every COMMAND has a corresponding READBACK+VERIFY step, no step trusts a bare command to have succeeded).

**What CANNOT be validated without a load** -- these are explicitly out of scope for this milestone and must not be claimed as validated by it:
- Real current flow (no load means no real current path to measure against a known reference).
- CC operation (constant-current regulation behavior requires an actual electrical load).
- CV operation (constant-voltage regulation/taper behavior requires an actual electrical load).
- EOC verification (end-of-charge current-taper detection needs a real charging profile).
- EOD verification (end-of-discharge voltage-droop detection needs a real discharging profile).
- Charge/discharge performance (capacity, energy, rate accuracy -- all require a real cell or an equivalent electronic load).

**Sequencing implication:** SMU Functional Validation (this milestone) must pass before ChargeCycle/DischargeCycle logic is harvested into a real `ChargeSequence`/`DischargeSequence` (Section 33), and real battery/load validation of EOC/EOD/CC/CV behavior is a separate, later milestone that follows Charge/Discharge Sequence implementation -- not a prerequisite to it, and not satisfied by this one.

## 33. ChargeCycle / DischargeCycle Harvest Plan

**Scope:** `test_control/charge_cycle.py::ChargeCycle` and `test_control/discharge_cycle.py::DischargeCycle`, re-read in full for this review (unchanged since the prior architecture review -- confirmed from source, not assumed). Classified below as KEEP / MIGRATE / REMOVE / RETIRE. **No large-scale migration performed as part of this review** -- this is a documented plan only, per the explicit instruction not to migrate ahead of the roadmap (Section 35).

| Piece | Classification | Notes |
|---|---|---|
| EOC logic: `if v >= voltage_limit_v and abs(i) <= CHARGE_CUTOFF_A: return True` | **KEEP / MIGRATE** | Real, working, combined CV-voltage + tail-current threshold check. Port as-is into a future `ChargeSequence`. `CHARGE_CUTOFF_A` deliberately stays a global Settings constant (Section 28's documented scope boundary) -- preserve that. |
| EOD logic: `if v <= cutoff_v: return True` | **KEEP / MIGRATE** | Simple voltage-cutoff check, correct for CC-only discharge (no taper phase). Now uses the target-vs-floor-clamped `cutoff_v` (Section 30) -- carry the clamp forward into the migrated version, not just the bare comparison. |
| CV taper detection | **KEEP, flag as coarse** | Today it is a same-sample combined check (`v >= voltage_limit_v and abs(i) <= CHARGE_CUTOFF_A`), not a distinct "entered CV phase" state. Fine to carry forward as-is for a first `ChargeSequence`; if phase-accurate `ExecutionFrame.phase_detail` reporting (CC vs CV) is wanted later, that is a small, separate REFACTOR (track an explicit `constant_voltage_entered` flag) -- not required to harvest the existing logic. |
| PSU sequencing: `set_*_mode()` -> `output_enable()` -> sampling loop -> `emergency_output_off()` in `finally`, with the `try/finally` starting immediately after `output_enable()` (the fixed ordering from Section 27) | **KEEP / MIGRATE** | Correct and already timing-hardened. Port this exact sequencing and exception-safety shape into `ChargeSequence`/`DischargeSequence`, built through `BatteryOperationSequence.run_guarded()` rather than a bespoke try/finally (see below). |
| Emergency shutdown logic (`smu.emergency_output_off()` in `finally`, unconditional on every exit path) | **KEEP / MIGRATE** | Must be preserved exactly. This is the one piece of Section 27's fix that must not regress during migration. |
| `battery_cfg` threading pattern (`battery_cfg.get(...)` resolving commanded current/voltage, `safety.set_battery_limits(battery_cfg)`, `mode="charge"/"discharge"` passed into every `safety.check()`) | **KEEP / MIGRATE** | Already proven (Section 28); maps directly onto how `ChargeSequence`/`DischargeSequence` should resolve setpoints. |
| Reusable state machine | **N/A -- none exists to harvest** | Neither cycle uses `test_control/state_machine.py::StateMachine` (confirmed unused/unreferenced by both, same finding as the prior review). Both are plain `while True` sampling loops with inline threshold checks. Keep this shape in the migrated version -- do not force it through the dead `StateMachine` class. |
| `daq.read_all_batteries()` call for telemetry | **REMOVE (from the migrated version)** | Per Section 31's DAQ Strategy decision, `ChargeSequence`/`DischargeSequence` must source telemetry from the DMM, not `DAQ.read_all_batteries()` (currently a stub returning fixed zeros regardless). This is the one piece of `ChargeCycle`/`DischargeCycle`'s logic that should NOT be carried forward as-is. |
| `t_c = None  # TODO: read from NTC` | **MUST FIX in the migrated version, not deferred again** | Both cycles currently never read temperature -- the overtemperature safety check silently no-ops (`temp_c is not None and ...` in `SafetyMonitor.check()`). This is the single most safety-relevant piece of debt in scope for Charge/Discharge Sequence work; do not carry the stub forward unexamined. |
| Direct construction inside `TestExecutor.__init__` (`self._charge = ChargeCycle(hw.smu, hw.daq, self._safety, settings)`) | **REMOVE / RETIRE** | This orchestration shell -- `TestExecutor` constructing `ChargeCycle`/`DischargeCycle`/`BatteryTestSequence` directly -- is legacy-path coupling. A `ChargeSequence`/`DischargeSequence` should be constructed the same way `MonitorBatterySequence` is today (by `test.py`, given already-resolved hardware handles), not by a `TestExecutor`-equivalent. |
| `BatteryTestSequence` coupling: `charge.run()` then `discharge.run()` always called back-to-back per channel inside one loop | **REMOVE / RETIRE** | The new Charge Sequence and Discharge Sequence must be independently invokable (the menu already implies this: separate "Charge Battery"/"Discharge Battery"/"Cycle Battery" entries) -- not hardwired to always run charge immediately before discharge in a single call. `CycleSequence` (Section 35, roadmap step 8) is where composition belongs, as a thin wrapper, not baked into each individual sequence. |
| `data_collector.record(channel, sample)` call shape (raw `DataStorage.record()`, not `record_measurement()`/`_render_frame()`) | **REMOVE / RETIRE** | Replace with `BatteryOperationSequence`'s established pattern (`storage.record_measurement()`, `self._render_frame()`, `run_guarded()`) -- the legacy `record()`/narrow `measurements` write path predates the Milestone II schema and UI work and should not be extended further. |
| `TestExecutor`/`BatteryTestSequence`/legacy workflow infrastructure as a whole | **RETIRE** (after Charge/Discharge/Cycle Sequence are validated on the new stack -- see Section 35 roadmap step 9, not immediately) | Do not delete yet -- the LEGACY `main.py` still depends on this chain. `test.py` and the Sequence stack are the production/operator path; `main.py` is not the recommended operational path. |

**Migration strategy:** do not merge the two stacks wholesale. Build `ChargeSequence`/`DischargeSequence` as new classes on `BatteryOperationSequence` (preserving it as the target execution architecture, per explicit instruction), porting only the KEEP/MIGRATE logic above -- not the surrounding orchestration, which `run_guarded()`/`_render_frame()`/`hardware_for_group()` already replace, as `MonitorBatterySequence` already demonstrates. Only once Charge/Discharge/Cycle Sequence are validated against real hardware should `ChargeCycle`/`DischargeCycle`/`BatteryTestSequence`/`TestExecutor` be retired and `main.py` repointed (Section 35, roadmap step 9).

## 34. ProtoTestSequence Review Findings

Re-examined against current source for this review (unchanged since the prior review's findings -- confirmed, not assumed).

**1. Does it duplicate `BatteryOperationSequence` behavior? Yes.** `ProtoTestSequence` (`test_control/proto_test_sequence.py`) does **not** subclass `BatteryOperationSequence` -- it is a standalone class with its own constructor and its own hand-rolled `try`/`except OperationCancelledError`/`except SafetyViolationError`/`except RelayError`/`except Exception`/`else` block inside `run()`, structurally identical to `BatteryOperationSequence.run_guarded()`'s four-branch pattern but implemented independently.

**2. What parts are duplicated specifically:**
- The exact 4-exception-type handling shape (`OperationCancelledError` -> `safe_cancel_shutdown`; `SafetyViolationError`/`RelayError`/generic `Exception` -> `emergency_stop`), each branch logging, writing `storage.record_execution_state()` + `storage.finish_run_summary()`, then re-raising -- this is `run_guarded()`'s logic, hand-duplicated rather than reused.
- Inline `ExecutionFrame.from_live()` construction + `render_execution_frame()` call, built directly inside `run()`'s per-relay loop rather than via `BatteryOperationSequence._render_frame()` (which additionally centralizes pulling `recent_measurements`/`recent_events` from storage -- `ProtoTestSequence` does this inline too, duplicating that fetch pattern as well).
- `hardware_traceability_messages()`/`start_run_summary()` traceability logging at the top of `run()` -- conceptually the same pattern `test.py::_run_monitor_battery()` uses, implemented separately here rather than through a shared helper.

**3. Is migration recommended? Yes, eventually** -- for the same reason `MonitorBatterySequence`/`MonitorBatteryScanSequence` were migrated onto `BatteryOperationSequence`: `ProtoTestSequence` is a second, independently-maintained copy of the same skeleton, one release behind its own sibling classes, meaning any future fix to the shared exception/shutdown/rendering pattern (as already happened twice -- the Relay+PSU Safety Verification Pattern, Section 24-25, and BATTERY_CONFIGS integration, Section 28) must be manually reapplied here if it isn't kept in sync.

**4. Is migration urgent? No.** `ProtoTestSequence` is validated, working, real-hardware-tested infrastructure code (Section 18) that is not part of any workflow currently under active development. Migrating it carries real regression risk (its own docstring states explicitly: "Relay sequencing, SMU sourcing configuration/timing, DMM measurement logic, dwell timing, and the safety-exception handling ... are byte-for-byte the same calls, in the same order" as the pre-migration version -- i.e. it was deliberately *not* touched during the last architecture pass specifically to preserve this guarantee) for a benefit (avoiding future duplicate-fix risk) that has not yet materialized into an actual missed fix. No large-scale refactor is warranted right now, per this review's explicit scope.

**5. Risks of leaving it unchanged:** the primary risk is exactly the failure mode named above -- a future safety/traceability fix applied to `BatteryOperationSequence.run_guarded()` or `_render_frame()` could be forgotten here, silently leaving Proto Test Execution one fix behind its siblings. This is a process risk (remember to check `ProtoTestSequence` when touching the shared pattern), not a current functional defect. Recommendation: track this migration as low-priority future cleanup (see `docs/TODO.md`), not urgent work, and note it explicitly any time `run_guarded()`/`_render_frame()` changes so the parallel implementation isn't silently missed.

## 35. Revised Roadmap Priority (This Review)

Supersedes the priority ordering implied by earlier "Recommended next milestone" notes in `docs/MILESTONES.md`. **`BatteryOperationSequence` remains the target execution architecture** -- nothing below changes that; this only reorders and grounds the near-term sequence in the SMU status verified in Section 29.

1. **Review SMU implementation** -- done, this review (Section 29).
2. **Complete missing SMU functionality** -- `set_charge_mode()`/`set_discharge_mode()`/`output_enable()`/`measure()`, following the COMMAND->READBACK->VERIFY discipline and PSU Safety Verification Pattern (Section 25) already proven in `source_dc_voltage_point()`.
3. **Perform SMU Functional Validation (no load)** -- Section 32's new milestone; validates mode configuration, output state transitions, readback, safety shutdown, and command verification, explicitly without a battery or load.
4. **Validate behavior/results** -- confirm step 3's results against expected instrument behavior before building anything on top of it.
5. **Harvest ChargeCycle/DischargeCycle logic** -- per Section 33's plan (KEEP/MIGRATE the EOC/EOD/CV-taper/PSU-sequencing/emergency-shutdown logic; REMOVE/RETIRE the DAQ telemetry call and legacy orchestration coupling).
6. **Implement ChargeSequence** -- on `BatteryOperationSequence`, DMM telemetry (Section 31), real NTC temperature wiring (no longer deferred).
7. **Implement DischargeSequence** -- on `BatteryOperationSequence`, applying the Discharge Cutoff Policy (Section 30) from the start.
8. **Implement CycleSequence** -- a thin composition of Charge Sequence -> rest -> Discharge Sequence, not a third independent state machine; this is where charge-then-discharge composition belongs (Section 33 flags the old `BatteryTestSequence`-style hardwired coupling as something to explicitly avoid re-introducing here).
9. **Legacy retirement** -- once Charge/Discharge/Cycle Sequence are validated on real hardware, retire `ChargeCycle`/`DischargeCycle`/`BatteryTestSequence`/`TestExecutor` and repoint (or retire) `main.py`. Not before.

---

## 36. SMU Charge/Discharge Implementation + ChargeSequence/DischargeSequence

**Executes roadmap steps 2, 3, 6, and 7 from Section 35.** Re-verifies nothing (the Section 29/30/31/32/33/34 findings still hold as documented) -- this section records what changed once implementation actually began.

### Step 2: SMU functions implemented

`hardware/smu.py::SMU.set_charge_mode()`/`set_discharge_mode()`/`output_enable()`/`measure()` are now real, extending the existing driver rather than redesigning it:

- **`_configure_current_source(current_a, voltage_limit_v, context)`** (new, private) -- the one shared configuration path both `set_charge_mode()` (positive `current_a`) and `set_discharge_mode()` (`current_a` negated internally -- a current SINK, never a negative-voltage source) call, since charge and discharge are the same NI-DCPower `DC_CURRENT` configuration differing only in sign. Reuses `force_output_off_and_verify()` (Section 25) as its first action and `_verify_config_readback()` (Section 12.6b) for the post-`commit()` readback -- no new safety/verification helpers invented, both existing ones applied to `DC_CURRENT` instead of `DC_VOLTAGE`.
- **`output_enable()`** -- COMMAND (`output_enabled = True`, `commit()`, `session.initiate()`, left open rather than scoped to a `with` block, since a caller's sampling loop must be able to call `measure()` repeatedly afterward) -> READBACK+VERIFY (`query_output_state()`, raising `SMUError` if not confirmed ON).
- **`output_disable()`** (extended, not replaced) -- now attempts `session.abort()` before `output_enabled = False`, swallowing the case where nothing was initiated (the common case for every existing caller, including `source_dc_voltage_point()`'s own `with initiate():` block, which already aborts itself on exit). Backward compatible: the abort attempt is a no-op for every prior caller.
- **`measure()`** -- COMMAND (`session.measure(VOLTAGE)`/`session.measure(CURRENT)`, the exact call `source_dc_voltage_point()` already uses) -> READBACK -> VERIFY (`math.isfinite()` on both, mirroring `hardware/dmm.py::DMM.measure_dc_voltage()`'s own finite check) -> return `{"voltage_v", "current_a"}`. Raises `SMUError` on a non-finite reading or if called before `output_enable()` -- never silently returns the previous stub's fixed `{"voltage_v": 0.0, "current_a": 0.0}`.

**Safety implications:** every new method follows "unknown/failed state = unsafe" exactly as the rest of this driver -- a failed configuration, a failed enable-verify, or a non-finite measurement all raise, never substitute a default. `_configure_current_source()` re-establishes a verified-off baseline before every configuration, so a stale prior configuration (e.g. switching from charge to discharge on the same channel) can never leak into the new one unverified.

**Limitations (see Section 32 for the full no-load/with-load boundary):** these methods have been validated without a battery or load only. Real CC/CV regulation behavior, EOC/EOD accuracy under an actual electrical load, and charge/discharge current accuracy remain unvalidated and are explicitly out of scope for this step.

### Step 3/4: SMU Functional Validation (no load) -- performed

Validated directly against `nidcpower`'s own `simulate=True` mode (the real NI-DCPower driver runtime, not a hand-rolled mock) -- this environment has the NI-DCPower runtime installed, so `set_charge_mode()`/`output_enable()`/`measure()`/`output_disable()`/`set_discharge_mode()`/`emergency_output_off()` were exercised through the actual, unmodified production code path, not a substitute.

**Confirmed:** configuration + readback + verification (commanded vs. readback `current_level`/`voltage_limit` match); output state transitions (OFF -> ON -> OFF, each independently verified via `query_output_state()`/`verify_output_disabled()`); `measure()` returns real ADC values distinguishing charge (positive current) from discharge (negative current, confirming the sink direction); `force_output_off_and_verify()`'s pre-check genuinely engaged (the simulated session initialized with output already reporting enabled, and the pre-check correctly detected and corrected it -- a real exercise of the safety net, not a hypothetical); `emergency_output_off()` confirmed working; `measure()` correctly raises `SMUError` (not a silent bad value) when called against a non-running session.

**One real finding, resolved as a test-environment artifact, not a code defect:** `nidcpower`'s default simulated instrument model is unipolar (`current_level` domain strictly positive) -- a negative `current_level` (discharge/sink) was rejected the first time, against that default model. Re-tested against a simulated PXIe-4141 (a real, bipolar production card model, via `driver_setup`) and confirmed negative `current_level` configures, reads back, and measures correctly. `SMU.connect()` does not pass `driver_setup` when `self._simulate` is set, so this default-model mismatch will recur for anyone using this project's own `simulate: True` config path for future dev-mode testing -- **not fixed in this session** (out of the requested scope), but worth a small future fix (pass `driver_setup={"Model": ...}` derived from `cfg["model"]` when simulating) so simulate-mode testing exercises a representative model automatically. Does not affect real hardware: every configured production SMU (`PRIMARY_SMU`/PXIe-4141, `HIGH_POWER_SMU`/PXIe-4139, `AUX_SMU_1`/`AUX_SMU_2`/PXI-4130) is a bipolar card.

**Not validated (explicitly out of scope, unchanged from Section 32):** real current flow into an actual load, CC/CV regulation behavior, EOC/EOD accuracy, charge/discharge performance/capacity.

**No major blocker found** -- implementation proceeded to steps 5-7 below.

### Step 5 (harvest) + Steps 6/7: ChargeSequence / DischargeSequence implemented

**New files:** `test_control/charge_sequence.py::ChargeSequence`, `test_control/discharge_sequence.py::DischargeSequence` -- both subclass `BatteryOperationSequence` (preserved, unmodified, as the target execution architecture), following `MonitorBatterySequence`'s exact shape (constructor, `run_guarded()`, `_render_frame()`, `complete()`).

**Harvested from `ChargeCycle`/`DischargeCycle` unchanged in shape** (EOC: `v >= voltage_limit_v and abs(i) <= CHARGE_CUTOFF_A`; EOD: `v <= cutoff_v`; PSU sequencing with the `try/finally` starting immediately after `output_enable()`; `battery_cfg`-driven setpoint resolution + `safety.set_battery_limits()` + `mode="charge"/"discharge"` on every `safety.check()`). **Not carried forward:** `daq.read_all_batteries()` (replaced by DMM voltage + the SMU's own `measure()` for current -- see below) and the `TestExecutor`/`BatteryTestSequence` construction/orchestration shell (replaced by direct construction in `test.py`, exactly as `MonitorBatterySequence` already is).

**Telemetry (Section 31's DAQ Strategy applied):** `battery_voltage` is the DMM's independent reading (`dmm.measure_dc_voltage()`); `battery_current` is the SMU's own ADC readback (`smu.measure()`) -- the only real current signal available without DAQ. Both are additionally recorded as `smu_measured_v`/`smu_measured_i`/`dmm_measured_v` (the same `measurements` columns `ProtoTestSequence` already populates), so a future DAQ migration has this session's data to cross-check against. `battery_temp` remains `None` (NTC not wired -- unchanged, tracked gap).

**Discharge Cutoff Policy (Section 30) applied from the start:** `DischargeSequence.run()` resolves `target_v`/`floor_v` from `battery_cfg["voltage_min_v"]` (today's `BATTERY_CONFIGS` defines only one voltage per type) and clamps `cutoff_v = max(target_v, floor_v)`, logging a warning if a target is ever configured below the floor -- the floor always wins.

**Battery type required, never inferred:** both `run()` signatures take `battery_cfg: dict` as a required parameter (no `battery_cfg=None` fallback, unlike the legacy cycles) -- `test.py` resolves it via the existing `_select_battery_type()` before either sequence is constructed.

**Timeout wiring improved over the legacy cycles:** a charge/discharge timeout now raises `NIPXITimeoutError` (instead of `ChargeCycle`/`DischargeCycle`'s `return False`, which `docs/TODO.md` already flagged as discarded/unwired by `BatteryTestSequence`/`TestExecutor`), so it flows through `run_guarded()`'s existing generic-exception handling -- relay-open, PMU-off, and `run_summary`/`event_log` finalization all happen on timeout now, reusing existing machinery rather than adding a parallel timeout-specific shutdown path.

**Wired into `test.py`:** new `_run_charge_or_discharge()` (shared skeleton, factored once since Charge/Discharge Battery differ only in sequence class/event-log source/confirmation-screen limit line) plus `_run_charge_battery()`/`_run_discharge_battery()`, called from `run_main_test()`'s menu choices 2/3 (previously "not yet implemented" prints). Uses `hardware_for_group()`, `_confirm_operation()`, the same traceability `event_log` sequence, `CancellationToken`/SIGINT handling, and `HardwareManager`/`DataStorage` construction as `_run_monitor_battery()` -- no new workflow shape, no `TestExecutor`/`BatteryTestSequence` involved. `daq` is deliberately NOT a required hardware role for this workflow (unlike Monitor Battery Scan) -- Charge/Discharge Battery must not be blocked by an unassigned or unapproved DAQ.

**Verified:** `py_compile` clean on all touched/new files. Mocked end-to-end smoke tests (real `DataStorage`/`SafetyMonitor`, mocked SMU/DMM/relay): `ChargeSequence.run()` reaches EOC and returns `True`, `run_summary` finalized `COMPLETED`/`PASS`; `DischargeSequence.run()` reaches EOD and returns `True`, same finalization; a forced overcurrent condition correctly raises `SafetyViolationError`, triggers `safety.emergency_stop()` (`smu.emergency_output_off()` + `relay.open_all()`), and finalizes `run_summary` as `SAFETY_VIOLATION`/`FAIL` -- confirming the safety-abort path works identically to every other `BatteryOperationSequence` subclass. Not validated: real hardware, real battery/load behavior (unchanged scope boundary from Section 32).

**Remaining before real hardware use:** NTC temperature is still not wired (`t_c = None`); `BATTERY_CONFIGS` voltage/current limits are still unconfirmed placeholders pending datasheet confirmation; no physical rack validation of either sequence has been performed (mocked-hardware validation only, matching the same maturity stage Monitor Battery was at before its own physical rack validation). `CycleSequence` (charge -> rest -> discharge composition) remains unimplemented -- roadmap step 8.

**Remaining safety architecture status:** with this fix, `SafetyMonitor`/`ChargeCycle`/`DischargeCycle` are now battery-type-aware end to end, closing the last gap identified by `docs/SAFETY_MONITOR_BATTERY_LIMITS_REVIEW.md`. No further significant safety-architecture blocker is known before implementing a real Charge Battery workflow; remaining items (e.g. NTC temperature wiring, `cross_validate_output_state()`'s stub status per Section 26) are pre-existing, separately tracked, and not blocking.

---

## 37. Post-Implementation Validation Review -- ChargeSequence/DischargeSequence

A thorough, adversarial validation pass over the Section 36 implementation, performed before adding any new functionality. Re-verified everything from current source, not from Section 36's own claims. Two real, confirmed defects were found and fixed; the architecture review found no duplication, no legacy coupling, and no bypass of `hardware_for_group()`/explicit battery selection.

### Architecture review (Phase 1) -- clean

Confirmed by direct inspection: `ChargeSequence`/`DischargeSequence` import only `BatteryOperationSequence`, `SafetyMonitor`, `utils.cancellation`, `utils.errors` -- no `TestExecutor`/`BatteryTestSequence` reference anywhere. `test.py::_run_charge_or_discharge()` resolves hardware exclusively via `config/devices.py::hardware_for_group()` (no direct `SMU_ASSIGNMENTS`/`DAQ_CONFIGS`/`DMM_CONFIGS` lookup), and battery type is exclusively operator-selected via `_select_battery_type()` -- never inferred from channel/group/position/relay. `config/devices.py` remains the only hand-authored device/battery config. No new architectural layer was introduced.

### Bug 1 (confirmed, fixed): relay never opened on successful completion

**Finding:** `ChargeSequence.run()`/`DischargeSequence.run()` closed the relay at the start of their guarded function, but neither the function itself, `BatteryOperationSequence.run_guarded()` (which only opens relays via `safety.emergency_stop()`/`safe_cancel_shutdown()` on the four *exception* paths), nor `BatteryOperationSequence.complete()` (which only does `record_execution_state`/`finish_run_summary`/`log_event` -- confirmed from source, no relay call) ever opened the relay on the *success* path. A charge or discharge that reached EOC/EOD normally left the relay closed indefinitely -- inconsistent with every other real relay path in this codebase (legacy `BatteryTestSequence.run()`'s `else: self.relay.open(ch)`, `ProtoTestSequence.run()`'s identical `else:` clause, `MonitorBatteryScanSequence`'s explicit open/close per position) and with the relay-isolation principle documented throughout (`docs/RELAY_SAFETY_COMPLIANCE_REVIEW.md`, `MonitorBatteryScanSequence`'s "only one relay ever energized at a time is structural"). This answers Phase 3 question 2 ("Can a relay remain selected after failure?") more sharply than asked -- it could remain selected after *success*, which is worse, since an operator has no reason to suspect anything is wrong.

**Fix:** both sequences now `self.relay.open(relay_address)` immediately after their inner `try/finally` (which confirms PMU output OFF) completes on the EOC/EOD success path, with its own `event_log` entry ("Relay N deactivated -- charge/discharge complete"). Every failure/cancellation path is unaffected -- those already force-open every relay via `safety.emergency_stop()`/`safe_cancel_shutdown()`'s `relay_matrix.open_all()`.

**Verified:** mocked smoke test asserts `relay.open(relay_address)` is called exactly once on a successful EOC/EOD run; a separate forced-overcurrent test confirms `relay.open()` (singular) is NOT called on the abort path (only `relay.open_all()`, via `emergency_stop()`, as before) -- no double-handling introduced.

### Bug 2 (confirmed, fixed): discharge SMU compliance voltage was set to the EOD cutoff, not a ceiling

**Finding (the more serious of the two):** `DischargeSequence.run()` called `self.smu.set_discharge_mode(current_a=current_a, voltage_limit_v=cutoff_v)` -- passing the low EOD cutoff/safety floor (~3.0 V) as the SMU's compliance `voltage_limit`. Confirmed directly against `nidcpower`'s real driver (not assumed): the default `compliance_limit_symmetry` is `SYMMETRIC`, meaning a `DC_CURRENT` session's `voltage_limit` bounds the terminal voltage to **+/-voltage_limit**, not a one-sided floor. A real battery starts discharge near its `voltage_max_v` (e.g. 4.2 V for HUB/SB) -- well outside a +/-3.0 V compliance window. Had this shipped unmodified, the SMU would have sat in voltage compliance (unable to actually sink the commanded discharge current) for virtually the entire discharge, only able to sink freely once voltage happened to fall inside +/-3.0 V -- by which point EOD (`v <= cutoff_v`) would already have triggered on the same sample. **This would have silently invalidated every real CC discharge test** -- the SMU would never have actually performed constant-current discharge as commanded.

This defect was inherited unchanged from the harvested `DischargeCycle.run()` (same `voltage_limit_v=cutoff_v` call), which could never have exposed it, since `set_discharge_mode()` was a no-op stub until this session's predecessor implemented it for real. The no-load SMU Functional Validation (Section 32/36) also could not have caught it -- no-load validation never establishes a nonzero starting terminal voltage, so the compliance mismatch never manifests without a real (or realistically modeled) battery attached. Every mocked smoke test run so far also missed it, since mocking `smu.measure()`'s return value bypasses real compliance behavior entirely. Found only by reasoning through NI-DCPower's actual compliance semantics and confirming the default symmetry mode against the real driver.

**Fix:** `DischargeSequence.run()` now passes `battery_cfg["voltage_max_v"]` as the SMU compliance ceiling (mirroring how `set_charge_mode()`'s `voltage_limit_v` is already the CV ceiling, i.e. the same kind of bound, not a floor) -- a new local `compliance_voltage_v`, kept explicitly distinct from `cutoff_v` (still used, unchanged, only for the EOD-detection comparison and as the input to the target/floor clamp). `hardware/smu.py::SMU.set_discharge_mode()`'s and `_configure_current_source()`'s docstrings (written in the prior session with the incorrect "safety-floor compliance limit" characterization) were corrected to state the real requirement plainly, so a future reader/implementer doesn't reintroduce the same conflation.

**Verified:** mocked smoke test asserts `smu.set_discharge_mode()` is called with `voltage_limit_v == battery_cfg["voltage_max_v"]`, not `cutoff_v`; the compliance-window arithmetic itself (`+/-voltage_max_v` contains the real battery's full discharge range, `+/-cutoff_v` does not) was confirmed directly against `nidcpower`'s real `simulate=True` driver, not assumed.

---

### Safety review (Phase 3) -- answers

1. **Can hardware remain energized unintentionally?** No PMU-energized case found (every exit path -- success, timeout, safety violation, cancellation, unexpected error -- ends in a verified `emergency_output_off()`, either the sequence's own `finally` or `run_guarded()`'s `safety.emergency_stop()`/`safe_cancel_shutdown()`, both idempotent-safe to call twice). The relay-left-closed gap (Bug 1) was real but is not "energized" in the PMU-output sense -- the SMU output was already confirmed off; the relay simply stayed connected to a de-energized output. Fixed regardless, since it violates the isolation principle.
2. **Can a relay remain selected after failure?** No -- every failure/cancellation path already force-opens every relay via `open_all()`. (It *could* remain selected after **success**, until Bug 1's fix.)
3. **Can PSU output remain enabled after failure?** No confirmed case -- `emergency_output_off()` is called on every abnormal exit, and its own internal READBACK+VERIFY means a `False` return is loudly logged CRITICAL rather than silently assumed safe.
4. **Is shutdown behavior consistent?** Yes, and redundantly so by design -- both `ChargeSequence`/`DischargeSequence`'s own local `finally` and `run_guarded()`'s exception-branch `safety.emergency_stop()` independently call `emergency_output_off()` on any abnormal exit (the same accepted double-call pattern already present in legacy `ChargeCycle`/`DischargeCycle` + `BatteryTestSequence`).
5. **Hidden failure paths?** One found and fixed (Bug 2) -- a "successful-looking" failure mode where the code runs without raising any exception, but the underlying electrical behavior would have been wrong (SMU in compliance, not truly doing CC discharge). This is the most dangerous class of bug in this kind of system: it produces plausible logs and a `PASS` result while not doing what it claims.

### Traceability review (Phase 4) -- confirmed working, no gaps found

`event_log`: full traceability sequence (Run started -> Operation selected -> Battery selected -> capacity -> group -> position -> configuration snapshot -> hardware assignment -> per-instrument "in use" messages -> operator confirmation) confirmed to complete entirely before `sequence.run()` is invoked (i.e. before the first relay close), identical in ordering to `_run_monitor_battery()`. `run_summary`: battery-config snapshot (`battery_type`/`battery_voltage_max_v`/`battery_voltage_min_v`/`battery_charge_current_limit_a`/`battery_discharge_current_limit_a`/`capacity_ah`) and hardware-identity snapshot (`smu_*`/`dmm_*`/`daq_*`/`relay_matrix_*`) both populated via `start_run_summary()` before hardware activation; `finish_run_summary(stop_reason=..., result=...)` confirmed correct for both the success path (`COMPLETED`/`PASS`, via `complete()`) and the safety-abort path (`SAFETY_VIOLATION`/`FAIL`, via `run_guarded()`). `measurements`: `record_measurement()` calls include `test_type`/`channel`/`relay`/`phase_detail`/`voltage_v`/`current_a`/`temp_c` plus `smu_measured_v`/`smu_measured_i`/`dmm_measured_v` every sample -- confirmed schema-compatible by successful real (non-mocked) `DataStorage` writes during validation, not assumed. `station_state`: `record_execution_state()` called on entry (`"ACTIVE"`) and on every terminal outcome via `run_guarded()`/`complete()`. No missing traceability found.

### SMU review (Phase 5) -- see Bug 2 above for the compliance-polarity finding

Beyond Bug 2, `set_charge_mode()`/`output_enable()`/`measure()` re-confirmed correct: NI-DCPower usage matches the documented COMMAND->READBACK->VERIFY pattern, `output_enable()`'s `session.initiate()` correctly left open (not scoped to a `with` block) for repeated `measure()` calls, `output_disable()`'s new `session.abort()` call correctly precedes `output_enabled = False` and is safely swallowed when nothing was initiated. Charge/discharge polarity confirmed correct (`current_a` positive for charge, negated for discharge -- verified against `nidcpower`'s real driver, both directions measured correctly in Section 36's original validation). Weakness identified (not a bug, a documentation/config gap): `SMU.connect()` still does not pass `driver_setup` when simulating, so simulate-mode testing keeps hitting an arbitrary (and possibly unipolar) default model -- unchanged from Section 36, still not fixed, still low priority.

### New finding: PRIMARY_SMU's real current rating may not cover BATTERY_CONFIGS' commanded currents

**Not a code bug -- a hardware/configuration-level risk surfaced by this review, requiring a wiring/hardware decision, not a silent code fix.** `config/devices.py::BATTERY_GROUPS["A"]["smu"]` is `"PRIMARY_SMU"` (`PXI_SLOTS[5]`, model `PXIe-4141`). Confirmed directly against `nidcpower`'s real simulated model data (not assumed): a simulated PXIe-4141 session rejects any `current_level_range` above 100 mA (`Maximum Value: 100.0e-3`). Compared against `BATTERY_CONFIGS`:

| Battery | `max_charge_current_a` | `max_discharge_current_a` | Within PXIe-4141's 100 mA limit? |
|---|---|---|---|
| HUB | 0.525 A | 1.05 A | **No -- both exceed it (5.25x / 10.5x over)** |
| SB | 0.08 A | 0.16 A | Charge: yes. Discharge: **no (1.6x over)** |

If this is accurate for the real (not just simulated) PXIe-4141 hardware, `_configure_current_source()`'s `current_level_range = abs(current_a)` line would raise `SMUError` immediately for every real combination except SB charging, the moment `ChargeSequence`/`DischargeSequence` are run against Group A's actual assigned SMU. `docs/TODO.md` already tracks "Multi-SMU/multi-DAQ channel assignment... not yet assigned to any battery channel" as open work (`HIGH_POWER_SMU`/PXIe-4139 and `AUX_SMU_1`/`AUX_SMU_2`/PXI-4130 are all configured but unassigned) -- this finding sharpens that existing gap into a concrete, quantified blocker for real hardware use specifically, not a generic scaling task. **Not fixed here** -- reassigning `BATTERY_GROUPS["A"]["smu"]` is a physical wiring/capacity decision requiring a real datasheet check against the actual installed hardware, not something to silently change in config without that confirmation. Flagged as the top blocker before any real hardware validation of `ChargeSequence`/`DischargeSequence`.

### Verification performed this review

`py_compile` clean on all touched files (`hardware/smu.py`, `test_control/charge_sequence.py`, `test_control/discharge_sequence.py`, `test.py`). Mocked end-to-end smoke tests re-run after both fixes: `ChargeSequence`/`DischargeSequence` happy paths (EOC/EOD reached, `relay.open()` confirmed called once, `run_summary` `COMPLETED`/`PASS`); forced-overcurrent safety-abort path (`SafetyViolationError` raised, `relay.open_all()` confirmed called, singular `relay.open()` confirmed NOT called, `run_summary` `SAFETY_VIOLATION`/`FAIL`). Compliance-window arithmetic and default `compliance_limit_symmetry` confirmed directly against `nidcpower`'s real driver (`simulate=True`), not assumed from documentation memory.

---

## 38. Battery Group Assignment Architecture -- Review and Recommendations

Reviewed `BATTERY_GROUPS`, `BATTERY_CHANNELS`, `BATTERY_CONFIGS`, `hardware_for_group()`, and the current A-D assignments, per this review's Phase 7. No redesign performed or recommended -- the existing architecture (groups as relay-routing sections, `hardware_for_group()` as the single resolver, `resolve_group_position()`/`group_for_position()` as the group<->global-position translation) is sound and should be extended, not replaced.

**Concrete gap found: `BATTERY_CHANNELS` only covers global positions 1-8.** Its dict comprehension is hardcoded `for i in range(1, 9)`, independent of `BATTERY_GROUPS`' `position_start`/`position_end` ranges (Group B alone claims positions 9-16). If Group B were enabled today without first extending `BATTERY_CHANNELS`, `resolve_group_position("B", n)` would correctly compute a global position (e.g. 11), but `BATTERY_CHANNELS.get(11)` would return `None` -- already handled gracefully (`test.py` checks for this and aborts with `[FAIL]`, never a crash), but it means Group B cannot actually be used yet even if `enabled` were flipped to `True`.

**Sharper, previously-undocumented risk found: naively extending `BATTERY_CHANNELS`' existing per-position DAQ-channel formula to Group B would collide with Group A on the shared `MAIN_DAQ`.** `BATTERY_CHANNELS[i]`'s `daq_voltage_ch`/`daq_current_ch`/`daq_ntc_ch` are computed as `Dev1/ai{i-1}` / `ai{i+7}` / `ai{i+15}` -- for positions 1-8 this maps to `ai0-7`/`ai8-15`/`ai16-23` (24 channels on `MAIN_DAQ`). `BATTERY_GROUPS["B"]["daq"]` is currently `"MAIN_DAQ"` (the same device as Group A) -- extending the *same formula* to positions 9-16 would compute `ai8-15`/`ai16-23`/`ai24-31`, directly **overlapping Group A's current and NTC channel ranges on the identical physical DAQ**. This is silent and easy to miss (no error until real channel data from two "different" positions turns out to be reading the same physical wire).

**Recommendation (extend existing architecture, already partially present):** `config/devices.py::PXI_SLOTS` already has commented-out entries for `EXPANSION_DAQ` (PXIe-6368, slot 17) and `PRECISION_DAQ` (PXIe-6365, slot 18) -- hardware anticipated for exactly this scaling step but not yet installed/enabled. When Group B is wired for real:
1. Enable `EXPANSION_DAQ` in `PXI_SLOTS` (uncomment, confirm real installation).
2. Set `BATTERY_GROUPS["B"]["daq"] = "EXPANSION_DAQ"` instead of `"MAIN_DAQ"` -- giving Group B its own physical channel space, not a shared/overlapping one.
3. Extend `BATTERY_CHANNELS` for positions 9-16 using the same per-position formula shape (`ai{n-1}`/`ai{n+7}`/`ai{n+15}`) but with `n` re-based to 1-8 *within* Group B (i.e. `position_in_group`, not the raw global position `i`) -- so Group B's channels are `ai0-7`/`ai8-15`/`ai16-23` on `EXPANSION_DAQ`, mirroring Group A's layout on its own device rather than continuing the global numbering onto a shared one.
4. Do the same for Groups C/D with `PRECISION_DAQ` (or a further additional DAQ) once real relay matrices/SMUs exist for them -- `relay_matrix`/`smu`/`dmm`/`daq` are already `None` placeholders for both, so this is additive, not a rename.

This keeps `hardware_for_group()`'s return shape, `resolve_group_position()`, and every caller (`test.py`, `ChargeSequence`/`DischargeSequence`/`MonitorBatterySequence`) completely unchanged -- only `PXI_SLOTS`/`BATTERY_GROUPS`/`BATTERY_CHANNELS` data grows, exactly matching this project's established "config is the single source of truth, extend the data not the code" pattern.

**Other recommendations (lower priority, no urgent action needed):**
- **Group scalability:** the `hardware_for_group()`/`BATTERY_GROUPS` shape already scales cleanly to N groups with zero code changes -- the only real work is the DAQ-channel-collision point above, plus confirming each new group's SMU has adequate current capacity for `BATTERY_CONFIGS` (see this session's PRIMARY_SMU finding -- this should be checked for every group's assigned SMU as it's wired, not just Group A after the fact).
- **Battery assignment workflow:** `_select_battery_type()`/`_select_battery_group()`/`_select_battery_position()` are already clean, explicit, and consistently reused by every workflow (Monitor/Monitor Scan/Charge/Discharge) -- no change needed. One minor usability gap: `_select_battery_group()` shows "(no relay matrix installed yet)" for a disabled group but doesn't distinguish *why* a group might be unusable once `enabled=True` but a specific role (e.g. `smu`) is still `None` (Group B today: `relay_matrix` is real, `smu` is `None`) -- `_missing_hardware_roles()` already catches this correctly at confirmation time with a clear `[FAIL]` message, so this is a display polish opportunity, not a gap in the safety-relevant path.
- **Station usability:** no change recommended -- the confirmation screen already shows resolved hardware per role, and a missing role aborts before any hardware activation.
- **Future multi-group execution (running Group A and Group B concurrently):** not yet a concern -- `HardwareManager`/`ChargeSequence`/`DischargeSequence` are single-group/single-channel per invocation today, and nothing in this review found an assumption that would block a future operator from running two groups' sequences in separate processes/invocations, since each resolves its own hardware via `hardware_for_group()` independently. True concurrent multi-group execution (one process, multiple simultaneous sequences) is a larger future design question (thread-safety of `DataStorage`/shared `run_id`, etc.) -- out of scope for this review, not identified as blocking anything planned now.
- **Configuration consistency:** `BATTERY_GROUPS`' comment block already documents the `None`-means-unassigned convention well; the one gap (the DAQ-channel-collision risk above) is now documented here and in `docs/TODO.md`.

---

## 39. Battery Group Test Configuration Architecture

**SUPERSEDED IN PART by Section 40.** This section's "Resolving the battery-type-inference tension" subsection below describes battery type as operator-selected-and-cross-checked. That has since been corrected: battery type is no longer operator input at all, in any workflow -- it is read directly from the group. Section 40 is authoritative on this point; the rest of this section (the conceptual distinction between `BATTERY_CONFIGS` and `test_setpoints`, the SMU capability data, the validation pipeline's Stage 2/3 logic) is unchanged and still accurate. Kept here, not rewritten, as a record of the intermediate design and why it changed.

**Objective:** formalize each `BATTERY_GROUPS` entry into a complete, self-contained operational test definition -- one place defines battery type, hardware assignment, and test configuration, without a parallel config system.

### The conceptual distinction this section formalizes

`BATTERY_CONFIGS[type]` is, and remains, **battery safety limits** -- absolute ceilings/floors describing what the battery can tolerate, used only for enforcement (`SafetyMonitor`) and validation. It has never been, and must never become, a source of *commanded setpoints*. Before this session, `ChargeSequence`/`DischargeSequence` violated this distinction in practice: they read `battery_cfg["max_charge_current_a"]`/`voltage_max_v` etc. directly as the commanded PSU setpoint, conflating "the most this battery can take" with "what we command it to." A group's `test_setpoints` (new, below) is the **chosen operating point** for that group's protocol -- which may legitimately sit well below the battery's own limit (a conservative/slow-rate recipe), and is never required to equal it.

### Resolving the battery-type-inference tension

This project has a standing, safety-motivated rule: battery type is always an explicit operator choice, never inferred from group/position/channel/relay (`test.py::_select_battery_type()`, restated in Section 30). Adding `battery_type` to `BATTERY_GROUPS` could easily have violated this. It does not, by design: `BATTERY_GROUPS[group]["battery_type"]` is a **declaration** of which battery that group/station is wired and qualified to test -- not a substitute for selection. The operator still always explicitly picks a battery type; `utils/validators.py::validate_group_test_config()` then cross-checks the selection against the group's declaration and raises `GroupConfigurationError` on a mismatch. Selection remains mandatory; a wrong pick is caught, never silently resolved.

### The new structure (additive, no new file)

```python
BATTERY_GROUPS = {
    "A": {
        "relay_matrix": "MATRIX_NUMATO_201", "position_start": 1, "position_end": 8,
        "enabled": True, "smu": "PRIMARY_SMU", "dmm": "MAIN_DMM", "daq": "MAIN_DAQ",
        "battery_type": "SB",                 # declaration, not inference (see above)
        "test_setpoints": {                   # the chosen recipe, not a limit
            "charge_current_a": 0.05, "charge_voltage_v": 4.2,
            "discharge_current_a": 0.08, "discharge_cutoff_v": 3.0,
        },
    },
    # B/C/D: "battery_type": None, "test_setpoints": None -- not yet configured,
    # same "None = unassigned" convention already used for hardware roles.
}
```

`config/devices.py::group_test_config(group)` -- new, pure accessor (mirrors `hardware_for_group()`'s shape) returning `{"battery_type", "test_setpoints"}`. It never validates; it just reads.

**Hardware capability data, also new and additive:** `PXI_SLOTS[...]["max_current_a"]` on every SMU entry, threaded through `SMU_ASSIGNMENTS`'s existing per-field reshape (a real gap found and fixed during implementation -- see "Implementation finding" below). Confirmed via `nidcpower`'s own simulated model data (the same method used in Section 37, not assumed from memory): `PRIMARY_SMU`/PXIe-4141 = 0.1 A, `HIGH_POWER_SMU`/PXIe-4139 = 3.0 A, `AUX_SMU_1`/`AUX_SMU_2`/PXI-4130 = 1.0 A (all per-channel current_level_range ceilings).

**Why Group A is declared for SB, not HUB:** `PRIMARY_SMU`'s 0.1 A cap is below HUB's own limits (0.525/1.05 A) entirely, and even below SB's own discharge limit (0.16 A) -- so Group A's `test_setpoints` were deliberately chosen as a conservative recipe (0.05 A charge / 0.08 A discharge) that fits inside PRIMARY_SMU's real capability while staying under SB's limits, rather than commanding SB's own max. This makes Group A a fully valid, three-stage-validated configuration today; HUB requires reassigning Group A's `smu` to a higher-current card first (a wiring decision, not made here -- see `docs/TODO.md`).

### Validation architecture (Phase 3)

`utils/validators.py::validate_group_test_config(group, battery_type) -> dict` -- the pipeline, run by `test.py::_run_charge_or_discharge()` immediately after `hardware_for_group()`'s missing-role check and before `HardwareManager` is constructed (no relay, no PSU touched on any failure):

```
Group Configuration  ->  Battery Limits Validation  ->  Hardware Capability Validation  ->  Execution
```

- **Stage 1 (Group Configuration):** group exists; `relay_matrix`/`smu`/`dmm` all resolve (reuses `hardware_for_group()`); `battery_type` is declared and matches the operator's selection; `test_setpoints` is present with all four required keys. Raises `GroupConfigurationError`.
- **Stage 2 (Battery Limits Validation):** each setpoint compared against `BATTERY_CONFIGS[battery_type]` -- `charge_current_a <= max_charge_current_a`, `charge_voltage_v <= voltage_max_v`, `discharge_current_a <= max_discharge_current_a`, `discharge_cutoff_v >= voltage_min_v` (the floor -- see Section 30). Raises `ConfigurationError`, never silently clamps.
- **Stage 3 (Hardware Capability Validation):** `charge_current_a`/`discharge_current_a` compared against the assigned SMU's `max_current_a` (skipped, not failed, if that field is absent -- a card without capability data is not blocking, matching this project's "unconfirmed, not unsafe" convention elsewhere). Raises `HardwareConfigurationError`.

Returns the validated `test_setpoints` dict, threaded unchanged into `ChargeSequence.run(battery_cfg=..., test_setpoints=..., ...)` / `DischargeSequence.run(...)`.

### Error handling (Phase 4)

**Exception hierarchy** -- all three new exceptions subclass the existing `ValidationError` (itself a `NIPXIError`), the same pattern `DeviceConfigError` already established -- no parallel hierarchy:
- `GroupConfigurationError` -- missing/mismatched group definition.
- `ConfigurationError` -- setpoint exceeds the battery's own limit.
- `HardwareConfigurationError` -- setpoint exceeds the assigned hardware's capability.

**Validation flow:** all three stages run inside one `try` in `test.py`, before `HardwareManager(...)` is even constructed -- fail early, fail loud, by construction (there is no hardware object yet to touch). **Logging behavior:** the validator itself does not log (it's a pure function -- raise or return); `test.py` prints `f"[FAIL] {type(e).__name__}: {e}"` and returns immediately, matching every other pre-flight abort in this codebase (missing hardware role, `HardwareInitError`, etc.). **Operator-facing messages:** each raised exception's message names the exact group, the exact field, the exact configured value, and the exact limit/capability it exceeds (e.g. `"Group 'A': configured discharge_current_a (0.150 A) exceeds PRIMARY_SMU's rated capability (0.100 A)."`) -- never a generic "invalid configuration."

### Implementation finding: a real propagation gap, caught by testing the validator, not assumed

While wiring Stage 3, `hw["smu_cfg"]["max_current_a"]` came back `None` even though `PXI_SLOTS[5]["max_current_a"]` was set to `0.1`. Root cause: `SMU_ASSIGNMENTS` (what `hardware_for_group()` actually returns) is built by explicitly re-shaping each `PXI_SLOTS` entry field-by-field (`{"type": ..., "slot": cfg["slot"], "resource": cfg["resource"], ...}`), not by passing the dict through -- so a new field added to `PXI_SLOTS` silently does not appear in `SMU_ASSIGNMENTS`/`DAQ_CONFIGS`/`DMM_CONFIGS` unless that comprehension is also updated. Fixed by adding `"max_current_a": cfg.get("max_current_a")` to `SMU_ASSIGNMENTS`'s comprehension. **This is a structural trap worth remembering:** any future field added to a `PXI_SLOTS` entry needs a matching edit in whichever of the three derived-dict comprehensions applies, or it silently vanishes downstream with no error -- confirmed the hard way here (`validate_group_test_config()`'s Stage 3 test initially passed when it should have failed, because the capability data it needed wasn't actually there).

### Verification

Direct calls to `validate_group_test_config()` confirmed all three stages independently reachable and correctly ordered: Group A + SB passes; Group A + HUB raises `GroupConfigurationError` (mismatch); Group B raises `GroupConfigurationError` (missing hardware role); an unknown group raises `GroupConfigurationError`; a setpoint exceeding SB's own limit raises `ConfigurationError`; a setpoint within the battery limit but exceeding `PRIMARY_SMU`'s capability raises `HardwareConfigurationError` (only after the `SMU_ASSIGNMENTS` propagation fix above). Mocked end-to-end smoke tests re-run for both `ChargeSequence`/`DischargeSequence` with the new `test_setpoints` parameter -- `set_charge_mode()`/`set_discharge_mode()` confirmed called with the group's setpoint values (not `battery_cfg`'s), `relay.open()` confirmed called once on success, matching Section 37's already-established fix.

### Multi-group scalability assessment (Phase 5)

Adding Group B/C/D as real, usable configurations now requires **only data** -- populate `battery_type`/`test_setpoints` alongside the hardware roles already anticipated -- zero code changes to `hardware_for_group()`, `resolve_group_position()`, `validate_group_test_config()`, or either sequence class. The DAQ-channel-collision risk (Section 38) is unrelated to and unaffected by this change. Future DAQ integration is likewise unaffected -- `test_setpoints` never touches DAQ. Operator workflow gains one new possible abort (`GroupConfigurationError` on a battery-type/group mismatch) and a clearer confirmation screen (setpoints now shown as "commanded", distinct from the battery's own limits) -- no regression to Monitor Battery/Monitor Battery Scan, which are untouched by this section's changes.

---

## 40. Architectural Correction: Battery Type Is Never Operator Input

**Corrects Section 39's "Resolving the battery-type-inference tension" subsection.** That design let the operator still explicitly select a battery type, with the group's own declaration used only as a cross-check (raising `GroupConfigurationError` on a mismatch). This has been corrected: **battery type is not, and must never become, operator input, in any workflow.** It is engineering-configured entirely within `config/devices.py::BATTERY_GROUPS[group]["battery_type"]`, read directly, with no operator prompt and no cross-check to perform (there is nothing left to cross-check against).

### The corrected model

- **`BATTERY_CONFIGS[type]`** -- battery characteristics and safety limits (`max_charge_current_a`, `max_discharge_current_a`, `voltage_max_v`, `voltage_min_v`, `max_temp_c`, `nominal_voltage_v`, `capacity_ah`). Defines what the battery *allows*. Unchanged by this correction.
- **`BATTERY_GROUPS[group]`** -- the complete operational test definition: `relay_matrix`/`smu`/`dmm`/`daq` (hardware), `position_start`/`position_end` (positions), `battery_type` (which battery this group is engineering-configured for), `test_setpoints` (`charge_current_a`/`charge_voltage_v`/`discharge_current_a`/`discharge_cutoff_v` -- the chosen recipe). Defines *how the test will actually run*.
- **Operator responsibility: select Group. Only.** Battery type, charge/discharge current, charge voltage, and cutoff voltage are all engineering-controlled settings the operator never chooses at runtime -- they come from whichever group was selected.

### Why this is not the same as the previous "declaration + cross-check" design

The previous design still asked the operator "which battery?" -- just with a safety net catching a wrong answer. The corrected model removes the question entirely: there is no battery-type prompt anywhere in the real execution workflows (Monitor Battery, Monitor Battery Scan, Charge Battery, Discharge Battery). This is a stronger form of "config/devices.py is the single source of truth" than the prior design achieved -- battery type genuinely has exactly one place it can come from, with no runtime input path that could diverge from it, rather than two paths (operator input, group declaration) kept in sync by a validation check.

### Implementation

- **Removed:** `test.py::_select_battery_type()` -- deleted entirely (confirmed unused by any remaining caller before removal, not just unreferenced by convention).
- **`test.py::_select_battery_group()`** is now explicitly documented as the *only* selection prompt for any battery workflow.
- **`_run_monitor_battery()`**: order changed from (select battery type -> select group -> select position) to (select group -> select position -> resolve hardware -> **derive battery type from `dev_cfg.group_test_config(group)["battery_type"]`**, aborting with a clear `[FAIL]` before any hardware activation if the group has none configured).
- **`_run_monitor_battery_scan()`**: same reordering.
- **`_run_charge_or_discharge()`** (Charge/Discharge Battery): battery type is now returned by `validate_group_test_config(group)` itself (see below) rather than resolved separately before calling it.
- **`utils/validators.py::validate_group_test_config(group)`** -- signature changed from `(group, battery_type)` to `(group)`. Stage 1 no longer takes or checks an operator-supplied battery type; it reads `BATTERY_GROUPS[group]["battery_type"]` directly and raises `GroupConfigurationError` only if that's `None` (group not yet configured). Return value changed from `test_setpoints` alone to `{"battery_type": ..., "test_setpoints": ...}`, since callers now need both from this single call. Stages 2 (Battery Limits) and 3 (Hardware Capability) are otherwise unchanged -- they always compared setpoints against `BATTERY_CONFIGS[battery_type]`/the SMU's capability using whatever `battery_type` was in scope, and that value is simply sourced differently now.
- **`_confirm_operation()`**: signature unchanged (still displays `battery_type`/`battery_cfg`) -- only the label changed, to "Battery Type (engineering-configured for this group)", so the operator sees what will run without it implying a choice they made.

### What was deliberately NOT changed

- **`test.py::_select_safety_simulation_battery()`** (used only by the Safety Monitor Simulator, `test_safety_monitor()`) still lets a developer pick a battery type to preview `SafetyMonitor`'s behavior against. This is a hardware-free, database-free walkthrough/exploration tool for comparing behavior across battery types side by side -- not a real execution workflow, and not something a real operator uses to run a test. Changing it to derive from a group would defeat its purpose (seeing how the simulator behaves for HUB vs. SB in the same session). Left untouched, deliberately, not overlooked.
- `BATTERY_CONFIGS` itself -- untouched, exactly as intended.
- The three-stage validation pipeline's Stage 2/3 logic -- unchanged, only Stage 1's source of `battery_type` changed.

### Verification

Direct calls confirm `validate_group_test_config('A')` returns `{"battery_type": "SB", "test_setpoints": {...}}` with no parameter beyond `group`; Group B/an unknown group both still raise `GroupConfigurationError` at the same point as before. Scripted smoke tests (mocked `input()`, declining the confirmation screen before any hardware touch) confirm all three real workflows -- Monitor Battery, Monitor Battery Scan, Charge Battery -- now prompt for Group and Position only, never battery type, and the confirmation screen correctly displays the group-derived battery type and (for Charge/Discharge) the commanded setpoints. `py_compile` clean; no remaining reference to `_select_battery_type` anywhere in `test.py`.

---

## 41. Simulator & Reference-Blueprint Reconciliation + Pre-Hardware-Validation Readiness

Performed immediately before the Real Hardware Validation milestone, on the explicit finding that the Safety Monitor Simulator had drifted from the real implementation across the last several sessions of real architecture work. "Simulator drift from the real architecture is not acceptable" -- this section both fixes the drift found and establishes that this class of check must happen before hardware validation, not be discovered during it.

### Drift found and corrected

**1. Setpoint source.** `test.py::_charge_phase_steps()`/`_discharge_phase_steps()` derived their simulated commanded voltage/current from `battery_cfg["voltage_max_v"]`/`max_charge_current_a`/`max_discharge_current_a` -- **the exact limit-as-setpoint conflation bug that was found and fixed in the real `ChargeSequence`/`DischargeSequence` two sessions ago** (Section 37 Bug context). The simulator had continued modeling the *pre-fix* behavior the whole time, since nothing had gone back to reconcile it. Fixed: both functions now take `test_setpoints` (a `BATTERY_GROUPS[group]["test_setpoints"]` entry) for the commanded value; `battery_cfg` is used only where the real sequences use it -- the discharge safety floor and `max_temp_c` in `_discharge_phase_steps()`, nowhere at all in `_charge_phase_steps()` (which no longer takes `battery_cfg` as a parameter, matching `ChargeSequence.run()` exactly).

**2. Battery-type selection model.** `_select_safety_simulation_battery()` let the operator pick a battery type directly from `BATTERY_CONFIGS` -- but no real workflow does this anymore (Section 40). Replaced with `_select_safety_simulation_group()`, which lists only groups that have both `battery_type` and `test_setpoints` configured (i.e. groups that could actually run a real workflow today) and derives both via `group_test_config()`, exactly mirroring `test.py::_run_charge_or_discharge()`. Group A/SB is the only real candidate today -- by design, the simulator can no longer simulate a configuration that couldn't exist in practice.

**3. Stale status claims.** `_charge_phase_steps()`/`_discharge_phase_steps()`'s docstrings said *"Simulated INTENDED operational sequence for the **not-yet-implemented** ... workflow"* and referenced legacy `ChargeCycle.run(battery_cfg=...)`/`DischargeCycle.run(battery_cfg=...)` -- both wrong (Charge/Discharge are implemented, and the real classes are `ChargeSequence`/`DischargeSequence`). Corrected to describe the real, current implementation. The module-level comment introducing the simulator was corrected the same way (Monitor/Charge/Discharge implemented in software; only Cycle Battery remains a genuine forward-looking blueprint).

**4. A second, separately-discovered instance of the same drift class:** `test.py::test_ui_preview()` (the "UI Test" menu) still lumped "Charge/Discharge/Cycle Battery screens" together as a single "not yet implemented" option. Charge and Discharge have been implemented for two sessions. Added `_demo_charge_battery_frame()`/`_demo_discharge_battery_frame()` (mirroring `_demo_monitor_battery_frame()`'s existing pattern -- real `ExecutionFrame`s with static demo data, rendered through the real `render_execution_frame()`, no hardware/database) and split the menu into separate Charge/Discharge (now implemented) and Cycle (still correctly "not yet implemented," since `CycleSequence` genuinely doesn't exist) entries.

**5. A stale inline comment**, unrelated to the simulator: `test.py::test_configuration()`'s cross-check comment referenced only legacy `DischargeCycle.run()` for the target/floor clamp; corrected to also name `DischargeSequence.run()` (the real implementation) and the simulator's own now-reconciled `_discharge_phase_steps()`.

### Verification

Scripted smoke tests (mocked `input()`, clicking through every step) confirm: Charge Battery walkthrough for Group A displays `Configure PSU limits (V=4.20 V, I_limit=0.050 A)` -- Group A's real `test_setpoints`, not SB's `max_charge_current_a` (0.08 A); Discharge Battery walkthrough displays `I_discharge=0.080 A sink` -- Group A's real discharge setpoint; Cycle Battery walkthrough correctly aborts at the injected overtemperature fault (`50.0 C > 45.0 C`, SB's real `max_temp_c`); the "Skip" fallback still exercises the global `Settings.CHARGE_VOLTAGE_V`/`CHARGE_CURRENT_A` constants unchanged. UI Test's new Charge/Discharge demo screens render correctly via the real `render_execution_frame()`. `py_compile` clean; no remaining reference to `_select_safety_simulation_battery`, `ChargeCycle.run(battery_cfg`, or `DischargeCycle.run(battery_cfg` anywhere in the codebase.

### Architecture consistency review (Phase 2) -- findings

Monitor Battery, Monitor Battery Scan, `ChargeSequence`, `DischargeSequence`, and the (now-reconciled) Simulator all agree on: **group ownership** (group is the only real selection, everywhere); **battery ownership** (derived from the group via `group_test_config()`, everywhere); **setpoint ownership** (`test_setpoints` for commanded values, `BATTERY_CONFIGS` for limits only, everywhere setpoints exist at all -- Monitor/Monitor Scan have none, correctly). Two intentional, documented asymmetries, not inconsistencies: the Simulator does not run the three-stage `validate_group_test_config()` pipeline (it never touches hardware, so hardware-capability validation is moot, and its candidate list is already filtered to configured groups) and does not write any traceability record (by design, stated in its own module comment since Milestone II). **Execution flow order** was already correct before this session (the simulator's step *sequence* matched the real code's operation order); only the *values* flowing through that sequence were wrong.

### Pre-hardware-validation review (Phase 3) -- other findings

No further stale assumptions, incorrect defaults, invalid configuration flows, traceability gaps, or validation gaps were found beyond the drift already documented above. `docs/TODO.md`'s remaining `[MUST]` items before real hardware use (SMU current-capability confirmation for HUB, relay/DAQ channel number confirmation, `BATTERY_CONFIGS` datasheet confirmation, physical rack validation itself) are all inherently hardware-access tasks, not software defects -- correctly out of this session's scope.

### DAQ readiness review (Phase 4)

1. **Can DAQ be integrated later without major refactoring? Yes.** Telemetry acquisition in both `ChargeSequence.run()` and `DischargeSequence.run()` is two lines per sampling iteration (`smu_reading = self.smu.measure()`; `dmm_v = self.dmm.measure_dc_voltage()`) -- swapping to `daq.read_all_batteries()` touches only those lines, not the surrounding control flow, safety checks, traceability, or shutdown logic.
2. **Are Monitor/Charge/Discharge prepared? Yes, with one gap closed this session.** `MonitorBatterySequence` already accepts no `daq` at all (DAQ was never in its constructor -- a pre-existing, separately-tracked gap, unrelated to this fix). `ChargeSequence`/`DischargeSequence`'s constructors did **not** accept a `daq` parameter at all, even though `BatteryOperationSequence` (their own base class) already supports one. Fixed: both constructors now take an optional `daq=None`, forwarded to the base class; `test.py::_run_charge_or_discharge()` now passes `daq=hw_mgr.daq` through (harmless -- neither class reads it yet). This is the minimal correction the task asked for: an interface placeholder, not a DAQ dependency.
3. **Architectural blockers? None found.** The `measurements` table and `ExecutionFrame` already have DAQ-shaped columns/fields (`daq_channel_0_raw`) from earlier work, unused by Charge/Discharge today but already present in the schema.
4. **Other placeholders adjusted?** Only the constructor fix above. Nothing else needed adjustment -- deliberately not touching `hardware/daq.py`'s stubs, not adding any DAQ call, per the explicit instruction not to introduce a DAQ dependency this session.

### Technical debt classification (Phase 5)

| Item | Classification |
|---|---|
| Simulator drift (setpoints, battery-type model, stale status claims) | **Must Fix Before Hardware Validation -- DONE this session** |
| UI Test's stale "Charge/Discharge/Cycle not implemented" claim | **Must Fix Before Hardware Validation -- DONE this session** |
| `ChargeSequence`/`DischargeSequence` missing `daq` constructor parameter | **Must Fix Before Hardware Validation -- DONE this session** (minimal placeholder only) |
| Relay/DAQ channel number confirmation, `BATTERY_CONFIGS` datasheet confirmation, PRIMARY_SMU-vs-HUB reassignment | **Must Fix Before Hardware Validation** -- but inherently requires physical access, not a software task; cannot be closed in this session |
| Physical rack validation of `ChargeSequence`/`DischargeSequence` itself | **Is** the next milestone, not debt |
| `CycleSequence` implementation | **Can Wait Until After Hardware Validation** -- explicitly deferred this session; low complexity but should follow a proven hardware result, not precede it |
| `ProtoTestSequence` migration onto `BatteryOperationSequence` | **Can Wait Until After Hardware Validation** -- already correctly triaged low-priority, unchanged |
| Legacy `ChargeCycle`/`DischargeCycle`/`BatteryTestSequence`/`TestExecutor` retirement | **Can Wait Until After Hardware Validation** -- retire only once the new sequences are hardware-proven |
| `hardware/simulated.py` wiring into `HardwareManager` | **Can Wait Until Production Runtime** |
| DAQ integration, NTC integration | **Can Wait Until Production Runtime** (or later) -- explicit, standing decisions, unaffected by this session |
| `main.py` replacement / continuous runtime | **Can Wait Until Production Runtime** -- explicitly out of scope |

### Milestone readiness decision (Phase 7)

**The software architecture is ready to leave the implementation phase and enter the Real Hardware Validation milestone.** Reasoning: every workflow (`Monitor`, `Monitor Scan`, `Charge`, `Discharge`) and the development reference blueprint (the Simulator) now agree on group ownership, battery ownership, setpoint ownership, validation flow, traceability flow, and execution flow -- verified by direct testing this session, not assumed. The two real defects found in the last review (relay-not-opened-on-success, discharge compliance-voltage) were already fixed and verified before this session began; this session found and fixed the simulator/UI-preview drift and closed the one missing DAQ-readiness interface gap. No further software-only blocker was found.

**Blockers remaining (all hardware-access tasks, not software defects):**
- Confirm `PRIMARY_SMU`'s real current rating against the physical PXIe-4141's datasheet (Group A is currently declared for SB specifically because of this).
- Confirm relay channel numbers and DAQ channel aliases against real NI-MAX wiring.
- Confirm `BATTERY_CONFIGS`' HUB/SB voltage/current/temperature limits against the real BLOSS Hub/SB datasheet (currently `# unconfirmed placeholder`).
- The physical rack validation run itself.

---

## 42. Pre-Hardware-Validation MUST-FIX Closure

Performed in direct response to a pre-hardware-validation architecture FAQ
review (`docs/FAQ.md`, committed separately) that inspected the codebase
question-by-question and flagged several RED (not handled) and YELLOW
(partially handled) findings. This session closed the four highest-priority
items that review identified, all verified via mocked regression tests (no
physical hardware access performed or required for this closure work).

### 1. Reverse Polarity Protection

Closes FAQ Section 10's RED findings ("no reverse-polarity detection or
classification anywhere," "no pre-output-enable voltage sanity check" --
previously the single highest-priority gap the FAQ review identified, given
batteries were about to be connected for real).

- New `Settings.REVERSE_POLARITY_VOLTAGE_THRESHOLD_V = -0.5` V
  (`config/settings.py`, placed immediately after
  `ZERO_CURRENT_THRESHOLD_A`), with a comment explaining why the threshold
  sits below 0.0 V rather than at it: a small negative reading can occur
  from ordinary ADC/DMM offset noise on a near-zero (deeply discharged or
  disconnected) cell, so the threshold must sit safely below that noise
  floor to avoid false-tripping on a merely-discharged-but-intact cell.
- New `ReversePolarityError(SafetyViolationError)` (`utils/errors.py`) --
  deliberately a `SafetyViolationError` subclass so it is caught by
  `BatteryOperationSequence.run_guarded()`'s EXISTING `SafetyViolationError`
  branch and triggers the identical `SafetyMonitor.emergency_stop()`
  shutdown (PMU off + all relays forced open, `StopReason.SAFETY_VIOLATION`
  recorded in `run_summary`/`event_log`) -- no new shutdown path was
  introduced for this.
- New `BatteryOperationSequence._check_battery_polarity(voltage_v, *,
  channel, relay_address)` -- logs an ERROR-level event via
  `self.storage.log_event(...)` and then raises `ReversePolarityError` if
  `voltage_v <= Settings.REVERSE_POLARITY_VOLTAGE_THRESHOLD_V`.
- Both `ChargeSequence.run()` and `DischargeSequence.run()` now call, in
  this exact order immediately after `relay.close()`/
  `record_execution_state(state="ACTIVE")` and strictly BEFORE
  `set_charge_mode()`/`set_discharge_mode()`/`output_enable()`:
  `interruptible_sleep(self.s.STABILIZATION_S, token=token)` ->
  `pre_enable_v = self.dmm.measure_dc_voltage()` ->
  `self._check_battery_polarity(pre_enable_v, channel=channel,
  relay_address=relay_address)`. The SMU output is never enabled if this
  raises.

**Verification:** a mocked regression test asserts a DMM reading of -3.5 V
raises `ReversePolarityError` before `smu.set_charge_mode()`/
`output_enable()` are ever called (`not smu.set_charge_mode.called`, etc.);
a plausible positive reading proceeds normally through to a completed
charge.

**Residual, intentional scope limit (documented as YELLOW in
docs/FAQ.md):** this check answers "is it safe to enable the SMU," not
"what is physically wrong with the battery" -- a reversed cell, a
disconnected lead, a genuinely damaged/over-discharged cell, and a wiring
fault all read identically and all raise the same `ReversePolarityError`.
No attempt to disambiguate these was made this session; deferred pending
real-hardware operational experience.

### 2. Battery-Type Validation

Closes FAQ Section 5's "what happens if a group references a non-existent
battery type" finding (previously a bare, uncaught `KeyError` risk, not
reachable via any operator input today but not defensively guarded either).

- `utils/validators.py::validate_group_test_config()`'s Stage 2 (Battery
  Limits Validation) now has an explicit
  `if battery_type not in dev_cfg.BATTERY_CONFIGS: raise
  ConfigurationError(...)` check, BEFORE the
  `battery_cfg = dev_cfg.BATTERY_CONFIGS[battery_type]` lookup that used to
  be able to raise a bare `KeyError`.
- The two other code paths that read `BATTERY_CONFIGS[battery_type]`
  directly without going through `validate_group_test_config()` --
  `test.py::_run_monitor_battery()` and `_run_monitor_battery_scan()` --
  each got the identical explicit check, printed as a `[FAIL]` message in
  the same style as the pre-existing "has no battery_type configured"
  check immediately above it in both functions.

**Verification:** a mocked regression test monkeypatches a group's
`battery_type` to an unknown string and confirms `validate_group_test_config()`
now raises `ConfigurationError` (not `KeyError`).

**Residual, intentional scope limit (documented as YELLOW in
docs/FAQ.md):** the Safety Monitor Simulator's `_select_safety_simulation_group()`
and its two callers (test.py:2623, test.py:2769) still do a bare
`BATTERY_CONFIGS[cfg["battery_type"]]` lookup with no equivalent guard.
Simulator/demo-only code -- no hardware activation, no real battery, no
safety consequence -- noted, not fixed, this session.

### 3. Timeout Traceability

Closes the "`StopReason.TIMEOUT` defined but never used" finding (FAQ
Sections 3-4's timeout questions, and Section 12's technical-debt/risk
list).

- `BatteryOperationSequence.run_guarded()` now has a dedicated `except
  NIPXITimeoutError` branch, placed after the `RelayError` branch and
  before the generic `except Exception` branch, that records
  `StopReason.TIMEOUT` (not the generic `StopReason.FAILED`) in both
  `record_execution_state()` and `finish_run_summary()`. Shutdown behavior
  (`safety.emergency_stop()`) is unchanged/identical to every other fault
  path -- only the recorded stop_reason differs.

**Verification:** a mocked regression test runs a `ChargeSequence` with
`CHARGE_TIMEOUT_S=0.0` and confirms `StopReason.TIMEOUT` now appears in both
the `record_execution_state` and `finish_run_summary` mock call args
(previously would have been `FAILED`).

**Scope boundary:** applies to `ChargeSequence`/`DischargeSequence` (both
built on `BatteryOperationSequence`) only. Does NOT apply to the legacy
`charge_cycle.py`/`discharge_cycle.py`/`ChargeCycle`/`DischargeCycle`
classes, which are non-`BatteryOperationSequence` code already documented
elsewhere (Section 33) as superseded.

### 4. Database Startup Hardening

Closes FAQ Section 7's "what happens if the database is unavailable"
findings (previously: an uncaught `sqlite3.Error`/`OSError` from
`storage.open()` or `start_run_summary()` would propagate as a raw,
operator-unfriendly traceback, though hardware safety itself was never
compromised since teardown lived in an outer `finally`).

- New `test.py::_open_storage_guarded(hw_mgr=None)` -- wraps
  `DataStorage(settings=Settings)` + `.open()` in `try/except (OSError,
  sqlite3.Error)`, prints a clean `[FAIL] Database unavailable -- could not
  open storage: {e}` message (no raw traceback shown to the operator), and
  disconnects `hw_mgr` if given. Returns `None` on failure; callers check
  `if storage is None: return`. Diagnostic detail is preserved because
  `DataStorage.open()` (`data/storage.py`) already calls
  `self.log.error(...)` with the exception before re-raising -- this
  change only replaces what the OPERATOR sees, not what is logged.
- New `test.py::_start_run_summary_guarded(storage, test_type, **fields)`
  -- wraps `storage.start_run_summary(...)` in `try/except sqlite3.Error`,
  prints an equivalent clean `[FAIL]` message, and returns `True`/`False`;
  callers check `if not _start_run_summary_guarded(...): return`.
- All FOUR real workflow entry points now use these helpers instead of
  calling `storage.open()`/`storage.start_run_summary()` directly:
  `_run_monitor_battery()`, `_run_monitor_battery_scan()`,
  `_run_charge_or_discharge()` (shared by Charge Battery / Discharge
  Battery), and `run_proto_test_execution()`. The read-only
  `_open_real_storage_readonly()` database-viewer tool was deliberately
  left untouched -- it's a read-only inspection tool, not a real test
  workflow, and carries no hardware risk.

**Verification:** mocked regression tests confirm `_open_storage_guarded()`
returns `None` and calls `hw_mgr.disconnect_all()` when `DataStorage.open()`
raises `sqlite3.OperationalError`; `_start_run_summary_guarded()` returns
`False` (no exception propagates) when `start_run_summary()` raises
`sqlite3.Error`, and `True` on success.

**Residual, intentional scope limit (documented as YELLOW in
docs/FAQ.md):** per-write calls made DURING a test --
`record_measurement()`/`record_execution_state()`/`log_event()` -- remain
unwrapped; an in-flight SQLite failure mid-test still propagates as an
unhandled exception (though it is still caught by `run_guarded()`'s
generic `except Exception` branch, so hardware safety shutdown still runs
-- only the clean-`[FAIL]`-messaging benefit is missing for that specific
failure mode). Not addressed this session; startup-time failures were the
priority.

### Documentation updated

`docs/FAQ.md` Sections 3, 4, 5, 6, 7, 10, and 12 were updated to reflect
all of the above -- statuses changed from Not/Partially Implemented to
Implemented (or Partially Implemented, where a residual gap is explicitly
named), evidence re-cited against the real file:line locations in the
current code, and Section 12's GREEN/YELLOW/RED tally and Top-10 lists
re-derived from the entries actually changed (not blindly incremented).
`docs/TODO.md` gained a "Pre-Hardware-Validation MUST-FIX Closure" entry
under Completed (Summary) and a matching "(residual, low priority)"
subsection under Remaining Work for the two deferred items.
`docs/MILESTONES.md` gained Milestone IX recording this closure.

### Final Readiness Assessment for Real Hardware Validation

**Software blockers: none.** All four MUST-FIX items identified by the
pre-hardware-validation FAQ review are closed and verified by mocked
regression test. No new software defect was found or introduced while
closing them.

**Hardware blockers (unchanged, carried forward from Milestone VIII /
Section 41 -- not re-investigated this session, per explicit instruction
that this closure work is software-documentation-only):**
- Confirm `PRIMARY_SMU`'s real current rating against the physical
  PXIe-4141's datasheet (Group A is currently declared for SB specifically
  because of this).
- Confirm relay channel numbers and DAQ channel aliases against real
  NI-MAX wiring.
- Confirm `BATTERY_CONFIGS`' HUB/SB voltage/current/temperature limits
  against the real BLOSS Hub/SB datasheet (currently `# unconfirmed
  placeholder`).
- Confirm the SMU output stage's and Numato relay module's actual
  fail-safe behavior under power loss (docs/FAQ.md Section 9 -- "the
  least-characterized risk in the system," per Section 17).
- Confirm, on the bench, the actual real-hardware voltage/current
  signature of a reversed-polarity connection, and whether the new -0.5 V
  threshold is well-chosen against real readings.
- The physical rack validation run itself.

**Decision: GO for the Real Hardware Validation milestone.** The four
software MUST-FIX items are closed; no software blocker remains. The
following RED items are explicitly, deliberately deferred -- not
blockers for this milestone gate, per the user's explicit instruction that
DAQ/NTC/`CycleSequence`/runtime power-loss-and-incomplete-run recovery work
is out of scope for this gate:
- Power-loss / incomplete-run recovery (docs/FAQ.md Section 9) -- no
  startup check for an incomplete `run_summary` row exists; explicitly and
  accurately documented as deferred, not a silent gap.
- Reverse-polarity / damaged-battery / disconnected-lead / wiring-fault
  disambiguation (docs/FAQ.md Section 10) -- intentionally out of scope
  for the safety-gate check closed this session.
- The Safety Monitor Simulator's unguarded `battery_type` lookup
  (docs/FAQ.md Section 5) -- simulator/demo-only, no hardware risk.

None of these three deferred items block Group A + a real SB battery on
one relay-selected channel, the validation scope Milestone VIII already
recommended and this session does not change.

**Recommendations:** validate `ChargeSequence`/`DischargeSequence` against Group A + a real SB battery first (the only fully-validated software configuration today); do not attempt HUB until a group is reassigned to a higher-current SMU; do not start `CycleSequence` until at least one real charge and one real discharge have completed successfully on real hardware.

## 43. Single Global Relay Settling/Dead-Time Constant

**Driver for this change:** a pre-hardware-validation timing review (Sections
1, 4, 8, 9 and `docs/TIMING_ANALYSIS.md`) found relay settling delay was
inconsistent across workflows -- `MonitorBatteryScanSequence` used
`Settings.RELAY_SETTLE_TIME_S` (`0.2s`), `MonitorBatterySequence` and the
`test.py` relay validation/hardware-validation scans had **no delay at
all** between a relay action and the next step, and `ChargeSequence`/
`DischargeSequence` used the unrelated `Settings.STABILIZATION_S` (`5.0s`,
also serving a second, different purpose: post-output-enable electrical
settling). This meant relay dead-time was not a single, deliberately-chosen
value -- it was zero in some paths and an inherited, undifferentiated
constant in others.

**Decision:** relay settling/dead-time must be `2.0` s, everywhere a relay
is switched, with no exceptions and never `0`.

**Implementation -- enforced structurally in `RelayBase`, not per-caller:**
`hardware/relay.py::RelayBase.open()`/`close()` are now concrete (no longer
abstract) and are the single point where every relay switch happens.
Each calls the driver-specific `_open_impl()`/`_close_impl()` (the renamed
abstract methods `NumatoRelayMatrix`/`SerialRelay`/`SimulatedRelay` must
implement), then unconditionally blocks for `Settings.RELAY_SETTLE_TIME_S`
via a new `_settle()` helper, which raises `ValidationError` if that
constant is ever configured `<= 0`. Because every concrete relay driver
subclasses `RelayBase` and no subclass overrides `open()`/`close()`
themselves anymore, **every relay switch in the application -- in every
workflow, every commissioning/validation test, and any future caller --
automatically waits the same 2.0 s before returning control to the
caller**, without that caller needing to add its own delay. This also
means a subsequent relay action (open-then-close, close-then-open, or one
channel to another) can never begin less than 2.0 s after the previous
one completed, since the previous `open()`/`close()` call does not return
until that wait has elapsed.

**Call sites updated to remove now-duplicate, inconsistent delays:**
- `config/settings.py::RELAY_SETTLE_TIME_S` changed from `0.2` to `2.0`,
  and re-documented as the one global constant for this purpose (not a
  `MonitorBatteryScanSequence`-specific value).
- `MonitorBatteryScanSequence` no longer takes a `settle_s` parameter or
  calls its own `interruptible_sleep(settle_s, ...)` after `relay.open()`/
  `relay.close()` -- the wait already happened inside those calls.
- `ChargeSequence`/`DischargeSequence` no longer sleep
  `Settings.STABILIZATION_S` immediately after `relay.close()` (that
  delay was relay-related and is now redundant); the second
  `STABILIZATION_S` sleep, after `smu.output_enable()`, is unchanged --
  it is genuine electrical/output stabilization, not relay settling, and
  `STABILIZATION_S`'s docstring was updated to make that distinction
  explicit so the two concerns are not re-merged later.
- `MonitorBatterySequence` and every `test.py` relay validation/hardware-
  validation scan (`_run_relay_matrix_scan`, `test_relay_safety_selftest`,
  etc.) needed no code change -- they call `relay.open()`/`relay.close()`
  directly, so they inherit the enforced delay automatically. This also
  closes the "no delay found -- back-to-back" gap the timing review
  identified in `MonitorBatterySequence` and in the 32-channel relay
  matrix scan.

**Non-goals / explicitly unchanged:** `Settings.STABILIZATION_S` (SMU
output electrical settling) and `Settings.PROTO_TEST_DWELL_S` (per-relay
measurement dwell) remain separate constants for separate physical
concerns -- this change only consolidates the relay contact settling/
dead-time value itself, per the explicit requirement that there be a
single constant for relay switching, not that all hardware timing
collapse into one number. `hardware/relay_matrix.py::RelayMatrix` (dead,
unreferenced legacy code, not a `RelayBase` subclass, not reachable via
`RelayFactory`) was left untouched, consistent with Section 24's
precedent of not modifying unreachable scaffolding.

**Verification:** all touched modules byte-compile cleanly
(`hardware/relay.py`, `hardware/relay_eth.py`, `hardware/relay_serial.py`,
`hardware/simulated.py`, `config/settings.py`,
`test_control/monitor_battery_scan_sequence.py`,
`test_control/charge_sequence.py`, `test_control/discharge_sequence.py`).
Real-hardware confirmation that 2.0 s is sufficient for the Numato relay
bank's actual mechanical settling time is still a first-hardware-
validation task (see Section 42 and `docs/TIMING_ANALYSIS.md`'s
Recommendations) -- this change fixes the software's *consistency* and
*floor*, not a hardware-measured value.

## 44. RelayEthernetTest Bypassed the Global Relay Settle Constant -- Root Cause and Fix

**Observed issue:** running `[3] RelayEthernetTest (native 0-based
primitives)` against the 8-relay Numato board showed relay transitions
happening immediately, with none of the expected ~2.0 s
(`Settings.RELAY_SETTLE_TIME_S`) gap between them.

**Root cause:** Section 43's fix enforces the settle delay inside
`RelayBase.open()`/`close()` -- but `test.py::test_relay_ethernet_test()`
was never calling those methods. As documented in Section 24 ("The one
deliberate exception"), this test intentionally exercises
`NumatoRelayMatrix`'s native primitives (`write()`, `write_all()`,
`verify_all()`) directly, bypassing the `open()`/`close()` wrapper, to
validate that command layer independently. Section 43 did not account for
this pre-existing, already-documented bypass path: since the settle delay
lived entirely inside `open()`/`close()`, any code that legitimately
calls the native primitives directly received no settle delay at all --
exactly the immediate-transition behavior observed on the physical rack.
This was a real gap in the Section 43 implementation, not a hardware
issue and not a misconfiguration.

**Fix:** `hardware/relay.py::RelayBase._settle()` was renamed to a public
`settle()` -- the single implementation of the settle delay, still called
automatically by `open()`/`close()`, but now also callable directly by any
path that deliberately operates below that wrapper. `test.py::
test_relay_ethernet_test()` now calls `relay.settle()` after each of its
three state-changing native operations per relay index (`write_all(0)`
force-off, `write(relay_index, True)` energize, `write_all(0)`
de-energize), and once more on the operator-cancellation force-off path.
This reuses `Settings.RELAY_SETTLE_TIME_S` and `RelayBase.settle()`'s
existing `> 0` guard -- no second constant, no duplicated sleep logic.

**Audit performed (per this review's Phase 3/4 scope) -- every relay-state-changing call site in the repo:**

| Call site | Reaches settle? | How |
|---|---|---|
| `NumatoRelayMatrix`/`SerialRelay`/`SimulatedRelay` via `RelayBase.open()`/`close()` | Yes | Automatic |
| `MonitorBatterySequence.run()` | Yes | `relay.close()`/`open_all()` |
| `MonitorBatteryScanSequence._scan_one_position()` | Yes | `relay.open()`/`close()` |
| `ChargeSequence`/`DischargeSequence` | Yes | `relay.close()`/`open()` |
| `ProtoTestSequence.run()` | Yes | `relay.close()`/`open()` |
| `HardwareManager` startup/shutdown/`atexit` | Yes | `relay.open_all()` |
| `SafetyMonitor.emergency_stop()`/`safe_cancel_shutdown()` | Yes | `relay_matrix.open_all()` |
| `test.py` "Relay 1 quick check" / Matrix Scan / Safety Self-Test | Yes | `relay.close(ch)`/`relay.open(ch)` |
| `test.py::test_relay_ethernet_test()` (`RelayEthernetTest`) | **No, until this fix** | Native `write()`/`write_all()` bypassing the wrapper -- now calls `relay.settle()` explicitly |

No other bypass path was found (confirmed by a repo-wide search for direct
`.write(`/`.write_all(` calls on a relay object outside
`hardware/relay_eth.py` itself -- `test_relay_ethernet_test()` was the
only caller).

**Read/write verification audit (Phase 4):** every relay-state-changing
call site above -- including `test_relay_ethernet_test()` -- already
followed Read Current State -> Verify -> Write -> Read -> Verify before
this fix (Section 24's pattern); that part of the architecture was not
violated. The gap was specifically the missing settle delay on the one
documented native-primitive path, not a missing read/verify step. No
read/write/verify correction was needed as part of this fix.

**Verification performed:** `hardware/relay.py` and `test.py`
byte-compile cleanly after the change. `RelayBase.settle()`'s `> 0` guard
means `test_relay_ethernet_test()` cannot silently regress to a 0 s delay
either, for the same reason `open()`/`close()` cannot.

## 45. Monitor Battery Operational Behavior -- Real Hardware Validation Readiness Review

**Purpose:** `MonitorBatterySequence` (`test_control/monitor_battery_sequence.py`)
was reviewed at the implementation level -- against the actual code, not
architectural assumptions -- as the first workflow scheduled for Real
Hardware Validation. This section is the technical record of that review;
docs/FAQ.md Section 13 carries the same findings in Q&A form, and
docs/MILESTONES.md/docs/TODO.md record the GO decision. **Conclusion: GO.
No software blocker identified.**

### Startup sequence

`test.py::_run_monitor_battery()`: select group -> select position ->
`_confirm_operation()` gate -> `HardwareManager.connect_all()` ->
`_open_storage_guarded()` (`DataStorage.open()`) ->
`_start_run_summary_guarded()` (`DataStorage.start_run_summary()`) -> a
fixed block of `log_event()` traceability calls (config snapshot,
hardware identity) -- all strictly before the relay is ever touched. If
`connect_all()`, `open()`, or `start_run_summary()` fails, the workflow
aborts at that point with a clean `[FAIL]` message and no relay
activation (test.py:3779-3830).

### DMM dependency behavior

Mode-dependent, via `HardwareManager.connect_all()`'s strict/lenient
dispatch (`test_control/hardware_manager.py`):
- **PRODUCTION (strict):** DMM connect failure raises `HardwareInitError`
  from the all-or-nothing connect sequence -- the workflow never starts,
  no storage is opened, no relay is touched.
- **DEVELOPMENT/VALIDATION (lenient):** DMM connect failure only logs and
  records `hardware_status["DMM"]`; `connect_all()` does not raise and
  nothing downstream checks that status. The workflow proceeds: relay
  closes, the first `dmm.measure_dc_voltage()` call raises `DMMError`,
  caught by `run_guarded()`'s generic exception branch, triggering the
  full emergency-shutdown sequence (relay opens) and ending the run.

A DMM disconnected mid-run (rather than never connected) follows the
identical `DMMError` path -- the code makes no distinction between the
two cases once the sequence is executing.

### Long-duration monitoring behavior

`_loop()` is a bare `while True:` with no `break`, no iteration cap, and
no duration/timeout check anywhere in the file -- this is intentional
(module docstring: monitoring continues "until the operator cancels ...
or a real fault occurs"). `BatteryOperationSequence.complete()` (the
shared normal-completion bookkeeping other operations use) is never
called by Monitor Battery -- there is no normal completion path, only
cancellation or fault. Reviewed specifically for an example 8-hour
continuous session: no memory-growth risk (`_VoltageStats` accumulates
only four floats across the entire run) and no buffering risk (every
measurement is committed to the database immediately, never queued) --
**supported**.

### Database persistence behavior

Every write is synchronous and immediate: `DataStorage.record_measurement()`/
`record_execution_state()`/`log_event()` each issue one `INSERT` and call
`commit()` before returning -- no batching, no `executemany`, no
in-memory queue anywhere in `data/storage.py`. Per loop iteration: one
DMM read, one `record_measurement()` commit, one screen render (`_render_frame()`).

### Relay behavior

The relay closes exactly once, before the loop starts
(`monitor_battery_sequence.py:138`), and remains closed for the entire
session -- there is no periodic re-close/re-verify inside the loop. It is
opened only on exit, via the shared safety-shutdown path
(`safety.safe_cancel_shutdown()`/`safety.emergency_stop()`, both called
from every `run_guarded()` exception branch) or, as a backstop, via
`HardwareManager.disconnect_all()`'s own independently-guarded relay
`open_all()` step in `test.py`'s outer `finally`.

### Cancellation (shutdown) behavior

The intended, fully-verified normal termination path:
```
check_cancellation(token) raises OperationCancelledError
  -> (trace event "detected")
  -> safety.safe_cancel_shutdown()   (SMU output-off + relay open_all(), both "never raise")   [FIRST]
  -> log_event() / record_execution_state(CANCELLED) / finish_run_summary(...)   [after, each guarded]
  -> re-raise
  -> caught cleanly at test.py ("hardware is in a verified safe state")
  -> outer finally: storage.close() + hw_mgr.disconnect_all()
```
(`test_control/battery_operation_sequence.py:141-153`, `test.py:3849-3850, 3858-3868`).

### No retry/recovery

There is no retry or backoff logic anywhere in `hardware/dmm.py`'s
`connect()`/`measure_dc_voltage()`, nor in `monitor_battery_sequence.py`'s
loop, nor in `run_guarded()`. The first measurement failure -- transient
glitch or genuine fault, the code does not distinguish -- ends the
workflow via the standard fault-shutdown path. Consistent with the
project's stated safety-first philosophy (never mask a real fault by
retrying blindly).

### Mid-run database failure

`run_guarded()` runs the hardware shutdown first (`safe_cancel_shutdown()`/`emergency_stop()`: SMU off, then relay open) and
only then the bookkeeping (`log_event()`, `record_execution_state()`, `finish_run_summary()`), each step independently
guarded. If the database is the original failure, the relay is still opened; a failed bookkeeping step logs CRITICAL
("hardware safe, traceability incomplete") and the original exception is re-raised. A measurement write failure during the run
is raised as `StorageFailureError`, a station-level fault. See Sections 85.2 and 85.6.

### GO decision

**GO for Real Hardware Validation using Monitor Battery.** No software
blocker identified. The database-failure traceability caveat above is
tracked as an optional, low-priority follow-up (wrap the storage calls
inside `run_guarded()`'s except-branches so a DB failure while handling
an unrelated fault does not itself skip `safety.emergency_stop()` at that
layer -- redundant with the outer backstop for hardware safety, but would
restore clean stop-reason classification for this one failure mode), not
a gate on proceeding.

---

## 46. Production Runtime Architecture Review -- Reuse, Concurrency, and Failure-Policy Assessment

**Purpose:** Monitor Battery and Monitor Battery Scan are validated on real
hardware (Section 45; ChargeSequence/DischargeSequence real-hardware
validation is the next milestone, still pending). Before designing a
production runtime that starts every enabled `BATTERY_GROUPS` group and
runs indefinitely, this section reviews whether the existing architecture
can be reused unchanged, whether `BATTERY_GROUPS` already models hardware
ownership well enough to derive concurrency, and what a safe failure
policy looks like. **Documentation-only session -- no implementation code
was changed.** docs/FAQ.md Section 14 carries the same findings in Q&A
form; docs/MILESTONES.md records the GO/NO-GO decision.

### Architecture assessment -- do the four sequences share one framework?

Yes, for everything built on `test.py`'s Milestone II path. `MonitorBatterySequence`,
`MonitorBatteryScanSequence`, `ChargeSequence`, and `DischargeSequence` all
subclass `test_control/battery_operation_sequence.py::BatteryOperationSequence`
and call its shared methods directly -- no per-sequence reimplementation of
any of the following:

- **Shared shutdown path:** `run_guarded()`'s five exception branches
  (`OperationCancelledError`/`SafetyViolationError`/`RelayError`/
  `NIPXITimeoutError`/generic `Exception`) all end by calling
  `safety.safe_cancel_shutdown()` or `safety.emergency_stop()` -- the
  identical two-instrument sequence (PMU output off + verified, then all
  relays forced open + verified) in every case, differing only in
  `stop_reason`/log severity. Backed up by `HardwareManager.disconnect_all()`
  in `test.py`'s outer `finally` (all four `_run_*()` entry points), and
  again by `HardwareManager`'s `atexit`-registered handlers.
- **Shared safety path:** one `SafetyMonitor` instance per run, constructed
  identically in all four `test.py` entry points. `ChargeSequence`/
  `DischargeSequence` call `set_battery_limits()` + `check(mode="charge"/"discharge")`
  every sample; Monitor/Scan never source current so never call `check()`,
  but route through the identical shutdown methods on every exit.
  `_check_battery_polarity()` (defined once, on the base class) gives
  Charge/Discharge identical reverse-polarity coverage.
- **Shared database path:** one `DataStorage` instance per run
  (`data/storage.py`), one `run_id` for every table write. All four
  sequences write through the same `record_measurement()`/`log_event()`/
  `record_execution_state()`/`start_run_summary()`/`finish_run_summary()`
  methods -- no sequence writes SQL directly.
- **Shared traceability path:** `test.py::_hardware_snapshot_fields()` +
  `config/devices.py::hardware_traceability_messages()` produce the
  identical hardware-identity `event_log` narrative for all four
  entry points, built from the same `hardware_for_group()`-resolved
  cfg dicts `HardwareManager` was actually constructed with.
- **Shared cancellation path:** `CancellationToken` + `check_cancellation()`/
  `interruptible_sleep()` (`utils/cancellation.py`), with the identical
  SIGINT-handler swap/restore bracketing the sequence call in all four
  `test.py::_run_*()` functions.

**This satisfies the stated goal for the code paths test.py drives today.**
See the next subsection for where this breaks down elsewhere in the repo.

### Reuse assessment -- is ChargeSequence/DischargeSequence really the *only* implementation?

**No -- not yet, and this is the most important finding in this review.**
`main.py` (`python main.py` -- the LEGACY entry point; `test.py` is the
production/operator entry point) builds and runs a **second, live, independent
charge/discharge implementation** today:

```
main.py -> TestExecutor (test_control/test_executor.py)
        -> BatteryTestSequence (test_control/battery_test.py)
        -> ChargeCycle / DischargeCycle (test_control/charge_cycle.py / discharge_cycle.py)
```

This is not dead code -- `main.py:113` constructs `TestExecutor`, which
constructs `ChargeCycle`/`DischargeCycle` (`test_executor.py:136-137`) and
runs them via `BatteryTestSequence.run()` on every real `python main.py`
invocation. It shares `SafetyMonitor` with the new path (same class,
constructed fresh per run) but **does not** share `BatteryOperationSequence`,
does not call `_check_battery_polarity()` (confirmed: no reference to
polarity/`ReversePolarityError` anywhere in `charge_cycle.py`), and writes
measurements through the legacy `DataStorage.record()` (`_COLUMNS` only) --
not `record_measurement()` -- so it produces **no `event_log`, no
`run_summary`, no hardware-identity traceability** for any run it drives.
`ChargeSequence`/`DischargeSequence` were explicitly "harvested from"
`ChargeCycle`/`DischargeCycle` (see Section 33) -- the two pairs are
related by ancestry, not by being the same code.

**Consequence:** today, which charge/discharge implementation actually
runs depends entirely on which file the operator launches (`test.py` vs.
`main.py`) -- an accidental, entry-point-selected fork, not a designed one.
A production runtime built on `ChargeSequence`/`DischargeSequence`
(correctly, per this review) would become a **third** implementation
sitting alongside two pre-existing ones unless `main.py`'s path is
explicitly retired as part of this work. This must be a named deliverable
of the runtime effort, not an afterthought: either `main.py` is rewritten
to build on `HardwareManager` + `BatteryOperationSequence` subclasses the
same way `test.py` does (and `test_executor.py`/`battery_test.py`/
`charge_cycle.py`/`discharge_cycle.py` are retired), or the new Runtime
replaces `main.py` outright and the legacy
files are deleted once nothing imports them. (Update: `test.py` has since been
decided as the production entry point and `main.py` as the legacy workflow.) Leaving both live after the
Runtime ships would permanently violate goal 2/3 as stated.

### Concurrency assessment -- does `BATTERY_GROUPS` already model hardware ownership?

**Yes, the data model is already sufficient** -- `hardware_for_group(group)`
(`config/devices.py:647-674`) resolves `relay_matrix_name`/`smu_name`/
`dmm_name`/`daq_name` for any group from `BATTERY_GROUPS[group]` alone; no
topology file or runtime map is needed to know which physical instruments a
group depends on. Deriving a "hardware set" partition is a pure function
of this existing data: two groups belong to the same hardware set if the
tuples of (`relay_matrix`, `smu`, `dmm`, `daq`) they resolve to share *any*
name in common -- not just the relay matrix. Today: Group A and Group B
both resolve to `relay_matrix="MATRIX_NUMATO_202"`, `dmm="MAIN_DMM"`,
`daq="MAIN_DAQ"` (Group B additionally has `smu=None`, i.e. unassigned) --
so A and B are already, correctly, one hardware set by this definition
(matching the example in the request). Groups C/D are unconfigured
placeholders (`relay_matrix: None`) and are not real hardware sets yet.

**However, real hardware inventory today cannot support three
independent, contention-free hardware sets as drawn in the request.**
`PXI_SLOTS` has exactly one enabled DMM (`MAIN_DMM`, slot 3) and one
enabled DAQ (`MAIN_DAQ`, slot 2) in the entire rack. Every group defined
in `BATTERY_GROUPS` today references these same two names -- there is no
second physical DMM or DAQ to assign to a second hardware set. This exact
risk is already flagged in `docs/TODO.md` ("Multi-SMU/multi-DAQ channel
assignment... `BATTERY_GROUPS["B"]["daq"]` is currently `"MAIN_DAQ"`, not a
dedicated device") for Group B specifically -- this review generalizes it:
**any** future hardware set sharing `dmm`/`daq` with an already-running
one cannot safely run at the same time under the current instrument count,
regardless of how many additional relay matrices/SMUs exist (three Numato
units are already configured in `ETHERNET_DEVICES` -- `MATRIX_NUMATO_201`
is defined but not referenced by any group today, `_203` likewise -- so
relay-matrix-level parallelism is closer to real than DMM/DAQ-level
parallelism is).

Two additional structural points a Runtime must account for, both derived
from the same ownership model rather than new mechanism:

- **`HardwareManager` builds its own driver instances per construction**
  (`hardware_manager.py:111-114`) -- it has no concept of a second,
  concurrent owner of the same physical relay matrix/SMU/DMM. A Runtime
  must guarantee at most one live `HardwareManager` (one live connection)
  per physical resource at any moment; two workers independently
  constructing a `HardwareManager` against the same `relay_cfg` (e.g. both
  pointed at `MATRIX_NUMATO_202`) would open two uncoordinated Telnet
  sessions against one physical relay matrix -- a real hardware risk, not
  a modeling detail.
- **A resource-checkout layer, not a new hardware/safety implementation,
  is the correct fix.** A Cycle Controller can resolve each enabled
  group's required resource names via the existing `hardware_for_group()`,
  and only start a worker for a group once every one of its resource names
  is free (held by no other running worker); the worker releases them when
  its `HardwareManager`/`DataStorage` close. Two groups whose resource
  tuples are disjoint run concurrently for free; two groups sharing any
  resource serialize automatically, because the second one's checkout
  blocks. This is scheduling logic sitting in front of the existing
  architecture, not a parallel implementation of anything named in goal 3.

### Failure policy -- isolate the affected hardware set, or stop everything?

**Recommendation: (A) isolate the affected hardware set by default, with
one named escalation rule for resources that are, today, actually shared.**

Reasoning:
- `SafetyMonitor.emergency_stop()`/`safe_cancel_shutdown()` already operate
  on the specific `(smu, relay_matrix)` handles passed to them -- they are
  inherently per-hardware-set, not global, today. There is no existing
  registry of "every active `SafetyMonitor`" to fan a stop out to; building
  one would be new orchestration code (acceptable, since it only calls the
  existing method once per affected worker -- see below), not a new safety
  implementation.
- A safety violation, relay fault, SMU fault, or timeout on one hardware
  set's electrically-independent instrument stack has no causal
  relationship to a different hardware set's electrical state, *given*
  the hardware sets are genuinely disjoint (own relay matrix, own SMU).
  Stopping unaffected hardware sets on every fault would halt otherwise-healthy,
  unrelated cycles with no safety benefit -- unacceptable for a "runs
  forever" runtime whose whole premise is unattended operation.
- **Escalation rule:** any fault on a resource actually shared across
  hardware sets today -- `MAIN_DMM`/`MAIN_DAQ` failing, or the single
  SQLite database file becoming unwritable -- must stop every hardware set
  that currently depends on that specific resource (derived from the same
  ownership tuple used for scheduling above), not just the worker that
  first observed the fault. A dead shared DMM leaves every dependent
  hardware set with no telemetry to safety-check against, which is
  equivalent to that DMM failing individually for each of them. This is
  "stop workers whose dependency set intersects the failed resource," not
  a blanket stop of everything regardless of dependency -- Option A and
  Option B are not mutually exclusive; B only applies within A's own
  dependency-scoped definition of "affected."
- A database failure specifically also revives the caveat already
  documented in Section 45: every `run_guarded()` exception branch writes
  to storage *before* calling the safety-shutdown method, so if storage
  itself is the fault, that write raises a second exception and skips
  `safety.emergency_stop()`/`safe_cancel_shutdown()` **at that layer**.
  Section 45 found this is backstopped today by `test.py`'s outer
  `finally: hw_mgr.disconnect_all()`, which cannot be skipped (plain
  `finally`, and its own steps are independently guarded so they cannot
  raise). **A Runtime's Cycle Controller must replicate this exact outer
  backstop per worker** (call `disconnect_all()` in a `finally` around
  every cycle, unconditionally) -- this redundant safety net exists today
  because of how `test.py` happens to call these sequences, not because
  `BatteryOperationSequence` guarantees it itself; losing it in the
  Runtime would reopen a gap Section 45 already closed once.

### Database -- what's already there, and is it restart-durable?

- **Already written:** `measurements` (per-sample), `run_summary` (one row
  per run -- battery config + hardware-identity snapshot + stop_reason/
  result + duration), `event_log` (fine-grained narrative), `station_state`
  (last-known relay/state, across all run_ids).
- **Errors already persisted:** every `run_guarded()` exception branch logs
  an `event_log` row (`level="ERROR"`), a `station_state` row (the matching
  `StopReason`), and finishes `run_summary` with a classified `stop_reason`/
  `result` -- for `SafetyViolationError`/`RelayError`/`NIPXITimeoutError`/
  generic `Exception` alike (`battery_operation_sequence.py:141-213`).
- **Execution states persisted:** `ACTIVE` (loop start), `CANCELLED`/
  `SAFETY_VIOLATION`/`FAILED`/`TIMEOUT`/`COMPLETED` (`utils/stop_reason.py`'s
  vocabulary, one row per transition, via `record_execution_state()`).
- **Traceable after restart:** yes, for every case except the one narrow
  DB-failure-during-exception-handling edge case above -- SQLite is a real
  file on disk, and `get_last_run_summary()`/`get_recent_events(run_id)`/
  `get_measurements(run_id)`/`get_last_execution_state()` all already work
  identically whether called moments after a run or after a full process
  restart (this is exactly the pattern `test.py`'s Database Tools/"Last
  Test Summary" menu entries and the recovery display already use). Even
  in the narrow edge case, the plain Python logger (`self.log.error(...)`)
  always executes *before* any storage write in every branch, so the
  fault is still visible in application logs independent of SQLite.
- Neither `record_measurement()`/`log_event()`/`finish_run_summary()`/
  `record_execution_state()` catch `sqlite3.Error` internally (unlike the
  legacy `record()`/`query()` pair) -- a genuine mid-write DB fault
  surfaces as an ordinary Python exception, caught by whichever
  `run_guarded()` branch is active (usually the generic `Exception`
  branch), which is what produces the Section 45 caveat above.

### Runtime design recommendation

```
Runtime
  -> Cycle Controller  (new -- resource checkout + scheduling only)
       -> resolves hardware_for_group() per enabled BATTERY_GROUPS entry
       -> starts one worker per free hardware-set resource tuple
       -> each worker: HardwareManager + SafetyMonitor + DataStorage,
          constructed/torn down exactly as test.py's _run_*() functions
          do today, wrapping disconnect_all() in an unconditional finally
       -> each worker drives the existing MonitorBatterySequence /
          ChargeSequence / DischargeSequence -- no new charge/discharge/
          safety/shutdown logic anywhere in this layer
```

No conflict was found between this shape and the existing architecture
*for the sequences themselves* -- the Cycle Controller is additive
scheduling logic sitting where `test.py`'s interactive prompts sit today,
calling the same constructors with the same arguments. The one required,
non-additive change is retiring or replacing `main.py`'s `TestExecutor`
path (see Reuse assessment above) -- without that, the Runtime becomes a
third implementation rather than the second's replacement.

`CycleSequence` (charge -> rest -> discharge, "runs forever") does not
exist yet. It must be built the same way the other four were -- subclass
`BatteryOperationSequence`, compose the *existing* `ChargeSequence.run()`/
`DischargeSequence.run()` calls (not new charge/discharge logic) with a
rest/dwell phase between them -- before "Runtime runs forever" is literally
possible. This is new code, but it is composition of existing sequences,
not a parallel implementation of what they already do.

### Config ownership

**Confirmed: `config/devices.py` can remain the sole source of truth.**
Hardware ownership (`relay_matrix`/`smu`/`dmm`/`daq` per group), battery
ownership (`battery_type` per group), group ownership (`position_start`/
`position_end`/`enabled`), and position ownership (`BATTERY_CHANNELS`) are
all already there, and `hardware_for_group()`/`group_test_config()`/
`resolve_group_position()`/`group_for_position()` already derive everything
a Runtime needs from them. The only new function this review identifies as
needed is a pure derivation -- something like `hardware_sets() ->
list[frozenset[group]]`, grouping `BATTERY_GROUPS` keys by shared resource
names -- which reads `BATTERY_GROUPS` and returns a partition; it does not
introduce a second ownership model, any more than `resolve_group_position()`
introduces a second position registry today. No topology file, runtime
map, or duplicate hardware map is required.

### Risks

1. **`main.py`'s legacy `TestExecutor`/`ChargeCycle`/`DischargeCycle` path
   (LEGACY -- not the recommended operational path) is a currently-live second implementation** with weaker safety coverage
   (no reverse-polarity check) and no Milestone II traceability at all.
   Highest-priority item -- see Reuse assessment.
2. **Shared `MAIN_DMM`/`MAIN_DAQ` across every currently-configured group**
   caps real concurrency below what the 3-hardware-set example assumes,
   until either additional DMM/DAQ hardware is assigned per set or a
   resource-checkout layer serializes access to the shared instruments
   specifically (already partially documented in `docs/TODO.md`).
3. **`run_guarded()`'s traceability-before-shutdown ordering** (Section 45)
   is backstopped today only by `test.py`'s calling convention; the
   Runtime must reproduce that same outer `finally` per worker or the
   backstop is silently lost for a code path nobody is watching
   interactively.
4. **`CycleSequence` does not exist** -- the "runs forever" runtime concept
   cannot be literally realized until it is built (as a composition of the
   existing Charge/Discharge sequences, per Runtime design above).
5. **Only one real hardware set exists today** (Group A; Group B is
   disabled, C/D are unconfigured placeholders) -- the concurrency design
   above can be authored and reasoned about now, but cannot be
   hardware-validated for actual N-way concurrency until at least a second
   fully wired hardware set (its own relay matrix + SMU, at minimum)
   exists. Design now, validate concurrency later.
6. **Minor doc hygiene:** the `BATTERY_GROUPS` comment block
   (`config/devices.py` lines ~507-509) still describes Group A as wired
   to `MATRIX_NUMATO_201`; the live dict entry (and real-hardware
   validation results reported for this milestone) confirm Group A is
   actually on `MATRIX_NUMATO_202`. Stale comment, not a code defect --
   worth a one-line fix so a future reader doesn't derive hardware-set
   membership from the comment instead of the dict.
7. **ChargeSequence/DischargeSequence real-hardware validation is still
   pending** (per this session's status) -- the Runtime design can
   proceed in parallel, but the Runtime should not be the first thing to
   exercise Charge/Discharge against real batteries; that validation
   (Milestone-equivalent to Section 45's Monitor Battery review) remains
   the immediate next step independent of this architecture work.

### GO / NO-GO decision

**GO for starting Production Runtime Architecture design**, on the
following conditions carried into that design rather than treated as
blockers:

- The design must include an explicit plan for `main.py`'s legacy path
  (retire-and-replace, or rewrite onto `HardwareManager`/
  `BatteryOperationSequence`) -- not merely build the Runtime alongside it.
- The design must include the resource-checkout/hardware-set-partition
  layer described above before any concurrency claim is made, given the
  shared-DMM/DAQ constraint.
- `CycleSequence` must be designed (composition over `ChargeSequence`/
  `DischargeSequence`) as part of this same effort, not deferred silently.
- Concurrency behavior can be designed and code-reviewed now but is
  gated on a second real hardware set existing before it can be
  hardware-validated.

No finding in this review blocks starting the design work itself.

---

## 47. Architecture Standardization Review -- Group Naming, Enabled Groups, Group-Centric Workflows, Database, and Runtime Prep

**Purpose:** with ChargeSequence/DischargeSequence implemented, Generic Run
Summary/Last Test Summary/NTC Group Scan/NTC Presence Detection implemented,
and CycleSequence/Runtime Architecture designed (Section 46), this review
standardizes the operator workflow around `BATTERY_GROUPS` before Runtime
implementation begins. **Documentation-only session -- no implementation
code was changed.** docs/FAQ.md Section 15 carries the same findings in
Q&A form; docs/MILESTONES.md records the review; docs/TODO.md tracks the
resulting follow-up items.

### 1. Battery group naming standard (A -> A1/A2/A3/A4)

Confirmed by direct search of `test.py`, `config/devices.py`, and
`utils/validators.py`: `group` is used everywhere as an opaque dict-key
string (`BATTERY_GROUPS.keys()`, `if group not in dev_cfg.BATTERY_GROUPS`,
`.strip().upper()`) -- no code assumes a single uppercase letter (no
length check, no alphabet/`ord()` math, no regex). A rename of
`BATTERY_GROUPS`' keys is mechanically a data-only change with **zero
required code changes** anywhere in `test.py`/`config/devices.py`/
`utils/validators.py`/`test_control/*`.

**Database impact:** none structurally -- `group` is not a `run_summary`/
`measurements` column today (see item 6 below), only free text inside
`event_log.message` (`"Group selected: A"`). Renaming changes what future
rows say; historical rows keep the old name, same consideration as any
text-valued rename.

**Runtime impact:** none -- Runtime doesn't exist yet; it will read
`BATTERY_GROUPS.keys()` directly, whatever they are named.

**Open decision, not resolvable from the code -- needs an operator
decision before the rename itself is executed:** the example
(`A1..A4, B1..B4, ...`) is ambiguous between (a) a 1:1 rename of today's
four groups (`A->A1, B->B1, C->C1, D->D1`, each keeping its exact
`position_start`/`position_end`/hardware assignment, with `A2/A3/A4`
reserved for additional hardware added later under the same letter), or
(b) a reorganization where today's four groups become sub-groups of one
family (`A1="old A", A2="old B", ...`), freeing other letters for a
different equipment class entirely. (a) is a pure rename; (b) requires
re-deciding what a "family" conceptually groups. Recommended: (a), as the
lower-risk, more literal reading -- but this is the operator's call.

### 2. Enabled/disabled groups

**Already implemented, not a new field.** Every `BATTERY_GROUPS` entry
already carries `"enabled": True/False` (Group A `True`; B/C/D `False`),
enforced at `test.py::_select_battery_group()` (the one shared gate every
real battery workflow -- Monitor Battery, Monitor Battery Scan, Charge/
Discharge Battery, NTC Group Scan -- routes through via
`_select_group_with_hardware_summary()`). No parallel `ENABLED_GROUPS`
list exists or is needed; `BATTERY_GROUPS` remains the sole ownership
model, satisfying the stated requirement as-is.

**One nuance that must NOT be regressed:** `test.py::_select_relay_scope()`
(Relay Functional Validation's channel-range scoping) deliberately does
*not* gate on `enabled` -- its own docstring documents this as a
previously-fixed bug: `enabled=False` means "no battery relay matrix
wired for battery testing," not "these physical relay channels don't
exist or can't be tested." Gating that selector on `enabled` previously
collapsed every Group B/C/D scope choice back to scanning all 32
channels. "Disabled groups must not appear in operator menus" must be
scoped to *battery* workflows, not raw hardware-validation scope
selectors -- the codebase currently gets this distinction right and any
future change must preserve it.

**Runtime/Cycle impact:** trivially satisfied once Runtime exists --
it reads the same `BATTERY_GROUPS[g]["enabled"]` field directly.

### 3. Operator workflow standardization

No conflicts. Every implemented workflow already matches the proposed
"Select Group -> Select Position (when applicable) -> Execute" shape:
Monitor Battery/Charge Battery/Discharge Battery select both group and
position; Monitor Battery Scan/NTC Group Scan select only a group (and
operate over every position in it). All six (including the not-yet-built
Cycle Battery, which will inherit this shape once composed from
Charge/DischargeSequence) route through the same two shared functions
(`_select_group_with_hardware_summary()` + `_select_battery_position()`
where applicable) -- this standardization already exists structurally.

### 4. Hardware test standardization -- a real risk, not just a design preference

Current: `test_smu()`/`test_dmm()`/`test_daq()`/`test_relay_numato()` all
route through the shared `_run_hardware_category()` (`test.py:136`),
which lists **every individually configured device in that category**,
not group-scoped -- e.g. `test_smu()` can directly select `PRIMARY_SMU`,
`HIGH_POWER_SMU`, `AUX_SMU_1`, or `AUX_SMU_2`.

**Risk of replacing this with a pure group-resolved test:**
`HIGH_POWER_SMU`/`AUX_SMU_1`/`AUX_SMU_2` are physically present
(`PXI_SLOTS`) but not assigned to any group today. A group-only resolver
(Select Group -> Resolve Group SMU -> Run) can only ever reach whatever
`BATTERY_GROUPS[group]["smu"]` currently points at -- today, exclusively
`PRIMARY_SMU`. Replacing the direct picker would make it impossible to
validate not-yet-assigned hardware before deciding which group to assign
it to -- exactly the pre-commissioning use case these tests exist for.

**Recommendation:** add group-centric resolution as an *additional* path
(e.g. a "Select by Group" option alongside the existing device list, or a
separate "Test Group Hardware" entry that resolves and runs all four
roles for a group at once) -- do not replace the existing device picker.

### 5. Group ownership review -- the resolution chain

```
Group (operator selects)
  -> config/devices.py::group_test_config(group)        battery_type, test_setpoints
  -> config/devices.py::hardware_for_group(group)        relay_matrix_name/_cfg (-> ETHERNET_DEVICES)
                                                          smu_name/_cfg         (-> SMU_ASSIGNMENTS)
                                                          dmm_name/_cfg         (-> DMM_CONFIGS)
                                                          daq_name/_cfg         (-> DAQ_CONFIGS)
                                                          ntc_daq_name/_cfg     (-> _ALL_DAQ_CONFIGS,
                                                                                    falls back to "daq")
  -> config/devices.py::resolve_group_position(group, position_in_group)   global channel number
  -> config/devices.py::BATTERY_CHANNELS[channel]        relay_address, daq_voltage_ch/
                                                          daq_current_ch/daq_ntc_ch
```
Every real workflow calls this exact chain via the shared
`_select_group_with_hardware_summary()`/`_resolve_group_hardware()`
helpers -- no workflow re-derives hardware assignment independently.

### 6. Database improvements -- the blocking gap

`run_summary` has no `group` column. `group`/`position_in_group` exist
only as free text inside `event_log.message` (`"Group selected: A"`,
`"Position selected: 3 (Group A Position 3)"`) -- `run_summary_report.py::
_lookup_group()` already had to work around this by parsing event_log
text. Every group-centric reporting feature requested (Group History,
Last Test From Group, Group Statistics) needs to filter/aggregate by
group, which is exactly what a free-text field cannot do efficiently or
reliably.

**Recommendation:** add `group_name` (and optionally `position_in_group`)
as real, additive `run_summary` columns -- the same migration pattern
already used repeatedly in this schema (see the existing
`_RUN_SUMMARY_MIGRATION_COLUMNS` mechanism `battery_type`/hardware-identity
columns were added through). Populate at `start_run_summary()` time,
exactly like `battery_type` already is.

**Existing reusable code, once `group_name` exists:**
- `DataStorage.list_run_summaries()` -- **Group History** = filter by `group_name`.
- `DataStorage.get_last_run_summary()`/`get_run_summary()` -- **Last Test
  From Group** = the same query with `WHERE group_name=? ORDER BY id DESC
  LIMIT 1`, handed to the already-generic `run_summary_report.py::
  render_run_summary()` -- zero new rendering code, the same function
  end-of-run/Last Test Summary/Database Tools already share.
- **Group Statistics** -- pure SQL aggregation over `run_summary`
  (`SELECT test_type, result, COUNT(*) ... WHERE group_name=? GROUP BY
  test_type, result`) -- no new architecture, 1-2 new `DataStorage`
  query methods following existing method shapes.

**Missing fields:** `group_name` (blocking), `position_in_group`
(nice-to-have). Everything else the statistics view needs
(`test_type`/`result`/`stop_reason`/timestamps) already exists.

### 7. Traceability requirements

Group and position-within-group are the only two traceability dimensions
still free-text-only (`event_log`) rather than structured columns --
directly addressed by item 6's proposed schema addition. Battery Type/
Relay Matrix/SMU/DMM/DAQ are all already structured `run_summary` columns
for every workflow that uses them. Minor, non-blocking inconsistency: NTC
Group Scan doesn't echo `"Battery selected: {type}"` into `event_log` the
way Monitor/Charge/Discharge do (the value is still captured structurally
in `run_summary.battery_type` -- this is a narration-style gap, not a
data gap).

### 8. Runtime preparation -- consistency check

This standardization batch is consistent with, and strengthens,
`Runtime -> Enabled Groups -> NTC Presence Check -> CycleSequence ->
ChargeSequence -> DischargeSequence`:
- **Single source of truth preserved:** `enabled` already lives inside
  `BATTERY_GROUPS`; the naming change is a rename within the same
  structure; `group_name` is additive to the existing schema.
- **No duplicate ownership models:** the hardware-test recommendation
  (item 4) is explicitly additive, to avoid creating a second, narrower
  hardware-selection path that can't reach unassigned devices.
- **No duplicate charge/discharge implementations:** unaffected by this
  batch, and **still an open item from Section 46** -- `main.py`'s legacy
  `TestExecutor`/`ChargeCycle`/`DischargeCycle` path is still live and
  still needs retiring before Runtime ships. Restated here so it isn't
  lost among this round's changes.

### GO / NO-GO

**GO for this standardization work**, with the naming migration's open
(a)/(b) decision (item 1) requiring operator confirmation before that
specific rename is executed, and the `group_name`/`position_in_group`
schema addition (item 6) and additive hardware-test path (item 4) as the
concrete follow-up implementation items. No finding here blocks proceeding
toward Runtime implementation; `main.py` retirement (Section 46) remains
the standing prerequisite, unchanged by this review.

---

## 48. Group Hardware Ownership Model -- Multi-Matrix Topology (B1-B4/C1-C4) and the Position/Channel Storage Fix

**Purpose:** Section 47 left the group-naming semantics open (1:1 rename vs.
family reorganization). This section resolves that: groups are **hardware
ownership sets**, not workflow/battery-type/test-type families. Naming is
`<matrix letter><partition number>` -- e.g. `B1..B4` partition
`MATRIX_NUMATO_202`'s 32 channels into four independent 8-position groups;
`C1..C4` do the same for `MATRIX_NUMATO_203`. Any group can run any
supported workflow (Monitor Battery, Monitor Battery Scan, NTC Group Scan,
Charge/Discharge Battery, future Cycle Battery) -- nothing about a group's
name implies which workflows it supports; that's determined entirely by
which hardware roles are actually assigned to it (`smu`/`dmm`/`daq`/
`ntc_daq` each independently `None`-or-assigned, exactly as today).
**Documentation-only session -- no implementation code was changed.**
docs/FAQ.md Section 16 carries the same findings in Q&A form;
docs/MILESTONES.md records the review.

### The naming scheme itself fits the current design (confirmed, unchanged from Section 47)

`group` is used everywhere as an opaque string dict-key (`BATTERY_GROUPS.keys()`,
`if group not in dev_cfg.BATTERY_GROUPS`, `.strip().upper()`) -- no code
assumes single-letter format. `B1`/`C1` are exactly as valid a key as `A`
was. This part requires zero code change.

### The real blocker: `BATTERY_CHANNELS` is a flat, global position/relay-address space -- and a validator bug proves it

`BATTERY_CHANNELS` (`config/devices.py`) is one dict keyed by an
ever-increasing "global position" number, with `relay_address` derived
directly from that global index (`resolve_group_position()` computes
`global = position_start + position_in_group - 1`; `relay_address` for
Group A's positions is literally that same global number). This has been
silently correct only because exactly one physical relay matrix has ever
been populated (Group A on `MATRIX_NUMATO_202`) -- one matrix, one flat
namespace, nothing to collide.

**It breaks the moment a second physically distinct matrix is populated**
-- which is exactly what Group C1 (`MATRIX_NUMATO_203`) does. Confirmed by
direct inspection of `utils/device_validator.py`:

- `_check_duplicate_relay_identifiers()` (lines 142-162) flags any
  `relay_address` value that repeats *anywhere* in `BATTERY_CHANNELS`, with
  **no association between a channel and which relay matrix it's actually
  wired to**. B1's position 1 (`relay_address=1` on `MATRIX_NUMATO_202`)
  and C1's position 1 (`relay_address=1` on `MATRIX_NUMATO_203`) are two
  legitimately different physical relays that happen to share a channel
  *number* -- this validator would report them as a duplicate-relay
  collision, a false positive, the moment both are populated.
- `_check_relay_count_consistency()` (lines 193-224) loops every configured
  relay matrix and checks *every* `BATTERY_CHANNELS` entry's
  `relay_address` against *that* matrix's channel count -- again with no
  per-entry matrix association.
- `_check_battery_groups()` (lines 165-190) assumes every `BATTERY_CHANNELS`
  position falls inside exactly one contiguous `BATTERY_GROUPS`
  `position_start..position_end` range -- a model that only makes sense
  for one continuous global sequence, not per-matrix-partitioned groups.

**Root cause, stated plainly:** positions are *indexed into* a shared
global table via `position_start`/`position_end` arithmetic, not *owned
by* the group. This is precisely the "groups are hardware ownership sets"
philosophy this review is asked to confirm -- the current storage model
contradicts it structurally, independent of naming.

### Recommended model: positions live inside each group

```python
BATTERY_GROUPS = {
    "B1": {
        "relay_matrix": "MATRIX_NUMATO_202",
        "smu": "PRIMARY_SMU", "dmm": "MAIN_DMM", "daq": "MAIN_DAQ",
        "ntc_daq": None,   # falls back to "daq" once the rack DAQ serves NTC too
        "battery_type": "SB", "test_setpoints": {...}, "enabled": True,
        "positions": {
            1: {"relay_address": 1, "daq_voltage_ch": "Dev1/ai0",
                "daq_current_ch": "Dev1/ai8", "daq_ntc_ch": "Dev1/ai16",
                "fuse_rating_a": 2.0, "enabled": True},
            # ... 2..8
        },
    },
    "C1": {
        "relay_matrix": "MATRIX_NUMATO_203",
        "smu": None, "dmm": None, "daq": None,   # not yet wired for charge/discharge
        "ntc_daq": "NTC_DAQ_USB6211",
        "battery_type": None, "test_setpoints": None, "enabled": True,
        "positions": {1: {"relay_address": 1, "daq_ntc_ch": "Dev2/ai0", ...}, ...},
    },
}
```

`relay_address` is now scoped to its own group's `relay_matrix` --
`B1[1]["relay_address"]=1` and `C1[1]["relay_address"]=1` coexist without
contradiction, because they're keyed under groups pointing at different
physical matrices. No shared global namespace remains to collide in.
`hardware_for_group(group)` is extended to also return `positions`; no new
resolution mechanism, the same function every workflow already calls.

**Operator-facing behavior is unchanged.** `_select_battery_position()`'s
prompt already reads `"Position within Group {group} (1-{size})"` --
global position numbers have always been an internal-only detail, never
shown to the operator. Positions 1..8 *within a group* remains exactly
right; what changes is that this range is now the group's own dict, not
an indirection into a separate global table.

### Convergence with the Section 47 `group_name`/`position_in_group` migration

`measurements`/`run_summary`/`event_log`'s `channel` column (today: "the
global position") and the pending `position_in_group` column are not two
separate concerns -- once `group_name` disambiguates a run, `channel` no
longer needs global uniqueness and can simply become `position_in_group`
directly. Recommend sequencing the position-ownership redesign and the
Section 47 database migration together, using the final names (`B1`,
`C1`, ...) directly -- no reason to migrate through an intermediate
naming scheme.

### Files affected

**Pure naming (opaque key rename):** `config/devices.py::BATTERY_GROUPS`
keys and comments only -- unchanged from Section 47's finding.

**Structural (position/channel ownership redesign) -- confirmed by exact
search of every `BATTERY_CHANNELS`/`resolve_group_position`/
`group_for_position`/`position_start`/`position_end` reference:**
- `config/devices.py` -- `BATTERY_CHANNELS` absorbed into each group's
  `positions`; `resolve_group_position()`/`group_for_position()` rewritten
  or removed (no more global-position arithmetic); `position_start`/
  `position_end` fields retired.
- `test.py` -- every caller: `_select_battery_group()` (:3602),
  `_select_battery_position()` (:3618), `_select_relay_scope()` (:2032),
  `_select_group_with_hardware_summary()` (:3705), `_run_monitor_battery()`
  (:3885-3888), `_run_monitor_battery_scan()` (:4054),
  `_run_charge_or_discharge()` (:4229-4232), `_run_ntc_group_scan()`
  (:4417, 4451-4452), `test_sensors()`'s Test 6 (:2216), the startup
  config self-test (:293-310).
- `test_control/monitor_battery_scan_sequence.py` -- `DAQ_CHANNEL_0 =
  BATTERY_CHANNELS[1]["daq_voltage_ch"]` (line 85) must become
  group-relative, not a hardcoded reference to global position 1.
- `utils/device_validator.py` -- `_check_duplicate_relay_identifiers()`/
  `_check_relay_count_consistency()`/`_check_battery_groups()` (lines
  142-224) must become matrix-scoped (validate uniqueness/range *within*
  each group's own `relay_matrix`) -- this is the actual fix for the bug
  described above, not a byproduct of the rename.
- `config/settings.py::GROUP_SIZE` -- comment references only; not
  consumed by live logic today, no functional change needed.

### Database impact

Confirmed: store `group_name`/`position_in_group` using the final names
(`"B1"`, `"C1"`, ...) directly, per Section 47's already-designed
additive migration -- this topology clarification doesn't change that
migration's shape, only confirms the values it will store. The
position-ownership redesign makes `position_in_group` a directly
available value at every call site (a group's own `positions` dict key),
removing the `resolve_group_position()` indirection that currently
produces it.

### Runtime impact

Runtime should schedule **groups**, not relay matrices -- a matrix is a
shared physical resource, not a unit of work. Under this topology, B1-B4
sharing `MATRIX_NUMATO_202` (and, per the described real hardware, the
same rack DMM/SMU/DAQ) are exactly one hardware set in Section 46's
resource-partition model: **B1-B4 cannot run concurrently with each
other, only with C1-C4** (a different matrix). This is a concrete,
useful instance of Section 46's shared-resource concurrency constraint,
not a new concern -- the four sub-groups per matrix are four
independently addressable battery positions sharing one exclusive
hardware stack, not four independent execution slots.

### GO / NO-GO

**GO for adopting this group-ownership model and naming scheme.** The
naming itself was never the blocker; the position/channel storage
redesign is required regardless of naming, because the current model
already has a latent validator bug that triggers the moment a second
physical relay matrix (Group C1) is populated. Recommend implementing the
position-ownership redesign and the Section 47 `group_name`/
`position_in_group` migration together, using `B1`/`C1`-style names
directly, before Group C1's hardware is exercised for real.

---

## 49. Final Group Topology, Position Ownership Structure, and Validator Redesign Plan

**Purpose:** Section 48 left the naming scheme confirmed but the exact
topology and A1's enabled state open. This section locks the final,
production group topology, the recommended `BATTERY_GROUPS[group]
["positions"]` structure (with a correction to Section 48's own sketch),
the exact validator redesign, and A1's resolved enabled/hardware state.
**Documentation-only session -- no implementation code was changed.**
docs/FAQ.md Section 17 carries the same findings in Q&A form.

### Final topology (locked)

```
MATRIX_NUMATO_201 -> A1, A2, A3, A4   (channels 1-8, 9-16, 17-24, 25-32)
MATRIX_NUMATO_202 -> B1, B2, B3, B4   (channels 1-8, 9-16, 17-24, 25-32)
MATRIX_NUMATO_203 -> C1, C2, C3, C4   (channels 1-8, 9-16, 17-24, 25-32)
```

**Active groups:** `B1` (existing rack DMM/SMU/DAQ), `C1` (NI USB-6211,
NTC-only). **A1 is disabled** -- see the resolved decision below. All
other groups (`A2-A4`, `B2-B4`, `C2-C4`) exist as disabled placeholders
with position/`relay_address` assignments already reserved on their
owning matrix, so activating one later never requires reassigning
`relay_address` ranges already claimed by a sibling group on the same
matrix.

**Note:** `MATRIX_NUMATO_201` is the source of the existing
`NUMATO_RELAY_MATRIX_CONFIG` backward-compat alias -- the exact default
`main.py`'s still-live legacy path (Section 46) already targets. A1 and
`main.py`'s legacy default share the same physical instrument; retiring
`main.py` and standing up A1 are related future work on the same matrix.
Separately, the long-standing stale comment at `config/devices.py:514-516`
(tracked in `docs/TODO.md`, previously "Group A ... MATRIX_NUMATO_201"
when the code actually pointed at 202) resolves itself under this
topology -- A1 really does own 201 now.

### A1 resolution: disabled, zero hardware roles assigned

Three alternatives were reviewed:

1. **Enabled, full hardware assignment** -- rejected. Would require either
   a second physical DMM/SMU/PSU stack (not confirmed to exist) or sharing
   B1's "existing rack" instruments across two physically separate
   matrices, which would silently couple A1 and B1 into one hardware set
   for concurrency purposes despite being on different matrices --
   undermining the "one matrix = one independent hardware set" model this
   topology is built on.
2. **Disabled until hardware is assigned** -- **adopted.**
3. **Enabled, relay-only** -- rejected. Does not achieve "relay-only" given
   current code: Monitor Battery, Monitor Battery Scan, Charge Battery,
   and Discharge Battery all call `_select_group_with_hardware_summary()`
   with the default `required_roles=("relay_matrix","smu","dmm","daq")` --
   all four, not a subset. A1 with zero of `smu`/`dmm`/`daq` assigned
   would fail every one of those four workflows immediately with
   `[FAIL] Group A1 has no smu, dmm, daq assigned`. Only NTC Group Scan
   (`required_roles=("ntc_daq",)`) could ever succeed on a
   hardware-incomplete group, and A1 has no `ntc_daq` either.

**Principle applied, and why C1 is not the same situation despite also
lacking `smu`/`dmm`/`daq`:** enable a group once it has at least one
assigned hardware role giving it at least one genuinely working workflow.
C1 clears this bar (`ntc_daq` assigned, NTC Group Scan succeeds today);
A1, as specified, has zero roles assigned and would fail every workflow
with no exception.

**Cost of disabling A1: none for relay hardware bring-up.**
`test.py::_select_relay_scope()` (Relay Functional Validation / Matrix
Scan) already deliberately bypasses `BATTERY_GROUPS[group]["enabled"]` --
documented as a previously-fixed bug (see Section 47/48) -- so
`MATRIX_NUMATO_201`'s physical relay hardware remains fully testable
regardless of A1's `enabled` state.

### Recommended `positions` structure -- corrected from Section 48's sketch

Section 48's own example reset `relay_address` to 1-8 per group. That is
wrong for groups sharing one physical matrix: B1-B4 all live on the same
32-channel `MATRIX_NUMATO_202`, so the physical channel count does not
shrink just because it is partitioned across four group entries --
`relay_address` must stay unique across every group sharing a
`relay_matrix` (B1 owns 1-8, B2 owns 9-16, B3 owns 17-24, B4 owns 25-32),
and is only free to repeat across *different* matrices (B1's channel 1
and C1's channel 1 legitimately coexist). This is the precise meaning of
"(matrix, relay)-aware."

```python
BATTERY_GROUPS = {
    "A1": {
        "relay_matrix": "MATRIX_NUMATO_201",
        "smu": None, "dmm": None, "daq": None, "ntc_daq": None,
        "battery_type": None, "test_setpoints": None,
        "enabled": False,
        "positions": {
            1: {"relay_address": 1, "daq_voltage_ch": None, "daq_current_ch": None,
                "daq_ntc_ch": None, "fuse_rating_a": 2.0, "enabled": True},
            # ... 2..8, relay_address 2..8
        },
    },
    "A2": {  # disabled placeholder, SAME matrix as A1
        "relay_matrix": "MATRIX_NUMATO_201", "enabled": False,
        "positions": {1: {"relay_address": 9, ...}, ...},   # continues 201's numbering
    },
    # A3 -> relay_address 17-24, A4 -> 25-32, same matrix
    "B1": {
        "relay_matrix": "MATRIX_NUMATO_202",
        "smu": "PRIMARY_SMU", "dmm": "MAIN_DMM", "daq": "MAIN_DAQ", "ntc_daq": None,
        "battery_type": "SB", "test_setpoints": {...}, "enabled": True,
        "positions": {1: {"relay_address": 1, ...}, ..., 8: {"relay_address": 8, ...}},
    },
    # B2/B3/B4 -> relay_address 9-16 / 17-24 / 25-32, same matrix, disabled placeholders
    "C1": {
        "relay_matrix": "MATRIX_NUMATO_203",
        "smu": None, "dmm": None, "daq": None, "ntc_daq": "NTC_DAQ_USB6211",
        "battery_type": None, "test_setpoints": None, "enabled": True,
        "positions": {1: {"relay_address": 1, ...}, ..., 8: {"relay_address": 8, ...}},
    },
    # C2/C3/C4 -> relay_address 9-16 / 17-24 / 25-32, disabled placeholders
}
```

Per-position `"enabled"` carries over unchanged from today's
`BATTERY_CHANNELS[i]["enabled"]` -- lets one position inside an active
group be individually disabled (e.g. known-bad wiring) without disabling
the whole group. **`NTC_DAQ_USB6211` is a distinct device from
`NTC_DAQ_USB6210`** (introduced for what is now B1) -- both belong in
`USB_DAQ_DEVICES` side by side, one per group needing temporary NTC-only
acquisition; neither replaces the other.

### Validator redesign -- exact function-level plan

| Function | Change |
|---|---|
| `_check_duplicate_relay_identifiers()` | Key the "seen" map by `(relay_matrix, relay_address)`, resolved per group, instead of `relay_address` alone. |
| `_check_battery_groups()` | **Retire entirely** -- once positions live inside their owning group, there is no external global table a position could ever fall outside of; the invariant it protects becomes structurally impossible to violate. |
| `_check_relay_count_consistency()` | Loop *per group*: resolve that group's own `relay_matrix`'s channel count, validate only that group's own `positions` against it -- replaces today's full matrix x `BATTERY_CHANNELS` cross-product with a simpler per-group loop. |

**Disabled groups should still be validated for internal consistency**
(not skipped) -- catching a `relay_address` collision between, say, B1's
real positions and B2's placeholder positions at config-load time is
exactly the hygiene this validator exists for, before it could resurface
as a real hardware conflict the moment `enabled` is later flipped to
`True`.

### Menu impact -- confirmed, no change required

`test.py::_select_battery_group()` already lists every `BATTERY_GROUPS`
entry (disabled ones shown with a caveat, rejected on selection) --
already exercised and correct for today's disabled placeholders. Twelve
groups (three active, nine disabled) exhibit identical behavior to
today's four, through the same unchanged function. The one cosmetic-only
observation: the listing will show 12 lines instead of 4 -- optional
future polish (filter to enabled-only, or group the display by matrix),
not required now.

### Database planning -- confirmed simpler, unchanged from Section 48

`position_in_group` becomes the literal `positions` dict key at every
call site once this redesign lands -- no `resolve_group_position()`
arithmetic needed. The existing `channel` INTEGER column (today: "global
position," a concept this redesign retires) can be repurposed directly as
`position_in_group`'s value going forward.

### GO / NO-GO

**GO for this final topology and structure.** A1: disabled, zero hardware
roles, `MATRIX_NUMATO_201`, ready to enable the moment any real hardware
role is assigned. B1/C1: enabled, as already designed in Section 48.
Position ownership, validator redesign, and the database migration
(Section 47) should be implemented together, in that order, using these
final names.

---

## 50. main.py Legacy Path Review -- Impact of the Approved Topology (Pre-Implementation Check)

**Purpose:** before implementing the group topology (Section 49) and the
position-ownership redesign, this section reviews `main.py` and every
module reachable from it, to determine (a) whether it has any dependency
on `BATTERY_GROUPS`/`BATTERY_CHANNELS` that the redesign could break, and
(b) what would actually happen if `main.py` were executed today, exactly
as it exists. **Documentation-only session -- no code was changed.**

### Execution chain

```
main.py::main()
  -> validate_settings(Settings)                          [utils/validators.py]
  -> validate_devices_or_raise(dev_cfg)                    [utils/device_validator.py]
  -> HardwareManager(Settings, relay_cfg=dev_cfg.NUMATO_RELAY_MATRIX_CONFIG)
  -> hw.connect_all()
  -> ResultManager(settings=Settings)                      [test_control/result_manager.py]
  -> TestExecutor(hw=hw, storage=result_mgr.storage, settings=Settings)  [test_control/test_executor.py]
       -> constructs SafetyMonitor, ChargeCycle, DischargeCycle, BatteryTestSequence
  -> executor.run(channels=args.channels, token=token)
       -> BatteryTestSequence.run(channels or Settings.ACTIVE_CHANNELS, token)
            for ch in channels:   # raw ints 1-8, never resolved via any group
                relay.close(ch)
                charge_cycle.run(ch, data_collector, token, battery_cfg=None)   # battery_cfg NEVER passed
                discharge_cycle.run(ch, data_collector, token, battery_cfg=None)
                relay.open(ch)
  -> result_mgr.generate_report(result.run_id)   [data/report.py -- stub, no-op]
  -> hw.disconnect_all()
```

### Key finding: this path is safety-blind if actually run today, independent of the topology work

`ChargeCycle.run()`'s sampling loop reads `self.daq.read_all_batteries()`
(`hardware/daq.py`), which has always been a hardcoded stub:
```python
def read_all_batteries(self) -> dict:
    return {i: {"voltage_v": 0.0, "current_a": 0.0, "ntc_v": 0.0} for i in range(1, 9)}
```
Every voltage/current reading `ChargeCycle`/`DischargeCycle`/
`BatteryTestSequence._read_current()` ever sees is hardcoded `0.0`,
regardless of what's actually connected. If `main.py` were run today
against a real battery: `SafetyMonitor.check()` is evaluated against fake
zero readings and can never detect a real overvoltage/overcurrent; the
EOC condition (`v >= voltage_limit_v`) is never true, so a charge cycle
would run the full `CHARGE_TIMEOUT_S` (7200s / 2 hours) sourcing real
current via the (real) SMU, completely unmonitored; `is_safe_to_switch_relay(0.0)`
always returns `True`. No reverse-polarity check exists in `ChargeCycle`/
`DischargeCycle` either (unlike `ChargeSequence`/`DischargeSequence`'s
`_check_battery_polarity()`). Pre-existing, not introduced by this
review's subject -- but it is the concrete, literal answer to "what would
happen if executed today," and belongs on record as a standing risk.

### Configuration dependency review

| Dependency | Where | Conflicts with the approved topology? |
|---|---|---|
| `BATTERY_CHANNELS` | Not read anywhere in the execution chain. Only read by `utils/device_validator.py`'s checks, reachable from `main.py:82`. | Only at startup -- exactly the function Section 49 already plans to redesign. |
| `BATTERY_GROUPS` | Same -- startup validation only (`_check_battery_groups()`), never read during execution. | Same. |
| `relay_address` | Not referenced at all -- `BatteryTestSequence.run()` calls `relay.close(ch)` with the raw integer from `Settings.ACTIVE_CHANNELS`. | None. |
| Global channel numbering | `Settings.ACTIVE_CHANNELS = list(range(1, 9))`. | Conceptually incompatible with group ownership, but not broken by it -- no shared code path. |
| Group A/B/C/A1-C4 naming | Not referenced at all. | None. |
| `NUMATO_RELAY_MATRIX_CONFIG` | `main.py:94`, hardcoded relay target. | Real, but pre-existing and unrelated to this redesign -- see below. |
| Legacy aliases | `NUMATO_RELAY_MATRIX_CONFIG = ETHERNET_DEVICES["MATRIX_NUMATO_201"]`. | Same as above. |

### What would happen today

`main.py` would connect to `MATRIX_NUMATO_201` (via the legacy alias),
`PRIMARY_SMU` (`HardwareManager`'s positional default), `MAIN_DAQ` -- and
**no DMM at all** (`main.py:94` never passes `dmm_cfg`). Under the
approved topology, `MATRIX_NUMATO_201` is A1's matrix, and **A1 is
disabled with zero hardware assigned** -- `main.py` ignores this
entirely; it never reads `BATTERY_GROUPS`/`enabled` at all. It would
attempt to charge/discharge whatever is wired to channels 1-8 of
`MATRIX_NUMATO_201` using global `Settings` defaults, **not** B1's or
C1's real, approved hardware assignment. No workflow fails loudly --
hardware connects and the sequence runs, blind to real telemetry, per the
finding above. `main.py` has no concept of groups (old or new), so the
naming change is invisible to it either way.

### Legacy retirement impact

The approved topology does not make `main.py` more fragile -- it has zero
dependency on `BATTERY_GROUPS`/`BATTERY_CHANNELS` in its execution chain.
What the topology work does is sharpen the existing Section 46 retirement
prerequisite with a second, concrete reason: `main.py`'s hardcoded relay
target is now, under the approved topology, an explicitly disabled group
with no assigned hardware -- it targets exactly the one matrix everyone
has agreed isn't ready, while ignoring the two that are. Hidden assumption
worth surfacing: `BATTERY_GROUPS[group]["enabled"]` is enforced only by
`test.py::_select_battery_group()` -- it provides zero protection against
`main.py` operating on a disabled group's hardware, since `main.py` never
consults it.

### BATTERY_CHANNELS migration risk -- silent, not a crash

`utils/device_validator.py::_check_duplicate_relay_identifiers()`/
`_check_battery_groups()` read `BATTERY_CHANNELS` via `getattr(dev_cfg,
"BATTERY_CHANNELS", {})` -- a graceful default, not a hard dependency. If
`BATTERY_CHANNELS` is removed as part of the position-ownership redesign
without updating these functions in the *same* change, they will not
crash -- they will silently validate an empty dict and stop catching
relay-duplicate/coverage bugs at all, with no error and no warning. This
confirms (does not change) Milestone XV's existing plan: the validator
rewrite must land together with the `positions` restructure, not after it.

### Implementation readiness

| Dependency | Readiness |
|---|---|
| `BATTERY_CHANNELS`/`BATTERY_GROUPS` in `main.py`'s execution chain | SAFE TO DEFER -- no dependency exists |
| `BATTERY_CHANNELS`/`BATTERY_GROUPS` in `utils/device_validator.py` (reachable from `main.py:82`) | MUST BE CHANGED BEFORE/WITH IMPLEMENTATION -- same change as the `positions` restructure |
| `relay_address` | SAFE TO DEFER -- unused |
| Global channel numbering (`ACTIVE_CHANNELS`) | SAFE TO DEFER -- independent of this redesign; real fix is `main.py` retirement (Section 46) |
| Group A/B/C/A1-C4 naming | SAFE TO DEFER -- unused |
| `NUMATO_RELAY_MATRIX_CONFIG`/legacy aliases | NEEDS ATTENTION -- part of the standing `main.py` retirement work, now sharpened (targets a disabled, hardware-empty group) |
| `DAQ.read_all_batteries()` stub (new finding) | NEEDS ATTENTION -- a real safety gap if `main.py` is ever run against real hardware before retirement; not caused by the topology work, surfaced by this review |

### GO / NO-GO

**GO for proceeding with the position-ownership redesign and validator
rewrite as planned in Section 49** -- no blocker exists in `main.py`'s
own execution chain. The two items needing attention (`main.py`'s
hardcoded relay target, and the `DAQ.read_all_batteries()` stub) are
pre-existing risks unrelated to this specific redesign, both already
subsumed by the standing `main.py` retirement prerequisite (Section 46) --
tracked, not blocking.

---

## 51. Temperature Monitoring as a First-Class Feature -- Dual DAQ Ownership Model (Option A) and NTC Acquisition Pipeline

**Purpose:** implements real temperature acquisition for Monitor Battery,
Charge Battery, and Discharge Battery, resolving the architectural
question raised in a prior review (dual-DAQ ownership: a group's general
`"daq"` role vs. its `"ntc_daq"` role, which may be a physically different
instrument). **Implemented this session** -- not a design-review-only
entry; see the Implementation Readiness table below for exactly what
changed.

### Decision: Option A -- HardwareManager owns a fifth device role

```
BATTERY_GROUPS -> hardware_for_group() -> HardwareManager
                                             |- Relay
                                             |- DMM
                                             |- SMU
                                             |- DAQ
                                             `- NTC_DAQ
```

`HardwareManager.__init__()` gained an optional `ntc_daq_cfg` parameter
(default `None`, fully backward compatible -- `main.py`'s call site is
unaffected). Three outcomes, resolved once at construction:
- `ntc_daq_cfg is None` -> `self._ntc_daq = None` (group has no NTC
  acquisition capability yet -- e.g. A1, or any group before hardware is
  assigned).
- `ntc_daq_cfg is daq_cfg` (identity, not equality -- true exactly when
  `hardware_for_group()`'s `"ntc_daq"` fell back to the group's own
  `"daq"`) -> `self._ntc_daq = self._daq`. **The same physical instrument
  is never connected twice** -- this is the eventual production shape,
  one rack DAQ serving every role.
- Otherwise -> `self._ntc_daq = DAQ(ntc_daq_cfg)`, a genuinely separate
  driver instance and connection (today's real case: `MAIN_DAQ` vs. the
  temporary `NTC_DAQ_USB6210`/`NTC_DAQ_USB6211`).

`connect_all()` (both strict and lenient paths), `disconnect_all()`, and
`health_check()` all handle the shared-instance case by identity check
(`self._ntc_daq is not self._daq`) before treating it as a second device
to connect/disconnect -- confirmed by direct test: constructing
`HardwareManager` with a group whose `ntc_daq` falls back to `daq`
produces `mgr.ntc_daq is mgr.daq == True`; a group with a genuinely
separate NTC device produces two independent `DAQ` instances. Verified
programmatically for both cases before this was considered done.

### Per-position acquisition model (confirmed correct)

Monitor Battery, Charge Battery, and Discharge Battery each read *only*
the NTC channel for the position they are actively operating on
(`BATTERY_CHANNELS[channel]["daq_ntc_ch"]`, resolved by the caller exactly
where `relay_address` already is) -- once per sampling-loop iteration,
the same cadence as their existing DMM/SMU reads. This deliberately does
**not** continuously scan every position's NTC in the group; that remains
NTC Group Scan's distinct job. Cycle Battery will inherit this model
automatically once built as a composition over Charge/DischargeSequence.

### Safety integration -- two different mechanisms, deliberately

- **Charge/Discharge:** `SafetyMonitor.check(v, i, temp_c, mode=...)` already
  existed and already evaluated `temp_c` -- it was simply never supplied a
  non-`None` value. No change to `check()` itself; `t_c` in each sequence's
  sampling loop is now the real, classified reading instead of a hardcoded
  `None`.
- **Monitor Battery:** does not source/sink current, so it has no real
  `current_a` to pass into `check()` -- doing so would also silently start
  enforcing voltage/current limits Monitor Battery has never enforced
  before, a behavior change beyond a temperature-only integration. New
  `SafetyMonitor.check_temperature(temp_c)` -- a small, additive method
  reusing the existing `_temp_max()` resolution, changing nothing about
  `check()` -- gives Monitor Battery the same overtemperature enforcement
  without that side effect. `battery_cfg` is now threaded into
  `MonitorBatterySequence.run()` (new, optional parameter) specifically so
  `set_battery_limits()` can resolve the battery-type-specific
  `max_temp_c`, not just the global `Settings.BAT_TEMP_MAX_C` fallback.
- Both paths raise `SafetyViolationError` on an unsafe reading, routed
  through the existing `run_guarded()` safety-shutdown branch unchanged --
  no new shutdown mechanism.

### NTC presence/fault handling in a continuous loop

A reading classified `PRESENT` (`hardware/temperature.py::
classify_ntc_presence()`) converts to Celsius; `ABSENT`/`FAULT` leaves
`temp_c` as `None` (nothing to check or store) and logs one `event_log`
`WARNING` **per state transition**, not per sample -- a persistent fault
during an up-to-2-hour charge would otherwise write one row per ~1s
sample. The same throttling applies to a `DAQError` on the read itself.

### Implementation Readiness (what actually changed)

| Component | Change |
|---|---|
| `test_control/hardware_manager.py` | `ntc_daq_cfg` param + `ntc_daq` property + connect/disconnect/health_check wiring (Option A, above) |
| `test_control/safety_monitor.py` | New `check_temperature(temp_c)` method, additive, `check()` unchanged |
| `test_control/monitor_battery_sequence.py` | `daq=None` constructor param; `run()` gains `ntc_channel`/`battery_cfg`; per-iteration NTC read -> `check_temperature()` -> `record_measurement(temp_c=...)`/`_render_frame(battery_temp=...)` |
| `test_control/charge_sequence.py` / `discharge_sequence.py` | `run()` gains `ntc_channel`; per-iteration NTC read fills the previously-`None` `t_c` fed into the existing `check()` call |
| `test.py` | `_run_monitor_battery()`/`_run_charge_or_discharge()`: pass `ntc_daq_cfg=hw["ntc_daq_cfg"]` into `HardwareManager`; pass `daq=hw_mgr.ntc_daq` into the sequence constructor (repurposing ChargeSequence/DischargeSequence's previously-unused `daq` parameter for exactly the extension point its own comment anticipated); pass `ntc_channel=ch_cfg.get("daq_ntc_ch")` into `sequence.run()`; log `"NTC DAQ selected: ..."` when configured |

All changes are additive with `None`-safe defaults -- omitting `ntc_daq_cfg`/`ntc_channel`/`daq` anywhere preserves prior behavior exactly (temperature stays `"N/A"`, never checked). Verified: full compile check across all six modified files; `HardwareManager` dual-DAQ construction tested programmatically for both the shared-instance and distinct-instance cases; `SafetyMonitor.check_temperature()` unit-verified (None/safe/unsafe, with and without `battery_cfg`); `_run_monitor_battery()` and `_run_charge_battery()` dry-run end to end with no real hardware attached -- both fail cleanly at the expected real-network boundary (Numato relay matrix unreachable), with no exception from any new code path, confirming the full pipeline is wired correctly before real hardware is available.

**Explicitly out of scope for this pass, tracked as follow-ups (docs/TODO.md):** a separate, non-fatal *warning* threshold (below the existing critical `max_temp_c`) is new logic, not yet built; `run_summary`-level temperature aggregation (min/max/avg per run, mirroring the still-deferred Charge/Discharge voltage-stat enrichment) is not added; legacy `main.py` integration remains out of scope, structurally blocked by its lack of group awareness (Section 50).

### Database behavior

**Tables containing temperature information:** `measurements` (`temp_c` column, pre-existing, now populated with real values for `test_type` in `{"monitor", "charge_battery", "discharge_battery"}` when NTC hardware is configured for the group) and `event_log` (new `"NTC DAQ selected: ..."` INFO entry, throttled `WARNING` entries on presence/fault transitions). **`run_summary` gains no new columns in this pass** -- deliberately deferred, mirroring the already-standing decision to defer Charge/Discharge's own voltage-stat aggregation.

**Fields populated:** `measurements.temp_c` is a real float whenever (a) the group resolves an `ntc_daq` (directly or via the `"daq"` fallback), (b) the active position has a `daq_ntc_ch` entry, and (c) the NTC reading classifies `PRESENT`. Otherwise `NULL` -- the same graceful-degradation convention every other optional telemetry field in this schema already uses.

**Querying temperature history:** no new query helper -- `DataStorage.get_measurements(run_id=..., channel=...)` already returns `temp_c` like any other column, e.g. `SELECT timestamp, channel, temp_c FROM measurements WHERE run_id=? AND temp_c IS NOT NULL ORDER BY id`.

**Group History/Group Statistics reuse:** yes, once the already-pending `group_name`/`position_in_group` migration (Section 47) lands -- that migration, not this one, is what makes group-scoped cross-run queries possible at all. Temperature itself needs no additional migration; it already lives in `measurements` keyed by the same `run_id`/`channel` any future group-centric query already needs to join on.

**Complete data flow:**
```
NTC divider voltage
  -> DAQ.read_channel(ntc_channel)                    [hardware/daq.py, via HardwareManager.ntc_daq]
  -> classify_ntc_presence(v)                          [hardware/temperature.py]
       PRESENT -> ntc_voltage_to_celsius(v) -> temp_c
       ABSENT/FAULT -> temp_c stays None; event_log WARNING (once per transition)
  -> Safety check
       Monitor Battery:   SafetyMonitor.check_temperature(temp_c)        [new]
       Charge/Discharge:  SafetyMonitor.check(v, i, temp_c, mode=...)    [existing, now real]
       unsafe -> SafetyViolationError -> run_guarded() -> emergency_stop()
                 -> finish_run_summary(stop_reason=SAFETY_VIOLATION)
  -> Database storage
       storage.record_measurement(temp_c=temp_c, ...)  [measurements.temp_c]
       storage.log_event(...)                          [NTC selection / fault-transition entries]
  -> Reporting
       _render_frame(battery_temp=temp_c, ...)          [live console display -- ExecutionFrame]
       run_summary_report.py::render_run_summary()      [unchanged -- no temp_c surfaced yet,
                                                           since run_summary has no aggregate column]
```

### USB -> PXI migration -- confirmed unchanged

`HardwareManager` receives `ntc_daq_cfg` as a plain config dict; `hardware/daq.py::DAQ` remains device-form-factor-agnostic (pure `nidaqmx`, no PXI-vs-USB-specific code, confirmed in an earlier review). Migrating from the temporary USB NI DAQ to the future PXI DAQ requires exactly: repoint or remove `BATTERY_GROUPS[group]["ntc_daq"]` (falls back to `"daq"` automatically) and update `BATTERY_CHANNELS[...]["daq_ntc_ch"]` channel strings to the PXI DAQ's real per-position wiring. Zero changes to `HardwareManager`, `MonitorBatterySequence`/`ChargeSequence`/`DischargeSequence`, `SafetyMonitor`, or any database/UI code -- confirmed, not just asserted, by the fact that every new code path added this session reads `ntc_channel`/`daq` purely through parameters and config, never a hardcoded device identity.

---

## 52. Group NTC Pre-Check -- One-Time Full-Group Snapshot Before Charge/Discharge/Monitor Battery

**Purpose:** implements a one-time NTC scan of every position in the
selected group, before the target position's relay ever closes, for
Monitor Battery, Charge Battery, and Discharge Battery -- catching an
open/shorted NTC or unexpected battery absence before the operation
starts, while active-position-only monitoring continues unchanged during
execution. **Implemented this session.**

### Review findings

Confirmed low-risk, backward-compatible, and aligned with the existing
architecture, for one structural reason: **NTC channels are independent
per-position DAQ analog inputs, never routed through the relay matrix**
(established in the Section 51/earlier NTC work). A full-group NTC read
therefore requires zero relay switching and zero SMU/PMU interaction --
it can run entirely before the target position's relay is ever engaged,
using only the already-connected `ntc_daq`. This is the same structural
fact that already made NTC Group Scan possible with no relay/SMU
involvement at all.

### Design: reuse, not duplicate, NTC Group Scan's scan loop

`test.py::_ntc_group_snapshot(storage, daq, group, size, source,
phase_detail=None, log_summary=False)` is a new, shared function
extracted from `_run_ntc_group_scan()`'s own per-position loop --
**`_run_ntc_group_scan()` itself was refactored to call it**, producing
byte-for-byte identical output to before (verified by dry run). The new
pre-check is the second caller, passing `phase_detail="NTC_PRECHECK"` and
`log_summary=True` to get its own distinct measurement tag and
traceability without changing NTC Group Scan's own, more minimal logging
(it only logged on the two failure cases before; that stays true when
called through the shared function too, since `log_summary` defaults to
`False`).

### Where the pre-check runs

Inside `test.py::_run_monitor_battery()`/`_run_charge_or_discharge()`,
immediately after the existing pre-relay traceability `event_log` block
and before `CancellationToken`/relay activation -- the same "caller
already has this information, owns pre-relay bookkeeping" placement
`MonitorBatterySequence`'s own docstring already establishes for
`start_run_summary()`/config-snapshot logging. **No changes to
`ChargeSequence`/`DischargeSequence`/`MonitorBatterySequence` themselves**
-- the pre-check is pure orchestration in `test.py`, exactly where every
other pre-relay step already lives.

### Gating logic -- and a real refinement found during testing

The pre-check aborts the operation (no relay activation, `run_summary`
finished with `stop_reason="SAFETY_VIOLATION"`, `result="FAIL"`) **only
if the SELECTED position itself** comes back not `PRESENT`. A fault on
some *other* position in the group is recorded and logged but never
blocks this run -- it isn't part of what's being operated on.

**Found and fixed during dry-run verification, before considering this
done:** the first implementation treated a `DAQError` on the read itself
(a DAQ connectivity failure) identically to a successfully-read
`ABSENT`/`FAULT` signal -- both hard-aborted the operation. Dry-running
against this development machine (no real NTC hardware attached)
surfaced the problem immediately: every Charge/Discharge/Monitor Battery
run would abort purely because the *temporary* NTC DAQ isn't reachable
today, even though the exact same `DAQError` inside the *active*
monitoring loop (already implemented in Section 51) degrades gracefully
and never aborts. **This pre-check must not be stricter than the loop it
precedes.**

Fixed by adding a `"readable"` field to `_ntc_group_snapshot()`'s
returned dicts -- `True` only when a real ADC value was obtained and
classified; `False` for both "no `daq_ntc_ch` configured" (a config gap)
and a `DAQError` on the read (an infrastructure problem). The gate now
checks `target["readable"] and target["presence"] != PRESENT` -- a DAQ
comms hiccup no longer blocks the run; only a genuine, successfully-read
`ABSENT`/`FAULT` signal does. Re-verified after the fix: the same dry run
that previously hard-aborted now proceeds past the pre-check and fails
later at the real hardware boundary, exactly matching pre-pre-check
behavior.

### Verification

`_ntc_group_snapshot()` unit-tested directly (a fake `DAQError`-raising
DAQ, a fake DAQ returning an open-circuit-range voltage, and a fake DAQ
returning a balanced-divider voltage) -- confirmed `readable=False`/
`presence="fault"` for the first, `readable=True`/`presence="absent"` for
the second, `readable=True`/`presence="present"`/`temp_c=25.0` for the
third. `_run_ntc_group_scan()` dry-run confirmed unchanged output after
the refactor. `_run_monitor_battery()`/`_run_charge_battery()` dry-run
end to end with no real hardware attached -- both now proceed past the
pre-check (8 `measurements` rows recorded for the group snapshot) and
fail cleanly at the same real-network boundary as before this session's
change, confirming the fix restored backward compatibility.

### Database behavior

**What is stored:** one `measurements` row per group position
(`phase_detail="NTC_PRECHECK"`, `test_type` = the same short form the
operation's own sampling-loop rows already use -- `"monitor"`/`"charge"`/
`"discharge"`, not `"monitor_battery"`/`"charge_battery"`/
`"discharge_battery"`, to avoid introducing a third variant of the
already-flagged Section 46 vocabulary split within one run's own
`measurements`). One `event_log` line per position (`INFO` for `PRESENT`,
`WARNING` otherwise), all under the **same `run_id`** as the operation
itself -- the pre-check is part of that run's own story, not an
independent scan with its own `run_summary` row. On a target-position
abort: one additional `ERROR` `event_log` line, and the run's own
`run_summary` row is finished with `stop_reason="SAFETY_VIOLATION"`/
`result="FAIL"` via the existing columns -- no new schema.

**No new `run_summary` columns** -- consistent with Section 51's
deferral of run-level temperature aggregation.

**Querying later:** no new query helper -- `DataStorage.get_measurements(run_id=...,
channel=...)` already returns `phase_detail`, e.g. `SELECT channel, temp_c
FROM measurements WHERE run_id=? AND phase_detail='NTC_PRECHECK' ORDER BY
channel` reconstructs the full group snapshot for that run.

**Group History/Group Statistics reuse:** the same answer as Section 51
-- possible once the already-pending `group_name`/`position_in_group`
migration (Section 47) lands; nothing about this pre-check needs its own
additional migration. One natural future extension worth naming now: once
that migration exists, Group Statistics could add a "pre-check catch
rate" bucket (how often a group's pre-check found a non-`PRESENT` target
position before an operation started) -- not built in this pass.

### GO / NO-GO

**Implemented.** No architectural concern was found that warranted
stopping -- the one real issue surfaced (DAQError over-aborting) was
caught by dry-run testing during this same implementation pass, not left
for later discovery, and fixed before considering the work done.

## 53. Group Ownership Migration -- Position Ownership, Per-Matrix Validator, Database Traceability

Follow-up to Section 49's plan: the complete migration to the final
group-centric ownership model, covering three coupled changes implemented
together (Runtime/CycleSequence remain untouched, out of scope).

**Group rename executed.** `BATTERY_GROUPS`' old `"A"`/`"B"`/`"C"`/`"D"` keys
are retired. Locked naming `A1-A4, B1-B4, C1-C4` (Section 49) is now the
actual code, not just the plan: old `"A"` (real hardware --
`MATRIX_NUMATO_202`, `PRIMARY_SMU`, `MAIN_DMM`, `MAIN_DAQ`,
`NTC_DAQ_USB6210`, battery `SB`) became `B1`, unchanged in every
hardware/setpoint value. Old `"B"` (same matrix, `MAIN_DMM`/`MAIN_DAQ`
assigned, disabled) became `B2`. `B3`/`B4` are new disabled placeholders
continuing `MATRIX_NUMATO_202`'s address space. Per Section 49/FAQ Section
17's already-locked topology, every A/C-family group carries its family's
`relay_matrix` (`A1-A4 -> MATRIX_NUMATO_201`, `C1-C4 -> MATRIX_NUMATO_203`)
but no `smu`/`dmm`/`daq`/`ntc_daq` and `enabled=False` -- old `"C"`/`"D"`
carried no real hardware and did not map cleanly onto a 4-group family, so
they were not reused verbatim. `C1`'s intended `ntc_daq="NTC_DAQ_USB6211"`
(NTC-only) is a separate, still-pending item (see `docs/TODO.md` -- the
`USB_DAQ_DEVICES` entry doesn't exist yet).

**Task 1 -- position ownership.** `BATTERY_CHANNELS` (the flat, global,
8-position dict) is retired. Every group now owns its own
`BATTERY_GROUPS[group]["positions"]` dict, keyed by position-in-group
(1-based -- exactly what the operator selects as "Position N"). `B1`'s
positions carry the identical `relay_address`/`daq_voltage_ch`/
`daq_current_ch`/`daq_ntc_ch`/`fuse_rating_a` values `BATTERY_CHANNELS` used
to hold -- no data changed, only where it lives. `resolve_group_position()`/
`group_for_position()` (global-position arithmetic) are deleted entirely --
there is no global position number anymore; a new `config/devices.py::
group_size(group)` returns `len(positions)`. Every consumer (`test.py`'s
config self-test, `_functional_daq()`, `_select_relay_scope()`,
`test_sensors()` Test 6, group/position selection helpers,
`_run_monitor_battery()`/`_run_monitor_battery_scan()`/
`_run_charge_or_discharge()`/`_ntc_group_snapshot()`/`_run_ntc_group_scan()`,
and `test_control/monitor_battery_scan_sequence.py`'s `DAQ_CHANNEL_0`/`run()`)
was migrated to read positions off the owning group instead of the global
dict. `channel` (the int column `measurements`/`event_log`/
`record_execution_state()` have always used) is now simply
`position_in_group`'s value -- numerically unchanged for `B1` (whose
positions already started at 1), by construction for every future group.

**Task 2 -- validator redesign.** `utils/device_validator.py`'s
`_check_duplicate_relay_identifiers()` assumed `relay_address` was unique
across the whole rig -- false the moment a second physical matrix exists
(`MATRIX_NUMATO_202` relay 1 and a future `MATRIX_NUMATO_203` relay 1 are
distinct, valid channels). Replaced with `_check_relay_identifiers()`,
keyed by `(relay_matrix, relay_address)` -- uniqueness is now scoped per
matrix. `_check_battery_groups()` (every `BATTERY_CHANNELS` position covered
by exactly one `BATTERY_GROUPS` range) is deleted outright: that invariant
is now structurally impossible to violate, since a position only exists
inside its owning group's own dict -- there is no coverage left to check.
`_check_relay_count_consistency()` was restructured to loop the new
per-group positions instead of the flat dict, preserving the exact same
`num_channels == channel_count == Settings.RELAY_COUNT` + range checks.
Regression-verified: a duplicate `relay_address` on the SAME matrix is
still flagged; the same `relay_address` reused across two DIFFERENT
matrices is correctly allowed.

**Task 3 -- database traceability.** Additive `group_name TEXT`/
`position_in_group INTEGER` columns added to both `run_summary` and
`measurements` (`data/storage.py`'s `CREATE_RUN_SUMMARY_SQL`/
`_RUN_SUMMARY_COLUMNS`/`_RUN_SUMMARY_MIGRATION_COLUMNS` and
`CREATE_TABLE_SQL`/`_MEASUREMENT_EXTRA_COLUMNS`/
`_MEASUREMENT_MIGRATION_COLUMNS`) -- same `_migrate_add_missing_columns()`
pattern as every prior schema addition; a pre-existing database gets these
columns via `ALTER TABLE` on next `open()`, existing rows read back
`NULL`. No signature changes to `record_measurement()`/`start_run_summary()`
-- both already accept `**fields`. `BatteryOperationSequence` gained an
optional `group_name` constructor parameter (stored once per sequence
instance) and a `_record_measurement(position_in_group=..., **fields)`
wrapper that fills in `group_name` automatically; every sequence class
(`MonitorBatterySequence`, `ChargeSequence`, `DischargeSequence`,
`MonitorBatteryScanSequence`) now calls this wrapper instead of
`self.storage.record_measurement()` directly, passing their own `channel`
(== `position_in_group`) per call. `test.py` passes `group_name=group`
(and `position_in_group=position` where a single position is selected) at
every `_start_run_summary_guarded()` call and sequence construction, and at
`_ntc_group_snapshot()`'s direct `record_measurement()` call.
`run_summary_report.py::render_run_summary()` now reads `run_summary.group_name`
directly, falling back to the pre-existing `event_log` text-parsing
(`_lookup_group()`) only for rows written before this migration.

**Verified:** every `resolve_group_position`/`BATTERY_CHANNELS`/
`position_start`/`position_end` reference removed from all `.py` sources
(one intentional historical-context comment excepted in
`config/devices.py`). `validate_devices_or_raise()` passes cleanly.
Dry-ran Monitor Battery, Monitor Battery Scan, Charge Battery, Discharge
Battery, and NTC Group Scan against `B1` with no real hardware attached --
all fail cleanly at hardware connect (never a traceback), and the printed
Run Summary correctly shows `Group: B1` read from the new column. Confirmed
`C1` (a disabled placeholder) is correctly unselectable. Confirmed the
additive migration on both a fresh database and a simulated pre-migration
`run_summary` table (old row reads back with `group_name IS NULL`, a new
row populates both columns).

**Not touched (explicitly out of scope):** Runtime, CycleSequence,
`main.py`'s legacy path, and `utils/validators.py::validate_channel()`/
`Settings.BATTERY_POSITIONS`/`GROUP_SIZE` (a separate, still-functional
legacy Proto Test Execution numbering system with zero references to any
of the retired names).

## 54. NTC Runtime DAQ Selection, USB-6211 RSE Fix, NTC Summary Table, and Post-Run Charge/Discharge Diagnostic Classification

Four related usability/correctness passes on Test Sensors (NTC) and
Charge/Discharge Battery, ending with a review of whether `main.py`'s
legacy path inherits any of it.

### Runtime DAQ selection (Test Sensors -- Test 6)

**Problem:** Test 6 hardcoded the DAQ via `config/devices.py::
hardware_for_group("B1")["ntc_daq_cfg"]`; if the configured device (e.g.
`Dev2`) didn't match what NI-DAQmx actually enumerated (e.g. only
`usbdaq` present), the whole scan failed even with a valid DAQ connected.

**Fix:** `hardware/daq.py::DAQ.list_available_devices()` (a `@staticmethod`,
the same `nidaqmx.system.System.local().devices` enumeration `connect()`
already used for its own error message, exposed standalone). `test.py::
_select_ntc_daq_device()` enumerates and **always** prints the discovered
device list (even with exactly one device, auto-selected -- the operator
should always see what was actually found, not just the outcome), prompts
only when there's more than one, and returns `None` on empty/cancel (Test 6
then skips gracefully -- Tests 1-5 unaffected). The session-selected device
name is substituted only for the *resource* -- `daq_ntc_ch`'s configured
alias prefix (e.g. `"Dev2/ai0"`) is rewritten to the selected device's own
alias (`"usbdaq/ai0"`), since the channel *suffix* is what's actually
position-specific. Diagnostic-only: never writes to `config/devices.py`/
`BATTERY_GROUPS` (verified: `BATTERY_GROUPS["B1"]["ntc_daq"]` unchanged
after a Test Sensors run), never touches group ownership or runtime DAQ-
assignment logic. Config-driven, no USB-specific or PXI-specific logic --
verified against the real device (a USB-6211) and via a mocked multi-device
list (`["usbdaq", "PXI1Slot2", "PXI1Slot15"]`).

### USB-6211 real-hardware finding: wrong AI terminal configuration

Bench validation (meter on the actual DAQ pin) found NTC disconnected
reads ~0 V and NTC connected reads ~2.5 V, but Test 6 reported values like
6-8 V -- physically impossible for a 5 V divider.

**Root cause:** `hardware/daq.py::DAQ.read_channel()`'s `add_ai_voltage_chan()`
call never set `terminal_config`, leaving nidaqmx's own
`TerminalConfiguration.DEFAULT` (`-1`) -- an ambiguous, device-dependent
setting. On this USB-6211, with only `ai0`-`ai7` wired (an NTC-only DAQ)
and `ai8`-`ai15` floating, `DEFAULT` let nidaqmx pair each channel
differentially with its floating counterpart (`ai0`/`ai8`, etc.) instead of
measuring it single-ended against common ground -- the value returned was
genuinely what the ADC sampled (no software-side scaling/unit-conversion
bug was found; range/channel/raw-vs-processed all checked clean), just the
wrong physical quantity.

**Fix:** `DAQ.__init__()` gained a `terminal_config` field (from
`cfg["terminal_config"]`, defaulting to `"RSE"` -- Referenced Single-Ended,
matching every analog signal this driver reads, all single-ended relative
to common AI GND), validated against `nidaqmx.constants.TerminalConfiguration`'s
real member names at construction (caught by
`utils/device_validator.py`'s existing `_check_instantiable()` if
misconfigured). `read_channel()` now always passes it explicitly.
**Verified on the real USB-6211**: before the fix, every channel read
6-8 V; after, disconnected channels read ~0 V and the connected channel
read 2.4578 V -> 24.24 degC, matching the meter.

### NTC Summary table + ABSENT presentation fix

Test 6 now appends one additional, consolidated result (`_ntc_summary_table_result()`,
`test.py`) after every per-channel PASS/WARN/FAIL line -- a
Battery/Channel/Raw Voltage/Temperature/Status table built entirely from
data the existing scan loop already acquired (`v`/`t_c` already computed;
`classify_ntc_presence(v)` is a pure re-classification of the SAME `v`, not
a second DAQ read). Voltage is displayed to 3 decimal places (display
only -- the underlying float precision used for classification is
untouched).

A real bug surfaced during bench validation: microvolt-level noise on a
disconnected channel (e.g. `-0.0001 V`) was correctly classified `ABSENT`
in the table's Status column, but the per-channel line still called
`ntc_voltage_to_celsius()` unconditionally and displayed a bogus
temperature (e.g. `-102.27 degC`) -- mathematically "valid" (0 < v <
v_exc) but physically meaningless for an open channel. Fixed by
classifying presence **first** and skipping the temperature call entirely
for `ABSENT` (`hardware/temperature.py::ABSENT_VOLTAGE_THRESHOLD`, renamed
from `NTC_OPEN_VOLTAGE_MARGIN_V` -- same value, now the one place both
`test_sensors()` and `classify_ntc_presence()` agree "electrically open"
means, never a second/duplicate threshold). Verified end-to-end on real
hardware: `ABSENT` channels now show `Temperature: N/A`; a real ~2.46 V
reading through the identical path still correctly computes and displays
`24.28 degC`.

### Post-run Charge/Discharge diagnostic classification (`analysis_result`)

**Problem:** Test Mode deliberately allows Charge/Discharge to run without
NTC validation or battery-presence gating (so relay/SMU/DMM/SafetyMonitor/
logging can be validated against partially assembled hardware) -- but that
permissiveness makes an empty position deceptively look like a real
result. Traced from the actual code: `ChargeSequence`'s CV compliance into
an open circuit satisfies its own EOC condition (`v >= voltage_limit_v and
abs(i) <= CHARGE_CUTOFF_A`) almost immediately, indistinguishable at a
glance from a battery that was already fully charged; `DischargeSequence`
sinking current from an open circuit drives voltage toward the SMU's
compliance floor almost immediately, tripping `SafetyMonitor`'s
undervoltage check instead.

**Design:** new `test_control/battery_diagnostics.py` -- pure classification
functions, zero hardware access, single source of truth for
`ChargeDiagnosis`/`DischargeDiagnosis` (`ALREADY_CHARGED`/
`POSSIBLY_EMPTY_POSITION`/`NORMAL_CHARGE_BEHAVIOR`/`NORMAL_DISCHARGE_BEHAVIOR`)
and their message text (`message_for(result, mode)` -- `mode`-scoped
because `ChargeDiagnosis.POSSIBLY_EMPTY_POSITION` and
`DischargeDiagnosis.POSSIBLY_EMPTY_POSITION` deliberately share one string
value, per spec, so a single result-keyed message dict would let one
mode's wording silently clobber the other's -- caught during
implementation, fixed before considering it done). A shared
`_ChargeDischargeStats` accumulator (`battery_operation_sequence.py`) is
fed the exact `voltage_v`/`current_a` each sequence's sampling loop already
computes for `_record_measurement()` -- `add()` performs no read of its
own. **Critical correction found during implementation:** classifying from
the sampling loop's first sample doesn't work -- by then the SMU has
already driven an empty position to its compliance limit for
`Settings.STABILIZATION_S`, making it indistinguishable from a genuinely
full battery. Fixed by using the **pre-enable** DMM reading (`pre_enable_v`,
already computed for the existing reverse-polarity check,
`BatteryOperationSequence._check_battery_polarity()`) as
`stats.initial_voltage_v` instead -- reusing existing data, not a new read.
A reverse-polarity abort deliberately does NOT also get an empty-position
label (`stats.initial_voltage_v` is only set once the polarity check
passes -- that scenario already has its own distinct `ReversePolarityError`
event_log entry).

Thresholds (`battery_diagnostics.py`, all tunable placeholders pending
bench calibration): `NEAR_FULL_MARGIN_V=0.05` V, `EMPTY_POSITION_VOLTAGE_V=0.5`
V (same order of magnitude as the existing `REVERSE_POLARITY_VOLTAGE_THRESHOLD_V=
-0.5` V), `MIN_MEANINGFUL_CURRENT_FRACTION=0.05` (of the *commanded*
setpoint current, not an absolute amp value, so it scales across groups),
`SHORT_DURATION_S=15.0` (above the unavoidable `STABILIZATION_S(5.0)+1
sample` floor, far below a realistic multi-hour run).

**Integration point:** `BatteryOperationSequence.run_guarded()`'s existing
`extra_run_summary_fields_fn` hook -- the same mechanism Monitor Battery
already uses for its own voltage stats, called on every exit path
(success via `complete()`, and all four `run_guarded()` failure branches).
This mattered concretely: the Discharge-empty-position scenario exits via
`SafetyViolationError`, never reaching `complete()` -- without this hook
the classification would silently never fire for that case.
`data/storage.py` gained an additive `analysis_result TEXT` column
(`run_summary`, same `_migrate_add_missing_columns()` pattern as every
prior addition) plus an entry in `finish_run_summary()`'s write allowlist
(without it, the field would be silently dropped like any unlisted
`**fields` key). `run_summary_report.py` displays it
(`Diagnostic: <result> -- <message>`) for Charge/Discharge sections only.

**Verified against the real code paths** (mocked SMU/DMM/relay, not just
the pure classifier): all five cases (`ALREADY_CHARGED`,
`POSSIBLY_EMPTY_POSITION` x2, `NORMAL_CHARGE_BEHAVIOR`,
`NORMAL_DISCHARGE_BEHAVIOR`) produce the correct `analysis_result`, and
`stop_reason`/`result` are byte-identical to what they'd be without this
feature in every case (`COMPLETED`/`PASS` for both a real charge and an
empty-position charge; `SAFETY_VIOLATION`/`FAIL` for an empty-position
discharge) -- proving the classification never changes existing pass/fail
semantics. Persistence proven with a fresh, independent `DataStorage`
instance (no shared state with the writer) reading the row back from disk
after the writer closed its connection, and with a raw `sqlite3` query
bypassing `DataStorage` entirely.

**CycleSequence inheritance (not yet buildable, design intent only):** the
classification is wired inside `ChargeSequence.run()`/`DischargeSequence.run()`
themselves (their own `run_guarded()`/`complete()` calls), not in `test.py`'s
interactive wrapper -- so a future `CycleSequence` composing these two
classes as its charge/discharge phases inherits the same classification
automatically, with zero code of its own. **Caveat, unresolved:** if
Cycle's charge and discharge phases share one `run_summary` row (one
`run_id` for the whole cycle), the discharge phase's `finish_run_summary()`
UPDATE would overwrite the charge phase's `analysis_result` (last-write-
wins on the same row) -- one row per phase (matching today's one-
`DataStorage`-per-run granularity) vs. one row per whole cycle is a design
decision that needs making before CycleSequence is built, not something
this pass resolved.

### `main.py` legacy path review -- does NOT inherit any of this

Traced the complete chain: `main.py` -> `TestExecutor` -> `BatteryTestSequence`
-> `ChargeCycle`/`DischargeCycle` -> storage -> `ResultManager.generate_report()`
-> `data/report.py::ReportGenerator`.

- `ChargeCycle`/`DischargeCycle` (`test_control/charge_cycle.py`,
  `discharge_cycle.py`) do **not** subclass `BatteryOperationSequence` --
  standalone classes, a structurally separate architecture.
- They call `data_collector.record(channel, sample)` -- the original,
  narrow `StorageBackend.record()` method (`data/storage.py`'s `_COLUMNS`
  only), never `record_measurement()`.
- **No code anywhere in this chain calls `start_run_summary()`/
  `finish_run_summary()`** (confirmed via grep across all four files) --
  a legacy run has **no `run_summary` row at all**, not just a missing
  column. `ResultManager.generate_report()` -> `data/report.py::
  ReportGenerator.generate()` is an unimplemented placeholder (logs
  "Report generation not yet implemented.", never queries the DB) --
  `run_summary_report.py::render_run_summary()` is never called anywhere
  in this chain (confirmed via grep: zero hits).
- Therefore `POSSIBLY_EMPTY_POSITION`/`ALREADY_CHARGED` detection and its
  display were both unavailable via `main.py` before this pass, for the
  same root reason: the legacy path never touches `battery_diagnostics.py`,
  `_ChargeDischargeStats`, or `run_summary` at all.

**Minimum change implemented** (per explicit instruction: reuse the exact
same classification logic, no parallel diagnostic engine): `ChargeCycle`/
`DischargeCycle` now accumulate a `_ChargeDischargeStats` (imported from
`battery_operation_sequence.py` -- reused, not duplicated) from the exact
`v`/`i` values their existing `daq.read_all_batteries()` sampling loop
already reads, and classify via the SAME `battery_diagnostics.py`
functions in a `finally` block (so it fires on every exit -- normal
completion, timeout, or a raised `SafetyViolationError` -- without
touching any of those exit paths' existing control flow). Logged via the
existing Python logger (`self.log.info(...)`, always available) and, if
the storage backend duck-typing-supports it (`hasattr(data_collector,
"log_event")` -- `log_event()` is not part of the abstract
`StorageBackend` interface, so a plugged-in `MiniSQLStorage` without it
still works, just without the DB-side event), via `event_log` too.
Wrapped in its own `try/except` so a classification failure can never mask
a genuine exception already propagating out of the cycle.

**Known limitation, not silently worked around:** the legacy path has no
pre-enable (SMU-disabled) voltage reading to reuse as `initial_voltage_v`
-- there is no reverse-polarity check in `ChargeCycle`/`DischargeCycle` to
borrow one from, and adding a new hardware read here would change this
already-validated legacy path's behavior, which this pass deliberately
does not do. The first in-loop sample is used instead, which is less
reliable at distinguishing `ALREADY_CHARGED` from `POSSIBLY_EMPTY_POSITION`
than the new architecture (by the first loop sample, an empty channel may
already be compliance-limited toward the target too). **`analysis_result`
is still never persisted to `run_summary` for a legacy run** -- fixing
that requires resolving the same one-row-per-phase-vs-per-run granularity
question flagged in the CycleSequence caveat above, scaled to a
multi-channel run; deliberately not decided unilaterally here.

Verified: `validate_devices_or_raise()` passes cleanly; both `ChargeCycle`/
`DischargeCycle` mocked end-to-end (real code path, not just the pure
classifier) -- an empty-position charge logs `ALREADY_CHARGED` via both
the logger and `event_log`; an empty-position discharge still raises
`SafetyViolationError` exactly as before, with the diagnostic logged via
the logger alone when `log_event` isn't supported by the injected
collector (duck-typing confirmed safe).

## 55. Start/End Voltage Persistence and Compact Execution UI (post-first-hardware-validation usability pass)

Prompted by the first real B1 charge validation: an operator cancelling
(or a safety violation aborting) a run lost the initial/final battery
voltage entirely -- `run_summary`'s `start_voltage`/`end_voltage` columns
(already in the schema, already populated correctly by
`MonitorBatterySequence`'s own `_VoltageStats` since that sequence was
built) showed "N/A" for every Charge/Discharge run regardless of what was
actually measured, because `ChargeSequence`/`DischargeSequence`'s own
`_ChargeDischargeStats` (which already tracked `initial_voltage_v`/
`final_voltage_v`, for `analysis_result` classification only) was never
folded into the fields passed to `finish_run_summary()`. Separately, the
execution screen's "Recent Measurements" panel re-queried and re-printed
the run's ENTIRE measurement history on every single sample -- fine for a
short run, an "endless scrolling list" (and a growing per-render query
cost) on a multi-hour one.

### What changed, and why these were the right insertion points

**Initial voltage (`start_voltage`) -- `test_control/battery_operation_sequence.py::
_charge_diagnostic_fields()`/`_discharge_diagnostic_fields()`:** now fold
`stats.initial_voltage_v`/`stats.final_voltage_v`/`stats.sample_count`
into the returned dict alongside the existing `analysis_result` -- these
are the exact functions already threaded into every `run_guarded()`/
`complete()` call via `extra_run_summary_fields_fn`/`**_diagnostic_fields()`
in both `ChargeSequence.run()` and `DischargeSequence.run()`, so this one
change reaches every exit path (`COMPLETED`/`CANCELLED`/`SAFETY_VIOLATION`/
`TIMEOUT`/`FAILED`) with no new call sites. `start_voltage`/`end_voltage`/
`sample_count` were already in `data/storage.py::finish_run_summary()`'s
write allowlist (the same mechanism `MonitorBatterySequence` already
used) -- no schema or signature change was needed anywhere.

**A real ordering bug found in the process:** both `ChargeSequence.run()`
and `DischargeSequence.run()` measured `pre_enable_v` (the DMM reading
taken with the SMU output still disabled) and only assigned it to
`stats.initial_voltage_v` *after* `_check_battery_polarity()` had already
run -- so a run that failed `_check_battery_polarity()` itself
(`ReversePolarityError`) never recorded the one reading that would have
explained the rejection. Fixed by moving the assignment immediately after
the DMM read, before the polarity check, in both files.

**Final voltage (`end_voltage`), fresh at the moment of shutdown --
`BatteryOperationSequence._safe_final_voltage_reading()` + `run_guarded()`:**
a new base-class helper takes one more DMM reading, defensively (never
raises -- returns `None` on any failure or if no DMM is configured; a DMM
read is passive per `hardware/dmm.py`'s own docstring, safe to attempt
regardless of what actually went wrong with the SMU/relay). `run_guarded()`
calls this in **all five** of its exception branches
(`OperationCancelledError`/`SafetyViolationError`/`RelayError`/
`NIPXITimeoutError`/generic `Exception`), overlaying it onto
`end_voltage` **only when the fresh reading is not `None`** (so a subclass
that has no DMM, or whose own reading fails, keeps whatever
`extra_run_summary_fields_fn()` already computed rather than being
silently overwritten with a worse value). This happens *before*
`safety.emergency_stop()`/`safe_cancel_shutdown()` -- both of which open
every relay -- so the ordering matches the requested
"measurement → persist summary → relay open → cleanup" sequence exactly.

**Why the normal-completion path needed no equivalent change:** in both
`_run_charge()`/`_run_discharge()`'s sampling loop, `stats.add(v, i)` runs
on every iteration *before* that iteration's EOC/EOD `break` check --
meaning `stats.final_voltage_v` already holds the exact sample that
triggered a clean completion, captured before `self.relay.open()` runs a
few lines later. Adding a *second* fresh DMM read inside `complete()`
would actually be wrong: for Charge/Discharge, `complete()` is called
*after* `run_guarded()` returns, by which point the happy-path relay is
already open -- reading the DMM there would observe a now-disconnected
position, not "one final measurement while still connected." `complete()`
therefore continues to rely solely on whatever `**extra_run_summary_fields`
the caller already computed.

**Why this is safe for `MonitorBatterySequence`/`MonitorBatteryScanSequence`
too, automatically:** both already subclass `BatteryOperationSequence` and
call `run_guarded()` (`MonitorBatteryScanSequence` once per position); the
`None`-guard above means `MonitorBatterySequence`'s own already-correct
`_VoltageStats`-based `end_voltage` is only ever *improved* (overwritten
with a fresher reading taken right at the cancellation instant, since that
sequence never explicitly reopens its relay) — never regressed. No
per-subclass code was added for either.

**`CycleSequence` (still does not exist -- see Section 54's "not yet
buildable" caveat):** the moment a future `CycleSequence` is built on
`BatteryOperationSequence` and calls its inherited `run_guarded()`/
`complete()` (as `ChargeSequence`/`DischargeSequence` already do), it
receives initial/final voltage persistence and the compact execution UI
below for free -- this section's changes live entirely in the shared base
class and `execution_screen.py`, not in either concrete sequence.

### Compact execution UI (`test_control/execution_screen.py`)

- **Bounded measurement history, not a full re-fetch per render:**
  `data/storage.py::get_measurements()` gained a `recent_limit` param
  (`ORDER BY id DESC LIMIT n`, reversed to chronological order -- a real
  SQL-level bound, not "fetch everything and slice in Python"), and a new
  `get_first_measurement()` (`ORDER BY id ASC LIMIT 1`) for a cheap
  single-row "Initial" reading. `BatteryOperationSequence._render_frame()`
  now calls both -- `recent_limit=RECENT_MEASUREMENTS_DISPLAY_LIMIT` (5) --
  instead of the previous unbounded `get_measurements(run_id=...)`, which
  re-queried and re-printed the ENTIRE run history on every sample (up to
  ~7200 rows by the end of a 2-hour run at 1 Hz). Existing callers of
  `get_measurements()` that want the full history (e.g. CSV export/offline
  analysis) are unaffected -- `recent_limit` defaults to `None`.
- **`ExecutionFrame` gained `elapsed_s` and `initial_measurement` fields.**
  `elapsed_s` is threaded from each sequence's own already-existing
  `run_start_time = time.monotonic()` (added to `MonitorBatterySequence`,
  which didn't track one before, and to `MonitorBatteryScanSequence` as a
  `self._scan_start_time` instance attribute read by its `_render()`
  wrapper, to avoid threading it through every intermediate per-position
  call signature). `from_database()` computes it from
  `run_summary.duration_s` for historical replay.
- **Friendlier status + a lightweight running indicator:**
  `_status_label()` maps the existing `state` value (`"ACTIVE"` or a real
  `utils/stop_reason.py::StopReason` constant -- no new vocabulary) to
  `RUNNING`/`COMPLETED`/`CANCELLED`/`SAFETY STOP`/`FAILED`/`TIMEOUT`.
  `_running_indicator()` appends `"."`/`".."`/`"..."` cycling once per
  second of `elapsed_s` (`int(elapsed_s) % 4`, recomputed fresh on every
  render call -- no separate tick-counter state), and only while
  `state == "ACTIVE"`; a finished run shows its final label with no dots.
- **Screen refreshes in place instead of scrolling:** `render_execution_frame()`
  now prints an ANSI clear-screen+cursor-home sequence
  (`"\033[H\033[J"`) before each frame -- still plain `print()`, no
  curses/TUI framework (the module's pre-existing constraint, unchanged).
  Modern Windows terminals (Windows 10 1511+ conhost, Windows Terminal,
  PowerShell) interpret this natively; a legacy console without ANSI/VT
  processing enabled would show the raw escape sequence as visible
  characters instead of clearing -- cosmetic only, every other line still
  renders normally beneath it.
- **"Initial" + "Recent (last 5)" measurement tables**, each showing
  Time / DMM(V) / SMU(V) / Current(A) / Temp -- replacing the single
  unbounded, SMU/DMM-only table. The Temp column is always present (not
  conditionally shown only when NTC hardware exists) -- see the NTC note
  below.

### NTC hardware forward-compatibility (reviewed, no redesign needed)

The new measurement table's Temp column reads `measurements.temp_c`,
already written by `ChargeSequence`/`DischargeSequence`/
`MonitorBatterySequence` whenever NTC is wired (`t_c`/`temp_c` stays
`None` -- rendered `"N/A"` -- exactly as before when it isn't). Once real
NTC hardware is connected, values appear in this same column with no
layout change. NTC *presence*/*fault* transitions (`NTCPresence.PRESENT`/
`ABSENT`/`FAULT` from `hardware/temperature.py::classify_ntc_presence()`)
are not a `measurements` column at all in this codebase -- they already
surface as `event_log` rows (`"NTC reading {presence} -- temperature
monitoring degraded"` / `"NTC read failed -- {e}"`, throttled to one entry
per transition), which the existing "Recent Events" panel already
displays unchanged. No new schema column or renderer section was added
for this speculatively -- the two existing surfaces (Temp column,
Recent Events panel) already cover it.

## 56. Ctrl+C Safety Review -- SIGINT Handler Installed Before Hardware Init (Fix #1)

Prompted by an observed Proto Test Execution Ctrl+C where the SMU appeared
to remain enabled. Full trace (`test.py::run_proto_test_execution()`,
`ProtoTestSequence`, `hardware/smu.py::source_dc_voltage_point()`,
`SafetyMonitor.emergency_stop()`/`safe_cancel_shutdown()`,
`HardwareManager.disconnect_all()`, and the `atexit`-registered
`_atexit_smu_shutdown()`/`_atexit_relay_shutdown()` backstops) found the
*dwell/active-sourcing* cancellation path already triple-redundant and
correct. The one confirmed gap: in every hardware-activating entry point
(`run_proto_test_execution()`, `_run_monitor_battery()`,
`_run_monitor_battery_scan()`, `_run_charge_or_discharge()` in `test.py`,
and `main()`), the `CancellationToken`/`signal.signal(SIGINT, ...)`
installation happened *after* `HardwareManager(...).connect_all()` and
storage initialization. A Ctrl+C landing inside that window was a raw
`KeyboardInterrupt` (not cooperative cancellation), which propagated past
every safety mechanism in the entry point itself and was ultimately caught
by `test.py::_dispatch_menu_choice()`'s bare `except KeyboardInterrupt` --
which prints a message and returns to the menu **without exiting the
process**, so the `atexit` backstops (which only fire at actual interpreter
shutdown) never got a chance to run either.

**Fix implemented** (Fix #1 only -- shutdown logic itself, i.e.
`emergency_output_off()`/`emergency_stop()`/`safe_cancel_shutdown()`/
`disconnect_all()`/the `atexit` backstops, is byte-for-byte unchanged):
in all five `test.py` entry points and `main()`, `token =
CancellationToken(...)` + `signal.signal(SIGINT, ...)` now install
*before* `HardwareManager(...)`/`connect_all()`/storage open, wrapping
that code (including its own early-return failure paths) inside the same
outer `try/finally` that restores the previous SIGINT handler -- so the
handler's protected window now covers hardware connect, not just the
sequence's own `run()` call. Verified programmatically (not just by
inspection) against the live module objects: for every one of the six
entry points, the handler installs before `connect_all()`/storage open,
and exactly one restore call remains per function (no duplicate
`CancellationToken`/`disconnect_all()` call sites introduced by the
restructuring).

**Remaining, unchanged-by-design gaps** (out of scope for Fix #1): the
narrow window before the handler installs (menu/position-selection
prompts, `_confirm_operation()`'s blocking `input()` -- nothing hardware-
related has been touched yet at that point); non-checkpointed hardware
calls (relay verify sequences, SMU commit/initiate) remain
non-interruptible mid-operation by the cooperative-cancellation model's
own design rule (`utils/cancellation.py`: checkpoints only ever go
*between* atomic hardware operations); and `ProtoTestSequence` still does
not use `BatteryOperationSequence.run_guarded()` (a separate, hand-mirrored
exception-handling skeleton, per its own module docstring) -- unrelated to
Ctrl+C timing, untouched by this fix.

## 57. NTC Display Scoped to the Position Under Test

`test.py::_ntc_group_snapshot()` (the group-wide NTC pre-check run before
Charge/Discharge/Monitor Battery ever closes a relay -- see Section 52)
records one `measurements` row and one `event_log` line **per position in
the group**, each correctly tagged `channel=<that position>`. That
per-position tagging was always correct for the database record, but
`BatteryOperationSequence._render_frame()`'s three storage reads
(`get_first_measurement()`, `get_measurements()`, `get_recent_events()`)
were only ever scoped by `run_id` -- never by `channel` -- so the live
execution screen for, say, Position 5 could show Position 1's pre-check
reading as its "Initial Measurement," and every other scanned position's
"NTC snapshot -- Position N..." event line in "Recent Events," until
enough of Position 5's own real samples pushed the bounded 5-row window
clear of the noise.

**Fix:** `data/storage.py::get_recent_events()` gained an optional
`channel` param (mirroring the `channel` param `get_first_measurement()`/
`get_measurements()` already had from the Section 55 UI work) --
restricts to event_log rows tagged with that exact channel. `_render_frame()`
now passes `channel=channel` (the position this call is actually
rendering for) to all three reads. Effect: the "Initial"/"Recent"
measurement panels and "Recent Events" list for Charge/Discharge (and any
future `CycleSequence`, which inherits this for free via the same shared
base class -- see Section 55's identical inheritance rationale) now show
only the position under test's own data. Run-level setup messages logged
with no channel at all (`"Run started"`, `"Battery selected: ..."`) are
naturally excluded once a channel filter is given -- these were already
printed directly to the console at the time they happened, so nothing is
lost, only not repeated in the live panel. Monitor Battery is a no-op
change (single position for the whole run). Monitor Battery Scan is a
positive side effect: each scanned position's live frame now shows only
its own OPEN_BEFORE/CLOSED/OPEN_AFTER readings, not a mix with whichever
position was scanned immediately before it.

Verified against a live SQLite instance: seeded 8 positions' NTC
pre-check rows/events plus one real sample for Position 5, then confirmed
`get_first_measurement(channel=5)`/`get_measurements(channel=5)`/
`get_recent_events(channel=5)` return only Position 5's rows -- the other
seven positions' pre-check noise is fully excluded.

No changes to the voltage-measurement architecture (DMM as authoritative
voltage source, SMU as authoritative current source, polarity check flow,
SafetyMonitor voltage path, EOC/EOD logic) -- this section is display/
query scoping only, per the standing decision in Section 55 and reaffirmed
for this change.

## 58. B1 NTC Migration to MAIN_DAQ (Dev1) + Operator-Facing NTC Block

Bench validation confirmed Dev1 exists on the rack, is operational, and
is successfully used by the NTC test -- migrating B1 off the temporary
NI USB-6210 dev DAQ (`NTC_DAQ_USB6210`, resource `Dev2`, flagged
"placeholder -- confirm/update" since it was introduced) is no longer a
theoretical config review, per Section 51/52's original temporary-DAQ
rationale.

**Config change** (`config/devices.py`):
- Removed `BATTERY_GROUPS["B1"]["ntc_daq"] = "NTC_DAQ_USB6210"` entirely.
  `hardware_for_group()`'s own documented fallback (`ntc_daq_key =
  grp.get("ntc_daq") or grp["daq"]`) now resolves B1's NTC role to its
  existing `"daq"` -- `MAIN_DAQ` -- automatically. No new device entry was
  created; `hardware_for_group("B1")` was verified to now return
  `ntc_daq_name="MAIN_DAQ"`, `ntc_daq_cfg={"resource": "PXI1Slot2", "model":
  "PXIe-6363", ...}`.
- Each position's `daq_ntc_ch` changed from `Dev2/ai{i-1}` to
  `Dev1/ai{i-1}` (Position 1 -> `Dev1/ai0` ... Position 8 -> `Dev1/ai7`) --
  **bench-confirmed real wiring**, per direct operator observation. See
  "Correction" below: an earlier revision of this migration used
  `Dev1/ai16..ai23` instead, based on `Settings.DAQ_NTC_CHANNELS`/
  `hardware/daq.py::DAQ`'s documented (but never bench-validated) channel
  plan -- wrong for this rack's actual wiring.
- Verified end-to-end: `hardware_for_group("B1")` no longer resolves
  `NTC_DAQ_USB6210`/`Dev2` anywhere, and every position's `daq_ntc_ch`
  correctly maps to `Dev1/ai0..ai7`.

**Correction (bench-validated, supersedes the first pass of this
migration):** the initial implementation used `Dev1/ai16..ai23`, inferred
from `Settings.DAQ_NTC_CHANNELS` (`config/settings.py`) and
`hardware/daq.py::DAQ`'s class docstring, both of which document that
range as the NTC block. Neither is bench-validated, and neither is read
by any runtime code path (confirmed by repo-wide grep -- `DAQ_NTC_CHANNELS`
appears only in its own declaration). Direct bench observation established
the real wiring is `Dev1/ai0..ai7`; `Settings.DAQ_NTC_CHANNELS`/`DAQ`'s
docstring are left unchanged, since they describe a *different*,
not-yet-integrated dedicated rack DAQ's intended future layout, not Dev1's
current, temporary NTC-only role. The lesson generalized: "documented as
the intended channel" is not the same claim as "confirmed real wiring" --
exactly the distinction this codebase's own "unconfirmed placeholder"
convention already exists to flag, and should have been applied here
before the first pass shipped.

**`daq_voltage_ch`/`daq_current_ch` overlap with `daq_ntc_ch` (both now
`Dev1/ai0..ai7` per position) -- intentional, not a conflict, for the
current architecture:** Dev1/MAIN_DAQ is being used for NTC acquisition
only today. `daq_voltage_ch`/`daq_current_ch` are inactive placeholders --
Charge/Discharge source voltage from the DMM and current from the SMU
(see charge_sequence.py/discharge_sequence.py's "Telemetry Source
Strategy"); `DAQ.read_all_batteries()` remains an unimplemented stub. Two
diagnostic-only call sites do read position 1's `daq_voltage_ch` today
(`test.py`'s "DAQ Functional Validation" test, and
`MonitorBatteryScanSequence`'s module-level `DAQ_CHANNEL_0` constant) --
both treat the value as raw/uninterpreted, so reading the NTC divider's
output under that label is harmless, not a functional break. Future DAQ-
based voltage/current acquisition is expected to use a *different*,
dedicated rack DAQ, not Dev1 -- this overlap must not be used to infer or
redesign that future channel plan.

**Operator-facing NTC block** (Charge/Discharge, and any future
`CycleSequence` for free via the shared base class):
- `test_control/execution_screen.py::ExecutionFrame` gained `ntc_device`,
  `ntc_resource`, `ntc_channel`, `ntc_status` fields (temperature reuses
  the existing `battery_temp` field, not duplicated) -- threaded through
  `from_live()`'s explicit parameter list (this constructor does not
  accept `**kwargs`, unlike `_render_frame()`'s passthrough, so each new
  field needs an explicit parameter here). `render_execution_frame()`
  prints a new "NTC" block (Device / Resource / Channel / Status /
  Temperature) whenever `ntc_device`/`ntc_channel` is set, right after the
  Voltage/Current/Temperature block.
- `ChargeSequence`/`DischargeSequence` gained an `ntc_daq_name` constructor
  param (mirroring the existing `group_name` param) -- display-only,
  since the connected `daq` driver instance carries its own `resource`
  attribute but not its config-level nickname (e.g. `"MAIN_DAQ"`).
  `test.py::_run_charge_or_discharge()` passes
  `ntc_daq_name=hw["ntc_daq_name"]` (already resolved by
  `hardware_for_group()` at setup time) when constructing the sequence.
- The sampling loop's `presence` variable (previously used only for
  event-log throttling) is now initialized to `None` alongside `t_c` and
  passed into `_render_frame()` as `ntc_status`, alongside
  `ntc_resource=getattr(self.daq, "resource", None)` and the already-local
  `ntc_channel`.
- **Naming note**: the rendered "Resource" line shows the device's
  registered VISA/slot descriptor (`PXI1Slot2` for MAIN_DAQ), not the
  DAQmx alias `"Dev1"` -- these are two different identifiers this
  codebase's config already models separately (`resource` = slot
  descriptor; the `DevN` alias only ever appears embedded in channel
  strings, e.g. `daq_voltage_ch`/`daq_ntc_ch`). `"Dev1"` itself is visible
  in the "Channel" line (`Dev1/ai0`). If a literal `"Dev1"` on the
  "Resource" line specifically is wanted, that would need a new field on
  `PXI_SLOTS[2]`/`DAQ_CONFIGS["MAIN_DAQ"]` capturing the DAQmx alias
  separately from `resource` -- not added here, since the existing
  `resource` field already answers "which physical device" correctly and
  no code path needs a second identifier for it today.

Verified with a rendered frame built from `hardware_for_group("B1")`'s
actual resolved values for Position 1:
```
NTC
------------------------------------------------------------
Device         : MAIN_DAQ
Resource       : PXI1Slot2
Channel        : Dev1/ai0
Status         : PRESENT
Temperature    : 24.8 C
```

No changes to the voltage-measurement architecture, `SafetyMonitor`
inputs, or EOC/EOD logic -- this section is the NTC acquisition-path
migration plus a purely additive display block, per the standing decision
reaffirmed across Sections 55/57/58.

## 59. B1 battery_type: SB -> HUB (real battery under test is not an SB cell)

The battery physically under test on B1 is not an SB cell -- `battery_type`
changed from `"SB"` to `"HUB"` (`config/devices.py::BATTERY_GROUPS["B1"]`).
The 0.5 A `test_setpoints.charge_current_a` (see the prior 0.1 A ->
0.5 A change) is unchanged and was the reason this mismatch surfaced: 0.5 A
against SB's declared 160 mAh capacity is ~3C (aggressive for that cell
size), whereas HUB's declared 1.05 Ah/1050 mAh capacity puts the same
0.5 A at a much more ordinary ~0.48C -- consistent with "the 500 mA rate
was chosen for the larger battery under test."

**Fields that actually differ between SB and HUB** (`BATTERY_CONFIGS` in
`config/devices.py`) -- `chemistry`, `form_factor`, `nominal_voltage_v`,
`voltage_max_v` (4.2 V), `voltage_min_v` (3.0 V), and `max_temp_c`
(45.0 C) are IDENTICAL between the two profiles; only three fields change:

| Field | SB | HUB |
|---|---|---|
| `capacity_ah` | 0.16 (160 mAh) | 1.05 (1050 mAh) |
| `max_charge_current_a` | 0.6 (temporarily raised for the earlier 0.5 A/SB test) | 0.525 (unconfirmed placeholder, unchanged) |
| `max_discharge_current_a` | 0.16 | 1.05 |

**Validation re-checked, not assumed:** `validate_group_test_config("B1")`
verified to still pass with `battery_type="HUB"` and `test_setpoints`
unchanged (0.5 A charge / 3.7 V CV / 0.08 A discharge / 3.0 V cutoff).
Notably, HUB's own `max_charge_current_a` (0.525 A) already exceeds the
0.5 A commanded current with real headroom -- **no ceiling bump was
needed for this switch**, unlike the SB profile, which required a
temporary bump (0.12 -> 0.6) specifically because SB's own ceiling (0.12 A)
could not otherwise accommodate 0.5 A. `charge_voltage_v` (3.7 V) stays
well under HUB's `voltage_max_v` (4.2 V, identical to SB's) -- unaffected
either way. SMU capability (`AUX_SMU_1`, 1.0 A) is independent of
`battery_type` and was already satisfied.

**No other logic depends on `battery_type` numerically** beyond the
`BATTERY_CONFIGS` lookup above -- confirmed by re-tracing `SafetyMonitor`
(limits resolved generically from whichever `battery_cfg` is passed in,
never hardcoded to "SB"), EOC/EOD logic (compares against
`test_setpoints`/`CHARGE_CUTOFF_A`, not `battery_type`), and
`battery_diagnostics.py`'s classification thresholds (`NEAR_FULL_MARGIN_V`/
`EMPTY_POSITION_VOLTAGE_V`/`MIN_MEANINGFUL_CURRENT_FRACTION` are all
voltage/current-fraction based, not capacity-based). `capacity_ah`'s only
effect is display/persistence -- the "Battery capacity: X mAh" event_log
line and `run_summary.capacity_ah` -- no threshold or safety decision
reads it.

**Orphaned config, flagged not silently left stale:** SB's temporary
`max_charge_current_a` bump (0.6) now serves no purpose -- B1 no longer
references `BATTERY_CONFIGS["SB"]` at all. Left in place (not reverted)
in case SB is assigned to a future group/test, with an explicit "ORPHANED"
comment at the field itself so a future reader does not mistake it for a
currently-meaningful ceiling. NTC mapping (Dev1/ai0-ai7, Section 58),
DMM voltage authority, SMU current authority, and all UI additions
(Sections 55/57/58) are untouched by this change -- none of them read
`battery_type` for anything other than the `BATTERY_CONFIGS` lookup
already covered above.

## 60. Shutdown Safety -- Bounded Retry + Distinct Failure Modes (CURRENT IMPLEMENTATION)

Follow-up to Section 56's Ctrl+C safety review, which found and
instrumented (via `[SHUTDOWN-TRACE]` logging, not yet a behavior change)
a real gap: `HardwareManager.disconnect_all()` would log CRITICAL when
`SMU.emergency_output_off()` could not verify output was off, then
proceed to call `SMU.disconnect()` (`session.close()`) on that SMU
anyway. Closing an NI-DCPower session does not guarantee the instrument
returns output to a safe state if `output_enabled` was never confirmed
`False` -- this section fixes that, and is now implemented, not just
diagnosed.

**`hardware/smu.py`:**
- New `OutputVerificationResult` (plain string constants, same convention
  as `NTCPresence`/`StopReason`): `DISABLED`, `STILL_ENABLED`,
  `VERIFICATION_COMM_FAILURE`. New `_check_output_disabled_detailed()`
  distinguishes the two failure modes a verification attempt can produce
  -- the instrument genuinely still reports output enabled (a real
  electrical fact) versus the readback query itself raising (a
  communication failure that says nothing about the actual physical
  state; the preceding `output_disable()` command may have succeeded).
  **`verify_output_disabled()` itself is completely unchanged** -- same
  bool contract, same call sites -- because it is also used by
  `force_output_off_and_verify()`, called from
  `_configure_current_source()` at the *start* of every
  `set_charge_mode()`/`set_discharge_mode()` call, i.e. part of
  `ChargeSequence`'s/`DischargeSequence`'s already-validated operational
  path. This fix does not touch that path at all.
- `emergency_output_off()` now retries up to
  `Settings.EMERGENCY_OUTPUT_OFF_MAX_ATTEMPTS` (3) times, with
  `Settings.EMERGENCY_OUTPUT_OFF_RETRY_DELAY_S` (0.3 s) between attempts,
  returning `True` immediately on the first attempt that verifies OFF --
  **zero added latency on the common, first-attempt-succeeds path**. Only
  the failure path is slower, and only by a bounded amount (at most
  2 × 0.3 s = 0.6 s across 3 attempts). When every attempt fails, the
  final `CRITICAL` log line always distinguishes which failure mode
  occurred -- "output STILL ENABLED" vs "output state UNKNOWN... treated
  as unsafe per policy" -- never a single generic "verification failed"
  message. Per "unknown state = unsafe state": both failure modes still
  return `False`; the retry and the distinction change *why* and *how
  clearly* a failure is recorded, never *whether* it is treated as safe.

**`config/settings.py`:** two new tuning constants
(`EMERGENCY_OUTPUT_OFF_MAX_ATTEMPTS`, `EMERGENCY_OUTPUT_OFF_RETRY_DELAY_S`)
-- deliberately in `Settings`, not `config/devices.py`, since these are
retry-policy tuning, not hardware topology.

**`test_control/hardware_manager.py::disconnect_all()`:** no longer
proceeds to `SMU.disconnect()` when `emergency_output_off()` (now
internally retried) still fails. The SMU session is deliberately left
open under this process's control rather than closed unverified -- the
relay is still force-opened and the other devices (DMM/DAQ/relay) are
still disconnected regardless, since physically isolating the battery
matters *more*, not less, when the SMU's own state is uncertain.
**Operational tradeoff, worth knowing:** leaving the session open means
that specific SMU resource may be unavailable to a subsequent
`connect_all()` call until the process actually exits (the OS-level
session/resource lock is not released until the session object is closed
or garbage-collected) -- a deliberate choice, since the alternative
(closing an unverified session) risks silently abandoning a PMU that may
still be live.

**Known, related, NOT fixed here (flagged, not addressed -- out of this
task's approved scope):** `HardwareManager._connect_all_strict()`'s
startup-failure rollback path has an analogous gap -- if
`emergency_output_off("startup safety check")` fails there, the `except`
block's rollback still calls `.disconnect()` on every already-connected
device, including the SMU, without the same guard. Worth the same fix
later; not touched in this pass to keep this change scoped to the
originally-identified `disconnect_all()` gap.

**Tests:** `tests/test_smu_emergency_shutdown.py` -- a fake NI-DCPower
session (no real hardware, no `nidcpower` import required) exercising:
first-attempt success (zero added latency), a transient readback failure
that recovers on retry, a genuinely-stuck-enabled output exhausting all
retries, a persistent communication failure exhausting all retries, that
the two failure modes produce distinguishable `CRITICAL` log records, and
that `verify_output_disabled()`'s pre-existing bool contract is
byte-for-byte unchanged.

**Extended by Section 68:** `emergency_output_off()`/`verify_output_disabled()`
themselves are unchanged by Section 68's later post-isolation zeroing
step -- that step is a separate, non-safety-critical method
(`zero_output_setpoint_best_effort()`) called strictly after this
bounded-retry chain (and after relay-open) completes, never inside it.

## 61. Regression Test Suite (CURRENT IMPLEMENTATION)

A permanent `tests/` package (stdlib `unittest`, zero new dependencies --
run with `python -m unittest discover -s tests -v`) capturing fixes from
this validation cycle that were previously verified only with one-off
scratch scripts and never captured durably in the repo:

Discover and run the full suite with:

```
python -m unittest discover -s tests -v
```

The list of test modules is deliberately not enumerated here -- it is not exhaustive and drifts as tests are added; use the discovery command above (or `ls tests/`) for the current set. Examples of what the suite captures: Section 60 shutdown retry (`test_smu_emergency_shutdown.py`), Sections 55/57 storage scoping, Section 56 SIGINT ordering across the `test.py`/`main.py` entry points, Section 59/70 group-config validation, Section 58 NTC config, Section 62-63 orchestration modules, Section 68 post-isolation zeroing.

**Gotcha found and worked around:** `test.py:28` calls
`logging.disable(logging.CRITICAL)` at import time (a deliberate,
process-global choice for its own interactive-CLI UX). Because
`logging.disable()` is process-global, importing `test`/`main` in
`test_cancellation.py` silently broke log-capture assertions in `python -m
unittest discover` runs that also loaded other test files needing real
log records. Fixed via a shared `tests/_logging_helpers.py::
reenable_logging_for_this_test()` helper that any log-asserting test calls
for itself (via `addCleanup`), rather than relying on file-import order.

## 62. Future Architecture: Configuration-Driven Multi-Group Execution (read-only groundwork CURRENT; multi-group runtime PLANNED, not wired)

**FUTURE PLANNED ARCHITECTURE, with a CURRENT IMPLEMENTATION of its
read-only foundation layer only.** Nothing described here changes when or
how `ChargeSequence`/`DischargeSequence`/`BatteryOperationSequence`/a
future `CycleSequence` run today. The `orchestration/` package exists,
is fully unit-tested, and is imported by nothing on the current execution
path -- confirmed by grep against `test.py`/`main.py`/`test_control/`.
Building worker execution, supervisor execution, a real cross-process
broker, or any `main.py` integration is explicitly deferred until
Charge/Discharge/Cycle hardware validation is complete.

### Philosophy (unchanged, extended)

`config/devices.py` remains the single source of truth. The goal is a
portable NIPXI platform deployable on racks with different hardware
inventories (one PSU/one group up to many PSUs/many groups) running the
*same* software, differing only in configuration. The number of workers
must be *derived* from configuration, never hardcoded -- exactly the
existing philosophy `hardware_for_group()`/`BATTERY_GROUPS` already
embody, extended one layer up.

### Topology Discovery -- `orchestration/topology.py` (CURRENT IMPLEMENTATION, unused by anything real)

`discover_topology(battery_groups=None)` returns
`{ResourceKey(role, resource_name): {group_names using it}}` for every
`enabled` group. Deliberately does **not** call
`config/devices.py::hardware_for_group()` -- that function always reads
the real, global `BATTERY_GROUPS`/`SMU_ASSIGNMENTS`/etc. regardless of
any dict passed to it, which would make topology discovery untestable
against a synthetic rack config. Instead it reads the same plain
role-name fields directly and replicates `hardware_for_group()`'s one
non-trivial rule (`ntc_daq` falling back to `daq`) inline, with a comment
pointing back at the authoritative source of that rule.

Against today's real config this produces exactly today's reality: B1 is
the only enabled group, so five `ResourceKey`s each map to `{"B1"}`.
Against a synthetic config shaped like a bigger rack, it produces the
richer picture with the exact same code.

### Worker Discovery -- `orchestration/workers.py` (CURRENT IMPLEMENTATION, unused by anything real)

`discover_workers(battery_groups=None)` partitions `enabled` groups by
their declared `smu` field into `WorkerPlan(smu_name, groups,
shared_dependencies)` objects. A group with no `smu` assigned is not a
worker candidate. Against today's config this produces exactly one
worker (`AUX_SMU_1` → `["B1"]`).

**Worker = SMU-anchored but broker-dependent.** "Worker 1: B1, B2" does
**not** mean B1 and B2 charge simultaneously -- an SMU is a strictly
exclusive, one-battery-at-a-time resource by construction, so a worker
with multiple groups runs them *sequentially*. It means "this worker
serializes between B1 and B2, while running independently *alongside*
any other worker" -- and "independently" is qualified by the resource
graph below, since relay matrices, the DMM, and MAIN_DAQ remain
deliberately shared across every worker by design (per the stated future
architecture: DMM stays the authoritative voltage source, MAIN_DAQ stays
responsible for NTC acquisition, for *all* concurrently-active PSU
flows, not one each).

### Resource Dependency Graph -- `orchestration/resource_graph.py` (CURRENT IMPLEMENTATION, unused by anything real)

`build_resource_graph(battery_groups=None)` combines the two modules
above (over the *same* input, so they can never disagree about which
config they describe) into a `ResourceGraph(workers, conflicts)`, where
`conflicts` is `{(smu_name_a, smu_name_b): {shared resource names}}` for
every pair of workers that depend on at least one resource in common.

This is the piece that catches what a naive "group by SMU" derivation
would miss: today's B1-B4 already share one relay matrix
(`MATRIX_NUMATO_202`); a config where B1 and B2 both got their own SMU
would produce two workers that LOOK independent but are not.
`tests/test_orchestration.py::SyntheticRackScalingTests` proves this
exact scenario is detected correctly against a synthetic Rack-B-shaped
config, and that two workers on genuinely separate relay matrices
correctly produce zero conflicts (no over-reporting of sharing that
doesn't exist).

### Shared-Resource Arbitration -- `orchestration/arbiter.py` (interface + trivial placeholder only)

`Arbiter.claim(resource_name, owner) -> ClaimHandle` /
`Arbiter.release(handle)` -- an interface only. `InProcessArbiter` is a
trivial, single-process, dict-backed implementation, correct *only*
because there is exactly one worker today; it exists to let the calling
shape be designed and tested now, not to solve real concurrent
contention. **A real cross-process broker must replace it before any
second concurrent worker is ever allowed to run against real hardware**
-- this explicitly waits (see the phase list below).

### Why `BatteryOperationSequence` remains the execution unit, unchanged

`ChargeSequence`/`DischargeSequence`/a future `CycleSequence` are not
asked to become concurrency-aware. Their constructor-injected dependencies
(`smu`/`dmm`/`relay`/`daq`/`storage`) and `run_guarded()`-driven lifecycle
are exactly the right shape for "one instance, one flow, running inside
one worker" -- adding locking/scheduling concerns into these classes
would make them worse at the one thing they do cleanly today. A future
worker is a wrapper *around* this layer (claims hardware via the
`Arbiter`, constructs the sequence exactly as `test.py` does today, runs
it, reports status) -- never a rewrite of it.

### Why orchestration is intentionally separated from sequence execution

Two different concerns, two different lifetimes: "how do I safely charge
one battery" (validated today, changing slowly) versus "which of several
batteries gets hardware access right now" (not yet needed, will change
as rack sizes grow). Conflating them into one layer means every future
rack-scaling change risks touching the exact code currently under real-
hardware validation. Keeping them separate means the answer to "did this
change affect Charge/Discharge validation?" is always answerable by
"does it live in `orchestration/`?" -- confirmed today by the zero-import
grep above, and worth re-confirming with the same grep after any future
change to this area.

### Thin `main.py` -- eventual shape, not yet implemented

```
validate_settings() / validate_devices_or_raise()   # unchanged, already exist
topology = discover_topology()
workers  = discover_workers()
graph    = build_resource_graph()
# print worker/graph summary; let the operator enable/disable
supervisor.run(enabled_workers, graph)              # everything past here lives
                                                     # in orchestration/supervisor.py,
                                                     # NOT main.py -- not yet built
```

`main.py` today still drives the legacy `TestExecutor`/
`BatteryTestSequence` path (pre-Group-Ownership, doesn't read
`BATTERY_GROUPS` at all -- see the Section 54 "`main.py` legacy path
review"). This future shape would finally give a reason to retire that
path, but **no change to `main.py` is made or proposed as part of this
task.**

### Phased plan -- what is safe now vs. what must wait

**Implemented now (this task):** `orchestration/topology.py`,
`workers.py`, `resource_graph.py`, `arbiter.py` (interface +
`InProcessArbiter` placeholder only), all unit-tested against both
today's real config and synthetic multi-rack configs, zero imports from
anywhere on the current execution path.

**Must wait until Charge/Discharge/Cycle hardware validation is
complete:**
- `orchestration/worker_runtime.py` -- would construct and run
  `ChargeSequence`/`DischargeSequence`/`CycleSequence` from a second code
  path alongside `test.py`'s current, validated one; doubles the surface
  area needing validation for zero present benefit.
- A real cross-process `Arbiter` implementation -- needs NI-driver
  concurrent-access behavior verified first (documentation or bench
  experiment), and nothing to test it against until a second real worker
  exists.
- `orchestration/supervisor.py`'s real multi-worker execution logic -- a
  supervisor with one worker to supervise validates nothing. (Its
  *interface*, plus a hardware-free single-worker reference
  implementation, was added in Section 63 below -- that is not this.)
- Real, hardware-affecting `main.py` integration (worker execution,
  supervisor execution) -- no orchestration runtime exists yet for it to
  delegate to. (A read-only reporting flag was added in Section 63 below
  -- that is not this: it prints, it does not execute.)
- The analogous `_connect_all_strict()` startup-rollback gap flagged in
  Section 60 -- a real fix, deliberately deferred to keep this pass
  scoped to the originally-identified `disconnect_all()` gap.

**Superseded/extended by Section 63:** Section 63 adds Execution
Planning, Worker Lifecycle, a Supervisor interface + reference
implementation, a Reporting layer, and one read-only `main.py`
integration point -- all still read-only/hardware-free, deliberately
narrower than the "must wait" items above.

## 63. Future Architecture: Execution Planning, Worker Lifecycle, Supervisor Interface, Reporting, and the main.py Integration Seam (read-only modules CURRENT; real worker/supervisor runtime PLANNED)

**FUTURE PLANNED ARCHITECTURE, with a CURRENT IMPLEMENTATION of four more
read-only/hardware-free modules plus one deliberately narrow, read-only
`main.py` integration point.** This section extends Section 62 in
response to a change in stated goal: the objective is no longer "prepare
for a bigger future rack" but "once `ChargeSequence`/`DischargeSequence`/
`CycleSequence` are validated, reach a production-oriented `main.py` with
as little remaining architectural work as possible." Everything below is
additive to Section 62 -- `topology.py`/`workers.py`/`resource_graph.py`/
`arbiter.py` are unchanged, and this section changes nothing about when
or how `ChargeSequence`/`DischargeSequence`/`BatteryOperationSequence`/a
future `CycleSequence` run. `git diff --stat` against those three files
is empty for this task.

### Execution Planning -- `orchestration/execution_plan.py` (CURRENT IMPLEMENTATION, unused by anything real)

`build_execution_plan(battery_groups=None, enabled_workers=None)` turns
Worker Discovery + the Resource Dependency Graph into an `ExecutionPlan`:

- `steps` -- every included worker (`ExecutionStep(smu_name, groups,
  depends_on)`), in an order that never places a worker before another
  worker it conflicts with.
- `parallel_batches` -- the same workers grouped so that no two workers
  in one batch conflict; a greedy graph-coloring pass over the conflict
  graph from `resource_graph.py`. **Informational only** -- nothing
  reads this to actually run two workers at once today, and nothing
  should until a real cross-process `Arbiter` exists (Section 62). It
  exists so that when concurrency *is* built, the "which workers are
  even eligible to overlap" analysis does not need to be invented then.
- `excluded_workers` -- any discovered worker left out by the caller's
  `enabled_workers` selection (worker enable/disable without touching
  `config/devices.py`), always listed explicitly rather than silently
  dropped.

Against today's real config: one step, one single-worker batch, no
exclusions -- `build_execution_plan()` with no arguments reproduces
exactly what running `test.py` today already does, by construction.
Against a synthetic two-worker config sharing a relay matrix (the same
Rack-B-shaped fixture from Section 62's tests), the two workers land in
separate batches with an explicit dependency edge; against a synthetic
config with two genuinely independent workers, both land in the same
batch with zero dependencies -- proving the planner neither over- nor
under-serializes. See `tests/test_execution_plan.py`.

### Worker Lifecycle -- `orchestration/worker_lifecycle.py` (CURRENT IMPLEMENTATION, unused by anything real)

A `WorkerState` enum (`IDLE, DISCOVERED, READY, CLAIMING, RUNNING,
COMPLETED, FAILED, ABORTED`) plus an explicit `ALLOWED_TRANSITIONS` table
and a `WorkerLifecycle` object that enforces it (`transition_to()` raises
`InvalidWorkerTransitionError` on an illegal move, never silently
ignores one). No runtime behavior lives here -- it is a state machine
definition and validator only, with no hardware or `test_control/`
coupling whatsoever.

Two properties were deliberately designed in, both discovered to matter
during implementation (see "Recommendations" below):

1. **`ABORTED` is reachable from every non-terminal state, not just
   `RUNNING`.** This mirrors the existing cooperative-cancellation
   philosophy in `utils/cancellation.py` (`check_cancellation()`
   checkpoints between atomic operations, not just mid-operation) --
   a cancellation requested while a worker sits `IDLE` between two
   sequential groups must be representable, not just one requested
   mid-`RUNNING`.
2. **Terminal states (`COMPLETED`/`FAILED`/`ABORTED`) return only to
   `IDLE`, never directly to `CLAIMING`/`RUNNING`.** This is what makes
   "Worker 1: B1, B2" (Section 62's "Worker = SMU-anchored but
   broker-dependent") representable as a real state sequence: a second
   group must re-enter through `IDLE -> DISCOVERED -> READY -> CLAIMING`
   like the first one did, never skip the queue.

See `tests/test_worker_lifecycle.py`.

### Supervisor Interface -- `orchestration/supervisor.py` (interface CURRENT IMPLEMENTATION; real runtime FUTURE PLANNED)

`Supervisor.start()/stop()/status()` is the abstract contract a future
`worker_runtime.py` (still not built -- explicitly out of this task's
scope) will implement for real, mirroring the same interface-now/
implementation-later pattern already used by `arbiter.py::Arbiter`.

`SequentialSupervisor` is a reference implementation proving the contract
is sufficient for **today's actual behavior** -- one worker, groups run
one at a time, synchronously, in the caller's own thread, exactly what
`main.py`/`test.py` already do. It takes an injected `run_group(name) ->
bool` callable rather than importing `test_control/` or constructing a
`ChargeSequence`/`DischargeSequence`/`CycleSequence` itself -- so it can
be fully exercised in tests with a fake, with zero coupling to the
sequence layer and zero hardware access. `stop()` is cooperative (a
request, not a guaranteed-immediate halt), consistent with the rest of
this codebase's cancellation model; it can only take effect either
before `start()` is called, between groups, or from inside the injected
`run_group` callback itself, since nothing here is threaded.

A future `worker_runtime.py` would provide a *different* `Supervisor`
implementation that actually constructs and runs sequences (and may run
on a separate thread/process) -- callers written against `Supervisor`
today do not change when that happens. See `tests/test_supervisor.py`.

### Reporting Layer -- `orchestration/reporting.py` (CURRENT IMPLEMENTATION, read-only)

Pure string formatters over the four data-producing modules above:
`topology_report()`, `worker_report()`, `dependency_report()`,
`conflict_report()`, `execution_plan_report()`, and `full_report()`
(all five, in a fixed order). No hardware access, no side effects beyond
returning a string -- callers decide whether/where to print it. This is
the one orchestration module with a real, live `main.py` caller today
(see below), specifically because rendering a report changes nothing
about test execution or hardware state -- there was no safety reason to
keep it disconnected the way the other modules deliberately are. See
`tests/test_reporting.py`.

### The `main.py` Integration Seam -- read-only today, the seam future work extends

`main.py --show-topology` prints `orchestration.reporting.full_report()`
and returns immediately -- **before** logging-level configuration
validation, hardware construction, or test execution. It is checked
first among `main()`'s branches specifically so it can never be reached
after any hardware-affecting step has already run.

```python
if args.show_topology:
    from orchestration.reporting import full_report
    print(full_report())
    return
```

This is deliberately the *only* line of production `main.py` that
imports anything from `orchestration/` today. `tests/
test_main_show_topology.py` enforces the safety properties directly:
it patches `main.HardwareManager`/`validate_settings`/
`validate_devices_or_raise` to raise `AssertionError` if called at all,
then asserts `main()` still completes and prints every report section --
proving the flag genuinely returns before any of them, not just that it
happens to work when they succeed. A second test inspects the source of
the `--show-topology` branch directly and asserts it contains no
`connect_all`/`HardwareManager(` call -- a regression guard against a
future edit accidentally moving the branch below the hardware section.

**Why this is the safe integration point and worker/supervisor execution
is not:** printing a report is idempotent, side-effect-free, and
reversible by construction -- there is no state it could leave wrong.
Wiring `discover_workers()`/`build_execution_plan()`/`Supervisor` into
`main.py` for *real* execution is a different category of change (it
would decide what hardware gets touched and when) and stays exactly
where Section 62 already put it: waiting for Charge/Discharge/Cycle
validation to finish first.

### Planned migration path -- from today's validation workflow to a future production `main.py`

> Note: `test.py` is the production/operator entry point today; `main.py` is the legacy workflow. "Production `main.py`" below is a planned future shape, not the current state.

1. **Today (implemented):** `main.py` drives the legacy `TestExecutor`
   path for validation; `--show-topology` is a side door that reports on
   the *future* config-driven view without affecting that path at all.
2. **Once `CycleSequence` is validated:** `worker_runtime.py` gets
   written for the first time -- but by this point `execution_plan.py`,
   `worker_lifecycle.py`, and the `Supervisor` contract already exist,
   are already tested against both today's config and synthetic
   multi-worker configs, and already have a reference implementation
   proving the contract fits single-worker reality. The new work is
   narrowed to: replace `SequentialSupervisor`'s injected `run_group`
   stand-in with real construction of a validated
   `ChargeSequence`/`DischargeSequence`/`CycleSequence`, and give
   `main.py` a real (not reporting-only) code path that builds a plan
   and runs it -- still single-worker, still sequential, no concurrency
   yet.
3. **Only if/when true concurrent multi-worker execution is wanted:** a
   real cross-process `Arbiter` (Section 62), SQLite WAL/concurrency
   hardening (flagged as a recommendation below), and a `Supervisor`
   implementation that can actually run on a separate thread/process.
   Nothing above requires this step; it is deliberately the last one.

### What requires `CycleSequence` validation first

Only step 2 above -- `worker_runtime.py`'s real body must call an actual
validated sequence class, and `CycleSequence` does not exist yet. The
interface/lifecycle/planning/reporting layers built in this task do not
depend on `CycleSequence` at all (they were exercised entirely with
synthetic configs and injected fakes) and needed no changes for it.

### What requires future concurrency work

Everything in Section 62's "must wait" list, unchanged: a real
cross-process `Arbiter`, `Supervisor` implementations that run on a
separate thread/process, and any `main.py` code path that decides what
hardware to touch based on more than one worker's plan.

### Recommendations discovered during implementation

- **`WorkerState.ABORTED` needed to be reachable from `IDLE`, not just
  `RUNNING`.** The first draft of `ALLOWED_TRANSITIONS` only allowed
  `ABORTED` from `RUNNING`/`CLAIMING`/etc.; `SequentialSupervisor`'s own
  tests (`stop()` requested between two groups, while the worker sits
  `IDLE`) failed against that draft. Fixed by allowing `ABORTED` from
  every non-terminal state -- documented above as a deliberate design
  property, not a special case.
- **A worker with more than one group must re-enter `DISCOVERED ->
  READY` before every group, not just the first.** The first draft of
  `SequentialSupervisor.start()` transitioned `IDLE -> DISCOVERED ->
  READY` once before its loop; the second group in a two-group plan then
  tried `IDLE -> CLAIMING` directly, which `ALLOWED_TRANSITIONS`
  correctly rejects (caught by `tests/test_supervisor.py`, not by manual
  inspection). This is the concrete evidence that the lifecycle table
  and the reference supervisor needed to be built and tested together,
  not one validated by inspection and the other assumed correct from it.
- **SQLite concurrency hardening remains unaddressed** (`sqlite3.connect()`
  with no `timeout=`/WAL pragma today) -- still not urgent, since nothing
  in this task or Section 62 writes concurrently, but it remains on the
  list for step 3 of the migration path above, before any real
  concurrent worker writes to storage.
- The `_connect_all_strict()` startup-rollback gap (Section 60) remains
  open, unrelated to this task's scope.

## 64. Preparation Phase: Six Resolved Decisions Before worker_runtime.py

**FUTURE PLANNED ARCHITECTURE decisions, with a CURRENT IMPLEMENTATION of
the shared-helper extraction they depend on.** A readiness review of the
accepted `RunSpec`/`CycleSequence`/orchestration designs (Sections
62-63) surfaced six concrete decisions that had to be made before
`worker_runtime.py` could be written without immediately needing
rework. All six are now accepted. This section records what was decided
and why, and what preparation work in this repository already exists to
support each one. **`worker_runtime.py` itself is still not built** --
nothing in this section changes execution behavior, and nothing here is
called from `main.py`'s real (non-`--show-topology`) path.

### The six decisions

1. **A shared `CancellationToken` will be passed to both `Supervisor`
   and `worker_runtime`; `Supervisor.stop()` will call
   `token.request_cancel()`.** Chosen because `Supervisor`'s own
   `_stop_requested` flag and `CancellationToken`/`check_cancellation()`
   (already used throughout `ChargeSequence`/`DischargeSequence`) are
   two independent mechanisms today -- without this, a `stop()` call
   would never actually interrupt a running sequence's own cancellation
   checkpoints. **Not yet implemented in `orchestration/supervisor.py`**
   -- this is a small, additive constructor parameter
   (`cancellation_token=None`) to be added when `worker_runtime.py`
   itself is built, not part of this preparation phase's scope (this
   phase touches `test.py` extraction only). Documented here so the two
   pieces of work aren't designed independently and then found to
   disagree.
2. **Hardware connection granularity stays one connect/disconnect cycle
   per position**, matching `test.py`'s exact validated pattern
   (`test.py:4467-4473`) -- not a new "stay connected across positions"
   pattern. Chosen to avoid introducing an unvalidated hardware-usage
   pattern in the same change that's supposed to reduce risk; efficiency
   gains from holding a connection open across positions can be
   revisited later, once `worker_runtime.py` itself has been validated
   against real hardware in this simpler form first.
3. **`CycleSequence` owns the open/close lifecycle of any storage
   instances it internally constructs** for its charge/discharge
   sub-phases -- `BatteryOperationSequence` subclasses never close their
   own `storage` today (the caller does, in its own `finally`); a
   composing `CycleSequence` is the first sequence for which that
   responsibility has to move inside the sequence itself, since it is
   the only one that constructs more than one storage-scoped sub-phase
   per invocation.
4. **The NTC pre-check remains mandatory** and is explicitly a
   `worker_runtime.py` responsibility, not something the RunSpec/
   execution-plan/supervisor design was allowed to silently drop. This
   is why `test_control/ntc_snapshot.py` (see below) was extracted in
   this same phase, rather than left as a `test.py`-only detail to
   rediscover later.
5. **Reporting follows `test.py`'s validated pattern** -- raw
   `DataStorage` + `render_run_summary()` -- **not** `main.py`'s legacy
   `ResultManager.generate_report()` path, because the former is what
   has actually been exercised against real hardware during this
   validation cycle and the latter has not.
6. **RunSpec resolution + execution-plan reporting (`orchestration/
   reporting.py`) is the non-interactive replacement for
   `_confirm_operation()`** -- there is no automated equivalent of an
   operator's Y/N gate, so a production run's "confirmation" is that the
   plan was built and printed/logged from validated configuration before
   any hardware is touched, not a runtime prompt.

### Preparation completed in this phase

To let `worker_runtime.py` reuse this logic instead of duplicating it,
three pieces of already-existing `test.py` logic (candidates identified
in an architecture readiness review) were extracted into shared,
pure modules, with `test.py` reduced to a thin, behavior-preserving
wrapper around each. A fourth and fifth followed in Section 65 below,
once a second readiness review found them still missing:

- **`utils/group_hardware.py`** -- `resolve_group_hardware()`,
  `missing_hardware_roles()`, `validate_position_in_group()`. The two
  resolution functions took an added `on_fail` callback (defaulting to
  nothing) so the pure logic and the operator-facing `[FAIL]` message
  are separable -- `test.py`'s wrappers pass `on_fail=print` and are
  therefore byte-for-byte unchanged in behavior; a future
  `worker_runtime.py` passes a logger or nothing and inspects the
  return value itself.
- **`test_control/storage_session.py`** -- `open_storage_guarded()`,
  same `on_fail`-callback pattern, same "no behavior change to
  `test.py`" guarantee.
- **`test_control/ntc_snapshot.py`** -- `ntc_group_snapshot()`, moved
  as-is (it already had no `print()`/`input()` before this phase) --
  this is a pure relocation, not a refactor, done specifically so a
  future `worker_runtime.py` does not have to import `test.py` (and
  inherit `test.py:28`'s `logging.disable(logging.CRITICAL)` import-time
  side effect -- see Section 61's "gotcha") just to reuse it.

`test.py`'s own functions (`_resolve_group_hardware`,
`_missing_hardware_roles`, `_open_storage_guarded`, `_ntc_group_snapshot`,
and the bounds-check inside `_select_battery_position`) keep their exact
original names, signatures, and call sites -- every existing call site
in `test.py` is unchanged. Only the function *bodies* now delegate.

### How `worker_runtime.py` is expected to use these

- Calls `utils.group_hardware.resolve_group_hardware()` directly (not
  via `test.py`), passing `on_fail=None` or a logger, then constructs
  `HardwareManager` exactly as `test.py` does today, once per selected
  position (decision #2).
- Calls `test_control.ntc_snapshot.ntc_group_snapshot()` for the
  mandatory pre-check (decision #4) before constructing `SafetyMonitor`,
  matching `test.py`'s existing ordering.
- Calls `test_control.storage_session.open_storage_guarded()` to obtain
  a raw `DataStorage`, then reports via `render_run_summary()` on
  completion (decision #5), never via `ResultManager`.
- Receives a shared `CancellationToken` from `main.py` (decision #1) and
  threads it into both the `Supervisor` it's paired with and every
  sequence `.run()` call it makes.

### Relationship to `RunSpec`

None of the six decisions change `RunSpec`'s shape (Section 66, "RunSpec
-- Final Contract") -- `RunSpec.groups`/`positions` still resolve to
`hardware_for_group()`-scoped work exactly as designed; decision #2
clarifies *how many* times that resolution happens (once per position,
not once per group), and decision #6 clarifies that `RunSpec` resolution
*is* the pre-flight gate, with nothing further to design there.

### Relationship to `Supervisor`

Decision #1 is the only one that eventually touches
`orchestration/supervisor.py`, and it is deliberately **not implemented
in this phase** -- `SequentialSupervisor`'s contract and reference
implementation (Section 63) are unchanged by this preparation phase. It
is recorded here so that when `worker_runtime.py` is built, the small
`cancellation_token` constructor addition to `Supervisor` is made as
part of that same effort, already agreed rather than re-litigated.

### Regression tests added

`tests/test_group_hardware.py`, `test_storage_session.py`,
`test_ntc_snapshot.py` -- unit tests for the three new shared modules in
isolation. `tests/test_testpy_extraction_parity.py` -- proves `test.py`'s
own wrapper functions still produce identical printed messages, return
values, and delegate (rather than reimplement) to the shared modules,
using stdout capture and spy patches; no hardware access in any of these
four files.

## 65. Remaining Helper Extraction Before worker_runtime.py (CURRENT IMPLEMENTATION)

A second architecture readiness review (conducted after Section 64's
preparation phase, before any `worker_runtime.py` code was written)
re-walked `test.py`'s real `_run_charge_or_discharge()` flow end to end
and found two more pure, `test.py`-only functions it calls that a future
`worker_runtime.py` would also need, but that were not in the original
four-candidate extraction list:

- **`_hardware_snapshot_fields()`** (built the run_summary
  hardware-identity snapshot dict -- `smu_name`/`smu_resource`/
  `smu_model`, `dmm_*`, `daq_*`, `relay_matrix_*` -- from the same
  resolved `config/devices.py` dicts `HardwareManager` was constructed
  with). Already had no `print()`/`input()` -- a pure move, like
  `ntc_group_snapshot()` in Section 64.
- **`_start_run_summary_guarded()`** (calls `DataStorage.
  start_run_summary()`, catching `sqlite3.Error` with an operator-facing
  `[FAIL]` message instead of a raw traceback). Had the same `print()`-
  on-failure pattern as `_open_storage_guarded()`/`_resolve_group_hardware()`
  in Section 64, so it got the same `on_fail`-callback split.

Both were extracted into `test_control/storage_session.py` (extending
the module Section 64 created for `open_storage_guarded()`, rather than
a new module -- all three functions cover the same "guarded storage
session" concern: open storage, describe the hardware attached to this
run, start the run's summary row) as `hardware_snapshot_fields()` and
`start_run_summary_guarded(storage, test_type, on_fail=None, **fields)`.
`test.py`'s `_hardware_snapshot_fields()`/`_start_run_summary_guarded()`
keep their exact original names, signatures, and call sites, reduced to
thin wrappers (`on_fail=print` for the latter) -- every existing call
site in `test.py` (`test.py:4478-4481` and three others) is unchanged.

Regression tests: `tests/test_storage_session.py` (new
`HardwareSnapshotFieldsTests`/`StartRunSummaryGuardedTests` classes) for
the shared implementations in isolation, and `tests/
test_testpy_extraction_parity.py` (new `HardwareSnapshotFieldsParityTests`/
`StartRunSummaryGuardedParityTests` classes) proving `test.py`'s wrappers
still produce identical output and genuinely delegate. No hardware
access in any of these tests.

With this extraction, every pure helper `worker_runtime.py` needs from
`test.py`'s validated flow now has exactly one shared implementation:
group/hardware resolution and position validation
(`utils/group_hardware.py`), the NTC pre-check (`test_control/
ntc_snapshot.py`), and the full storage-session lifecycle -- open,
snapshot, start, and (already existing, unchanged) `finish_run_summary()`
(`test_control/storage_session.py`).

## 66. RunSpec -- Final Contract (FUTURE PLANNED ARCHITECTURE, design persisted here for the first time)

**This section exists because a readiness review found that `RunSpec`'s
full design -- agreed upon in an earlier design discussion -- had never
been written into this document or into any code.** Nothing in this
section is implemented yet: there is no `RunSpec` class anywhere in this
repository. This is the authoritative, persisted version of that design,
so it survives independent of any single conversation. `worker_runtime.py`
must be built against this contract.

`RunSpec` is the one place "what should run right now" is described --
deliberately separate from `config/devices.py::BATTERY_GROUPS` (hardware/
setpoint truth, unchanged) and from `orchestration/workers.py::WorkerPlan`/
`orchestration/execution_plan.py::ExecutionPlan` (pure, worker/SMU-
granular, unchanged). It is the input `worker_runtime.py` will consume
alongside an `ExecutionPlan`.

### Required fields

- **`operation`** -- exactly one of `"charge" | "discharge" | "cycle"`.
  Registry-backed (`{"charge": ChargeSequence, "discharge":
  DischargeSequence, "cycle": CycleSequence}`), extensible later to
  `"monitor"` without changing this contract. One `RunSpec` = one
  operation, applied uniformly to every group/position it selects -- no
  mixed-operation runs in a single `RunSpec`.

### Optional fields

- **`groups: list[str] | None`** -- `None` (default) means "every group
  in `BATTERY_GROUPS` that is `enabled` and owns an `smu`" -- i.e.
  exactly `discover_workers()`'s own filter, so an omitted field
  reproduces today's single-worker reality automatically.
- **`positions: dict[str, list[int]] | None`** -- per-group explicit
  position numbers. A group missing from this dict, or the field being
  `None` entirely, means "every position in that group with
  `positions[i]["enabled"] == True`, ascending."
- **`cycle_count: int | None`** -- only meaningful when
  `operation == "cycle"`; `None` behaves as `1`. Present with
  `operation != "cycle"` is a construction-time validation error, not a
  silently-ignored field -- matches `validate_group_test_config()`'s
  existing "fail before hardware is touched" posture.
- **`profile_name: str | None`** -- pure provenance/logging label (e.g.
  which saved profile produced this `RunSpec`). Never read by dispatch
  logic -- nothing behaves differently based on whether a `RunSpec` came
  from a CLI flag or a file.

Five fields total, one required.

### Position-selection rules

1. Default: all positions in the group with
   `positions[i]["enabled"] == True`, ascending order.
2. Explicit override (`positions={"B1": [3]}`): restricts to exactly
   those numbers. A requested number that doesn't exist in the group's
   `positions` dict, or exists but has `enabled: False`, is a
   **validation error at resolution time** -- never a silent skip.
3. Positions within one group always run sequentially, ascending order
   -- matches existing hardware reality (one relay/SMU, one position
   engaged at a time). No operator-controlled reordering in this
   version of the contract.

### Group-selection rules

1. Default: every `enabled`, SMU-owning group -- identical to
   `discover_workers()`'s own filter.
2. Explicit list (`groups=["B1"]`): must be a subset of enabled,
   SMU-owning groups; anything else is a resolution-time validation
   error.
3. **The one real piece of glue logic this contract requires:**
   `groups` is group-granular; `build_execution_plan()`'s
   `enabled_workers` is worker/SMU-granular, and one worker can own
   multiple groups run sequentially ("Worker 1: B1, B2"). Resolution:
   derive `enabled_workers = {worker.smu_name for worker whose .groups
   intersects RunSpec.groups}`, pass that unchanged into
   `build_execution_plan()`; then at execution time, `worker_runtime`
   filters each `ExecutionStep.groups` down to the requested subset
   before iterating. This belongs in the new `orchestration/run_spec.py`
   module (see "Interaction with worker_runtime" below), not improvised
   inside `worker_runtime.py` itself.

### Operation-selection rules

Covered above (required field, registry-backed, `cycle_count` gated to
`cycle`, one operation per `RunSpec`).

### `cycle_count` behavior

Only legal alongside `operation == "cycle"`. `None`/absent behaves as
`1` (a single charge -> rest -> discharge composition). An integer
greater than 1 means `CycleSequence` repeats that composition that many
times, each repetition constructing fresh `ChargeSequence`/
`DischargeSequence` instances with fresh storage (see Section 67,
"Cycle count handling") -- `RunSpec` itself does not repeat anything; it
only carries the count through to `CycleSequence.run(cycle_count=...)`.

### Future profile compatibility

`RunSpec` is defined so a "profile" is *the same shape*, loaded from a
file instead of `argparse` -- zero shape change, only a different
construction path. `profile_name` is the provenance hook; no field's
meaning depends on its origin.

### Future automation compatibility

Every field has a deterministic default (`None` -> "everything enabled,
safely"), so a fully-specified `RunSpec` requires zero interactive input
to resolve or run -- the prerequisite for any unattended/scheduled
invocation. A future scheduler enqueuing several runs just constructs/
loads multiple `RunSpec`s and runs them one after another; nothing about
the contract changes to support that.

### Examples

**Charge one position:**
```
operation: "charge"
groups: ["B1"]
positions: {"B1": [3]}
```

**Charge all enabled positions:**
```
operation: "charge"
groups: ["B1"]
positions: None
```

**Discharge one group in full:**
```
operation: "discharge"
groups: ["B1"]
```

**Run a complete cycle:**
```
operation: "cycle"
groups: ["B1"]
cycle_count: 1
```

**Future unattended execution:**
```
operation: "cycle"
groups: None
positions: None
cycle_count: 3
profile_name: "nightly_hub_cycle_v1"
```

### Interaction with worker_runtime

`resolve_run_spec(run_spec, battery_groups=None)` (planned for a new
`orchestration/run_spec.py` module, not yet built) is the pure function
that applies every rule above and produces the `enabled_workers` set
`build_execution_plan()` needs, plus the concrete per-group position
lists. `worker_runtime.py` consumes that resolved result -- it never
re-implements RunSpec's own selection rules.

## 67. CycleSequence -- Final Design (CURRENT IMPLEMENTATION)

**Now implemented** -- `test_control/cycle_sequence.py::CycleSequence`,
wired into `test.py`'s Run Main Test submenu ("4. Cycle Battery",
`_run_cycle_battery()`), replacing the previous "not yet implemented"
stub. The design below (originally written up as future/planned
architecture) was implemented essentially as agreed, with two deviations
forced by a fact discovered only at implementation time: `RunSpec` and
`orchestration/worker_runtime.py`, which this design's "Interaction with
RunSpec"/"Interaction with worker_runtime" subsections assumed as
`CycleSequence`'s caller, **do not exist anywhere in this codebase** --
grepped and confirmed absent. `CycleSequence` was instead wired into the
REAL current caller, `test.py`'s existing Charge/Discharge orchestration:

1. **`cycle_count` is read from `test_setpoints["cycle_count"]`** (default
   `1`), not a separate `run()` parameter as sketched below. This makes
   `CycleSequence.run()`'s signature IDENTICAL to `ChargeSequence.run()`/
   `DischargeSequence.run()`, which is what lets it slot into
   `test.py::_run_charge_or_discharge()` /
   `_run_one_charge_or_discharge_position()` /
   `_run_charge_or_discharge_all_positions()` as a drop-in `sequence_cls`
   with **zero changes** to that shared, already-validated code -- Group
   -> ALL support for Cycle Battery is free as a result. A new,
   optional `test_setpoints["cycle_rest_s"]` key (falling back to
   `Settings.CYCLE_REST_S = 60.0`) controls the rest duration the same
   way. Both added to `config/devices.py::BATTERY_GROUPS["B1"]
   ["test_setpoints"]` as explicit, documented, optional overrides.
2. **`storage_factory` is not a caller-injected constructor parameter** --
   `CycleSequence._make_phase_storage()` builds its own fresh per-phase
   `DataStorage` internally, from the same `Settings` (`self.s`)
   `CycleSequence` itself was constructed with. This keeps
   `CycleSequence`'s constructor signature identical to
   `ChargeSequence`/`DischargeSequence`'s, for the same drop-in reason as
   (1).

**A real gap this design's original pseudocode did not account for, found
and fixed while writing the tests:** `ChargeSequence`/`DischargeSequence`
deliberately never call `start_run_summary()` themselves -- that has
always been the CALLER's responsibility (`test.py::
_run_one_charge_or_discharge_position()` calls it before constructing the
sequence). The original pseudocode below composes `ChargeSequence`/
`DischargeSequence.run()` directly with no mention of this -- doing so
literally means each phase's own `finish_run_summary()` (inside its
`run_guarded()`/`complete()`) has no row to update.
`_make_phase_storage()` was extended to also call `start_run_summary()`
for each phase it creates, closing this gap. This was caught by
`tests/test_cycle_sequence.py` failing with exactly the error
`data/storage.py` already logs for this case ("no run_summary row found
... start_run_summary() was never called for this run") -- not
discovered by inspection.

**Same motivation as Section 66:** this design was agreed upon in an
earlier design discussion and never written down. This is the
authoritative, persisted version of that original discussion (below,
unchanged from when it was first written), which `CycleSequence` was
then implemented against.

### Core structural decision

`CycleSequence` subclasses `BatteryOperationSequence` directly -- a
sibling of `ChargeSequence`/`DischargeSequence`, not a subclass of
either. Internally, it **composes** fresh `ChargeSequence`/
`DischargeSequence` instances and calls their complete, self-contained
`.run()` -- it never reimplements a sampling loop, a safety check, an
EOC/EOD condition, or a shutdown call. Everything hardware-touching
stays exactly where it is already validated.

### Lifecycle

```
run_guarded(_run_cycle) called on CycleSequence itself
  for i in range(1, cycle_count + 1):
      check_cancellation(token)                     # repetition checkpoint
      charge_phase = ChargeSequence(<shared smu/dmm/relay/safety/settings/group_name>,
                                     storage=storage_factory())     # fresh instance, fresh run_id
      charge_phase.run(channel, relay_address, battery_cfg, test_setpoints, ntc_channel, token)
      # -- fully self-contained: own run_guarded(), own complete(), own emergency_output_off(),
      #    own relay.open(). If it raises, that exception propagates straight through --
      #    CycleSequence adds no try/except of its own around this call.
      _render_frame(state="RESTING", phase_detail="CYCLE_REST", ...)   # UI visibility only
      interruptible_sleep(rest_s, token=token)        # cancellable dwell, reused primitive
      discharge_phase = DischargeSequence(<same shared deps>, storage=storage_factory())
      discharge_phase.run(channel, relay_address, battery_cfg, test_setpoints, ntc_channel, token)
  return True
complete(...) called on CycleSequence itself afterward, same as Charge/Discharge today
```

Each repetition gets a **brand-new** `ChargeSequence`/`DischargeSequence`
instance with a **brand-new** storage instance -- never reused across
repetitions. Reusing one instance/`run_id` across repetition 2 would
silently overwrite repetition 1's row (`finish_run_summary()` is
`UPDATE ... WHERE run_id=?`, last-write-wins). Fresh instances per
repetition eliminate that risk structurally, at zero cost, without
touching `ChargeSequence`/`DischargeSequence` at all.

### Composition model

`CycleSequence` composes `ChargeSequence.run()` and `DischargeSequence.run()`
as complete, self-contained calls -- never inlining their bodies. This is
what makes the classification/shutdown/storage guarantees those two
classes already provide (Sections 30/33/35/39/60) apply automatically to
`CycleSequence` with zero code of its own: the classification is wired
inside `ChargeSequence.run()`/`DischargeSequence.run()` themselves (their
own `run_guarded()`/`complete()` calls), not in a caller's wrapper.

### State model

No new state enum. Two existing, unmodified vocabularies are reused
as-is:

- **`StopReason`** (`COMPLETED`/`CANCELLED`/`SAFETY_VIOLATION`/`FAILED`/
  `TIMEOUT`) -- `CycleSequence`'s own `run_guarded()` maps exceptions
  through the *exact same table* Charge/Discharge already use.
- **`phase_detail`** -- an opaque per-subclass string in the base class,
  not an enum. `CycleSequence` introduces exactly one new value:
  `"CYCLE_REST"`, used only for UI/log visibility during the dwell
  period. The charge and discharge sub-phases keep writing their own
  existing values (`"CC_CV"`, `"CC_DISCHARGE"`) completely unchanged.

This is a different concept from `orchestration/worker_lifecycle.py::
WorkerState` (Section 63) -- that is supervisor/plan-level bookkeeping, a
different layer, tracking whether a *worker* is claiming/running/idle.
`CycleSequence`'s state is about what is physically happening to one
battery right now.

### Cycle count handling

`CycleSequence.run(..., cycle_count: int = 1)` -- a strict superset of
`ChargeSequence`/`DischargeSequence`'s existing `run()` signature (same
`channel`/`relay_address`/`battery_cfg`/`test_setpoints`/`ntc_channel`/
`token`, plus this one addition). `battery_cfg`/`test_setpoints` are the
*same dicts* its caller already resolved once, passed through unchanged
to both internal phases every repetition -- no new parsing, no
duplicated setpoint logic. A failed repetition stops the whole cycle
immediately (see "Stop conditions" below).

### Rest handling

Exactly one rest phase per repetition, between charge and discharge --
matching the documented "charge -> rest -> discharge" composition
literally (Section 62/`docs/TODO.md`). No rest is added after discharge
before the next repetition's charge begins -- an explicit non-goal; a
future `rest_after_discharge_s` knob could be layered on without
redesign if ever wanted. Implementation is
`interruptible_sleep(rest_s, token=token)` -- the exact existing
primitive (`utils/cancellation.py`), reused with zero new cancellation
code. During rest, the SMU is already off and the relay already open
(each phase's own `finally`/normal-exit path already did this at that
phase's own end) -- rest is a genuinely passive dwell with nothing
energized. `rest_s` lives in `test_setpoints` (e.g. `cycle_rest_s`),
config-driven like every other setpoint, not a `RunSpec` field.

### Cancellation behavior

Cooperative, same token, same `check_cancellation()`/`interruptible_sleep()`
primitives, no new mechanism. Checkpoints: top of each repetition (new,
small), inside each sub-phase's own existing checkpoints (inherited,
free), and during rest (via `interruptible_sleep`, inherited, free). If
cancelled during a charge/discharge sub-phase, that sub-phase's own
`run_guarded()` catches `OperationCancelledError`, calls
`safe_cancel_shutdown()`, finishes its own phase-level row as
`CANCELLED`, then re-raises. That propagates up through `CycleSequence`'s
own `run_guarded()`, which also calls `safe_cancel_shutdown()` (again,
redundant but safe -- `emergency_output_off()`/`open_all()` are already
idempotent by design, per Section 60) and marks the cycle-level row
`CANCELLED` too. This double-shutdown-call behavior is intentional
redundancy, not a bug.

### Stop conditions

1. **Normal completion** -- all `cycle_count` repetitions finish; cycle-
   level row -> `COMPLETED`/`PASS`, each phase's own row also `PASS`.
2. **Operator cancellation** -- at any checkpoint above; whichever phase
   is active gets `CANCELLED`, propagates to the cycle-level row too.
3. **Safety violation / relay error / timeout / any exception** in
   either sub-phase -- that phase's own `run_guarded()` already ran
   `emergency_stop()` and finished its own row as `FAIL`; the exception
   propagates unchanged, `CycleSequence`'s own `run_guarded()` runs
   `emergency_stop()` again and marks the cycle-level row `FAIL`. **The
   cycle stops entirely -- no remaining repetitions run, no attempt to
   finish "the other half" of the current repetition.** Direct
   extension of "unknown state = unsafe state" to the cycle level.
4. `CycleSequence` adds **no new safety check of its own** -- the only
   new logic it introduces is the per-repetition cancellation
   checkpoint; every safety decision remains inside `SafetyMonitor.check()`,
   called only from within the sub-phases, exactly as today.

### Reporting model

Resolves the "one row per phase vs. one row per whole cycle" question
(flagged as unresolved when this design was first discussed) as
**both, via the existing mechanism, with zero schema change**:

- One **cycle-level** `run_summary` row (`test_type="cycle_battery"`) --
  `CycleSequence`'s own storage instance, own `run_id`, written via its
  own inherited `run_guarded()`/`complete()` -- the exact same mechanism
  every other sequence already uses. **Verified against the current
  schema while writing this section:** `data/storage.py::
  finish_run_summary()` already accepts `cycle_count` as a recognized
  kwarg (alongside `capacity_ah`/`energy_wh`/`analysis_result`), and
  `run_summary`'s schema already has a `cycle_count` column
  (`docs/CONFIGURATION.md`'s `run_summary` table description) --
  `CycleSequence`'s cycle-level summary write requires **zero
  `data/storage.py` changes**. This is what `run_summary_report.py`'s
  already-stubbed `_print_cycle_section()` (Section 54) is waiting for.
- One **phase-level** row per Charge sub-phase and one per Discharge
  sub-phase, per repetition -- each via a fresh, independent
  `DataStorage` instance, in the *exact existing shape*
  (`test_type="charge_battery"`/`"discharge_battery"`), completely
  unchanged from today's standalone-invocation behavior.
- Repetition ordering, if ever needed by a report, is already
  recoverable from each phase's own timestamp-based `run_id` -- no new
  linking column is required for this design to be complete.

### `storage_factory` concept

`worker_runtime.py` passes a `storage_factory` callable (something that
builds a fresh `DataStorage`, e.g. closing over `Settings`) into
`CycleSequence`'s constructor -- a parameter unique to `CycleSequence`,
**not** added to `BatteryOperationSequence`'s shared base signature,
keeping the base class's constructor contract unchanged for every other
subclass. `CycleSequence` calls it twice per repetition (once for that
repetition's Charge phase, once for Discharge) and is responsible for
closing each resulting storage instance itself once that phase's `.run()`
returns or raises, before constructing the next -- the one lifecycle
responsibility that moves inside the sequence for `CycleSequence`
specifically, since `BatteryOperationSequence` subclasses never close
their own `storage` today (the caller does, in its own `finally`); a
composing `CycleSequence` is the first sequence that constructs more
than one storage-scoped sub-phase per invocation, so it is the first for
which that responsibility has to move inside the sequence itself.

### Interaction with RunSpec

`RunSpec.operation == "cycle"` selects `CycleSequence` from the
dispatch registry (Section 66). `RunSpec.cycle_count` feeds
`CycleSequence.run()`'s `cycle_count` parameter directly, with the same
default-to-1 rule specified in Section 66. Group/position selection
rules are unaffected -- `CycleSequence` runs once per selected position,
`cycle_count` repetitions each, exactly like Charge/Discharge run once
per selected position today.

### Interaction with worker_runtime

`worker_runtime.py`'s dispatch loop stays **uniform across all three
operations** -- construct `HardwareManager`/`SafetyMonitor`/one storage
instance, look up the sequence class from the registry, call `.run(...)`
with the shared kwargs. The one Cycle-specific addition:
`worker_runtime.py` also passes a `storage_factory` callable into
`CycleSequence`'s constructor, and conditionally includes
`cycle_count=run_spec.cycle_count` in the call kwargs only when
`RunSpec.operation == "cycle"` -- the one small, expected piece of
per-operation glue that belongs at the `worker_runtime` layer, not
inside the sequence classes or the pure `orchestration/` modules.

### What this design deliberately does not touch

`BatteryOperationSequence`'s constructor, `run_guarded()`'s exception
table, `ChargeSequence`/`DischargeSequence`'s internals (sampling loops,
EOC/EOD logic, safety calls, shutdown calls), `SafetyMonitor`,
`data/storage.py`'s schema, and `run_summary_report.py`'s per-row
dispatch logic (only its already-existing Cycle stub gets filled in
later, at implementation time) -- all confirmed unchanged by this
design. `CycleSequence` adds exactly: one new class, one new
`phase_detail` value, one new constructor parameter (`storage_factory`)
scoped to itself only, and a per-repetition composition loop.

**As actually implemented**: no `storage_factory` constructor parameter
after all (see deviation 2 above -- built internally instead); otherwise
matches this list exactly. `run_summary_report.py`'s Cycle stub was not
filled in as part of this implementation pass -- flagged as a remaining
follow-up, not silently dropped.

### Test suite

`tests/test_cycle_sequence.py` (7 cases, real temp-directory `DataStorage`
-- `CycleSequence` constructs real `DataStorage` instances internally, so
a mock/fake storage object cannot exercise that path -- with scripted
fake SMU/DMM/relay/safety): one cycle-level `run_summary` row plus two
phase-level rows for a single repetition; five total rows for
`cycle_count=2`; every phase gets a distinct `run_id`; rest/phase-boundary
events logged to `event_log`; `cycle_count` defaults to `1` when omitted;
a charge-phase failure produces exactly one `charge_battery` row, zero
`discharge_battery` rows, and no further repetitions (direct test of the
"unknown state = unsafe state" stop condition); cancellation before the
first repetition marks the cycle-level row `CANCELLED` with zero phase
rows created. Full repository suite: **575/575 passing**, no regressions.

### Post-implementation hardening (pre-hardware-validation review)

A CycleSequence engineering review (conducted before any real-hardware
run, specifically to catch this class of issue while it was still cheap
to fix) identified three findings, all closed in the same pass rather
than deferred, per the explicit design goal of minimizing rework once
real hardware data exists:

1. **TIMEOUT result collapsed into "FAIL"** -- `run_guarded()`'s
   `NIPXITimeoutError` branch (`test_control/battery_operation_sequence.py`)
   wrote `result="FAIL"`, identical to `RelayError`/generic-`Exception`
   branches; only `stop_reason="TIMEOUT"` disambiguated it. **Fixed**:
   `result="TIMEOUT"` now, its own dedicated value. Historical rows written
   before this fix keep `result="FAIL"` (no backfill -- no reliable way to
   distinguish a pre-fix timeout row from a genuine failure after the fact
   without re-deriving it from `stop_reason`, which is exactly the
   asymmetry this fix removes going forward).
2. **CycleSequence phase rows had no link back to their cycle** --
   `run_summary` gained a `parent_run_id` column (`data/storage.py`,
   migration-safe via `_migrate_add_missing_columns()`, indexed). Populated
   by `CycleSequence._make_phase_storage()` on every phase row; NULL for
   every other run_summary row, including the cycle-level row itself.
   `DataStorage.get_child_run_summaries(parent_run_id)` added as the read
   path. `scripts/export_run.py` gained a `related_runs` section
   (`{"parent": {...} | null, "children": [...]}`) using this column
   directly -- closes the forensic-export gap identified in the original
   Forensic Export review ("no schema-level link between a cycle's row and
   its phase rows... a fragile heuristic" would otherwise be required).
3. **STATION_FAULT reclassification only reached the cycle-level row** --
   `test.py::_run_one_charge_or_discharge_position()`'s existing
   `_classify_position_exception()` reclassification overwrites the
   run_summary/station_state rows of whatever `storage` object it was
   given, which for a Cycle Battery run is the CYCLE-level storage only --
   it has no reference to `CycleSequence`'s internally-created
   `charge_storage`/`discharge_storage`. A charge-phase `STATION_HARDWARE_
   EXCEPTIONS` fault therefore left the cycle-level row correctly
   reclassified to `STATION_FAULT` while the phase's own row stayed
   permanently `FAILED`/`"FAIL"`. **Fixed**:
   `CycleSequence._reclassify_phase_as_station_fault()` catches
   `STATION_HARDWARE_EXCEPTIONS` around each phase's `.run()` call and
   applies the identical reclassification (`record_execution_state()` +
   `finish_run_summary()`, same `UPDATE ... WHERE run_id=?` mechanism) to
   that phase's own storage before re-raising -- the outer, orchestration-
   level reclassification in `test.py` is untouched and still runs
   afterward for the cycle-level row.

None of these three change CycleSequence's execution flow, stop
conditions, or console behavior -- all three are purely about what gets
persisted, addressing "minimal rework later / deterministic logging /
forensic traceability" ahead of a real-hardware validation still months
away. Test suite after these fixes: **587/587 passing** (12 new cases:
`tests/test_run_guarded_result_classification.py` pins the full
stop_reason/result table for all five `run_guarded()` exception branches;
`tests/test_cycle_sequence.py` gained `parent_run_id` linkage and
phase-level `STATION_FAULT` reclassification cases;
`tests/test_export_run.py` gained `RelatedRunsTests`).

## 68. Post-Isolation SMU Setpoint Zeroing (CURRENT IMPLEMENTATION)

**Origin:** a real-hardware investigation following a `ChargeSequence`
timeout. An operator measured ~3.7-4.1 V directly at the SMU's own
output terminals after a timeout, after `emergency_output_off()` and
`SafetyMonitor.emergency_stop()` both reported success, and after the
relay was confirmed open. A shutdown-path comparison against the
standalone PSU test (`test.py::_functional_smu()`/`hardware/smu.py::
source_dc_voltage_point()`) -- known-good on the same physical hardware
-- found that **the SMU-disable command sequence is already identical
across every path** (`output_disable()`: `session.abort()` ->
`session.output_enabled = False`; `verify_output_disabled()`: readback
of that same flag). There was no evidence of a sequencing defect. The
leading hypotheses that remained (see the shutdown-hypothesis reviews
this section's change grew out of) were a high-impedance/floating
output artifact, or an independent relay-verification gap (Section 26)
-- neither confirmed, neither ruled out. **This change does not claim to
fix either** -- it is deliberately root-cause-agnostic defense-in-depth,
whose only goal is to leave the SMU's own commanded state unambiguous
once a run has ended, regardless of which hypothesis (if either) turns
out to be correct.

### The new sequence

```
Existing (unchanged, safety-critical):
    SMU output OFF, verified      (emergency_output_off())
    Relay OPEN                    (relay.open() / relay_matrix.open_all())

New (added, NOT safety-critical):
    SMU setpoint -> 0             (zero_output_setpoint_best_effort())
    commit
```

The existing SMU-off-before-relay-open ordering is **unchanged and
untouched** -- this was an explicit, approved constraint on this change,
not merely preserved incidentally. The new step is appended strictly
*after* both existing steps, everywhere a relay is involved.

### Why relay-open-before-zeroing is safe

Reversing this (zeroing or opening the relay *before* confirming SMU
output is off) was explicitly evaluated and rejected in the review that
preceded this change: breaking a live connection with a relay contact
(hot-switching) risks contact wear/arcing, and an SMU still in active
current regulation facing a suddenly-opened circuit can slew toward its
voltage-compliance ceiling. The approved design keeps the SMU-off step
first for exactly this reason. Zeroing the setpoint is ordered *after*
relay-open specifically because, by that point, the SMU has already been
commanded to `output_enabled = False` (regardless of whether that
command was later verified) -- writing a new setpoint value to an
already-disabled session's `current_level`/`voltage_level` property does
not re-enable output or drive current; it only changes what value would
be presented *if* the disable mechanism doesn't behave the way this
codebase currently assumes it does (Section 26's still-open question).

### Why zeroing occurs only after battery isolation

The stated rationale (unchanged from the approved design): once the
relay is open, the battery is electrically isolated from the SMU
circuit, so a setpoint change at that point cannot affect the battery
either way -- whether the relay-open genuinely succeeded or not, since
`emergency_output_off()` has already run beforehand in every path. This
makes the new step strictly additive risk-wise: it either helps (if the
disable mechanism does retain some image of the last commanded setpoint)
or does nothing (if it doesn't) -- there is no path by which adding it
makes the existing shutdown less safe than it already was.

### Implementation -- centralized, not duplicated

`hardware/smu.py::SMU.zero_output_setpoint_best_effort(context: str = "") -> bool`
is the single shared implementation. It reads the session's active
`output_function` and zeroes whichever property is actually the live
setpoint for that mode -- `current_level` for `DC_CURRENT` (the mode
`set_charge_mode()`/`set_discharge_mode()` configure, i.e. every real
Charge/Discharge Battery run), `voltage_level` for `DC_VOLTAGE` (the
mode `source_dc_voltage_point()` configures, i.e. the standalone PSU
test) -- these are two different NI-DCPower properties and only one is
meaningful at a time. No-op (returns `True`) if there is no open
session. **Never raises, never retried, never blocks**: any failure
(property write, `commit()`, or reading `output_function` itself) is
caught, logged as a WARNING (deliberately not CRITICAL -- this step is
cosmetic, and its failure must never be visually confused in the logs
with an `emergency_output_off()` failure, which remains the actual
safety-critical signal), and swallowed. Every call site additionally
wraps the call in its own defensive `try/except` even though the method
itself already promises not to raise -- belt-and-suspenders, matching
this codebase's established shutdown-cleanup philosophy (mirroring how
`relay_matrix.open_all()`'s own internal safety attempt is *also*
wrapped in `try/except` at every call site).

**Call sites (every location that can shut down an SMU, per the
approved review scope):**
- `test_control/charge_sequence.py::ChargeSequence.run()`'s normal
  (EOC) completion path -- called immediately after `self.relay.open(relay_address)`.
- `test_control/discharge_sequence.py::DischargeSequence.run()`'s
  normal (EOD) completion path -- same position.
- `test_control/safety_monitor.py::SafetyMonitor.emergency_stop()` --
  called after `relay_matrix.open_all()`, unconditionally (regardless of
  whether either preceding step succeeded), covering every exception
  path (timeout, safety violation, relay error, generic exception) for
  **both** `ChargeSequence` and `DischargeSequence`, since both dispatch
  through the same `run_guarded()` -> `emergency_stop()` chain.
- `test_control/safety_monitor.py::SafetyMonitor.safe_cancel_shutdown()`
  -- same position, covering the operator-cancellation path for both
  sequence classes.
- `test_control/hardware_manager.py::HardwareManager.disconnect_all()`
  -- called after `self._relay.open_all()`, before the device-disconnect
  loop that might close the SMU's session (so the session is still open
  and addressable when this runs).
- `test.py::_functional_smu()` (the standalone PSU test) -- called
  immediately after its own `emergency_output_off()`; there is no relay
  in this circuit, so no isolation step needs to precede it here.

**Why this counts as centralized, not duplicated:** the actual zeroing
*logic* (property selection, error handling, logging) exists in exactly
one place, `SMU.zero_output_setpoint_best_effort()`. The six call sites
above are one-line additions each, positioned wherever relay-open already
independently happens today -- relay-open itself is not centralized in
this codebase (each sequence's normal-completion path and `SafetyMonitor`'s
two emergency methods each call it separately), so a small number of call
sites is unavoidable without restructuring that unrelated, already-validated
relay-handling code, which was explicitly out of scope for this change.

### Interaction with `CycleSequence` (FUTURE PLANNED ARCHITECTURE, Section 67)

No new code or new call site is needed for a future `CycleSequence`.
Per its accepted design (Section 67), it composes fresh `ChargeSequence`/
`DischargeSequence` instances and calls their complete, self-contained
`.run()` -- each sub-phase already inherits this zeroing behavior
automatically, at both its own normal-completion and exception paths,
exactly as it already inherits `run_guarded()`/`complete()`/shutdown
behavior generally (Section 67, "What this design deliberately does not
touch"). `CycleSequence`'s own outer `run_guarded()` (for the cycle-level
summary row) also dispatches to the same `SafetyMonitor.emergency_stop()`/
`safe_cancel_shutdown()`, which already includes this step.

### Expected operator-visible behavior

After any Charge/Discharge Battery run -- normal completion, timeout,
safety violation, or operator cancellation -- and after the standalone
PSU test, the SMU's own commanded setpoint (`current_level` or
`voltage_level`, whichever was active) is driven to `0` as the final
step, after the battery is already isolated. This does not change
`verify_output_disabled()`'s pass/fail contract, does not add a new log
line an operator needs to react to (a zeroing failure logs only a
WARNING, never CRITICAL), and does not add any delay to the
safety-critical portion of shutdown -- `emergency_output_off()` and
`relay.open()`/`relay_matrix.open_all()` behave identically to before.
Whether this measurably changes what a handheld meter reads at the SMU
terminals afterward is exactly the open question this change was built
to help answer, not something it assumes the answer to.

### What this change explicitly does not do

It does not reorder SMU-off relative to relay-open (evaluated and
rejected). It does not implement `cross_validate_output_state()`
(Section 26 remains open). It does not change
`verify_output_disabled()`/`_check_output_disabled_detailed()`'s
verification mechanism (Section 60 remains unchanged). It does not
claim to explain or fix the wiring-resistance/charge-timeout
investigation from the same hardware session -- that remains a separate,
unresolved hardware question.

## 69. Configurable Validation Timeout (CURRENT IMPLEMENTATION)

**Origin:** a real ChargeSequence run timed out (`Settings.CHARGE_TIMEOUT_S`,
2h) before reaching EOC -- a real, legitimate timeout (see Section 68's
origin story and the shutdown-hypothesis reviews it grew out of), not a
software defect. This created a validation gap: the timeout path and
emergency-shutdown path were now well-exercised on real hardware, but
EOC termination, EOD termination, normal completion, and normal cleanup
had NOT been -- because the 2h ceiling kept cutting the run short before
any of them could be reached on this specific hardware's actual
charge/discharge rate.

### Design review -- the four candidate options

- **Option A (`timeout_enabled: false`) / Option B (`disable_timeout: true`)**
  -- rejected. Both are booleans that remove the timeout entirely, which
  conflicts with this codebase's "unknown state = unsafe state"
  philosophy applied to timing: a charge/discharge run must always have
  *some* finite wall-clock ceiling, even during validation, or a fault
  that nothing else catches (a stuck sensor, a miscalibrated safety
  limit, an operator walking away) can leave hardware energized for a
  genuinely unbounded, unattended period. A boolean flag also invites a
  `None`-valued special case in the sampling loop's timeout comparison
  (`if timeout_enabled: if elapsed > timeout_s: ...`) -- a new branch in
  code that has been real-hardware-validated in its current, branch-free
  form, for a benefit (skipping the check entirely) that a large finite
  value already provides without the new branch.
- **Option C (`timeout_s: null`)** -- rejected for the same reason as A/B
  from a different angle: `None` propagating into `elapsed > None` either
  crashes (`TypeError`) or requires the same new conditional the boolean
  options do to avoid crashing. Same risk, different spelling.
- **Option D (chosen): make the timeout a configurable VALUE, not a
  switch.** A group's `test_setpoints` may declare
  `charge_timeout_s`/`discharge_timeout_s` to override
  `Settings.CHARGE_TIMEOUT_S`/`DISCHARGE_TIMEOUT_S` for that group only,
  defaulting to the existing global constants when absent. The sampling
  loop's timeout comparison (`if elapsed > charge_timeout_s:`) is
  identical in shape whether the value is 7200 or 21600 -- **zero new
  branches, zero new code path, in the exact loop that has already been
  validated on real hardware.**

### Q4 -- disable entirely, or use a large timeout?

**A large, explicit, finite timeout -- never true disablement.** This is
the central design decision and is enforced structurally, not just by
convention: there is no code path anywhere in `ChargeSequence`/
`DischargeSequence` that skips the timeout check. `Settings.
MAX_TIMEOUT_OVERRIDE_S` (86400s / 24h) is a hard ceiling `utils/
validators.py::validate_group_test_config()` enforces on any override --
generous enough for any legitimate single validation session, small
enough that a run can never become effectively unattended-indefinite.

### Q2 -- global, per-group, or per-sequence?

**Per-group**, via the group's existing `test_setpoints` dict -- the same
config surface `charge_current_a`/`charge_voltage_v`/etc. already live
in, per this codebase's standing rule that test parameters are always
engineering-configured per group, never operator-supplied per invocation
(`docs/architecture.md` "Battery Group Test Configuration Architecture").
Not global: a global `Settings`-level toggle would silently affect every
group in the system, including ones with no validation need for a longer
ceiling, and would be far easier to leave on by accident. Not
per-invocation/per-sequence-call: that would reintroduce exactly the
operator-supplied-test-parameter pattern this codebase has deliberately
avoided everywhere else.

### Q3 -- preventing accidental production use

Two independent, structural guards, both enforced at config-validation
time (Stage 4 of `validate_group_test_config()`, before any hardware is
touched -- see `utils/validators.py`):

1. **Deliberate opt-in only.** The override requires adding a specific,
   named key to a specific group's `test_setpoints` -- nothing implicit,
   no global switch, nothing that could be toggled by a stray unrelated
   change.
2. **Refused outright in PRODUCTION mode.** If `Settings.SYSTEM_MODE ==
   "PRODUCTION"` and a group's `test_setpoints` still declares
   `charge_timeout_s`/`discharge_timeout_s`, `validate_group_test_config()`
   raises `GroupConfigurationError` -- it does **not** silently fall back
   to the global default. An operator must explicitly remove the leftover
   validation override before that group can run in production at all.
   This is deliberately louder than "silently ignored" -- a leftover
   override silently doing nothing in production would look identical to
   correctly-configured production behavior in the logs, while a raised
   error forces the mismatch to be noticed and resolved.

Convention (not enforced by code, matching this codebase's existing
practice for other temporary per-group overrides -- see B1's own
config history): any group using this override should carry an inline
`# VALIDATION ONLY` comment, per the example in `docs/CONFIGURATION.md`
"Per-group timeout override (validation only)".

### Q5/Q6 -- ChargeSequence, DischargeSequence, and future CycleSequence

`ChargeSequence`/`DischargeSequence` each resolve their own timeout once,
at the top of their sampling loop setup:
```python
charge_timeout_s = test_setpoints.get("charge_timeout_s", self.s.CHARGE_TIMEOUT_S)
...
if elapsed > charge_timeout_s:
    raise NIPXITimeoutError(...)
```
(and the discharge equivalent, symmetrically). `test_setpoints` is
already a required, caller-supplied, pre-validated parameter to both --
no signature change, no new constructor parameter, no new call site.

**`CycleSequence` inherits this entirely from its child sequences --
it does not get its own timeout configuration.** Per its accepted design
(Section 67), `CycleSequence` composes fresh `ChargeSequence`/
`DischargeSequence` instances and passes the *same* `test_setpoints`
dict through to both, unchanged, every repetition. Each sub-phase
resolves its own override from that shared dict exactly as it would
standalone -- `CycleSequence` needs zero new code and zero new config
surface for this. (`CycleSequence` itself has no wall-clock ceiling of
its own today -- its only bound is `cycle_count`, a repetition count, not
a timer -- so there is no analogous "cycle-level timeout" to design; if
one is ever wanted, it would wrap the whole repeat loop as a new,
separate, optional `test_setpoints["cycle_timeout_s"]`, but nothing in
the current design requires it.)

### Production behavior verification

No group in `config/devices.py::BATTERY_GROUPS` declares
`charge_timeout_s`/`discharge_timeout_s` today -- every group's timeout
behavior is byte-for-byte unchanged from before this section, confirmed
by `tests/test_configurable_timeout.py`'s backward-compatibility tests
running against B1's real, current config.

### Operational guidance

- **Keep the timeout at its default (or a modest override) for any run
  where a human isn't actively watching it.** The timeout is the last
  backstop if EOC/EOD is never reached for a reason nothing else catches.
- **A validation override is appropriate when:** the operator is present
  for the session, the hardware's actual charge/discharge rate is known
  (or being characterized) to exceed the 2h default, and the goal is
  specifically to observe EOC/EOD/normal-completion/normal-cleanup rather
  than to exercise the timeout path itself (already validated -- see
  Section 68's origin).
- **Risk of using a large override:** hardware can remain energized for
  up to the overridden ceiling if something goes wrong that
  `SafetyMonitor.check()`'s own voltage/current/temperature limits don't
  catch. This is why `Settings.MAX_TIMEOUT_OVERRIDE_S` exists as a hard
  ceiling rather than trusting operators to always pick a reasonable
  number, and why the override must be removed (not just left inert)
  before production use of that group.
- **Do not use this to "fix" a run that isn't reaching EOC/EOD for a real
  electrical reason** (e.g. the wiring-resistance investigation this
  session's Charge validation surfaced) -- a longer timeout only gives a
  slow, otherwise-healthy charge/discharge more time to finish; it does
  not change whether the underlying electrical behavior is actually
  correct.

### Tests

`tests/test_configurable_timeout.py` -- Stage 4 validation rules
(backward compatibility, valid overrides accepted in
DEVELOPMENT/VALIDATION mode, invalid values rejected [zero, negative,
non-numeric, `bool`, above the ceiling], PRODUCTION mode refusing the
override outright even for an otherwise-valid value) using the same
snapshot/restore pattern as `tests/test_group_validation.py`; plus
source-level checks (matching the technique already established in
`tests/test_cancellation.py`/`tests/test_post_isolation_zeroing_ordering.py`)
confirming both `ChargeSequence`/`DischargeSequence` actually resolve
and use the override variable in their timeout comparison, not merely
accept it as a config value. A full fake-hardware `ChargeSequence.run()`
integration test reaching real EOC was deliberately not built -- see
that test file's own docstring for why the source-level check already
covers the realistic failure mode at much lower cost/fragility.

## 70. B1 Validation Update: 1.0 A / 4.0 V

**Context:** a final readiness review before a planned real-battery
validation session (following commit `b0c07b6`, the configurable
validation timeout) confirmed no blocker in `ChargeSequence`/
`DischargeSequence`, the timeout override, or the recent shutdown
hardening (`b12d914`, `22c4e2a`). B1's operator then requested a specific
new charge recipe -- `charge_current_a = 1.0`, `charge_voltage_v = 4.0`
-- for that session.

### Review of the proposed values

`charge_voltage_v = 4.0` was accepted as proposed: it is within `HUB`'s
`voltage_max_v` (4.2 V) with margin, and is a materially more realistic
full-charge target for a nominal-3.7V Li-ion cell than the previous
3.7 V (which sat notably below typical full-charge voltage -- part of
why EOC was so hard to reach in the original 500 mA run).

`charge_current_a = 1.0` was **not** accepted as proposed without
review: it exceeded `BATTERY_CONFIGS["HUB"]["max_charge_current_a"]`
(0.525 A at the time) by ~90%, and `utils/validators.py::
validate_group_test_config()` was confirmed (empirically, not just by
inspection) to already reject it:
```
ConfigurationError: Group 'B1': configured charge_current_a (1.000 A)
exceeds HUB's max_charge_current_a (0.525 A).
```
This was raised as a blocking concern before any implementation, per
this codebase's standing practice of not silently substituting a safer
value or proceeding past a hard, already-validated limit.

### Resolution: HUB's own ceiling was explicitly raised, with the operator's informed confirmation

The operator, presented with this finding, chose to raise
`BATTERY_CONFIGS["HUB"]["max_charge_current_a"]` from 0.525 A to 1.5 A
(~0.5C -> ~1.43C for this cell's 1.05 Ah capacity) rather than reduce the
commanded current, and explicitly confirmed this choice after being told:

- This is a change to the battery's own declared safety ceiling, not a
  per-test setting -- and, importantly, a **real runtime** one:
  `SafetyMonitor.check()` reads `max_charge_current_a` directly from
  `battery_cfg` once `set_battery_limits(battery_cfg)` is called (every
  Charge/Discharge Battery run does this) -- it does **not** fall back to
  the global `Settings.BAT_CURRENT_MAX` (1.0 A) once a `battery_cfg` is
  set. Raising this value genuinely raises what `SafetyMonitor` will
  allow through during a live run, not just what `validate_group_test_config()`
  accepts before hardware is touched.
- It is global to every group with `battery_type: "HUB"`, not scoped to
  B1 alone.
- Both the old (0.525 A) and new (1.5 A) values are **unconfirmed
  placeholders** -- `config/devices.py`'s own long-standing header
  comment already flagged `max_charge_current_a` as "assumed 0.5C,"
  never a manufacturer datasheet figure. This change replaces one
  unconfirmed assumption with another, explicitly and knowingly, not a
  verified limit being overridden -- but it is not risk-free for exactly
  that reason: neither number is confirmed against a real datasheet for
  this cell.
- This project has hit this exact pattern once before (the `SB` battery
  type's earlier temporary `max_charge_current_a` bump, later flagged
  orphaned once B1 moved to `HUB`) -- recorded here explicitly so this
  one does not go unnoticed the same way if `HUB` usage or setpoints
  change again later.

The operator confirmed explicitly, in response to being shown this exact
tradeoff, to proceed with the 1.5 A ceiling and the 1.0 A test current.

### Expected behavior, given the previously observed current-limitation behavior

**Do not expect a clean, full 1.0 A CC phase.** The ~0.8 ohm wiring
series resistance characterized during the original 500 mA/3.7V run
(from the DMM-vs-SMU voltage delta observed on that run, cross-checked
against the standalone PSU test and Section 68's shutdown-path review)
does not go away with a higher current ceiling. Using the same model
(`V_smu_needed = V_battery + I x R`, clamp begins once this reaches the
CV target):

```
i_crit(V_battery) = (4.0 - V_battery) / 0.8
```

At a plausible current battery voltage (~3.6-3.65 V, likely higher than
the original 3.554 V baseline given charge already delivered by the
100 mA validation run), `i_crit` is roughly **0.4-0.5 A** -- well below
the newly-commanded 1.0 A. **Expect early, likely near-immediate,
voltage-clamping, similar in character to the original 500 mA run** --
the SMU will very likely enter CV-limited operation quickly, and the
actual delivered current will settle well below the commanded 1.0 A.

This is not expected to be a wasted run, for two reasons the original
500 mA/3.7V run didn't have:
- **A higher, more realistic CV target (4.0 V vs. 3.7 V)** means more
  voltage headroom is available before the ceiling is hit at any given
  battery voltage -- the settled/tapering current should be meaningfully
  *higher* than the ~130-174 mA observed in the original run, even though
  it is still resistance-clamped rather than a true 1.0 A CC phase.
- **The extended, config-driven timeout** (`charge_timeout_s = 28800`,
  8h, via Section 69's mechanism) gives this resistance-limited taper
  real room to actually reach 4.0 V and the `CHARGE_CUTOFF_A` threshold,
  where the original run's 2h ceiling did not.

If this run also clamps immediately and does not complete within 8h,
that is further evidence the wiring resistance -- not the current
setpoint -- is the binding constraint, and should be investigated
physically (per the earlier shutdown-path/resistance reviews) rather
than addressed with a still-higher current or ceiling.

### Configuration changes

`config/devices.py`:
- `BATTERY_CONFIGS["HUB"]["max_charge_current_a"]`: `0.525` -> `1.5`.
- `BATTERY_GROUPS["B1"]["test_setpoints"]`: `charge_current_a` `0.5` ->
  `1.0`; `charge_voltage_v` `3.7` -> `4.0`; added `charge_timeout_s:
  28800` and `discharge_timeout_s: 28800` (8h each, via Section 69's
  per-group override mechanism). `discharge_current_a`/
  `discharge_cutoff_v` unchanged.

All four `test_setpoints` additions/changes are marked `VALIDATION ONLY`
in the config's own comments, per Section 69's established convention --
remove before any production use of B1.

### Consequence: B1 cannot currently run in PRODUCTION mode

Because `charge_timeout_s`/`discharge_timeout_s` are present in B1's
`test_setpoints`, `validate_group_test_config("B1")` now raises
`GroupConfigurationError` whenever `Settings.SYSTEM_MODE == "PRODUCTION"`
-- exactly Section 69's intended guardrail, now exercised against a real
group's live config rather than only a synthetic test fixture. This is
expected and correct: B1 is explicitly in a validation configuration
right now, not a production one.

### Tests

Two `tests/test_configurable_timeout.py` tests that had asserted "B1's
real config has no override" (true when written, no longer true once B1
adopted the feature) were updated to construct that scenario explicitly
(stripping the override keys from a copy) rather than relying on B1's
then-current state -- the fix is to the test's fixture assumption, not
the feature. A new test,
`test_production_mode_currently_rejects_b1s_real_config`, documents the
real, current consequence above. Full suite: 170/170 passing.

## 71. Future Architecture: Configurable Charge Modes (validation layer CURRENT; CV charge mode PLANNED, rejected by the validator today)

**FUTURE PLANNED ARCHITECTURE, with a CURRENT IMPLEMENTATION of its
validation-layer groundwork only.** This section follows a design review
(triggered by a real-hardware observation that B1's CC-CV charge was
running voltage-clamped rather than true-CC -- see the charging-behavior
review earlier in this validation cycle) that recommended a phased path
toward per-group charge-mode selection: `CC_CV` (today's only strategy)
and `CV` (a real, scoped future addition), with a third mode (`CC`-only)
explicitly deferred pending its own termination-condition design.

**Nothing in this section changes current behavior.** `ChargeSequence`
does not read `charge_mode` and is not modified by this work.
`test_control/charge_sequence.py`, `discharge_sequence.py`,
`hardware/smu.py`, `safety_monitor.py`, and `hardware_manager.py` --
every file in the active real-hardware-validation path -- are untouched.
All groundwork lives in `utils/validators.py`'s pre-flight validation
stage, which runs before any hardware is constructed or touched, and in
documentation/tests. This was a deliberate scoping decision: real
battery validation was actively in progress when this work was done, and
the explicit goal was infrastructure preparation with zero behavioral
risk to that validation.

### What was added -- Stage 5 of `validate_group_test_config()`

A group's `test_setpoints` may declare an optional `charge_mode`:

```python
"test_setpoints": {
    "charge_current_a": 0.5,
    "charge_voltage_v": 3.7,
    "discharge_current_a": 0.08,
    "discharge_cutoff_v": 3.0,
    "charge_mode": "CC_CV",   # optional -- this is also the default when absent
},
```

- **Absent (every group today, including B1):** defaults to `"CC_CV"` --
  the only strategy that has ever existed in `ChargeSequence`. Zero
  behavior change, by construction.
- **`"CC_CV"`, explicit:** accepted, behaves identically to the default.
- **`"CV"`:** a *recognized* name -- the vocabulary is reserved and will
  validate as "a real, spellable mode" -- but is **rejected outright**,
  not silently accepted-and-ignored. `ChargeSequence` has no CV dispatch
  logic yet; letting a group configure `charge_mode: "CV"` today would
  mean the config claims one behavior while the software silently runs
  another (`CC_CV` regardless) -- exactly the class of "unknown state"
  this codebase's safety philosophy already refuses elsewhere (compare
  Section 60's "never silently proceed without recording the exact
  condition"). The rejection message names this explicitly ("recognized
  but not yet implemented") rather than reading like a generic typo
  error.
- **Anything else:** rejected as an unrecognized value.

Implementation detail worth calling out: `validate_group_test_config()`
now returns a **shallow copy** of `test_setpoints` with `charge_mode`
normalized in, rather than the original dict reference it returned
before. `config/devices.py::BATTERY_GROUPS[group]["test_setpoints"]`
itself is never mutated by validation -- confirmed by a dedicated test.
Every current caller (`test.py::_run_charge_or_discharge()`) only reads
from the returned dict and passes it straight into `sequence.run()`, so
this is not an observable change for anything today; it exists so a
future `ChargeSequence` can rely on `test_setpoints["charge_mode"]`
always being present, without needing its own `.get(..., "CC_CV")`
fallback scattered around.

The vocabulary itself is a small, explicit two-constant design:
```python
_RECOGNIZED_CHARGE_MODES = ("CC_CV", "CV")
_IMPLEMENTED_CHARGE_MODES = ("CC_CV",)
```
Enabling `CV` later is meant to be "move it from `_RECOGNIZED`-only into
`_IMPLEMENTED`" once `ChargeSequence` actually supports it -- a small,
additive change to this validator, not a redesign.

### Design questions

**Q1 -- is it possible to prepare this infrastructure with zero behavior
change?** Yes, demonstrated, not just claimed: every file in the
hardware-active path is untouched, B1's real config is untouched, and
the full existing regression suite (170 tests before this work) passes
unmodified alongside 9 new tests, none of which needed to change any
prior assertion.

**Q2 -- can `CycleSequence` automatically inherit `charge_mode`?** Yes,
by the same mechanism as the timeout override (Section 69): per its
accepted design (Section 67), `CycleSequence` passes the *same*
`test_setpoints` dict through to its composed `ChargeSequence` phases,
unchanged, every repetition. The moment `ChargeSequence` itself reads
`test_setpoints["charge_mode"]`, `CycleSequence` inherits that behavior
with zero new code and zero new config surface -- exactly the same
"extend the shared dict, let it propagate for free" shape already
proven twice (timeout override, and now this).

**Q3 -- what remains for full CV support?**
- Design and implement a `ChargeSequence` mode dispatch: which SMU
  configuration call to make (`DC_VOLTAGE`/`voltage_level` sourcing,
  mirroring `source_dc_voltage_point()`'s pattern, vs. today's
  `DC_CURRENT`/`current_level` via `set_charge_mode()`) and which EOC
  condition applies (CV-only's natural EOC is current-taper-only, since
  voltage is already at target from the first sample by definition of
  CV mode -- there is no CC lead-in to wait through).
- A new, analogous `hardware/smu.py` method (e.g.
  `set_charge_mode_cv(voltage_v, current_limit_a)`) -- not added yet, to
  keep this phase's footprint to the validation layer only.
- Real-hardware validation of the new mode specifically -- per the
  design review's own conclusion, a new sourcing strategy needs its own
  hardware validation pass, not just unit tests, before it can be
  trusted the way `CC_CV` now is.
- Move `"CV"` from `_RECOGNIZED_CHARGE_MODES`-only into
  `_IMPLEMENTED_CHARGE_MODES` once the above is done and validated.
- Decide (separately, later) whether/how a `CC`-only mode's termination
  condition (time-based? Ah-based?) should be designed -- explicitly not
  part of this or the next phase.

**Q4 -- any reason not to merge this now?** None identified. It is
additive, isolated to the pre-flight validation layer, provably
behavior-preserving for every existing group, and directly reduces the
size of the future CV-enablement change (per Q3) without touching
anything currently under real-hardware validation.

### Documentation and example configuration

See `docs/CONFIGURATION.md` "Charge mode (future architecture, not yet
active)" for the illustrative `CC_CV`/`CV` example snippets referenced
above -- documentation-only, not applied to any real group.

### Tests

`tests/test_charge_mode_validation.py` -- default-is-`CC_CV`/backward-
compatibility (including the no-mutation-of-the-live-config-dict check),
explicit `CC_CV` accepted, `CV` rejected with the "not yet implemented"
message, and unrecognized/wrong-type values rejected. Full suite:
179/179 passing (170 prior + 9 new).

## 72. Future Architecture: Battery Sense Routing (design + B1 live wiring CURRENT; other groups PLANNED -- see Section 73)

**FUTURE PLANNED ARCHITECTURE, now with a CURRENT IMPLEMENTATION that
includes real live wiring for B1.** Today, B1's DMM is routed through a
temporary Numato relay module (`MATRIX_NUMATO_201`) before being read --
see Section 73 for the deployment review and Numato-allocation safety
analysis that preceded this. Every other group is still wired directly
(no `sense_channel` declared), and remains provably byte-for-byte
unaffected (see "Tests" below).

This section originally documented an abstraction-only phase (matching
Sections 69-71's "zero behavioral risk during active validation"
posture) that deliberately did not touch `charge_sequence.py`/
`discharge_sequence.py`/`battery_operation_sequence.py`. That phase is
now superseded: the live-wiring phase below **does** touch those files,
following an explicit request and a dedicated Numato-conflict review --
see Section 73 for exactly what was confirmed safe before that happened.

### Design questions

**Q1 -- what should a group's config look like?** `sense_channel: <int>`,
an optional **top-level** field on `BATTERY_GROUPS[group]` (sibling to
`relay_matrix`/`smu`/`dmm`/`daq`), not a `test_setpoints` entry --
`sense_channel` is a hardware-wiring fact (which physical sense path
this group uses), not a per-test parameter that varies between
validation runs. Resolved by `hardware_for_group()` alongside every
other role, defaulting to `None` when absent (every group today):
```python
"B1": {
    "relay_matrix": "MATRIX_NUMATO_202",
    "smu": "AUX_SMU_1",
    "dmm": "MAIN_DMM",
    "daq": "MAIN_DAQ",
    "sense_channel": 1,   # optional; omitted today on every real group
    ...
},
```
A group never names a relay module, IP address, or physical relay number
directly -- only this logical channel number. It describes intent
("route my sense signal"), never implementation.

**Q2 -- how is Numato-today/matrix-tomorrow abstracted with minimal
change?** By reusing `hardware/relay_factory.py::RelayFactory` --
already generic across relay transport types (`"ethernet"` ->
`NumatoRelayMatrix`, `"serial"` -> `SerialRelay`, extensible per its own
documented "Adding a new relay type" recipe) -- instead of inventing a
second, parallel backend-name registry. A future routing device that
needs a transport `RelayFactory` doesn't already support means adding
one `hardware/relay_<type>.py` driver (an already-established,
documented extension point); it never means touching sense-routing
callers.

**Q3 -- is a dedicated `SenseRouter` interface appropriate?** Yes,
implemented in the new `hardware/sense_router.py`:
```python
class SenseRouter:
    def connect(self, channel: int) -> None: ...
    def disconnect(self, channel: int) -> None: ...
```
mirroring `orchestration/arbiter.py::Arbiter`'s interface-now/
implementation-later pattern. `NumatoSenseRouter` is the reference
implementation -- a thin wrapper over one already-constructed
`RelayBase`-shaped driver's own `close()`/`open()` (connect = close the
relay, routing the sense path to the DMM; disconnect = open it). It does
not import or assume `NumatoRelayMatrix` specifically -- any
`RelayBase` subclass works.

**Q4 -- how are multiple routing backends supported?**
`ConfigDrivenSenseRouter` is the composite a future caller would hold
exactly one instance of. It reads `config/devices.py::SENSE_ROUTING`
to decide which physical relay matrix and relay number serves a given
logical channel, lazily constructing (via `RelayFactory`) and **caching
one `NumatoSenseRouter` per distinct relay matrix actually referenced**
-- so several sense channels on the same physical module share one
relay connection rather than opening redundant ones, and channels on
different matrices are dispatched to different connections
automatically. This is the one place that knows `SENSE_ROUTING`'s
shape; adding a second Numato module, a rack matrix, or a mix of several
is a config change here, never a change to a caller.

**Q5 -- should channels be mapped through `config/devices.py`?** Yes --
`SENSE_ROUTING`, keyed by logical channel number, naming an **existing**
relay-matrix nickname (the same `ETHERNET_DEVICES` namespace
`relay_matrix` roles already use) plus a physical relay number on that
matrix:
```python
SENSE_ROUTING = {
    1: {"relay_matrix": "MATRIX_NUMATO_201", "relay": 1},
    2: {"relay_matrix": "MATRIX_NUMATO_201", "relay": 2},
    3: {"relay_matrix": "MATRIX_NUMATO_202", "relay": 1},
}
```
This is a deliberate refinement over a generic `{"backend": "numato201"}`
string field: reusing the existing relay-matrix nickname namespace means
`ConfigDrivenSenseRouter` never needs its own separate backend-name-to-
class registry -- `RelayFactory` (dispatching on the named matrix's own
`"type"`) already is that registry. `SENSE_ROUTING` is `{}` today -- no
physical sense-routing hardware exists yet, so there is nothing to
describe.

**Q6 -- where should routing occur?** Originally sketched (in this
section's first draft) as "wrap `dmm.measure_dc_voltage()` at every
individual call site" via `read_battery_voltage_via_sense()`. **This was
refined once live wiring was actually implemented** (see "Live Wiring"
below) -- toggling a relay on every single sample (once per second for a
multi-hour run) is real, avoidable mechanical relay-cycle wear, for no
benefit, since nothing else needs the DMM during a Charge/Discharge run.
The connect/disconnect calls instead bracket the *whole operation* --
mirroring exactly how `self.relay.close(relay_address)`/`self.relay.open(relay_address)`
(the battery-position relay) already bracket the whole run, not each
sample. `read_battery_voltage_via_sense()` itself is unchanged and still
useful -- it is the right primitive for a genuinely single-shot read
(see `_safe_final_voltage_reading()`'s use of it below), just not for
the main sampling loop's repeated reads.
- Not `HardwareManager` -- sense routing is scoped to one operation's
  lifetime (a Charge/Discharge run), not the whole hardware session
  `HardwareManager` owns end to end.
- Not the DMM class -- `hardware/dmm.py::DMM` has no concept of a
  battery group or a sense channel; keeping it a passive, sense-agnostic
  measurement instrument (already its role today) means it never needs
  to know sense routing exists.
- The actual landing points (see "Live Wiring" below): `ChargeSequence`/
  `DischargeSequence`'s own `run()` (connect once, right after the
  battery relay closes; disconnect once, guaranteed on every exit path)
  and `BatteryOperationSequence._safe_final_voltage_reading()` (one
  single-shot reconnect-read-disconnect via
  `read_battery_voltage_via_sense()`, for the one best-effort reading
  that happens *after* the main operation has already disconnected).

**Q7 -- cleanest approach preserving the existing modular architecture?**
Exactly the shape implemented: one new, standalone module
(`hardware/sense_router.py`) that no existing file imports, one new
optional group field resolved by the existing `hardware_for_group()`
centralization point, and one new empty config table
(`SENSE_ROUTING`) -- no existing class's behavior, signature, or call
sites change.

### What was added (abstraction phase)

- **`hardware/sense_router.py`** (new) -- `SenseRouter` (abstract),
  `NumatoSenseRouter` (concrete, one matrix), `ConfigDrivenSenseRouter`
  (composite, reads `SENSE_ROUTING`, caches per-matrix connections,
  `shutdown()`), and `read_battery_voltage_via_sense()`.
- **`config/devices.py`** -- `hardware_for_group()` resolves an optional
  `"sense_channel"`.

### Live Wiring (CURRENT IMPLEMENTATION -- now deployed for B1)

Following a Numato-allocation safety review (see Section 73,
"SenseRouter Deployment: MATRIX_NUMATO_201"), this was wired into the
real execution path -- the first time this codebase's sense-routing
groundwork was actually connected to `ChargeSequence`/
`DischargeSequence`, not merely designed alongside them.

**Constructor changes (all new parameters default to `None`, so every
group without a `sense_channel` is provably unaffected -- see "Tests"
below):**
- `BatteryOperationSequence.__init__` gains `sense_router=None,
  sense_channel=None`, stored as `self.sense_router`/`self.sense_channel`.
- `ChargeSequence.__init__`/`DischargeSequence.__init__` gain the same
  two parameters, passed straight through to `super().__init__()`.

**`ChargeSequence.run()`/`DischargeSequence.run()` -- connect once,
disconnect once, guaranteed on every exit path:**
```
self.relay.close(relay_address)          # battery relay closes (unchanged)
if self.sense_channel is not None:
    self.sense_router.connect(self.sense_channel)
try:
    pre_enable_v = self.dmm.measure_dc_voltage()     # UNCHANGED call
    self._check_battery_polarity(...)                # may raise here
    ...
    <existing SMU try/finally, sampling loop, EOC/EOD, relay.open(), zeroing>
    return True
finally:
    if self.sense_channel is not None:
        self.sense_router.disconnect(self.sense_channel)   # wrapped, never raises
```
The interior pre-enable polarity read and every sampling-loop
`self.dmm.measure_dc_voltage()` call are **byte-for-byte unchanged** --
zero lines touched inside the hot loop. The sense channel is held
connected for the operation's *entire* duration once opened, exactly
mirroring the battery relay's own open-once/close-once pattern -- not
re-toggled per sample.

**The subtlety that required getting the nesting right:** a
`ReversePolarityError` (a `SafetyViolationError` subclass) can be raised
by `_check_battery_polarity()` *before* the SMU's own existing
try/finally even begins. The new sense-disconnect `finally` had to wrap
that too, not just the SMU's inner block -- confirmed by a real
(non-source-inspection) test that deliberately drives a
`ReversePolarityError` and asserts the sense channel still gets
disconnected (`tests/test_sense_routing_live_wiring.py::
test_reverse_polarity_failure_still_disconnects`).

**`_safe_final_voltage_reading()`** (called from `run_guarded()`'s
exception branches, *after* the sequence's own `finally` above has
already disconnected the sense channel on the way out) now calls
`read_battery_voltage_via_sense(self.dmm, self.sense_router,
self.sense_channel)` instead of `self.dmm.measure_dc_voltage()` directly
-- this **deliberately reconnects a second time** to take its own fresh
best-effort reading, then disconnects again. Two connect/disconnect
pairs on an exception path is correct, designed behavior, not a bug --
verified explicitly by the same test file (it initially looked like a
bug in this work's own test until traced back to this exact, intended
reason).

**`test.py::_run_charge_or_discharge()`** constructs a
`ConfigDrivenSenseRouter()` only when `hw["sense_channel"]` is not
`None` (so no router is even instantiated for a group without one),
passes `sense_router=`/`sense_channel=` into `sequence_cls(...)`, and
calls `sense_router.shutdown()` in its own `finally`, before
`storage.close()`/`hw_mgr.disconnect_all()`.

### Tests

`tests/test_sense_router.py` -- `NumatoSenseRouter`/`ConfigDrivenSenseRouter`
unit tests (updated to assert B1's *live* deployed values, including a
dedicated check that B1's sense-routing matrix and its own
battery-position relay matrix are never the same physical module) and
`read_battery_voltage_via_sense()`'s passthrough/ordering guarantees.
`tests/test_sense_routing_live_wiring.py` (new) -- a real, executing
fake-hardware harness against `ChargeSequence` (not source inspection):
proves `sense_channel=None` never touches a "poison" sense_router that
raises on any use; proves connect-once/disconnect-once on normal EOC
completion; proves the `ReversePolarityError` early-exit still
disconnects (with the two-pair reconnect explained above); proves
`sense_router.connect()` happens before the first DMM read.
`tests/test_sense_router_testpy_wiring.py` (new) -- source-inspection
confirming `test.py`'s construction/gating/teardown call sites are
correctly ordered. Full suite: 207/207 passing.

### Remaining work

1. Real-hardware validation of the connect -> read -> disconnect timing
   once MATRIX_NUMATO_201 is physically wired for this purpose -- in
   particular, whether `RelayBase.close()`'s existing settle delay
   (already reused automatically -- no new timing code was added) proves
   sufficient in practice, or whether an additional explicit delay is
   needed before the first post-connect DMM reading is trustworthy.
2. Decide whether/how `ConfigDrivenSenseRouter`'s lifecycle should ever
   integrate with `HardwareManager.disconnect_all()`'s shutdown sequence
   directly, rather than `test.py` owning it as a sibling -- not needed
   today (a single caller, a single group), revisit if a second group
   ever adopts sense routing.

## 73. SenseRouter Deployment: MATRIX_NUMATO_201

**Numato allocation analysis, performed before any implementation, per
an explicit request to verify no relay conflicts could occur.**

### Battery-position control today

Verified directly from `config/devices.py::BATTERY_GROUPS` (not from
memory): only `MATRIX_NUMATO_202` drives an enabled group (B1, 8 real
positions). `MATRIX_NUMATO_201` is assigned to A1-A4 and
`MATRIX_NUMATO_203` to C1-C4, but every one of those 8 groups is
`enabled: False` with empty `positions` -- neither is performing any
battery-position control today. `utils/device_validator.py` confirmed:
an relay-matrix config entry unreferenced by any enabled group is a
completely normal, untested-for state in this codebase, not an error
condition.

### The conflict risk that required a decision, not just a config check

`MATRIX_NUMATO_201` is bound to two legacy aliases --
`MAIN_MATRIX_ETH`/`NUMATO_RELAY_MATRIX_CONFIG`
(`config/devices.py:949,953`) -- and `main.py:112` constructs its
`HardwareManager` with `relay_cfg=dev_cfg.NUMATO_RELAY_MATRIX_CONFIG`,
i.e. **`.201` is `main.py`'s legacy-path default relay matrix.** Even
though no real validation in this project has gone through `main.py`
(exclusively `test.py`'s menu), `.201` is one `python main.py`
invocation away from a second, independent connection attempt to the
same physical module a `SenseRouter` would hold open for the duration of
a Charge/Discharge run.

`MATRIX_NUMATO_203` has no such binding -- lower conflict surface, but
no hardware-validation record exists for it (`docs/MILESTONES.md`
records a PASS for `.201`/`.202`, not `.203`), so its physical presence
on the bench could not be confirmed from config alone.

### Decision

Presented both options, with the trade-off stated plainly, to the
operator directly (this could not be resolved from code/config alone --
it required knowledge of physical bench reality and operational habits
outside this repository's visibility). **`MATRIX_NUMATO_201` was chosen**,
accepting the legacy-binding risk in exchange for known-good,
already-validated hardware. Operational mitigation (documentation only,
not code -- no cross-process locking was added, which would be
disproportionate to a risk this codebase's own usage pattern already
makes unlikely): **do not run `main.py` while a sense-routing session
against `MATRIX_NUMATO_201` is active.**

### No relay-address conflict on the chosen module

`SENSE_ROUTING` assigns B1's `sense_channel` to relay `1` on
`MATRIX_NUMATO_201`. Since no enabled group uses any relay on `.201`
today (A1-A4 are disabled, empty `positions`), there is no possibility
of two different logical purposes contending for the same physical relay
number on this module.

### Why sense routing and battery-position control were kept on
### physically separate modules

B1's own battery-position relay matrix (`MATRIX_NUMATO_202`) was
deliberately **not** reused for sense routing, even though it would also
technically satisfy "channel 1 is free" -- keeping sense routing on a
different physical module than battery-position control means the two
concerns can never share connection state, never contend for the same
TCP session, and a fault in one relay module's connection can never
directly affect the other. `tests/test_sense_router.py::
test_sense_channel_and_battery_relay_matrix_are_physically_separate`
makes this an enforced, tested invariant, not just a design intention.

## 74. Shutdown Trace Logging + Shutdown State Determinism (CURRENT IMPLEMENTATION)

Triggered by a real observation: after a Ctrl+C stop during a B1 charge
run, the operator measured ~4.0 V at the PSU output terminals, and the
DB-backed `event_log` (what `get_recent_events()`/the "Recent Events"
panel reads) showed only one row: `INFO / charge_battery / "Charging
stopped by operator"` -- nothing for `emergency_output_off()`, output-
disabled verification, relay open, or post-isolation setpoint-zeroing,
even though the prior review (Section 68) had already confirmed those
steps do execute unconditionally on every Ctrl+C.

### Root cause: two separate logging channels, not a missing execution step

This codebase has always had two independent logging destinations that
look superficially similar but are not connected:

1. **Python's `logging` module** (`self.log.warning/error/critical/info`,
   `nipxi.safety`/`nipxi.<source>` loggers) -- goes to whichever handlers
   `data/logger.py::setup()` configures (console/file). Every
   `"[SHUTDOWN-TRACE] ..."` line added in Section 60/68, and every
   CRITICAL/WARNING line in `emergency_output_off()`/`emergency_stop()`/
   `safe_cancel_shutdown()`, is one of these.
2. **`storage.log_event()`** -- writes a row into the SQLite `event_log`
   table, the ONLY thing `get_recent_events()` (and therefore the
   operator-facing execution screen's "Recent Events" panel) ever reads.

Before this section's change, `hardware/smu.py` and
`test_control/safety_monitor.py` used exclusively channel 1 for every
shutdown-related line -- neither module has ever held a `storage`
reference (a deliberate hardware/persistence layering boundary: SMU/relay
drivers and SafetyMonitor know nothing about the event_log schema). The
ONE `storage.log_event()` call anywhere in the whole cancellation path was
`BatteryOperationSequence.run_guarded()`'s own `except
OperationCancelledError` branch, recording exactly `cancel_message`
("Charging stopped by operator" for Charge). That is precisely, and only,
the single row the operator observed.

**Conclusion: this was a logging/observability gap, not evidence the
shutdown sequence failed to run.** The shutdown sequence's actual
execution was independently re-confirmed via code trace (Section 68):
`safe_cancel_shutdown()` unconditionally calls `emergency_output_off()` ->
`relay_matrix.open_all()` -> `zero_output_setpoint_best_effort()`, each
independently guarded, on every Ctrl+C.

### Shutdown State Determinism: the voltage_limit gap (fixed)

Section 68 separately identified that `zero_output_setpoint_best_effort()`
only zeroed `current_level`, never `voltage_limit` -- the SMU's compliance
ceiling. B1's real charge behavior throughout this validation cycle has
shown CV-limited/compliance operation (SMU voltage pinned at the
commanded ceiling, not a true constant-current region), so `voltage_limit`
-- not `current_level` -- is the value actually governing terminal
voltage while the output remains configured that way. The measured ~4.0 V
matched B1's `charge_voltage_v` exactly, supporting this as the specific
explanation (rather than a generic high-impedance artifact).

Fixed in `hardware/smu.py::zero_output_setpoint_best_effort()`: for a
DC_CURRENT session, both `current_level` AND `voltage_limit` are now
zeroed (previously only `current_level`). `voltage_limit_range` is
deliberately left untouched -- it is a resolution/scale setting, not a
value that itself presents a voltage; changing it would add a new
range/value-validity failure mode for no electrical benefit. The
DC_VOLTAGE branch (`voltage_level`) is unchanged.

### Design: an injectable `on_event` callback, not a `storage` reference threaded into the hardware/safety layers

Adding `storage.log_event()` calls directly inside `hardware/smu.py`/
`safety_monitor.py` was rejected -- it would violate the existing
hardware/persistence layering boundary those modules have always kept
(neither has ever taken a `storage` constructor argument, and both are
constructed and used well before/without any operation-specific
`DataStorage` in several call sites, e.g. `HardwareManager`'s own startup/
shutdown checks). Instead:

- `hardware/smu.py::emergency_output_off()` and
  `zero_output_setpoint_best_effort()` gained an optional `on_event=None`
  parameter: a plain `Callable[[str], None]`, called with one short
  message per checkpoint (`"emergency_output_off requested (...)"`,
  `"output disabled verification result: ..."`, `"current_level zeroed
  (was ...)"`, `"voltage_limit zeroed (was ...)"`). Any exception the
  callback itself raises is caught and swallowed at the call site -- a
  logging failure must never be able to interrupt or fail the real
  hardware action it is describing.
- `test_control/safety_monitor.py::emergency_stop()`/
  `safe_cancel_shutdown()` gained the same optional `on_event=None`,
  forwarded unchanged into their `smu.*` calls, and invoked directly
  around `relay_matrix.open_all()` (`"relay_matrix.open_all executed"` or
  `"relay_matrix.open_all FAILED: ..."`) and once more at the very end
  (`"shutdown completed"`) -- also independently guarded here, on top of
  the callee-side guarding.
- `BatteryOperationSequence._shutdown_trace_logger(*, channel,
  relay_address)` (new, in `test_control/battery_operation_sequence.py`)
  is the one place with legitimate access to both `self.storage` and the
  specific channel/relay a call concerns. It returns a closure that writes
  `storage.log_event(level="INFO", source=self.source, channel=...,
  relay=..., message=f"SHUTDOWN: {message}")` -- swallowing (and
  demoting to a Python-logging WARNING) any failure to write that row,
  never letting an event_log write failure affect the actual shutdown.
- `run_guarded()`'s five exception branches
  (`OperationCancelledError`/`SafetyViolationError`/`RelayError`/
  `NIPXITimeoutError`/generic `Exception`) each build one
  `_shutdown_trace_logger()` instance, emit a branch-specific
  `"<trigger> detected"` event (`"cancellation detected"`, `"safety
  violation detected"`, `"relay fault detected"`, `"timeout detected"`,
  `"unexpected error detected"`) immediately, then pass it as `on_event=`
  into `self.safety.safe_cancel_shutdown()`/`emergency_stop()`. The
  pre-existing `cancel_message`/`f"Safety violation -- {e}"`/etc.
  human-readable event_log lines are unchanged and additive, not replaced.
- `ChargeSequence`/`DischargeSequence`'s own inner
  `emergency_output_off()` call (the sampling loop's own try/finally,
  which runs BEFORE `run_guarded()` ever sees an exception) and their own
  normal-completion `zero_output_setpoint_best_effort()` call also build
  and pass an `on_event` via the same `_shutdown_trace_logger()` helper,
  so a normal EOC/EOD completion gets the identical trace, not just an
  abnormal exit.

Net effect: after a Ctrl+C, the DB-backed event_log now shows, in order,
`SHUTDOWN: cancellation detected`, the existing cancel_message,
`SHUTDOWN: emergency_output_off requested (...)`, `SHUTDOWN: output
disabled verification result: ...`, `SHUTDOWN: relay_matrix.open_all
executed`, `SHUTDOWN: current_level zeroed (...)`, `SHUTDOWN:
voltage_limit zeroed (...)`, `SHUTDOWN: shutdown completed` -- fully
traceable from the same panel the operator was already inspecting, with
no step able to disappear silently (every guarded step either succeeds or
logs its own explicit failure line, in both the Python logger and now the
event_log).

`hardware_manager.py::disconnect_all()`'s own, separate,
already-existing `zero_output_setpoint_best_effort()` call (Section 60)
is deliberately NOT wired to an `on_event` -- it runs in `test.py`'s
`finally` block AFTER `storage.close()` has already been called, so no
event_log write would be possible there regardless; this is an
unavoidable and pre-existing property of that specific redundant,
belt-and-suspenders call site, not a gap introduced here.

Tests: `tests/test_shutdown_trace_logging.py` (new -- direct
`_shutdown_trace_logger()` coverage plus an end-to-end `run_guarded()`
proof for all five exception branches), plus updated fakes/assertions in
`tests/test_safety_monitor_shutdown.py`, `tests/test_smu_post_isolation_zeroing.py`,
and `tests/test_sense_routing_live_wiring.py` to accept and, where
relevant, exercise the new `on_event` parameter.

## 75. HUB Battery Configuration Update: Real Datasheet Values (CURRENT IMPLEMENTATION)

Real cell + NTC datasheet figures supplied for the first time (2026-08-24
config review). Every field in `BATTERY_CONFIGS["HUB"]` that was
previously an "unconfirmed placeholder" (see the "CONFIRMED vs ASSUMED"
comment block above that dict) or a "TEMPORARY" validation-only override
is now either resolved to a real, confirmed figure, or explicitly left
flagged as still-unconfirmed (never silently guessed). `SB` was not
touched -- no SB datasheet was supplied, so it remains entirely assumed.

Policy applied throughout, per explicit direction: for every SAFETY-
RELATED limit, use the datasheet's nominal/recommended operating figure,
never its absolute-maximum figure -- "preferred safe operating value >
absolute maximum marketing limit." Where the datasheet gives a range
instead of a single typical value, the lower (more conservative) bound of
that range is used as the enforced ceiling.

### Field-by-field rationale

| Field | Old (placeholder) | New | Datasheet source | Note |
|---|---|---|---|---|
| `nominal_voltage_v` | 3.7 | **3.6** | "Nominal voltage: 3.600 V" | single stated value, used directly |
| `voltage_max_v` | 4.2 (unconfirmed) | **4.2** (confirmed) | operating range ceiling + charge voltage (4.200 V) | value unchanged, now confirmed not assumed |
| `voltage_min_v` | 3.0 | **2.75** | operating range floor "2.750 V to 4.200 V" | the manufacturer's own stated safe minimum, not a stretched figure |
| `capacity_ah` | 1.05 (1050 mAh) | **3.05** (3050 mAh) | "Rated capacity: 3050 mAh" | LOWER of rated (3050) vs nominal (3120-3220); not read by any current-limit calculation today (confirmed by search) -- display/record-keeping only |
| `max_charge_current_a` | 1.5 (TEMPORARY) | **2.0** (2000 mA) | "2000 mA typical / 2233 mA maximum" | typical figure used; 2233 mA maximum explicitly rejected |
| `max_discharge_current_a` | 1.05 | **2.0** (2000 mA) | "Nominal discharge current: 2000-2700 mA" | lower bound of the given nominal range used as the ceiling |
| `max_temp_c` | 45.0 (unconfirmed) | **45.0** (still unconfirmed) | not provided | no temperature rating was given -- left unchanged rather than guessed |

`max_charge_current_a` rising from 1.5 A to 2.0 A resolves the entire
"TEMPORARY -- raised 0.525 -> 1.5" saga documented in Section 59/the B1
Validation Update section: that was always an unconfirmed placeholder
being stretched to accommodate B1's 1.0 A validation setpoint before a
real number existed. B1's current 1.0 A commanded setpoint
(`BATTERY_GROUPS["B1"]["test_setpoints"]`) was NOT changed by this review
-- it remains comfortably within the new, real 2.0 A ceiling with no
exception needed, and is left as the operator's deliberately chosen
validation operating point.

`discharge_cutoff_v` (B1's test_setpoints, 3.0 V) was also left unchanged,
but its comment was corrected: it previously read "== HUB voltage_min_v"
(true when voltage_min_v was also 3.0, an unconfirmed placeholder). Now
that `voltage_min_v` is the real 2.75 V floor, 3.0 V is a deliberately
conservative 0.25 V margin above the real floor, not an exact match --
this is a comment-accuracy fix only, not a behavior change (a discharge
target above the safety floor is more conservative, never less safe).

### EOC termination threshold (`Settings.CHARGE_CUTOFF_A`)

Updated 0.05 A (50 mA, unconfirmed placeholder) -> **0.15 A (150 mA)**,
matching the datasheet's stated "Termination threshold: 150 mA". This is
a single GLOBAL constant with no per-battery-type equivalent (`hardware/
smu.py`, `test_control/charge_cycle.py`, and `test_control/
charge_sequence.py` all document this explicitly) -- HUB is the only real
battery type in active use, so this value is effectively HUB's own
termination threshold applied globally. Real behavioral effect: EOC
(`v >= voltage_limit_v and abs(i) <= CHARGE_CUTOFF_A`) now trips at a
higher tapering current than before, so a real charge will terminate
slightly earlier than the old placeholder would have allowed -- matching
the manufacturer's own specified termination point rather than an
arbitrary lower number.

### NTC: Beta correction (software WAS calculating temperature incorrectly)

`hardware/temperature.py`'s Beta-approximation formula
(`1/T = 1/T0 + (1/B)*ln(R/R0)`, referenced to R25/298.15 K) is exactly the
standard usage for a thermistor rated with a single "B25/85" Beta value --
the FORMULA was already correct. `NTC_R25_OHM` (10000.0) already matched
the real 103JT part. The one actual defect: `NTC_BETA` was `3950.0`, an
unverified placeholder explicitly marked "TODO: verify from datasheet" --
the real 103JT datasheet specifies `B25/85 = 3435 K`. **Fixed: `NTC_BETA`
3950.0 -> 3435.0.**

Verified against the datasheet's own resistance-vs-temperature reference
table (0/25/50/60/85/100/125 C) by converting each reference resistance to
the divider voltage this circuit would produce and running it through the
real `ntc_voltage_to_celsius()`: with the corrected Beta, computed
temperatures land within about 2 C of the datasheet's stated values across
the entire table, and within a few tenths of a degree near the 25-85 C
calibration window the part's B25/85 rating is centered on -- the small,
increasing spread at the table's extremes (0 C, 125 C) is the expected,
inherent behavior of a single-Beta (two-point) approximation this far
from its calibration range, not a defect in this implementation. This
does not affect PRESENT/ABSENT/FAULT classification thresholds or the
safety-relevant temperature range (`BAT_TEMP_MAX_C` = 45 C sits well
inside the most accurate part of this curve). See
`tests/test_ntc_beta_calibration.py`.

`test.py`'s Sensors/NTC bench-test tool had its own, separate copy of this
bug: a hardcoded display string, `"hardware/temperature.py  Beta=3950 K
R25=10 kOhm  V_exc=5.0 V"`, that would have stayed silently stale even
after this fix (it was a literal, not built from the real constants).
Changed to build `config_ref` from `NTC_BETA`/`NTC_R25_OHM`/
`NTC_EXCITATION_V` directly, so it can never drift out of sync with
`hardware/temperature.py` again.

### Items reviewed but deliberately NOT changed (safety concerns to flag, not silently implement)

- **Precharge current (150-310 mA, datasheet)**: this codebase's
  `ChargeSequence` has no precharge phase -- every charge goes straight to
  CC-CV at the configured `charge_current_a` regardless of the cell's
  starting voltage. For a genuinely deeply-discharged cell, commanding the
  full CC-CV current immediately (rather than a reduced precharge current
  first) is outside the manufacturer's specified charge algorithm. This is
  a pre-existing architectural gap, not something a config-value update
  can fix -- flagged here as a real safety consideration for a future,
  explicitly-scoped precharge-phase feature, not implemented in this
  change.
- **Charge-voltage temperature qualification (10-45 C, datasheet)**: the
  datasheet's 4.200 V charge voltage is only specified valid across
  10-45 C. `SafetyMonitor.check()` enforces only an upper temperature
  bound (`max_temp_c`) -- `Settings.BAT_TEMP_MIN_C` (20.0) is DEFINED but
  is never read anywhere else in this codebase (confirmed by search),
  i.e. there is no enforced low-temperature charge inhibit today. Charging
  a genuinely cold cell would not be stopped by any existing safety check.
  Flagged as a real, currently-unenforced gap -- not fixed here, since
  adding a low-temperature charge inhibit is a new safety feature (a
  behavior change to when/whether output_enable() may proceed), not a
  configuration value, and should be scoped and confirmed as its own
  change rather than folded silently into a config-value update.
- **AC impedance (122 mOhm @ 1 kHz, datasheet)**: informational only --
  no field in `BATTERY_CONFIGS` or any calculation in this codebase
  consumes an internal-resistance figure today (confirmed by search, no
  `impedance`/`internal_resistance` reference anywhere). Not added as a
  new, unused config field. Noted here as a candidate input for a future
  IR-compensation or cross-validation feature (see
  `hardware/smu.py::cross_validate_output_state()`'s own "FUTURE
  EXTENSION POINT" for a related, already-marked future hook), not
  something to add speculatively now.
- **Global `Settings.BAT_*` fallbacks** (`BAT_VOLTAGE_MAX`/`_MIN`,
  `BAT_CURRENT_MAX`, `BAT_TEMP_MAX_C`): intentionally untouched -- these
  are generic defaults used only when no `battery_cfg` is supplied at all
  (every real HUB run always supplies one via
  `SafetyMonitor.set_battery_limits()`), not HUB-specific, and out of this
  review's scope.

Tests: `tests/test_hub_battery_spec_update.py` (new -- pins every updated
`BATTERY_CONFIGS["HUB"]` field and `Settings.CHARGE_CUTOFF_A` to its real
datasheet-derived value, and proves B1's existing test_setpoints still
pass full validation against the updated limits) and
`tests/test_ntc_beta_calibration.py` (new -- verifies the corrected Beta
against the real datasheet's reference table, described above). Full
suite re-run clean after this change, no regressions -- no other test in
the suite hardcoded any of the changed numeric values (confirmed by
search before making the change).

## 76. Battery Presence + NTC Presence Diagnostics (CURRENT IMPLEMENTATION)

Triggered by a review request following the SenseRouter work (Section 73):
now that direct battery voltage measurement via the DMM is a well-
understood, established capability, is battery presence distinguished
from NTC presence for diagnostic purposes -- so an operator can tell WHICH
failed, not just that "something" failed?

### What was implemented before this change

Only ONE pre-test presence check existed: a group-wide NTC snapshot
(`test_control/ntc_snapshot.py::ntc_group_snapshot()`, called from
`test.py::_run_monitor_battery()`/`_run_charge_or_discharge()` BEFORE the
target relay ever closed) that aborted the run if the SELECTED position's
NTC channel was read and came back not `PRESENT`. Battery presence was
**never checked pre-test at all** -- `BatteryOperationSequence.
_check_battery_polarity()` (inside `ChargeSequence`/`DischargeSequence`,
AFTER the relay closes) only rejects a reading at/below
`Settings.REVERSE_POLARITY_VOLTAGE_THRESHOLD_V` (-0.5 V, reversed
polarity); a near-0 V empty socket passes that check, so the SMU would be
enabled and "charge" nothing until timeout, with the only ever record of
this being `test_control/battery_diagnostics.py`'s POST-RUN
`POSSIBLY_EMPTY_POSITION` classification -- informational only, computed
after a full charge/discharge attempt had already run against nothing,
never gating.

Direct answers to the review's questions:

1. **What is currently implemented?** Only an NTC-presence pre-test gate;
   no battery-presence check before a test starts (see above).
2. **Is the DMM battery voltage measurement executed when NTC detection
   fails?** No -- the NTC pre-check ran and could abort BEFORE the relay
   ever closed, and `_check_battery_polarity()`'s own DMM read only
   happens inside `ChargeSequence`/`DischargeSequence`, which were never
   constructed at all on an NTC-pre-check abort.
3. **Should battery voltage still be measured for diagnostic purposes?**
   Yes -- implemented below.
4. **Are battery presence and NTC presence currently treated as separate
   checks?** No -- battery presence wasn't checked pre-test at all.
5. **Can the event log distinguish between Battery Missing / NTC Missing
   / both?** Not before this change (there was no battery-presence
   pre-check to log). Yes, after -- see below.
6. **Would `Battery Presence Check -> NTC Presence Check -> Start/Abort
   decision` be reasonable while preserving current safety behavior?**
   Confirmed explicitly before implementing (see "Design decision
   confirmed" below) -- yes, implemented as a NEW, additive gate; the
   existing NTC gate is unchanged, never weakened.

### Design decision confirmed before implementing

Adding a battery-presence pre-test ABORT condition is a genuine new
safety-relevant behavior change (today, nothing blocks test start over an
absent battery at all) -- this was flagged and confirmed explicitly
before implementing, rather than assumed, given the review's own
"Keep test start blocked exactly as today" instruction was in tension with
its desired-logging examples (which show "Battery Missing" independently
causing `TEST ABORTED`). Confirmed choice: **add a new pre-test
battery-presence gate**, parallel to the existing NTC gate, accepting one
extra relay actuation + settle delay on every run (even a normal one) as
the cost of a real, present-day pre-test read (the DMM shares the same
relay-selected bus as the SMU, unlike the NTC channel, an independent DAQ
input never routed through the relay matrix).

### `classify_battery_presence()` (`test_control/battery_diagnostics.py`)

A `PRESENT`/`ABSENT`/`REVERSED` classifier (mirrors `hardware/
temperature.py::classify_ntc_presence()`'s exact idiom: pure
classification, no gating of its own -- the caller decides). Built from
TWO already-established thresholds, not a new invented number:
`Settings.REVERSE_POLARITY_VOLTAGE_THRESHOLD_V` (-0.5 V) and this same
module's own pre-existing `EMPTY_POSITION_VOLTAGE_V` (0.5 V, previously
used only by the POST-RUN classifiers above):

    <= -0.5 V         -> REVERSED
    (-0.5 V, 0.5 V]   -> ABSENT
    > 0.5 V           -> PRESENT

A `REVERSED` reading is deliberately NOT treated as "missing" -- a
reversed cell is a physically present battery, just backwards, a distinct
diagnostic dimension (polarity, not presence) already fully and
separately handled, unchanged, by `_check_battery_polarity()`'s own
`ReversePolarityError` once the real sequence starts. This new check
never duplicates or races that mechanism; it only records an informational
note and lets the run proceed to it normally.

### `battery_and_ntc_presence_precheck()` (new `test_control/battery_presence_precheck.py`)

Kept OUT of `test.py` for the same reason `ntc_snapshot.py` already is
(that module's own docstring: reusable without inheriting `test.py`'s
`logging.disable()` import-time side effect). For the selected position:
closes the relay, takes one passive DMM reading (SMU output is never
enabled at this point in any caller), classifies presence, and **always**
reopens the relay in a `finally` before returning -- regardless of
success, failure, or an absent reading. The caller's own sequence
(`ChargeSequence`/`DischargeSequence`/`MonitorBatterySequence`) closes the
relay again itself if/when it proceeds, exactly as before; this function
never leaves the relay in a different state than it found it. Then runs
the SAME, unchanged `ntc_group_snapshot()` call the old NTC-only pre-check
already used. A DMM (or DAQ) read failure degrades gracefully -- logged,
but never treated as "missing," matching the identical policy
`ntc_group_snapshot()` already applies to its own `DAQError` case ("this
pre-check must not be stricter than the loop it precedes").

Returns a structured `{"ok", "reasons", "battery_presence",
"battery_readable", "battery_voltage_v", "ntc_presence", "ntc_readable",
"station_fault"}` dict (`station_fault` added in Section 80 -- see there
for its semantics); the CALLER (`test.py`) still owns the actual abort
decision (`record_execution_state()`/`finish_run_summary()`/the console
report) -- this module only calls `storage.log_event()`/
`record_measurement()`, the same division of responsibility
`ntc_snapshot.py` already uses.

### Logging: event_log

Every run now gets one INFO (or ERROR, if aborting) event: `"Presence
check -- Battery: PRESENT (3.670 V), NTC: present"` -- recorded
unconditionally, not only on failure, so the DB-backed event log always
shows both dimensions' status. On abort, ALSO a distinct, greppable event:
`"TEST ABORTED -- Reason: Battery Missing"` / `"TEST ABORTED -- Reason:
NTC Missing"` / `"TEST ABORTED -- Reason: Battery Missing, NTC Missing"`
-- directly answering the review's Q5. A `REVERSED` battery reading gets
its own additional informational event (see above) rather than folding
into either of these two.

### Logging: console report (`test.py::_print_presence_precheck_failure()`)

Exact format fixed by explicit request:

    Battery present: YES
    Battery voltage: 3.67 V
    NTC present: NO

    TEST ABORTED
    Reason: NTC Missing

(or a bulleted `Reason:` list when both fail). `REVERSED` prints "Battery
present: YES" here too, for the same reason the event log treats it as
present, not missing.

### Wired into both existing pre-test gates

`test.py::_run_monitor_battery()` and `_run_charge_or_discharge()` (shared
by Charge Battery and Discharge Battery) each replaced their own,
previously NTC-only pre-check block with one call to
`battery_and_ntc_presence_precheck()`, before their respective sequence
class is ever constructed. `record_execution_state(SAFETY_VIOLATION)`/
`finish_run_summary(stop_reason="SAFETY_VIOLATION", result="FAIL")` on
abort are UNCHANGED from the prior NTC-only abort path (no `run_summary`
schema migration needed -- the added detail lives in `event_log`, exactly
where the pre-existing NTC-only abort message already put its own detail).
Both gates ALSO check `precheck["station_fault"]` BEFORE `precheck["ok"]`
(Section 80) -- this was initially wired into the Charge/Discharge path
only when `station_fault` was first introduced, then found missing from
Monitor Battery by a final Milestone XX code review and added to match
(same `STATION_FAULT` classification, `GROUP_RUN_ABORTED_STATION_FAULT`
event, and early-return-before-sequence-construction shape as the
Charge/Discharge path -- Monitor Battery has no Group -> ALL loop to
abort, but must not silently proceed past a station-level DAQ fault
either).
Monitor Battery was included even though the original review's examples
were charge/discharge-flavored -- it shares the identical pre-existing
NTC-gating code, and is exactly the tool an operator would reach for to
diagnose a "not functioning correctly" slot, so leaving it with weaker
diagnostics than Charge/Discharge Battery would have been an inconsistent,
confusing gap.

Tests: `tests/test_battery_presence_classification.py` (new -- boundary
tests for the three-zone classifier), `tests/test_battery_presence_precheck.py`
(new -- all four presence/absence combinations, relay always
closed-then-reopened including on a raising DMM read, DMM-failure grace
degradation, reversed-polarity non-abort, NTC FAULT-vs-ABSENT wording,
event_log content), and `tests/test_presence_precheck_testpy_wiring.py`
(new -- source-inspection proof that both `test.py` call sites are wired
in the correct order, mirroring the existing `test_sense_router_testpy_wiring.py`
technique). Full suite re-run clean, no regressions.

## 77. Battery Removal During Charge Detection (CURRENT IMPLEMENTATION)

Implements "Issue A" from the pre-completion review (Section 76's sibling
review): a battery physically removed mid-charge (after the pre-test
Battery Presence Check already passed) was reported as a clean, passing
end-of-charge, with no flag at all -- a false PASS. Confirmed by code
trace, not assumption: removing the battery leaves the SMU (CC-CV,
sourcing `current_a`) driving an open circuit, which rises to its own
`voltage_limit_v` compliance ceiling with delivered current collapsing
toward zero -- this exactly satisfies the existing EOC condition (`v >=
voltage_limit_v and abs(i) <= CHARGE_CUTOFF_A`). The post-run diagnostic
classifier (`battery_diagnostics.py::classify_charge_behavior()`) does
NOT catch this either: it requires `duration_s <= SHORT_DURATION_S`
(15 s), so a battery removed after any meaningful charging time reports
`NORMAL_CHARGE_BEHAVIOR`.

**Discharge needed no equivalent change** -- confirmed by the same code
trace: sinking current into an open circuit drives voltage sharply
NEGATIVE toward the SMU's own (symmetric) compliance floor, which
`SafetyMonitor.check(mode="discharge")`'s undervoltage branch already
catches, as a `SafetyViolationError`, BEFORE the `v <= cutoff_v` EOD
check ever runs in `DischargeSequence`'s loop. `discharge_sequence.py` is
otherwise unmodified by this work -- only a documentation note was added
explaining why, so a future reader doesn't wonder whether the asymmetry
between charge and discharge is an oversight.

### Detection approach

`test_control/battery_diagnostics.py::charge_transition_suggests_battery_removed()`
-- a new pure function, called once per sample from `ChargeSequence`'s
own loop, immediately before a sample satisfying the EOC condition is
accepted as genuine. Physical reasoning: a real cell's CC->CV transition
and its subsequent current taper both take many sample intervals (an
RC-like decay governed by the cell's own internal resistance/capacity) --
by the time current has genuinely decayed to `CHARGE_CUTOFF_A`, the
PRECEDING sample was already close to that same low value, not still near
the full commanded current. If the immediately preceding sample was still
clearly in the CC phase (current at/above `CC_PHASE_CURRENT_FRACTION`
(0.5) of the commanded current) and THIS sample already satisfies EOC,
that one-sample jump is not achievable by a real, connected cell.

Two thresholds only, both new and both documented as best-effort
starting points (same "unconfirmed placeholder" discipline as
`EMPTY_POSITION_VOLTAGE_V`/`NEAR_FULL_MARGIN_V` elsewhere in the same
module) -- `CC_PHASE_CURRENT_FRACTION = 0.5`. No new hardware read: the
detector only compares the sample the loop already just took against the
one immediately before it.

### Scope boundaries (disclosed, not oversights)

- **A removal in the first few seconds of a run** (between
  `output_enable()` and the very first sample -- the
  `Settings.STABILIZATION_S` window) cannot be distinguished from a
  battery that was already essentially fully charged from the start
  (`prev_v`/`prev_i` are `None` on the first sample, so the detector
  always returns `False` there -- matching the existing `ALREADY_CHARGED`
  classification's own acceptance of that same signature).
- **A removal during the LATE stage of a genuine CV taper** (current
  already well below the CC-phase fraction, close to the termination
  threshold) is not caught -- at that point a real cell's natural
  completion and a just-removed cell's compliance settling look too
  similar to distinguish from voltage/current alone.
- Both boundaries are accepted, narrower scope than "catch every possible
  removal instant" -- this still closes the large majority of a real
  charge's duration (the CC phase and the early-to-mid CV taper), which is
  the gap this feature exists to close. See the focused post-implementation
  review below for why these residual gaps do not reopen the false-PASS
  risk this feature was built to close.

### What happens when detected

`utils/errors.py::BatteryRemovedDuringChargeError` (new, a
`SafetyViolationError` subclass, mirroring `ReversePolarityError`'s exact
pattern) is raised instead of accepting the sample as EOC. This reuses
the EXISTING `BatteryOperationSequence.run_guarded()` `SafetyViolationError`
branch unchanged -- full `SafetyMonitor.emergency_stop()` shutdown (PMU
off + all relays forced open, the same shutdown-trace-logged path as
every other safety violation -- see Section 74), `StopReason.
SAFETY_VIOLATION`/`result="FAIL"` recorded, **never** `"PASS"`. Two
event_log entries are recorded, matching the existing `ReversePolarityError`
convention exactly: a detailed message at the raise site (previous and
current sample's voltage/current, explicitly naming "battery being
physically removed"), plus `run_guarded()`'s own generic `"Safety
violation -- {e}"` line afterward -- not a replacement for it.

### Files modified

- `utils/errors.py` -- new `BatteryRemovedDuringChargeError(SafetyViolationError)`.
- `test_control/battery_diagnostics.py` -- new `CC_PHASE_CURRENT_FRACTION`
  constant and `charge_transition_suggests_battery_removed()` function.
- `test_control/charge_sequence.py` -- tracks `prev_v`/`prev_i` across
  loop iterations; calls the detector immediately before accepting an
  EOC-satisfying sample; raises with a detailed log message if flagged.
  Module docstring updated (also corrected a stale claim that this
  workflow "does not gate on battery presence/NTC" -- no longer true as
  of Section 76).
- `test_control/discharge_sequence.py` -- documentation only (module
  docstring explains why no equivalent change was needed); no logic
  change.

Tests: `tests/test_battery_removal_during_charge.py` (new) -- direct
boundary tests for the pure detector (first-sample exemption, genuine
taper not flagged, abrupt jump flagged, exact-boundary inclusive, sign-
independence), plus full `ChargeSequence.run()` integration tests using
scripted fake hardware (a multi-sample gradual taper completing as a
genuine PASS; an already-charged-from-sample-one run still completing as
PASS; an abrupt mid-charge removal raising
`BatteryRemovedDuringChargeError`, routed to `emergency_stop()` and
`result="FAIL"`/`stop_reason="SAFETY_VIOLATION"`, confirmed never
`"PASS"`, with both the detailed and generic event_log messages present).
Full suite re-run clean, no regressions (discharge's own existing tests
are unaffected, confirming the "discharge unchanged" requirement).

### Focused post-implementation review: can a false PASS still occur on charge-side battery removal?

Performed by re-tracing every path that can reach `self.complete(...)`
(the only call that records `result="PASS"`) for a Charge Battery run,
after this change:

1. **The only way `_run_charge()` returns normally (without raising) is
   the `break` at the EOC check.** Every other exit (`NIPXITimeoutError`,
   `SafetyViolationError` from `safety.check()`, `OperationCancelledError`,
   `ReversePolarityError`, any unexpected exception, and now
   `BatteryRemovedDuringChargeError`) propagates out of `_run_charge()` to
   `run_guarded()`, which never calls `complete()` on any exception path --
   confirmed by re-reading `battery_operation_sequence.py::run_guarded()`
   in full: every `except` branch ends in `raise`, and `complete()` is only
   ever called from `_run_charge_battery()`'s own success path in
   `charge_sequence.py::run()`, after `run_guarded()` has already returned
   normally.
2. **The `break` is now unconditionally preceded by the removal check.**
   Re-read the final code: `if v >= voltage_limit_v and abs(i) <=
   CHARGE_CUTOFF_A:` is the ONLY place `break` is reachable in the loop,
   and `charge_transition_suggests_battery_removed(...)` is evaluated
   first, inside that same `if` block, before `break` -- there is no code
   path that reaches `break` without first passing through this check.
3. **The detector cannot silently fail closed.** It is a pure function
   with no hardware access, no exception-raising branch of its own (no
   I/O, no division -- `abs()`/comparisons only) -- it cannot itself throw
   and be swallowed. `prev_v`/`prev_i` are always plain `None` or a float
   already validated by `safety.check()` a few lines earlier in the same
   iteration (a `NaN`/non-finite reading would already have been rejected
   by `SafetyMonitor.check()`'s voltage-range comparisons before reaching
   this point, or by `hardware/dmm.py`'s own `math.isfinite()` guard on
   the read itself).
4. **The two disclosed scope boundaries (first-sample, late-CV-taper) do
   not create a NEW false-PASS beyond what already existed.** The first-
   sample boundary is identical in shape to the pre-existing, accepted
   `ALREADY_CHARGED` signature -- not a regression, a pre-existing,
   deliberate design choice this feature does not attempt to re-open. The
   late-CV-taper boundary means a removal in that narrow window is not
   *flagged*, but it is also not any WORSE than before this change (the
   pre-existing behavior for that window was also an unflagged PASS) --
   this feature strictly reduces the false-PASS window, it does not
   introduce any new one.
5. **Discharge is unaffected and was independently re-confirmed safe**
   (see "Discharge needed no equivalent change" above) -- no risk of this
   change's scope creeping into discharge, since `discharge_sequence.py`
   received no logic changes at all (only a docstring note), confirmed by
   `git diff`.

**Conclusion: no code path can report `result="PASS"` for a Charge
Battery run in which an abrupt CC-phase-to-EOC transition occurred --
every such transition now raises `BatteryRemovedDuringChargeError` before
`break` is reachable.** The residual gap is narrower and explicitly
disclosed (very-early and very-late removal windows), not silent or
unbounded.

## 78. Post-3d1433c Regression Investigation: First-Sample N/A + Safest Shutdown Sequence

Two issues reported after commit `3d1433c` (Battery Removal During Charge
Detection). Investigated by tracing the exact code, not by assumption --
one is a real regression, correctly identified as such but from a
DIFFERENT commit than reported; the other is a genuine, previously-
unidentified gap in the shutdown sequence itself.

### Issue 1: first-sample N/A -- root cause identified, NOT `3d1433c`

**`3d1433c` does not touch this.** Re-verified via `git show 3d1433c --
test_control/charge_sequence.py`: `_record_measurement()` is called
unconditionally on every sampling-loop iteration, unchanged, BEFORE any
of the new battery-removal-detection code runs; `stats.initial_voltage_v`
(the run_summary `start_voltage` source) is set from `pre_enable_v`,
captured before the sampling loop even starts -- also untouched.

**The real cause: `battery_and_ntc_presence_precheck()`** (commit
`4b1a1b9`, "Add separate Battery Presence + NTC Presence pre-test
diagnostics" -- Section 76), TWO commits before the reported one. It
records a `measurements` row for the selected channel, before the relay
ever closes: `phase_detail="BATTERY_PRECHECK"`, `voltage_v` populated,
`dmm_measured_v`/`smu_measured_v`/`current_a` all left `NULL`.
`DataStorage.get_first_measurement()` already had a filter for exactly
this SHAPE of row -- added earlier for `_ntc_group_snapshot()`'s own
`phase_detail="NTC_PRECHECK"` row, which has the identical problem (a
real, non-NULL `voltage_v` -- the raw NTC divider voltage -- but no
DMM/SMU/current data) -- but that filter named `'NTC_PRECHECK'`
specifically, by string, and was never updated when `BATTERY_PRECHECK`
was introduced. The new row silently became "row one" again, reproducing
the exact N/A symptom the `NTC_PRECHECK` filter was built to prevent, for
a second, different reason. The user's report attributed this to the
most recent commit (a reasonable inference, since testing happened after
it), but the regression was latent since `4b1a1b9`.

**Fix:** `data/storage.py::get_first_measurement()`'s SQL filter changed
from excluding `phase_detail != 'NTC_PRECHECK'` to `phase_detail NOT IN
('NTC_PRECHECK', 'BATTERY_PRECHECK')`. Both known precheck row shapes are
now named explicitly -- a comment flags that a third precheck-style
measurement, if ever added, must be added here too, or this will regress
a third time.

Tests: `tests/test_storage_measurement_scoping.py` gained
`test_battery_precheck_row_with_real_voltage_is_skipped` and
`test_first_real_sample_is_found_after_both_precheck_row_kinds` (a run
writing BOTH precheck row shapes before the genuine first CC_CV sample,
confirming both are skipped and the real sample is still found).

### Issue 2: ~4 V measurable after Ctrl+C -- Safest Shutdown Sequence

**Traced every Ctrl+C/abort/exception/SafetyViolationError/
emergency_stop path** (`run_guarded()`'s five exception branches ->
`SafetyMonitor.emergency_stop()`/`safe_cancel_shutdown()` ->
`SMU.emergency_output_off()` -> `relay_matrix.open_all()` ->
`SMU.zero_output_setpoint_best_effort()`) -- unchanged by this
investigation; the ORDERING of SMU-disable vs. relay-open was already
correct (SMU output disabled and VERIFIED before the relay ever opens --
"never switch a relay while current might still be flowing" -- confirmed
still intact, matches `tests/test_safety_monitor_shutdown.py`'s existing
`test_call_order_is_smu_off_then_relay_open_then_zero`).

**Is the SMU explicitly forced to 0 V and 0 A before output disable?**
Before this fix: **no.** `zero_output_setpoint_best_effort()` was always
called AFTER `emergency_output_off()` had already disabled and verified
output OFF -- and its own docstring said so explicitly: "the battery is
already electrically isolated, so driving the SMU's own commanded
setpoint to zero cannot affect it either way." That sentence is the bug:
writing `current_level`/`voltage_limit` to 0 AFTER `output_enabled` is
already `False` has **no physical effect** on the output terminals --
the active regulation loop has already stopped; those properties only
update a stored register for the next time output is enabled. The
earlier fix in commit `983fc64` (making this method also zero
`voltage_limit`, not just `current_level`) was well-reasoned about WHICH
register mattered, but applied at a point in the sequence where zeroing
ANY register could no longer have a physical effect -- it could only
ever fix a technician's later register readback, never the terminal
voltage itself. This explains why ~4 V (matching the commanded CV target)
remained measurable after Ctrl+C even after that fix.

**Why 4 V specifically:** at the instant Ctrl+C lands, if the run was in
its CV phase, the SMU's active regulation loop is holding the output AT
the commanded `voltage_limit_v` compliance ceiling. Disabling output
without first commanding the setpoint down leaves whatever the output
stage (and any output-side capacitance) was actively holding at that
instant electrically "frozen" the moment the output goes inert/high-
impedance -- consistent with a residual reading that matches the CV
target, not 0 V.

**The fix -- safest shutdown sequence:**
`SMU.emergency_output_off()` now actively zeros the commanded setpoint
FIRST, WHILE OUTPUT IS STILL ENABLED, before ever attempting
`output_disable()`:

    emergency_output_off(reason):
        1. [NEW] actively zero current_level+voltage_limit (or
           voltage_level in DC_VOLTAGE mode) -- WHILE STILL ENABLED
        2. output_disable() -> verify OFF, bounded retry (unchanged)
    -- then, unchanged, at the SafetyMonitor level:
        3. relay_matrix.open_all()
        4. zero_output_setpoint_best_effort() -- post-isolation, cosmetic
           second confirmation of the SMU's internal register state

Step 1 is what actually matters physically: the SMU's own active
regulation loop pulls the output down from whatever it was holding to a
low, controlled state BEFORE the output stage goes inert -- this is what
can discharge output-side capacitance/residual charge, unlike a register
write made after disable (step 4, unchanged, kept only as a second,
independent confirmation of final internal state, not a physical fix).
Implemented via a new shared private helper, `SMU._apply_zero_setpoint()`
-- the exact same read/write/commit logic `zero_output_setpoint_best_effort()`
already had, now called from TWO places (`stage="pre-disable"` inside
`emergency_output_off()`, `stage="post-isolation"` from the existing
public method), each stage folded into `on_event` messages so the two
calls a typical shutdown now produces are distinguishable in the event
log rather than showing identical text twice.

Best-effort and non-blocking, like every other defense-in-depth step in
this shutdown chain -- a failure to zero the setpoint never delays or
blocks the immediately-following, actually-critical `output_disable()`
retry loop.

No changes were needed to `safety_monitor.py`,
`battery_operation_sequence.py`, or any caller -- `emergency_output_off()`
is the single, canonical PMU fail-safe reflex called from every shutdown
path (charge/discharge sequences' own inner `finally`, `SafetyMonitor.
emergency_stop()`/`safe_cancel_shutdown()`, `HardwareManager.connect_all()`/
`disconnect_all()`), so fixing it once there automatically covers every
caller -- the same "fix centrally" principle already used elsewhere in
this driver.

Tests: `tests/test_smu_shutdown_sequence_ordering.py` (new) -- a fake
NI-DCPower session that records the exact order of every property write
AND whether output was still enabled at the moment of each write, proving
`current_level`/`voltage_limit` (or `voltage_level` in DC_VOLTAGE mode)
are zeroed strictly before the first `output_enabled = False` write, that
a failing pre-disable zero never blocks `output_disable()`, and that the
pre-disable/post-isolation `on_event` messages are distinguishable. Full
suite re-run clean, no regressions -- `safety_monitor.py`'s own existing
call-order tests (SMU off -> relay open -> zero) pass unchanged, since
this fix is entirely internal to `emergency_output_off()` and does not
change its external call contract.

## 79. Milestone Closure Implementation: Schema, Event Logging, Group -> ALL Support

Implements items 1/2/5 from the milestone closure review (Section 78's
sibling review is item-4's charge/discharge validation status; item 3
was a checklist only, no code). All three landed together, tested, in
this order: schema first (event logging wants the new columns available,
even though this pass doesn't yet populate them from every possible
source), then event logging, then Group -> ALL (which depends on
neither, but benefits from both already being settled conventions).

### Item 1: Measurement Schema Improvement

Four new nullable columns added to `measurements` via the existing
additive migration mechanism (`_migrate_add_missing_columns()`, already
used for every prior schema growth in this project) -- `matrix_card`,
`matrix_channel`, `source`, `unit`. `daq_channel_0_raw` and every other
existing column are unchanged; `record_measurement()`'s signature is
unchanged (still `**fields`, unknown keys still silently ignored).

These four columns describe WHICH PHYSICAL SENSOR HARDWARE PATH produced
a row's raw reading -- a different, previously entirely absent concept
from `channel`/`relay`/`group_name`/`position_in_group` (which describe
WHICH BATTERY a row belongs to, already solved). Populated so far for the
one concrete case in the original review's own target example: NTC
readings (`test_control/ntc_snapshot.py`) now ready to carry
`source="NTC"`, `unit="V"` (the raw divider voltage actually stored --
NOT "Ohm" as the review's illustrative example showed, since this
codebase does not compute/store thermistor resistance anywhere; using
"Ohm" for a value that is actually volts would be a fabricated,
misleading unit, not a "same as the example" match). `matrix_card`/
`matrix_channel` are left NULL for NTC rows -- NTC channels are direct
DAQ analog inputs, never routed through a relay matrix (confirmed by
existing code/comments), so populating a matrix identity for them would
be fabricated, not real provenance. A sense-routed DMM battery-voltage
read (B1's live `SENSE_ROUTING` deployment, Section 73) is the one real
case where `matrix_card`/`matrix_channel` have an honest, non-fabricated
value (the resolved `relay_matrix`/`relay` from `SENSE_ROUTING[sense_channel]`)
-- not yet wired into the sampling loop's own per-sample
`_record_measurement()` calls in this pass (that call records the SMU/
DMM's OWN readback columns, a separate, pre-existing concern); left as a
clearly scoped, honest gap rather than populated with an approximate or
inferred value.

A rejected design alternative: a separate normalized
`measurement_sources`/routing lookup table with `measurements` storing
only a foreign key. Rejected because the actual routing topology is
static per deployment and already fully owned by `config/devices.py` --
normalizing it into a second DB table would just re-derive what config
already states definitively, for no real query benefit, while adding
real migration/join complexity. The four new columns instead simply
RECORD what applied to a given row, matching the same pattern
`relay`/`group_name`/`position_in_group` already establish.

Tests: `tests/test_storage_measurement_scoping.py` gained a
`MatrixRoutingProvenanceColumnsTests` class (round-trip for all four new
columns, NULL-by-default backward compatibility, `daq_channel_0_raw`
and every pre-existing column confirmed unchanged) and a
`MigrationFromPreExistingDatabaseTests` class -- builds a REAL pre-
Measurement-Schema-Improvement SQLite database file (the true oldest
schema shape, missing all four Milestone-II-and-later columns, not just
the four newest ones) and proves `DataStorage.open()`'s migration adds
them via `ALTER TABLE` with the pre-existing row's data completely
untouched. This is the first test in the suite that actually exercises
the migration mechanism end-to-end against a real on-disk file, rather
than only asserting against the in-memory column-list constants.

### Item 2: Event Log Completeness

New `utils/event_format.py` -- `EventType` (one string constant per
required category) + `format_event(event_type, **fields)`, producing
`"EVENT_TYPE=<type> KEY=<value> ..."` lines stored in the existing
`event_log.message` column. `RUN_ID` is deliberately never embedded in
the text (that's already a real, populated column on every row --
repeating it would be redundant, not additive). A field whose value is
`None` is omitted entirely, never written as `KEY=None` -- lets a caller
pass every possible provenance field and have only the ones it actually
has appear.

Coverage review (grepped every `storage.log_event()` call site and every
`output_enable()`/`output_disable()`/relay `open()`/`close()` call site
before writing any code, not assumed):

| Required event | Was | Now |
|---|---|---|
| Charge/Discharge start/completed, Battery presence failure, Test abort (generic), NTC failures | already covered | unchanged |
| Relay enable/disable | bundled into "charging started" text only | ALSO a distinct `RELAY_CLOSE`/`RELAY_OPEN` structured event |
| SMU output disable | covered via Section 74's shutdown-trace `on_event` | ALSO a distinct `SMU_OUTPUT_DISABLED` structured event (includes `VERIFIED=`) |
| **SMU output enable** | missing entirely (Python-logged only, inside `hardware/smu.py`, never DB) | **new** `SMU_OUTPUT_ENABLED` |
| **Matrix routing changes** | missing entirely (`hardware/sense_router.py` has zero storage awareness) | **new** `MATRIX_ROUTE_APPLIED`/`MATRIX_ROUTE_CLEARED`, logged by the caller (ChargeSequence/DischargeSequence), not the router itself -- same layering discipline as `SMU`/`SafetyMonitor`'s own storage-free design |
| **DMM measurement failures** | absorbed into the generic "Unexpected error --" catch-all, no distinct category | **new** `DMM_MEASUREMENT_FAILED`/`DMM_MEASUREMENT_RECOVERED`, bounded-tolerance (see below) |
| Safety monitor state transitions | failures logged generically | ALSO a distinct `SAFETY_MONITOR_TRIGGERED`, added ONCE in `run_guarded()`'s shared `SafetyViolationError` branch (covers reverse polarity, a real `safety.check()` violation, and battery-removal-during-charge uniformly, never duplicated per raise site) |
| Emergency stop | Python-logged only, no single literal DB event | **new** `EMERGENCY_STOP_STARTED`/`EMERGENCY_STOP_COMPLETED`, `RELAY_OPEN_ALL`, added to `SafetyMonitor.emergency_stop()`/`safe_cancel_shutdown()` via the existing `on_event` callback |

**`SAFETY_MONITOR_RECOVERED` is defined in the vocabulary but is not
reachable by any code path today, and this is disclosed, not silently
omitted** (see `EventType`'s own docstring comment): a triggered safety
violation is, by design, immediately terminal -- `run_guarded()` always
re-raises after shutdown, so no run ever continues past one, meaning
nothing ever "recovers" within a single run. Making a safety violation
tolerable/recoverable would be a real, much bigger safety-behavior change
than "add event logging", and was not made here.

**DMM bounded-tolerance design decision:** DMM is the authoritative
voltage source for EOC/EOD and every `safety.check()` call in these
loops, so a read failure cannot be tolerated indefinitely the way an NTC
read failure already is (NTC only degrades temperature monitoring). But
`DMM_MEASUREMENT_FAILED`/`_RECOVERED` as a pair only makes sense if a
transient failure gets a real chance to resolve within the same run --
so the sampling loop now wraps `dmm.measure_dc_voltage()` in a bounded
retry: up to `Settings.DMM_MEASUREMENT_MAX_CONSECUTIVE_FAILURES` (3,
mirroring `EMERGENCY_OUTPUT_OFF_MAX_ATTEMPTS`'s existing convention)
consecutive failures are tolerated (logged, sample skipped, loop
continues at the normal sample interval); a successful read after one or
more failures logs `DMM_MEASUREMENT_RECOVERED` and resets the counter;
exceeding the bound raises the new `utils.errors.DMMMeasurementLostError`
(a `SafetyViolationError` subclass, mirroring `ReversePolarityError`/
`BatteryRemovedDuringChargeError`'s pattern), routed through the existing
`emergency_stop()` shutdown path unchanged.

New hardware-class properties added purely for event provenance (never
used in any decision): `SMU.model`, `DMM.model`, `NumatoRelayMatrix.host`/
`.port` -- all thin, read-only wrappers around already-stored private
config values.

Files touched: `utils/event_format.py` (new), `data/storage.py` (schema,
covered under item 1), `hardware/smu.py`/`hardware/dmm.py`/
`hardware/relay_eth.py` (provenance properties), `config/settings.py`
(new `DMM_MEASUREMENT_MAX_CONSECUTIVE_FAILURES`), `utils/errors.py` (new
`DMMMeasurementLostError`), `test_control/safety_monitor.py`,
`test_control/battery_operation_sequence.py` (`run_guarded()`'s shared
`SafetyViolationError` branch), `test_control/charge_sequence.py`,
`test_control/discharge_sequence.py`, `test_control/
monitor_battery_sequence.py` (`RELAY_CLOSE` only -- no `RELAY_OPEN`
call site exists there today; Monitor Battery only ever ends via
cancellation, handled by the existing safety shutdown path).

Tests: `tests/test_event_format.py` (formatter + full vocabulary
coverage) and `tests/test_hardware_event_logging.py` (scripted-hardware
integration tests against both `ChargeSequence`/`DischargeSequence` --
every new event type fires at the right point, the DMM bounded-tolerance
behavior for both "recovers within the bound" and "exceeds the bound and
raises", `MATRIX_ROUTE_APPLIED`/`_CLEARED` only fire when a
`sense_channel` is actually configured). Existing fake-hardware test
doubles across the suite (`tests/test_battery_removal_during_charge.py`,
`tests/test_sense_routing_live_wiring.py`) gained `.model`/`.resource`/
`.name` attributes to match the real driver classes' new provenance
surface -- the established "update the fake, not the code" pattern used
consistently throughout this project.

### Item 5: Group -> ALL Support

**UI:** `_select_battery_position(group, allow_all=False)` gained an
`allow_all` parameter (default `False` -- every pre-existing caller,
Monitor Battery/Monitor Battery Scan, is completely unaffected). When
`True` (Charge/Discharge Battery only, per explicit scope -- Cycle is
out of scope because `CycleSequence` does not exist yet), the literal
`"ALL"` (case-insensitive) is accepted and returned as the string
`"ALL"`; a specific position number remains fully supported the same way
it always was -- "B1 -> ALL" and "B1 -> 1" are both live at the same
prompt.

**Architecture:** `ChargeSequence`/`DischargeSequence` were NOT modified
for this feature at all (confirmed: neither class name appears anywhere
in the new orchestration function's source -- enforced by
`tests/test_group_all_support.py::
test_sequence_classes_are_never_referenced_by_name_inside_this_function`).
The pre-existing single-position workflow body of
`test.py::_run_charge_or_discharge()` (hardware-snapshot traceability,
the Battery Presence + NTC Presence pre-check, sequence construction and
`.run()`, post-run summary print) was extracted, UNCHANGED in logic, into
`_run_one_charge_or_discharge_position()`, which now returns one of
`"PASS"/"FAIL"/"SKIPPED"/"CANCELLED"` instead of implicitly returning
`None` -- classifying every outcome via the exact same try/except this
code already had, so no caller needs its own try/except around the call.
`_run_charge_or_discharge()`'s own single-position path calls this once
(discarding the return value, matching its pre-existing behavior
exactly); the new `_run_charge_or_discharge_all_positions()` calls it
once per enabled position in a loop -- this is the ONLY place any
looping happens. Hardware connect (`HardwareManager`), storage open, the
SIGINT handler, and teardown all happen ONCE for the whole group run, not
once per position -- `safety`/`sense_router`/`sense_channel` are also
constructed once and passed into every position's call (SafetyMonitor is
stateless across positions once `battery_cfg` is set; reconnecting the
sense-routing matrix per position would be wasted relay cycles for no
benefit).

**Empty positions / failures:** a position whose own Battery Presence +
NTC Presence pre-check fails returns `"SKIPPED"` (unchanged behavior,
now just reported as a classification instead of ending the whole call);
any other exception returns `"FAIL"` -- by the time either happens, the
position's own safety shutdown (inside `run_guarded()`, unchanged) has
already run, so hardware is back in a verified-safe state before the
next position's relay ever closes. Neither `SKIPPED` nor `FAIL` stops the
loop (confirmed by `test_the_loop_has_no_unconditional_break_for_fail_or_skipped`
-- the function's only `break` is inside the `CANCELLED` branch).
`"CANCELLED"` (operator Ctrl+C) DOES stop the loop -- pressing Ctrl+C
during a group run means "stop the whole run," not "skip to the next
battery." Only `enabled: True` positions
(`config/devices.py::BATTERY_GROUPS[group]["positions"]`) are ever
attempted -- a disabled/unwired position is never even reported as
`SKIPPED`, matching how "enabled" is already treated everywhere else in
this codebase.

**Storage design (explicit decision, not the default choice):** each
enabled position gets its OWN independent `run_summary` row -- a fresh,
guaranteed-unique `run_id` via the new `DataStorage.begin_new_run_id
(suffix=f"pos{position}")` (reassigns `self.run_id` without closing/
reopening the DB connection; every subsequent `start_run_summary()`/
`record_measurement()`/`log_event()`/`record_execution_state()` call
scopes to the new id, since they all read `self.run_id` fresh at call
time) called before every position. `run_summary.run_id` remains `UNIQUE
NOT NULL` -- unchanged schema, no migration needed for this part. The
per-position `run_summary` row is the AUTHORITATIVE record;
`_print_group_run_summary()` (console-only, informational, never
persisted as a substitute) prints the Processed/Passed/Failed/Skipped
rollup plus each position's own result after the loop ends. This was
deliberately NOT built as one shared row across positions (the shape
`MonitorBatteryScanSequence` already uses) -- that shape cannot satisfy
"independent results per position," which this feature explicitly
requires.

**Logging:** `GROUP_RUN_STARTED`/`GROUP_RUN_COMPLETED` (once each, start/
end of the whole group run) and `GROUP_SLOT_STARTED`/`GROUP_SLOT_SKIPPED`/
`GROUP_SLOT_FAILED`/`GROUP_SLOT_COMPLETED` (once per position, mapped
directly from that position's classification -- `CANCELLED` is logged as
`GROUP_SLOT_FAILED`, since "the operator stopped it" and "it failed" are
both accurately described as "this slot did not complete," and the
review's own requested vocabulary has no fifth, `GROUP_SLOT_CANCELLED`
category).

Tests: `tests/test_group_all_support.py` -- direct unit tests for
`_select_battery_position`'s `allow_all` behavior (including that every
pre-existing non-`allow_all` caller is unaffected) and for
`_print_group_run_summary()`'s pure console output, plus source-
inspection tests for `_run_charge_or_discharge_all_positions()`'s
structural properties (enabled-only filtering, per-position run_id
scoping, `CANCELLED`-stops/`FAIL`-and-`SKIPPED`-continue, hardware
connects exactly once, `GROUP_*` events logged, aggregate summary printed
after the loop, no direct `ChargeSequence`/`DischargeSequence`
reference). `tests/test_presence_precheck_testpy_wiring.py` and
`tests/test_sense_router_testpy_wiring.py`'s existing source-inspection
tests were updated to point at
`_run_one_charge_or_discharge_position()` (where that logic now lives
after extraction) instead of `_run_charge_or_discharge()` -- a mechanical
consequence of the extraction, not a behavior change; both files'
remaining tests (sense-router None-init/construction-gate/shutdown-in-
finally) still target `_run_charge_or_discharge()` correctly, since that
part of the single-position path did not move.

Full suite re-run clean after all three items: 337/337 passing, no
regressions.

## 80. Group -> ALL Fault Classification Policy (CURRENT IMPLEMENTATION)

Refines Section 79's Group -> ALL behavior before milestone closure.
Section 79 shipped a two-way outcome model: `CANCELLED` (operator Ctrl+C)
stops the whole group; every other exception is `FAIL`, and the loop
continues to the next position regardless of WHAT failed. A code-level
trace of that behavior (every timeout/exception path, from raise site
through `BatteryOperationSequence.run_guarded()`'s shutdown-then-reraise
to `_run_one_charge_or_discharge_position()`'s catch-all) found this
matched the intended requirements for battery-under-test problems
(absence, timeout, a real safety violation) but NOT for test-station
hardware problems: a `RelayError`/`DMMMeasurementLostError` (shared
relay-matrix or DMM comms failure) was being treated identically to "this
one battery didn't behave" -- FAIL, continue to the next position --
even though the fault is in equipment every remaining position also
depends on. Continuing past a station-level fault risks running every
subsequent position against unverified, possibly still-faulted shared
hardware.

**Three-way classification (replaces Section 79's two-way model):**

1. **Battery-under-test failures** (Category 1) -- specific to the one
   position under test; the DUT's own absence, electrical behavior, or
   condition. Result: `FAIL` or `SKIPPED`, loop continues to the next
   position. Members: battery absence, battery presence precheck failure,
   NTC absence for the current position (a config gap, not an equipment
   fault -- see below), charge/discharge timeout (`NIPXITimeoutError`), a
   real `SafetyViolationError` limit violation, `ReversePolarityError`,
   `BatteryRemovedDuringChargeError`.
2. **Test-station hardware failures** (Category 2) -- shared equipment
   (relay matrix, SMU, DMM, DAQ) that every remaining position in the
   group also depends on. Result: `STATION_FAULT` (new), loop aborts
   immediately -- no further positions are attempted. Members:
   `RelayError`, `SMUError`, `DMMError`, `DAQError`,
   `DMMMeasurementLostError`, and, per explicit policy, **any exception
   matching neither category** -- "unknown system state must be treated
   as unsafe," not silently continued past.
3. **Operator cancellation** -- unchanged from Section 79. Result:
   `CANCELLED`, loop aborts immediately, but for a different reason (an
   explicit operator request, not an unsafe/unknown state).

**Single source of truth:** `utils/errors.py::STATION_HARDWARE_EXCEPTIONS`
/ `BATTERY_UNDER_TEST_EXCEPTIONS` -- two `isinstance`-checkable tuples,
defined once, read by `test.py::_classify_position_exception()` rather
than re-derived inline. **Critical ordering rule:**
`DMMMeasurementLostError` is deliberately a `SafetyViolationError`
subclass (so it reuses `run_guarded()`'s existing `SafetyViolationError`
shutdown branch rather than needing a new one -- see Section 60), but
must be classified STATION-level. `_classify_position_exception()`
therefore checks `STATION_HARDWARE_EXCEPTIONS` membership FIRST, falling
back to `BATTERY_UNDER_TEST_EXCEPTIONS`, then defaulting to
`STATION_FAULT` for anything matching neither:

```python
def _classify_position_exception(exc: Exception) -> str:
    if isinstance(exc, STATION_HARDWARE_EXCEPTIONS):
        return "STATION_FAULT"
    if isinstance(exc, BATTERY_UNDER_TEST_EXCEPTIONS):
        return "FAIL"
    return "STATION_FAULT"
```

Checking the broader tuple first would misclassify
`DMMMeasurementLostError` as battery-level, since
`isinstance(exc, SafetyViolationError)` is also true for it -- the same
reasoning already applied to `ReversePolarityError`/
`BatteryRemovedDuringChargeError` in `BatteryOperationSequence`'s own
class hierarchy (Section 60).

**Relay matrix comms coverage:** `hardware/relay_eth.py` already wraps
every comms failure (socket timeout, connection refused, generic
exceptions) into `RelayError` -- confirmed by inspection, not assumed --
so no separate "matrix communication failure" exception type was needed;
`RelayError` alone covers Category 2's relay-matrix requirement.

**NTC/DAQ ambiguity resolved:** before this pass,
`ntc_snapshot.py::ntc_group_snapshot()`'s `readable=False` collapsed two
distinct causes into one signal -- "no `daq_ntc_ch` configured for this
position" (a benign, per-position config gap) and "a real `DAQError` on
the read" (a genuine DAQ hardware/communication problem, shared
equipment). A new `daq_comm_failure: bool` field on each position's
result dict distinguishes them: `True` only for the `DAQError`-on-read
case, `False` for both "no channel configured" and a genuinely successful
read. `test_control/battery_presence_precheck.py::
battery_and_ntc_presence_precheck()` surfaces this for the SELECTED
position specifically as a new `"station_fault": bool` field on its own
return dict. `test.py::_run_one_charge_or_discharge_position()` checks
`precheck["station_fault"]` BEFORE `precheck["ok"]` -- required ordering,
since an unreadable NTC never contributes to `reasons` (see that
module's `if ... and ntc_readable and ...` guard), so `ok` could
otherwise be `True` despite a genuine DAQ comms fault, silently
proceeding to close the relay and start the sequence against
unverified DAQ hardware. Desired behavior confirmed: no NTC configured ->
slot-level condition (unchanged, `ok=True` if nothing else blocks);
DAQ communication failure -> `STATION_FAULT` -> abort group (new).

**Group orchestration:** `_run_charge_or_discharge_all_positions()`'s
loop now breaks on `result in ("CANCELLED", "STATION_FAULT")` (was:
`result == "CANCELLED"` only) -- two `break` statements, one per branch,
each printing a distinct operator-facing message
("Operator cancellation..." vs "Test-station hardware fault..."). A
new `station_fault: bool` loop-local (mirrors the existing `cancelled`)
is threaded into `GROUP_RUN_COMPLETED`'s logged fields and into
`_print_group_run_summary()` (new `station_fault` parameter, always
passed by its one production call site in
`_run_charge_or_discharge_all_positions()`; the default value exists only
for the test suite's direct-call convenience) for a distinct
"Station Fault: ..." console note, parallel to the existing
"Cancelled: ..." note.

**Event logging:** a new `EventType.GROUP_RUN_ABORTED_STATION_FAULT`,
logged once, at the exact position that triggered the abort, from inside
`_run_one_charge_or_discharge_position()` (which already has `group`/
`channel`/the caught exception in scope -- no change to this function's
plain-string return contract was needed to carry exception detail back
to the caller) and, since the final code review below, from
`_run_monitor_battery()`'s matching `station_fault` gate too. Two shapes:
the `precheck["station_fault"]` early return (`EXCEPTION=DAQError`, a
fixed value -- the precheck only ever detects this one cause), and the
generic `except Exception as e:` branch after
`_classify_position_exception(e)` returns `"STATION_FAULT"`
(`EXCEPTION={type(e).__name__}`, `MESSAGE={e}`). Field name is
`POSITION=`, matching the pre-existing `GROUP_SLOT_*` events' own field
name for the identical value -- the design review that requested this
event used the word "slot" informally to describe the required field
(exception type, exception message, slot, group), not a literal field
key; `POSITION=` was chosen instead of `SLOT=` for consistency with
Section 79's already-established event vocabulary (a final code review
caught an initial implementation that used `SLOT=` here, inconsistent
with every sibling `GROUP_SLOT_*` event -- corrected before closure, see
below). Format (see `utils/event_format.py`):

```
EVENT_TYPE=GROUP_RUN_ABORTED_STATION_FAULT GROUP=B1 POSITION=3 EXCEPTION=DMMMeasurementLostError MESSAGE=DMM communication lost
```

`_run_one_charge_or_discharge_position()`'s own `run_summary` row AND
`station_state` row are both re-written on the generic-exception path
(`record_execution_state(state=StopReason.STATION_FAULT)` +
`finish_run_summary(stop_reason=StopReason.STATION_FAULT,
result="STATION_FAULT")`) -- overwriting `run_guarded()`'s own earlier
writes (every one of its exception branches already writes
`result="FAIL"`/some `stop_reason` and its own `record_execution_state()`
call before re-raising, per Section 60) so BOTH DB-persisted records
match the orchestration-level classification an operator would see, not
the pre-classification value `run_guarded()` wrote before the exception
ever reached this policy layer. (A final code review caught that the
initial implementation only re-wrote `run_summary` here, leaving
`station_state` stale at `run_guarded()`'s own `FAILED`/
`SAFETY_VIOLATION` value -- corrected before closure, see below.)
`utils/stop_reason.py::StopReason` gained a matching
`STATION_FAULT = "STATION_FAULT"` constant rather than a raw string
literal at each call site.

**Validation timeout methodology (300s/600s):** to exercise this policy
end-to-end without waiting out full-length charge/discharge cycles, B1's
`test_setpoints` override (`config/devices.py::BATTERY_GROUPS["B1"]
["test_setpoints"]`) is the correct, existing seam for a temporary
`charge_timeout_s`/`discharge_timeout_s` reduction -- the same mechanism
already used for B1's real, live 28800s (8h) "VALIDATION ONLY" override
(Section 69). `charge_sequence.py`/`discharge_sequence.py` read
`test_setpoints.get("charge_timeout_s", Settings.CHARGE_TIMEOUT_S)` --
never the global default directly -- so this is a per-group override,
not a production-default change; `Settings.CHARGE_TIMEOUT_S`/
`DISCHARGE_TIMEOUT_S` (7200s/2h) are untouched by it.
`utils/validators.py::validate_group_test_config()`'s Stage 4 validates
any override positive and `<= Settings.MAX_TIMEOUT_OVERRIDE_S` (86400s/
24h) -- 300/600 both pass with wide margin. The one validator that CAN
reject it: `Settings.SYSTEM_MODE == PRODUCTION` rejects ANY override
outright (Section 69's "no timeout shortcuts in production" rule) --
`DEVELOPMENT`/`VALIDATION` mode is therefore not just sufficient but
required for this test; production mode would reject the override
before any hardware is touched. 300s/600s are suitable to validate every
item on the requested list (Group -> ALL orchestration, timeout handling
triggering `NIPXITimeoutError` -> `FAIL` -> continue, independent
per-position `run_summary` rows via `begin_new_run_id(suffix=...)`,
`GROUP_*`/`GROUP_RUN_ABORTED_STATION_FAULT` event generation,
PASS/FAIL/SKIPPED/STATION_FAULT paths, and emergency shutdown between
positions via `run_guarded()`'s unchanged shutdown-then-reraise) -- none
of those behaviors depend on the timeout's actual duration, only on it
eventually firing, which 300s/600s does far faster than the 7200s/28800s
production/B1-live values while remaining well inside every validator's
accepted range.

Tests: `tests/test_group_all_fault_classification.py` (new) -- direct
unit tests for `_classify_position_exception()` against every exception
type named above (including the `DMMMeasurementLostError` ordering
case and an unrecognized `ValueError` defaulting to `STATION_FAULT`),
plus an integration-style harness (scripted fake `sequence_cls`, mirrors
`tests/test_hardware_event_logging.py`'s fake-hardware convention)
exercising `_run_one_charge_or_discharge_position()` end to end for all 8
required scenarios (RelayError/DMMMeasurementLostError/DAQError ->
STATION_FAULT; charge/discharge timeout -> FAIL; Ctrl+C/
OperationCancelledError -> CANCELLED; unknown Exception -> STATION_FAULT;
normal completion -> PASS), plus a `run_summary.result` overwrite check.
`tests/test_battery_presence_precheck.py` gained a
`StationFaultVsConfigGapTests` class for the new `station_fault` field
(DAQ comms failure sets it, no-channel-configured does not, a normal
reading does not, and a comms failure never contributes to `reasons`).
`tests/test_group_all_support.py`/`tests/test_presence_precheck_testpy_
wiring.py`'s existing source-inspection tests were updated for the new
two-break-statement loop shape and the `station_fault`-gate-precedes-
`ok`-gate ordering (both pre-existing tests that pinned the OLD one-break/
one-gate shape were updated, not deleted -- they now assert the new
shape exactly, mirroring how Section 79's own extraction updated these
same two files' prior assertions).

Full suite re-run clean after this refinement: 368/368 passing, no
regressions -- 337 pre-existing (Section 79) + 31 net-new: 22 in the new
`tests/test_group_all_fault_classification.py`, 4 new station_fault
cases in `tests/test_battery_presence_precheck.py`, 2 new station_fault-
note cases in `tests/test_group_all_support.py`'s
`PrintGroupRunSummaryTests`, and 3 new station_fault-gate cases in
`tests/test_presence_precheck_testpy_wiring.py` (that file's and
`test_group_all_support.py`'s existing tests were also updated in place
for the new two-break/two-gate shape, not counted again here since they
are not net-new test methods). Superseded by Section 81's final count
below -- three real gaps found by that review were fixed after this
initial 368/368 pass.

## 81. Milestone XX Final Code Review: Fixes and Disclosed Residual Risks

A dedicated final review of every Milestone XX change (Sections 55-80,
everything since Milestone XIX), focused specifically on Group -> ALL,
`STATION_FAULT`, event logging, the battery presence precheck, the DMM
authoritative-voltage migration, and shutdown logic, run before
formally closing Milestone XX. Six independent passes, one per area,
each explicitly instructed to verify claims against the actual code
rather than trust comments/docstrings, and to check for dead code,
duplicated logic, obsolete compatibility code, temporary/validation-only
code left switched on, and documentation drift.

### Real gaps found and fixed

1. **Monitor Battery never checked `precheck["station_fault"]`
   (`test.py::_run_monitor_battery()`).** Section 80 wired the
   `station_fault` early-return gate into
   `_run_one_charge_or_discharge_position()` (Charge/Discharge Battery)
   but not into `_run_monitor_battery()`, which only checked
   `precheck["ok"]`. Since an unreadable NTC never contributes to
   `reasons` (see Section 76), `ok` could be `True` despite a genuine
   DAQ comms fault on the selected position -- Monitor Battery would have
   silently closed the relay and started `MonitorBatterySequence` against
   confirmed-faulty shared DAQ hardware, never logging `STATION_FAULT` or
   distinguishing the fault from "no NTC configured." Fixed by adding the
   identical `if precheck["station_fault"]:` gate (checked before `ok`,
   same `STATION_FAULT` `record_execution_state`/`finish_run_summary`
   write, same `GROUP_RUN_ABORTED_STATION_FAULT` event) to
   `_run_monitor_battery()`, mirroring the Charge/Discharge path exactly.
   New wiring tests added to `tests/test_presence_precheck_testpy_
   wiring.py::MonitorBatteryWiringTests` (`test_station_fault_gate_
   precedes_the_ok_gate`, `test_station_fault_gate_returns_without_
   constructing_the_sequence`), mirroring the existing
   `ChargeOrDischargeWiringTests` coverage for the same property.
2. **`station_state` (via `record_execution_state()`) was never
   re-written on the generic-exception `STATION_FAULT` reclassification
   path (`test.py::_run_one_charge_or_discharge_position()`'s
   `except Exception as e:` branch).** The sibling
   `precheck["station_fault"]` early-return branch always re-wrote both
   `run_summary` (`finish_run_summary`) AND `station_state`
   (`record_execution_state`) to `STATION_FAULT`; the generic-exception
   branch only re-wrote `run_summary`, leaving `station_state`
   permanently stuck at whatever terminal state `run_guarded()`'s own
   exception branch wrote (`FAILED` for `RelayError`/generic `Exception`,
   `SAFETY_VIOLATION` for `SafetyViolationError`/`DMMMeasurementLostError`,
   `TIMEOUT` for `NIPXITimeoutError`) before re-raising -- an operator
   inspecting `station_state` after a `RelayError`-triggered
   `STATION_FAULT` would see `FAILED`, not `STATION_FAULT`, a real
   traceability inconsistency between the two persisted records for the
   same run. Fixed by adding the matching `record_execution_state(state=
   StopReason.STATION_FAULT)` call to that branch, immediately before its
   existing `finish_run_summary()` call. New test:
   `tests/test_group_all_fault_classification.py::
   RunOnePositionStationFaultIntegrationTests::
   test_station_fault_overwrites_execution_state_too`.
3. **`GROUP_RUN_ABORTED_STATION_FAULT` used `SLOT=` while every sibling
   `GROUP_SLOT_*` event uses `POSITION=` for the identical value** -- an
   undocumented, unintentional naming inconsistency (the original design
   review's brief used "slot" as an informal description of the required
   field, not a literal field-key spec). Fixed: all three call sites
   (`_run_one_charge_or_discharge_position()`'s two branches,
   `_run_monitor_battery()`'s new one) now pass `position=position`,
   matching `GROUP_SLOT_STARTED`/`_FAILED`/`_SKIPPED`/`_COMPLETED`'s own
   field name. Updated the one test that asserted the old `SLOT=` text
   (`tests/test_group_all_fault_classification.py`) and this document's
   own literal example (Section 80, above).

Also fixed, lower-severity documentation-only drift (no behavior
change): three source comments/docstrings (`hardware/sense_router.py`'s
module docstring, `config/devices.py::hardware_for_group()`'s
`sense_channel` comment, `test_control/battery_operation_sequence.py::
BatteryOperationSequence.__init__`'s docstring) still claimed "no group
declares `sense_channel`" / "both None for every operation today" --
stale since B1's live SenseRouter deployment (Section 73), which this
review's DMM-migration pass caught by cross-referencing the claim
against `config/devices.py`'s actual `BATTERY_GROUPS["B1"]` entry. All
three corrected to say "every group except B1."

### Findings reviewed and confirmed NOT gaps (no change made)

- **`DMMMeasurementLostError` classification ordering** -- re-derived
  from first principles (class hierarchy, tuple membership, check order),
  confirmed correctly `STATION_FAULT`, not `FAIL`. `RelayStateVerificationError`/
  `SMUStateVerificationError` correctly caught via their parent classes.
- **Every `STATION_HARDWARE_EXCEPTIONS`/`BATTERY_UNDER_TEST_EXCEPTIONS`
  member has a real, live `raise` site** -- verified by grep, not
  assumed; none are unreachable/dead entries.
- **`EventType.SAFETY_MONITOR_RECOVERED`** is defined but never logged --
  confirmed deliberate (a `SafetyViolationError` is always terminal in
  `run_guarded()`, so nothing ever "recovers" mid-run), not a gap;
  already explicitly documented in the constant's own comment.
- **The "safest shutdown sequence" ordering fix (Section 78: zero
  setpoint before disable, while still enabled)** lives in exactly one
  place (`SMU.emergency_output_off()`), called unchanged by every
  shutdown path (`SafetyMonitor.emergency_stop()`,
  `safe_cancel_shutdown()`, `charge_cycle.py`, `discharge_cycle.py`,
  `hardware_manager.py`) -- confirmed NOT partially applied; the fix
  cannot drift between call sites because there is only one
  implementation.
- **SenseRouter's B1-specific, `MATRIX_NUMATO_201`-bound wiring** is a
  disclosed, reviewed tradeoff (Section 73), not an undisclosed hack --
  confirmed the operational mitigation ("don't run `main.py` while
  sense-routing is active") and the legacy-binding tradeoff are both
  already documented there.
- **`GROUP_RUN_ABORTED_STATION_FAULT`'s field order/format** in this
  document's own literal example was independently re-verified against
  the actual `format_event(...)` call sites and matches exactly (once
  corrected per fix #3 above).

### Disclosed residual risks (not fixed this pass -- pre-existing, out of
this refinement's scope, tracked for a future milestone)

- **`battery_and_ntc_presence_precheck()`'s "never raises" contract is
  narrower than documented.** It wraps its own DMM read in
  `except Exception`, but calls `ntc_group_snapshot()` with no
  surrounding try/except, relying entirely on that function's internal
  `except DAQError`. `hardware/daq.py` only catches
  `nidaqmx.errors.DaqError` when wrapping into `DAQError` -- a different,
  unanticipated exception type from the DAQ read (or from
  `classify_ntc_presence()`/a config lookup) would propagate uncaught
  through both modules and `test.py`'s call sites, contradicting the
  "never raises" docstring. Pre-existing since `ntc_snapshot.py` was
  first extracted (not introduced by Section 80's `station_fault`
  addition) -- narrower in scope than this review, flagged for the next
  milestone rather than widened here without a dedicated review of what
  "catch everything" would mask.
- **`MonitorBatterySequence`'s own DMM read has no bounded-retry
  handling**, unlike `ChargeSequence`/`DischargeSequence`'s
  `DMM_MEASUREMENT_MAX_CONSECUTIVE_FAILURES`-bounded retry (Section 60).
  A transient DMM comms glitch during Monitor Battery propagates as an
  unhandled exception rather than degrading gracefully. Pre-dates this
  review; Monitor Battery's read-only nature (no EOC/EOD decision, no
  safety-critical action resting on a single sample) makes this lower
  urgency than it would be for Charge/Discharge, but it is a real,
  disclosed inconsistency.
- **Structural duplication between `_run_charge_or_discharge()` and
  `_run_charge_or_discharge_all_positions()`.** Both independently
  construct `CancellationToken`/install the SIGINT handler/construct
  `HardwareManager`/call `connect_all()`/open storage/construct the
  sense-router gate/run an identical `finally` teardown -- roughly 55
  lines, currently byte-identical apart from the `owner=` string. Not a
  bug today (nothing has drifted), but a future teardown fix applied to
  one path and missed in the other is a real risk this shape invites.
  Recommended as a future extraction (a shared `_group_hardware_session()`
  context manager), not undertaken this pass -- a non-trivial refactor
  of working, tested code is out of scope for a pre-closure review that
  found no correctness bug here.

### Test suite after this review's fixes

`tests/test_presence_precheck_testpy_wiring.py` gained 2 new
`MonitorBatteryWiringTests` cases (station_fault gate precedes the ok
gate; station_fault gate returns before sequence construction).
`tests/test_group_all_fault_classification.py` gained 1 new case
(`station_state` overwrite) and 1 existing assertion was updated
(`SLOT=1` -> `POSITION=1`). Full suite: **371/371 passing**, no
regressions (368 from Section 80 + 3 net-new).

### Milestone XX final readiness assessment

All three real gaps found were safety/traceability-relevant but narrow
(a missing gate on one of two pre-test-check call sites; a stale DB row
in an append-only trace table after an already-correct primary-record
fix; an inconsistent log field name) -- none reflect a systemic design
flaw, and all three are now fixed and test-covered. The disclosed
residual risks are pre-existing, narrower in scope than this review, and
already tracked rather than newly discovered blockers. **Milestone XX is
recommended for formal closure at ~93% readiness** for its stated scope
(single position B1, single battery type HUB, Charge/Discharge
independently) -- up from Section 80's ~92%, reflecting that this
review's gaps were found and closed BEFORE closure rather than
discovered afterward, which is exactly what a pre-closure review is for.
The disclosed residual risks (precheck exception-contract breadth,
Monitor Battery's unbounded DMM read, and the two orchestration
functions' structural duplication) do not block closure -- none is a
regression introduced by Milestone XX, none blocks the milestone's
stated single-position/single-battery-type scope, and all three are
explicitly carried forward to the next milestone rather than silently
dropped.

## 82. Safety Fault Lifecycle (CURRENT IMPLEMENTATION)

Closes a real gap disclosed nowhere above: a failed shutdown-verification
call (`emergency_output_off()`/`verify_output_disabled()`/
`force_output_off_and_verify()` returning `False`, or a relay
`open_all()`/`verify_all(0)` failure) was previously only logged
(CRITICAL) at every one of its call sites -- the calling sequence still
returned/continued normally, so "PMU may still be sourcing/sinking
current" never actually stopped anything. This section documents the fix:
every such failure is now escalated to a SAFETY FAULT, persisted, shown to
the operator, and (where a run is in progress) turned into a
STATION_FAULT via the *existing* Group -> ALL Fault Classification Policy
(Section 80) -- no new fault-classification system was introduced.

### Three trigger points, one shared implementation

All three call into `utils/safety_fault.py` (`report_safety_fault()` /
`display_safety_fault_screen()` / `acknowledge_safety_fault()`) -- one
persistence/display implementation, reused rather than duplicated:

1. **In-run escalation** (`test_control/charge_sequence.py::ChargeSequence.run()`,
   `test_control/discharge_sequence.py::DischargeSequence.run()`) -- at
   the exact point that used to just log CRITICAL and fall through to
   `self.relay.open(relay_address)` / `return True`. Now: force all
   relays open (`self.relay.open_all()` -- mirrors
   `SafetyMonitor.emergency_stop()`'s "isolate regardless of SMU outcome"
   ordering, Section 24/60), report + display + block on operator
   acknowledgement, THEN raise `utils.errors.SMUStateVerificationError`
   (an **existing** `SMUError` subclass, previously used only for
   config-readback mismatches in `_verify_config_readback()`). Because
   `SMUError` is already a member of `STATION_HARDWARE_EXCEPTIONS`
   (Section 80), `test.py::_classify_position_exception()` classifies
   this `STATION_FAULT` with zero changes to that policy, and Group ->
   ALL's existing break-on-`STATION_FAULT` loop
   (`_run_charge_or_discharge_all_positions()`) aborts remaining
   positions unchanged.

2. **Startup Safety Sweep** (`test_control/safety_sweep.py::
   run_startup_safety_sweep()`, called once from `test.py::main()`,
   between Configuration Validation and the Main Menu). Connects,
   force-safes, verifies, and disconnects **every** configured SMU
   (`config/devices.py::SMU_ASSIGNMENTS`) and **every** configured Numato
   relay matrix (`NUMATO_RELAY_MATRIX_CONFIGS`) -- broader than
   `HardwareManager.connect_all()`, which only ever touches the one
   SMU/relay pair resolved for whichever group is about to run. Respects
   `config/system_mode.py` exactly like `connect_all()` already does: a
   device that simply fails to **connect** is tolerated per SYSTEM_MODE
   (logged, sweep continues -- this is what keeps a hardware-free
   DEVELOPMENT laptop able to start at all), but a device that DID
   connect and failed its safety verification is **always** fatal,
   raising `SafetyFaultBlocked` (after the operator acknowledges the
   SAFETY FAULT screen), which `main()` catches and calls `sys.exit(1)`
   on -- the Main Menu is never shown.

3. **Post-Workflow Safety Sweep** -- folded directly into
   `test_control/hardware_manager.py::HardwareManager.disconnect_all()`,
   the universal teardown point every real hardware workflow already
   calls before returning to the Main Menu. Deliberately does **not**
   re-run `emergency_output_off()`/`open_all()` a second time (that would
   double an already-bounded-retry sequence and duplicate log lines) --
   it adds the report/display/acknowledge call at the two failure
   branches `disconnect_all()` already had (SMU verification failed;
   relay `open_all()` raised), using the SAME `utils/safety_fault.py`
   primitives as the other two trigger points. `HardwareManager`
   deliberately has no `storage` reference (same storage-free layering
   boundary as `hardware/smu.py`/`safety_monitor.py`, Section 41) --
   `report_safety_fault()`/`acknowledge_safety_fault()` tolerate
   `storage=None` and still persist to `raw_hardware_log`, which never
   depends on an open `DataStorage` session (Section 79).

### Console SAFETY FAULT screen

`utils/safety_fault.py::display_safety_fault_screen()` -- pure CLI (no
GUI framework exists in this project), mirrors the existing `"=" * 60`
rule/banner idiom already used throughout `test.py` (the app startup
banner, `run_section()`, the existing STATION FAULT summary in
`_print_group_run_summary()`) and the existing `input()`-then-swallow-
`KeyboardInterrupt`/`EOFError` blocking idiom already used everywhere
else (`_pause_before_main_menu()`) -- no new banner style or input-gating
pattern was introduced:

```
============================================================
                    SAFETY FAULT
============================================================

SMU state:
    UNKNOWN

Relay state:
    VERIFIED OPEN

Reason:
    <reason text>

Physically inspect the station.

Press ENTER to acknowledge...
============================================================
```

### Persistence -- no schema change

Reuses the existing `EventType` vocabulary (`utils/event_format.py`) --
two new constants, `SAFETY_FAULT_RAISED`/`SAFETY_FAULT_ACKNOWLEDGED` --
and the existing `event_log`/`raw_hardware_log` tables/writers verbatim;
no migration, no new table:

- **`event_log`** (via `DataStorage.log_event()`, when a `storage` is
  available) -- `source="SAFETY"`, `level="CRITICAL"` (RAISED) /
  `"INFO"` (ACKNOWLEDGED), `message` built by the existing
  `format_event()` helper carrying `fault_id`, `device_name`,
  `device_type`, `position`, `source_method`, `context`,
  `verification_result`, `reason` (RAISED) or `acknowledges_fault_id`
  (ACKNOWLEDGED) as flat `KEY=value` text.
- **`raw_hardware_log`** (via `RawHardwareLogWriter`, always -- see
  Section 79's "independent of any open DataStorage session" design,
  which is exactly why this table, not `event_log`, is the one guaranteed
  to have a row even for a Startup Safety Sweep failure that happens
  before any `DataStorage` is ever opened): `device_type`/`device_name`
  set to the actual faulting device; `command="safety_fault_raised"` /
  `"operator_acknowledged_safety_fault"`; `success=0` (RAISED) / `1`
  (ACKNOWLEDGED); **`error_type` carries the exact
  `OutputVerificationResult` value** (see below -- this is the
  highest-value single field this change adds); `additional_metadata`
  (free JSON, already existed, never required a migration) carries
  `fault_id`, `context`, `source_method`, and `linked_event_log_id` (the
  `event_log` row's own auto-increment id, when one was written) --
  correlating the two tables' rows for the SAME fault without a new
  foreign-key column. `acknowledges_fault_id` in the ACKNOWLEDGED row's
  `additional_metadata` correlates it back to its RAISED row's
  `fault_id`, generated once by `utils.safety_fault.new_fault_id()`
  (a process-unique label, not a database id -- so acknowledgement never
  needs a read-back round trip to know what to correlate against).

### OutputVerificationResult -- no longer discarded

`hardware/smu.py::OutputVerificationResult` (`DISABLED` / `STILL_ENABLED`
/ `VERIFICATION_COMM_FAILURE`, Section 74) already existed inside
`emergency_output_off()`'s retry loop, but was previously discarded after
being folded into one CRITICAL log line -- never reaching any persisted
record. It is now preserved end to end into `raw_hardware_log.error_type`
via a **caller-side, zero-signature-change** technique:
`emergency_output_off()`'s own `on_event` callback already emits the
exact string `"output disabled verification result: <value> ..."` (see
its docstring) -- `utils.safety_fault.extract_verification_result()`
parses that documented, stable message format. This deliberately avoids
adding a new keyword parameter to `emergency_output_off()` (which would
have required updating every scripted fake SMU across ~8 existing test
files that construct `ChargeSequence`/`DischargeSequence` with a
narrower fake) and avoids giving `hardware/smu.py` any new persistence-
layer knowledge (it still has zero awareness of `storage`/`raw_hardware_
log`, per its module docstring's storage-free layering boundary).

Meaning of the three values, for incident investigation:

- **`DISABLED`** -- output verified OFF. No fault; nothing is persisted
  for this call.
- **`STILL_ENABLED`** -- the instrument's own readback confirms output is
  still electrically enabled. A real, physical fact: the PMU may still be
  actively sourcing/sinking current. This is the single most important
  distinction for a battery-fire investigation -- it means the output
  stage was genuinely still live at the moment shutdown was attempted,
  not merely unconfirmed.
- **`VERIFICATION_COMM_FAILURE`** -- the readback query itself failed
  (a communication problem, unrelated to whether the preceding
  `output_disable()` command actually succeeded). Per "unknown state =
  unsafe state" (Section 12), this is treated identically to
  `STILL_ENABLED` for the safety DECISION (both escalate), but the two
  are never collapsed into one generic "verification failed" in the
  persisted record -- a communication fault points an investigator at the
  instrument link/driver, not at the output stage itself.

### Operator acknowledgement flow

1. A shutdown-verification failure is detected (any of the three trigger
   points above).
2. All relays are forced open (best effort -- the failure is reported
   either way, and the actually-achieved relay state, "VERIFIED OPEN" or
   "UNVERIFIED", is what gets displayed, never assumed).
3. `report_safety_fault()` persists the SAFETY_FAULT_RAISED record to
   both tables and returns a `fault_id`.
4. `display_safety_fault_screen()` shows the SAFETY FAULT screen and
   blocks on `input()` until the operator presses ENTER (or the process
   receives EOF/Ctrl+C, both of which resolve the block rather than
   hanging -- the same idiom `_pause_before_main_menu()` already uses).
5. `acknowledge_safety_fault()` persists the correlated
   SAFETY_FAULT_ACKNOWLEDGED record.
6. Only THEN does the trigger point raise/exit -- for the in-run case,
   `SMUStateVerificationError` propagates into the existing STATION_FAULT
   machinery (Group -> ALL aborts remaining positions); for the Startup
   Safety Sweep, `SafetyFaultBlocked` propagates into `main()`, which
   exits before the Main Menu is ever shown.

**Known, disclosed limitation** (deliberate scope decision, not an
oversight): the Post-Workflow Safety Sweep case (`disconnect_all()`)
blocks the OPERATOR immediately and unmissably at step 4 above, but once
acknowledged, control still returns to the Main Menu exactly as it did
before this change -- there is no persistent "station is in SAFETY_FAULT,
disable the menu" flag carried forward into the next menu selection. Every
individual workflow function's own teardown already wraps
`disconnect_all()` in a broad `except Exception:` (to keep one device's
shutdown failure from preventing another's), so raising out of
`disconnect_all()` itself would only be swallowed at each of those ~5
call sites, not actually block anything further. Implementing a durable
"station blocked until restart" flag threaded through `test.py::main()`'s
menu loop was judged a materially larger change than this pass's scope
(Change 3 specifically) and is flagged here as a follow-up, not silently
left unmentioned.

### Test suite after this change

New: `tests/test_safety_fault.py` (18 cases -- `extract_verification_result()`,
`report_safety_fault()`/`acknowledge_safety_fault()` persistence to both
tables, the `storage=None` path, the console screen), `tests/
test_shutdown_verification_escalation.py` (9 cases -- ChargeSequence/
DischargeSequence escalation, relay-forced-open-first ordering, fault_id
correlation, `STILL_ENABLED` vs `VERIFICATION_COMM_FAILURE` distinction),
`tests/test_startup_safety_sweep.py` (7 cases), `tests/
test_post_workflow_safety_sweep.py` (3 source-presence cases, mirroring
Section 68's established convention for this same hard-to-harness
method), plus 3 new cases in `tests/test_hardware_audit_proxy.py`
(SENSE_ROUTER position-attribution fix, Change 8) and 2 new cases in
`tests/test_group_all_fault_classification.py` (`SMUStateVerificationError`
classification + end-to-end Group -> ALL abort). Full suite: **484/484
passing**, no regressions.

### SENSE_ROUTER Position Attribution Fix (Change 8)

A pre-existing, previously undisclosed traceability bug, fixed alongside
the above: `hardware/audit_proxy.py::_extract_position()` recovers a
battery position from any of `channel`/`relay_address`/`position`-named
parameters (Section 79) as a best-effort convenience. `hardware/
sense_router.py::ConfigDrivenSenseRouter.connect(channel)`/
`disconnect(channel)` takes a **logical `SENSE_ROUTING` channel number**
(Section 72/73) -- not a battery position -- but happens to share the
parameter name `channel`, so every sense-routing call was being recorded
into `raw_hardware_log.position` as if it were a battery position.
Fixed at the one shared interception point
(`instrument_hardware_instance()`) rather than renaming SenseRouter's
parameter (which would not stop a FUTURE non-position `channel`-named
parameter from being misread the same way): a `_NON_POSITION_DEVICE_TYPES
= frozenset({"SENSE_ROUTER"})` set gates `_extract_position()`, so any
call instrumented with `device_type="SENSE_ROUTER"` always logs
`position=None`, while every other device type's identical
`channel`-named argument is extracted exactly as before.

## 83. Station Identity, Global Run Sequence, Telemetry/Index Database Split, Monthly Rotation (CURRENT IMPLEMENTATION)

Implements Phases A/B/C of the multi-rack-deployment groundwork reviewed
in the database-architecture discussion: station identity, a permanent
global run counter, splitting the single database file into a permanent
index database and a rotating monthly telemetry database, and the
rotation-gate logic that decides when the telemetry file may change.

### Station Identity (Phase A Item 1)

`config/devices.py::STATION_INFO` -- a single flat dict identifying the
PHYSICAL RACK this configuration describes:

```python
STATION_INFO = {
    "station_id":   "RACK01",
    "station_name": "FIN-RACK01",
    "location":     "Finland - Line 1",
}
```

**Station identity is NOT PC identity.** `hostname`/`ip_address` are
deliberately absent from this dict and are never persisted as identity --
a PC can be swapped without changing which rack it controls, and vice
versa. Any future diagnostic that wants the PC's hostname/IP should
resolve it live (`socket.gethostname()`) and log it alongside
`STATION_INFO`, never merge it into this dict.

Placed in `config/devices.py`, not a new `station_identity.py` module --
revising the earlier review's recommendation: `devices.py` is already
"what does this physical rack contain" (`PXI_SLOTS`, `SMU_ASSIGNMENTS`,
`BATTERY_GROUPS`, ...); station identity ("which rack is this") is the
same category of fact, not a different concern, and a new module would
have added a file for one flat dict with no behavior. One line of that
file's module docstring was updated to mention it also carries station
identity.

### Global Run Sequence (Phase A Items 2-4)

`run_sequence` -- a new, permanent, single-row counter table in the index
database (never the rotating telemetry database):

```sql
CREATE TABLE IF NOT EXISTS run_sequence (
    id         INTEGER PRIMARY KEY CHECK (id = 1),
    next_value INTEGER NOT NULL
);
```

`DataStorage._allocate_sequence_number()` allocates transaction-safely
(`BEGIN IMMEDIATE` / `SELECT` / `UPDATE` / `COMMIT`, rolling back on any
`sqlite3.Error`) and is the only writer. Because `run_sequence` lives in
the index database:

- **Never resets automatically** -- an ordinary committed row, never
  reinitialized by `DataStorage.open()` beyond `INSERT OR IGNORE ...
  VALUES (1, 1)` (a no-op once the row exists).
- **Survives monthly rotation** -- rotation only ever changes which
  *telemetry* file is open; the index database, and therefore
  `run_sequence`, is untouched.
- **Survives application restart** -- an ordinary SQLite commit, same
  durability guarantee every other table already relies on.

`run_summary` gained four new columns (via the existing
`_migrate_add_missing_columns()` mechanism, `_RUN_SUMMARY_MIGRATION_COLUMNS`
-- no new migration framework):

```
sequence_number INTEGER   -- this run's allocated global sequence number
station_id      TEXT      -- STATION_INFO["station_id"] at the time of the run
station_name    TEXT      -- STATION_INFO["station_name"] at the time of the run
telemetry_db    TEXT      -- exact telemetry filename this run's data lives in
```

All four are populated by `DataStorage.start_run_summary()` itself,
unconditionally, from `self._sequence_number`/`config.devices.STATION_INFO`/
`self._telemetry_db_name` -- **never** read from a caller's `**fields**`, so
no caller anywhere in the codebase can accidentally (or deliberately)
override them. This is also why zero of `start_run_summary()`'s ~5 call
sites across `test.py`/`test_control/storage_session.py` needed to change.

**Run ID format** -- `RACK01-00000001` (station_id + 8-digit
zero-padded sequence number). Deliberately **no timestamp component** --
`run_summary.start_time`/`end_time` already record when a run happened;
repeating it in the id would be redundant, not additive. Uniqueness comes
entirely from the sequence allocator, which is why `begin_new_run_id()`
(used by Group -> ALL to give each position its own row) no longer takes
a `suffix` parameter -- the previous timestamp-based id needed one to
disambiguate two positions started within the same wall-clock second; a
freshly-allocated sequence number is unique by construction on every
call, so nothing is left to disambiguate.

### Backfill (Phase A Item 4)

`scripts/backfill_run_sequence.py` -- a manual, one-time script (never run
automatically at startup or from `DataStorage.open()`):

- Assigns `sequence_number` to every pre-existing `run_summary` row with
  `sequence_number IS NULL`, in `id` order (insertion order), starting
  from `MAX(sequence_number)` + 1 (so re-running after a partial pass, or
  running against a database that already has some numbered rows, never
  reassigns or collides).
- Seeds/updates `run_sequence.next_value` to one past the highest
  `sequence_number` now present.
- Idempotent -- rows that already have a `sequence_number` are left
  untouched; running it twice in a row is a safe no-op.
- `--dry-run` reports what would change (including whether `run_sequence`
  would be created) without writing anything.
- `--migrate-legacy-file` renames the pre-split, per-mode single-file
  database (`nipxi_dev.db`/`nipxi_validation.db`/`nipxi.db`) into place as
  the new index database, if the index database doesn't exist yet and a
  legacy file does -- without this flag, a missing index database with a
  legacy file present is left alone and the script prints instructions
  instead of guessing.
- `station_id`/`station_name`/`telemetry_db` are deliberately left `NULL`
  for backfilled rows -- that data does not exist for runs recorded before
  this feature existed, and is never fabricated.

### Telemetry / Index Database Split (Phase B)

`data/storage.py::DataStorage` now manages TWO SQLite connections instead
of one:

| Connection | File | Tables |
|---|---|---|
| `self._db_index` | `nipxi_index.db` (permanent) | `run_summary`, `station_state`, `run_sequence` |
| `self._db` | `nipxi_<YYYY>_<MM>.db` (rotates monthly) | `measurements`, `event_log`, `raw_hardware_log` |

`event_log` was placed in the telemetry database (not explicitly listed
as "stays permanent") -- both because it is volume-wise closer to
telemetry (one row per meaningful transition, not one row per run) and
because the monthly-rotation policy (below) guarantees a run's `event_log`
rows can never span two telemetry files, eliminating the cross-boundary
concern `docs/DATABASE_ROADMAP.md` Section 5.1 originally raised about it.

Routing is entirely internal to `DataStorage` -- **every external caller
is completely unchanged**: `record_measurement()`/`log_event()`/
`record()`/`query()`/`get_measurements()`/`get_recent_events()`/
`get_first_measurement()` route to `self._db`; `record_execution_state()`/
`get_last_execution_state()`/`start_run_summary()`/`finish_run_summary()`/
`get_run_summary()`/`get_last_run_summary()`/`list_run_summaries()` route
to `self._db_index`. No call site anywhere in `test.py`/`test_control/*`
needed to change -- see `tests/test_run_sequence.py::
DualDatabaseRoutingTests::test_public_read_write_methods_are_unchanged_no_call_site_refactoring_needed`.

`data/raw_hardware_log.py::RawHardwareLogWriter` connects to the SAME
telemetry file `DataStorage` uses (via the identical
`data/rotation.py::telemetry_database_file()` resolver) instead of a
`Settings.DATABASE_FILE` constant, which no longer exists on real
`Settings` -- see "Path Resolution" below.

### Path Resolution (`data/rotation.py`)

```python
def telemetry_database_file(settings, dt=None) -> str:
    override = getattr(settings, "DATABASE_FILE", None)
    if override is not None:
        return override
    dt = dt or datetime.now()
    return os.path.join(settings.DATA_DIR, f"nipxi_{dt:%Y_%m}.db")

def index_database_file(settings) -> str:
    override = getattr(settings, "INDEX_DATABASE_FILE", None)
    if override is not None:
        return override
    return os.path.join(settings.DATA_DIR, "nipxi_index.db")
```

Both resolve `DATA_DIR` **live** (a plain attribute lookup at call time),
never a value frozen at class-definition time like the old `DATABASE_FILE`
was -- this is what lets a test monkeypatch `Settings.DATA_DIR` at runtime
(several existing tests already do this) and have both database paths
follow it automatically, with no separate patch needed for a second frozen
constant. Both also honor an explicit override attribute (`DATABASE_FILE`/
`INDEX_DATABASE_FILE`) for single-fixed-file test fakes and legacy
overrides -- real `config.settings.Settings` defines neither, so real
callers always get the computed path.

### Monthly Rotation (Phase C)

**Rotation never hot-swaps a live connection.** `DataStorage`/
`HardwareManager`/`RawHardwareLogWriter` are already constructed fresh per
workflow (confirmed: never a long-lived singleton anywhere in the
codebase), and `telemetry_database_file()` is resolved exactly ONCE, at
`DataStorage.open()`, and never re-read for that instance's life. This is
what makes "never split a group across databases" true **by construction**,
with no extra guard needed anywhere in the sampling/event-logging code
paths:

> Group starts Jan 31, finishes Feb 1 -> the entire group's telemetry
> stays in `nipxi_2026_01.db`, because the `DataStorage` instance that
> opened on Jan 31 keeps using the connection it opened, regardless of how
> long the group runs or how many months the wall clock crosses.

`data/rotation.py::should_rotate()` is the pure decision function:

```python
def should_rotate(*, current_telemetry_month, now_month,
                   group_finished, sequence_running, scheduler_idle) -> bool:
    if current_telemetry_month == now_month:
        return False
    return group_finished and not sequence_running and scheduler_idle
```

Rotation may occur only when the calendar month has actually changed
AND a group has completely finished AND no `BatteryOperationSequence` is
running AND the scheduler is idle. **No scheduler exists in this codebase
yet** (confirmed: zero hits for "scheduler" anywhere in source; `test.py`'s
`while True:` menu loop, blocking on operator `input()` every iteration,
is the only orchestration that exists). Integrated at the one real idle
checkpoint that exists today -- `test.py::_dispatch_menu_choice()`, right
after a workflow completes and before `_pause_before_main_menu()` -- where
`group_finished`/`sequence_running`/`scheduler_idle` are trivially
true/false by construction (the workflow that just returned IS the group
finishing; nothing else runs between menu actions). `should_rotate()` is
written to also serve a future real scheduler's idle tick unchanged.

`test.py::_check_telemetry_rotation()` tracks the last-seen telemetry
month in a module-level variable, purely for operator-visible logging of
the transition -- it does not, and does not need to, close or reopen
anything: the next workflow's `DataStorage.open()` already resolves
whatever month it is at that moment, on its own.

### telemetry_db Lookup Strategy

`run_summary.telemetry_db` records the exact filename (e.g.
`"nipxi_2026_01.db"`, not a full path) a run's `measurements`/`event_log`
rows actually live in. This is the deliberate alternative to inferring
database location from a run's timestamp:

```
run_id = RACK01-00014572
    -> look up run_summary.telemetry_db  ->  "nipxi_2026_01.db"
    -> open exactly that file for telemetry
```

`test.py`'s Database Tools "Latest Event Log"/"Latest Measurements" views
implement this directly (`_open_run_telemetry_db()`): if the requested
run's `telemetry_db` matches the currently-open telemetry connection's own
file, the existing `DataStorage` read methods are used unchanged;
otherwise the specific historical file is opened read-only and queried
directly. Verified end to end (a run recorded under a mocked January date,
then looked up from a real "now" in a different month) -- see
`tests/test_rotation.py::MonthBoundaryGroupTests` for the underlying
mechanism and the ad hoc smoke test run during this implementation.

### Future Multi-Rack Compatibility

- `run_id`/`sequence_number` are unique **within one rack's history
  only** -- each rack has its own index database and therefore its own
  independent `run_sequence` counter. `(station_id, sequence_number)`
  together, not `sequence_number` alone, is the cross-rack unique key once
  index databases are ever merged centrally (see the prior multi-rack
  database-architecture review) -- any future central-sync job must key on
  the pair, never the bare sequence number.
- Telemetry filenames (`nipxi_2026_01.db`) have no station component --
  safe today because each rack has its own `DATA_DIR` (one machine per
  rack). If racks ever share network storage, this needs a station
  subdirectory or filename prefix; not needed for the current one-rack
  deployment.
- `STATION_INFO` being a plain `config/devices.py` dict (not a database
  row) means every rack ships its own copy of this file with its own
  values -- there is nothing to synchronize or migrate for this piece
  specifically.

### Migration / Compatibility with Existing Data

No historical row is moved, copied, or transformed. The pre-split,
single-file database (`nipxi_dev.db`/`nipxi_validation.db`/`nipxi.db`,
selected by `SYSTEM_MODE`) becomes the index database going forward --
either renamed via `scripts/backfill_run_sequence.py --migrate-legacy-file`
or left in place if an operator prefers to rename it manually -- and simply
stops receiving new `measurements`/`event_log`/`raw_hardware_log` rows,
which move to the first new monthly telemetry file from the migration date
forward. Its old telemetry rows stay exactly where they are, historically
mixed in with the index tables in that one legacy file -- a documented,
permanent, low-risk artifact of the migration point for a single-rack
deployment, not something requiring cleanup. `DataStorage.open()`'s
existing additive migration (`_migrate_add_missing_columns()`) brings any
pre-existing `run_summary`/`station_state` table up to the current schema
on first open, exactly as it already did for every prior schema addition --
confirmed against a hand-built legacy-shaped table in
`tests/test_run_sequence.py::RunSummaryExtensionTests::
test_run_summary_migration_adds_new_columns_to_a_legacy_index_database`.

### Test Suite

New: `tests/test_station_info.py` (5 cases), `tests/test_run_sequence.py`
(15 cases -- allocation, persistence across restart/rotation, run_summary
extension, migration of a legacy schema, dual-database routing, and a
direct proof that no external call site needed to change),
`tests/test_rotation.py` (16 cases -- path resolution, the
`should_rotate()` decision matrix, month-boundary group safety via a
mocked clock, and the `test.py` dispatch-checkpoint integration),
`tests/test_backfill_run_sequence.py` (8 cases -- ordering, idempotency,
dry-run, legacy-file migration). Updated: `tests/test_group_all_support.py`
and `tests/test_storage_session.py` (both had a source/call-shape
assertion pinned to the old `begin_new_run_id(suffix=...)` signature),
`tests/test_testpy_extraction_parity.py` (its `setUp()`/`tearDown()`
assumed `Settings.DATABASE_FILE` always exists to save/restore -- fixed to
use `getattr`/`delattr` since it no longer does on real `Settings`). Full
suite: **527/527 passing**, no regressions.

## 84. Forensic Export (CURRENT IMPLEMENTATION)

`python scripts/export_run.py <run_id>` produces one self-contained JSON
(or JSON.gz) artifact for a single run, designed to be uploaded directly
to an AI system (Claude, Copilot, or a future forensic tool) for incident
investigation -- see the database-architecture and AI-usability reviews
this implements. Read-only, zero side effects, and every interpretive
field is a deterministic rollup of stored data -- nothing in the artifact
is AI-generated, inferred, or scored.

### AI-oriented design rationale

The stated goal was "an AI should understand what happened within seconds
without reconstructing relationships across multiple sections." Three
design choices follow directly from that:

1. **Pre-correlated, not raw.** `SAFETY_FAULT_RAISED`/`ACKNOWLEDGED`
   events are joined by `fault_id` into one `safety.fault_timeline` entry
   per fault -- the AI is never asked to match two lists itself. Same for
   `timeline`, which merges `event_log` + `station_state` transitions
   into one chronologically-sorted list instead of leaving three
   differently-shaped, differently-timestamped tables for the reader to
   interleave.
2. **Interpretation kept separate from, but traceable to, raw fact.**
   `incident_summary` (the 30-second digest) and `forensic_findings` (the
   deterministic confidence/communication-failure mapping) are both
   generated by fixed Python logic from `safety`/`run_summary` -- never
   duplicated derivation logic, never a second source of truth for the
   same fact.
3. **Never let "unavailable" collapse into "confirmed clean."** Every
   telemetry-dependent section (`safety`, `measurements`,
   `raw_hardware_log`) uses `available: false` + an explicit `reason`
   when the telemetry database can't be reached -- fault counts become
   `None` (unknown), never `0` (which would falsely read as "no fault
   occurred"). This matters specifically because `event_log` -- the only
   source of safety-fault detail -- lives in the *telemetry* database
   (Section 83), not the always-available index database.

### Read-only export path

`DataStorage.open_for_forensic_export(settings, run_id)` (classmethod) is
the one new entry point everything else builds on:

- Opens the index database via `sqlite3`'s `file:...?mode=ro` URI --
  **never allocates a `run_sequence` value, never runs `CREATE TABLE`/
  migration, never creates a CSV directory.** Both properties are
  verified directly (`tests/test_export_run.py::ReadOnlyExportPathTests`)
  by checking `run_sequence.next_value` and the CSV directory's existence
  are unchanged after an export.
- Looks up `run_id` via the *existing* `get_run_summary()` -- reused
  verbatim, no new query logic.
- Resolves telemetry **only** via the looked-up `run_summary.telemetry_db`
  column (never inferred from a timestamp, never guessed at a filename)
  and opens that exact file, also read-only. If `telemetry_db` is `NULL`
  (a pre-Phase-B legacy run) or the named file no longer exists, returns
  the instance anyway with `self.telemetry_unavailable_reason` set and
  `self._db` left `None` -- every index-database-backed section (
  `run_summary`, `execution_state`, and the parts of `incident_summary`
  sourced from them) is still exported in full; only the telemetry-
  dependent sections degrade, explicitly.
- Returns `(None, "reason")` only when `run_id` itself can't be found at
  all (or the index database doesn't exist) -- there is genuinely nothing
  to export in that case, unlike the partial-telemetry case above.

Two new read methods were added to `DataStorage`, and one existing method
extended, all reused directly by the exporter with no duplicated SQL:

- `get_station_state_for_run(run_id)` -- new. `get_last_execution_state()`
  deliberately reads *across* every run_id (by design, for "what did the
  station last do"); a forensic export needs exactly one run's own
  transitions.
- `get_raw_hardware_log(run_id)` -- new. `DataStorage` never *writes* this
  table (`RawHardwareLogWriter` owns that via its own connection -- see
  Section 41/79), but it is a normal table in the telemetry file
  `DataStorage` already has open, so reading it needed no new connection,
  only a new query method.
- `get_recent_events(limit=None)` -- extended (previously always applied
  a `LIMIT`, defaulting to 20). `limit=None` returns the complete event
  narrative for a run. Every existing caller passes an explicit int and
  is unaffected.

### Section-by-section structure

Top-level key order (json.dump() preserves dict insertion order --
`sort_keys=True` is never used, that would alphabetize and destroy this):

```
metadata → incident_summary → timeline → safety → forensic_findings →
critical_events → run_summary → execution_state → event_log →
measurements → raw_hardware_log
```

- **`metadata`** -- `export_version`, `exported_at`, `run_id`,
  `telemetry_db`, `telemetry_available`/`telemetry_unavailable_reason`,
  `generator`, `flags`, `sections_included`, and a fixed `description`
  string explaining the artifact's own structure to a reader (human or
  AI) that has never seen this schema before.
- **`incident_summary`** -- the 30-second digest: `result`,
  `stop_reason`, `duration_s`, `final_execution_state` (the run's last
  `station_state.state` -- an `ACTIVE` final state that never reached a
  terminal state is itself a red flag), `safety_fault_count`,
  `acknowledged_fault_count`, `operator_acknowledged`,
  `testing_continued_after_fault`, `primary_failure_mode`,
  `primary_device`, `additional_fault_count`, `root_cause_caveat`, and a
  template-generated `narrative` sentence. Uses **`primary_failure_mode`**,
  not "root cause" -- `verification_result` describes the failure mode
  observed (the SMU readback's own report), not a diagnosis of the
  underlying physical cause; `root_cause_caveat` states this explicitly
  whenever a fault exists, and no field anywhere in the export uses the
  term "root cause".
- **`timeline`** -- `event_log` + `station_state` transitions merged and
  sorted by timestamp; each entry is `{timestamp, source, event, detail,
  severity}`. Deliberately excludes `raw_hardware_log` (too high-volume,
  and its safety-relevant rows are already represented via `event_log`'s
  `SAFETY_FAULT_RAISED` entries).
- **`safety`** -- `fault_timeline`, each entry pre-joining a
  `SAFETY_FAULT_RAISED` event with its `SAFETY_FAULT_ACKNOWLEDGED`
  counterpart (matched by `fault_id`) and carrying `device_name`/
  `device_type`/`position`/`context`/`source_method`/`reason`/
  `verification_result`/`verification_result_meaning`.
- **`forensic_findings`** -- one entry per fault, the deterministic
  interpretation layer: `physical_state_confidence`/`communication_failure`
  looked up from a **fixed table**
  (`utils/safety_fault.py::FORENSIC_FINDINGS_BY_VERIFICATION_RESULT`),
  never computed. `still_enabled` → `HIGH` confidence, `communication_
  failure=false`; `verification_comm_failure` → **`UNKNOWN`** confidence
  (never `"LOW"` -- see "Verification Result Representation" below),
  `communication_failure=true`.
- **`critical_events`** -- a *filtered view* of `timeline`
  (`scripts/export_run.py::_build_critical_events()`), never an
  independently-populated second list (which would risk silently drifting
  out of sync with `timeline`). Includes every `ERROR`/`CRITICAL`-severity
  entry, plus an explicit allowlist
  (`ALWAYS_CRITICAL_EVENT_TYPES`: `SAFETY_FAULT_RAISED`,
  `SAFETY_FAULT_ACKNOWLEDGED`, `GROUP_RUN_ABORTED_STATION_FAULT`,
  `SAFETY_MONITOR_TRIGGERED`) for events that are narratively critical
  despite being logged at `level=INFO` (an acknowledgement is a
  resolution, not a problem, but is still one of the golden forensic
  questions: "did the operator acknowledge?").
- **`run_summary`** / **`execution_state`** / **`event_log`** -- the
  underlying raw records, largely as stored; `event_log` entries also
  carry a `parsed_fields` dict (via `utils/event_format.py::
  parse_event_fields()`) for any row in the `EVENT_TYPE=...` format, so
  the reader never has to re-parse `KEY=value` text already handed to it
  structured elsewhere.
- **`measurements`** -- `row_count`, `per_channel_statistics` (min/max/avg
  voltage/current/temp), `first_sample`/`last_sample` (full rows, not
  just scalars), and a bounded `sample` -- **always present**, regardless
  of `--include-measurements` (a handful of aggregate queries, not a row
  dump). Full `rows` only with `--include-measurements`.
- **`raw_hardware_log`** -- `hardware_failure_count` and
  `unique_error_types` (from `success=0` rows) **always present**; full,
  JSON-decoded `rows` only with `--include-raw-hardware-log`
  (`command_parameters`/`response`/`additional_metadata` are stored as
  JSON text -- decoded into nested objects here rather than left as
  double-encoded strings, since that's far more readable for both a human
  and an AI).

### Verification Result Representation

Every `verification_result` field is always paired with a fixed
`verification_result_meaning` string
(`utils/safety_fault.py::VERIFICATION_RESULT_MEANINGS`), never the bare
enum token alone:

| `verification_result` | `verification_result_meaning` |
|---|---|
| `still_enabled` | "SMU output was electrically confirmed as still enabled." |
| `verification_comm_failure` | "Readback verification failed. Actual output state could not be determined." |
| `disabled` | "SMU output was verified OFF." |

### Flags

| Flag | Effect |
|---|---|
| `--summary-only` | `metadata`+`incident_summary`+`safety`+`forensic_findings`+`run_summary` only -- `timeline`/`critical_events`/`execution_state`/`event_log` become empty |
| `--include-measurements` | embed full `measurements.rows` |
| `--include-raw-hardware-log` | embed full `raw_hardware_log.rows` (JSON-decoded) |
| `--gzip` / `--no-gzip` | force `.json.gz` / force plain `.json` regardless of size |
| (neither) | plain `.json`, auto-switching to `.json.gz` only if the payload exceeds 10 MB |

`event_log` is included by default (not gated behind a flag) -- it's
comparatively low-volume (one row per meaningful transition, not per
sample) and is the core human-readable narrative; only `--summary-only`
suppresses it, for a fast bulk-triage pass.

### Investigation workflow

```
python scripts/export_run.py RACK01-00000001
  -> RACK01-00000001.json
  -> upload directly to Claude/Copilot: "investigate this battery test run"
```

For a quick triage pass across many runs: `--summary-only` on each,
skim `incident_summary.narrative`/`primary_failure_mode` to decide which
runs warrant a full re-export with `--include-measurements`/
`--include-raw-hardware-log` for deeper analysis.

### Test suite

New `tests/test_export_run.py` (41 cases): read-only export path
(no sequence allocation, no CSV directory, no new telemetry file
created), `telemetry_db` lookup (including a simulated month mismatch,
proving it never falls back to timestamp inference), a legacy run with
`telemetry_db IS NULL` (confirms `None`-not-`0` fault counts),
`incident_summary`/`timeline`/`critical_events`/`safety` generation,
`verification_result` → `forensic_findings` mapping (including the
never-`LOW` guarantee), `--summary-only`/`--include-measurements`/
`--include-raw-hardware-log` modes, gzip (forced and auto-threshold),
determinism (two exports of the same run are byte-identical except
`exported_at`; top-level key order is fixed), and the actual `main()` CLI
entry point in-process. Full repository suite: **568/568 passing**, no
regressions.

---

## 85. Runtime Safety Model (CURRENT IMPLEMENTATION)

What the software does to reach and hold a safe state, what it does not do, and the assumptions it relies on. Nothing here has
been validated on the production rack unless explicitly stated ("bench-confirmed"); the safety logic was exercised only with
fake hardware. **Safe state = SMU output OFF (verified) AND every relay open (verified). An unknown state is treated as
unsafe.**

### 85.1 Layers (outermost = last resort)

| # | Layer | Where | Covers |
|---|---|---|---|
| 1 | Startup Safety Sweep | `test_control/safety_sweep.py`, called from `test.py::main()` | Every configured SMU and relay matrix is connected, forced safe, verified, disconnected before the Main Menu |
| 2 | Connect-time safe state | `HardwareManager.connect_all()` | Relay `open_all()` verified right after connect; startup aborts otherwise |
| 3 | Per-iteration supervision | `BatteryOperationSequence._periodic_safety_checks()` + `_frozen_check*()` | Watchdog pet, relay heartbeat, free-space check, frozen-signal check (Charge, Discharge, Monitor Battery) |
| 4 | `SafetyMonitor.check()` | `test_control/safety_monitor.py` | V/I/T limits per sample |
| 5 | `run_guarded()` -> `_abort_run()` | `test_control/battery_operation_sequence.py` | Every abnormal exit of a run: shutdown FIRST, bookkeeping after |
| 6 | Cooperative cancellation | `utils/cancellation.py` | Ctrl+C (per-operation SIGINT handler) and, via `cancel_all_tokens()`, process termination |
| 7 | Termination handlers | `utils/termination.py` | SIGTERM, SIGHUP (POSIX), Ctrl+Break, console close, logoff, system shutdown |
| 8 | Workflow teardown | `HardwareManager.disconnect_all()` in `finally` blocks | SMU off verified -> relay `open_all()` verified -> disconnect |
| 9 | `atexit` nets | `HardwareManager._atexit_smu_shutdown/_atexit_relay_shutdown` | Normal interpreter exit paths that skipped layer 8. NOT run on SIGTERM / console close / hard kill |
| 10 | Driver reflex | `NumatoRelayMatrix._emergency_all_off()`, `NIPXIe2569RelayMatrix._emergency_all_open()` | Any relay verification or communication failure forces all-open before the exception propagates |

Not covered by any layer: `SIGKILL`/Task Manager kill, BSOD, PC power loss, native
driver crash (see 85.9).


### 85.2 Shutdown ordering (`run_guarded()`)

Single choke point for abnormal exits of Charge, Discharge, Monitor Battery. Five
branches (cancelled, safety violation, relay error, timeout, other); all
call `_abort_run()`:

1. stop the loop watchdog
2. emit the shutdown-trace "detected" event
3. **hardware safety first**: `safe_cancel_shutdown()` (cancel) or `emergency_stop()` (everything else) = SMU `emergency_output_off` -> relay `open_all` -> zero output setpoint (best effort)
4. bookkeeping, each step independently guarded: `log_event`, execution state, extra run-summary fields, final voltage (read AFTER shutdown, so it is a rest voltage with the relay open), `finish_run_summary`
5. if any bookkeeping step failed: CRITICAL "hardware safe, traceability incomplete"; the ORIGINAL exception is re-raised

Consequence: a full disk or a broken database can no longer skip the relay
shutdown (this was a real ordering defect before this phase).

Charge/Discharge `finally` blocks log SMU_OUTPUT_DISABLED through
`_safe_log_event()` so storage failure cannot skip SMU verification there either.

Group -> ALL: `StorageFailureError` and `WatchdogTimeoutError` are members of
`STATION_HARDWARE_EXCEPTIONS` (checked before battery-under-test exceptions), so a
station-level fault aborts the remaining positions.


### 85.3 Watchdog (`utils/watchdog.py`)

- `LoopWatchdog(timeout_s, on_expire, ...)`. Armed lazily on the first `pet()` (so slow setup never trips it). `Settings.LOOP_WATCHDOG_TIMEOUT_S` = 60 s.
- A daemon thread fires `on_expire` if the loop stops petting: it runs `SafetyMonitor.emergency_stop()` from the watchdog thread (SMU off, relay open) without waiting for the stuck main thread.
- When the main thread eventually returns from the blocked call, `pet()` raises `WatchdogTimeoutError` and the run unwinds through `run_guarded()`.
- Wired only into the loops that call `_periodic_safety_checks()`: **Charge, Discharge, Monitor Battery.**
- Known limit: the watchdog thread and a still-blocked operation thread may use the same instrument/socket concurrently. Accepted: the alternative is leaving hardware energized.
- Known limit: SMU/DMM/DAQ calls have no explicit driver timeouts (Sections 13.6 and 17). The watchdog is the only bound on a hung NI call.

### 85.4 Communication heartbeat (relay)

- Every `Settings.RELAY_HEARTBEAT_INTERVAL_S` (10 s; 0 disables) `_relay_heartbeat()` calls `relay.closed_channels()` (one `relay readall` on the Numato, one position pass on the 2569).
- Relay/timeout error -> `RelayCommLostError` (a `RelayError`) -> standard shutdown with the "Relay communication lost" label.
- Closed set != `[active relay]` -> `RelayStateVerificationError`.
- First call only starts the clock. Skipped when the driver has no `closed_channels()`.
- **It is a readback of the commanded state, not an independent contact measurement.** It detects link loss and unexpected state, not a welded contact (85.8).
- No heartbeat to the SMU, DMM or DAQ. Their loss is detected only by the failing measurement call (DMM: `DMM_MEASUREMENT_MAX_CONSECUTIVE_FAILURES`) or by the watchdog.

### 85.5 Frozen measurement detection (`test_control/frozen_signal.py`)

`FrozenSignalDetector(window, epsilon)`: frozen when `max - min <= epsilon` over `window` consecutive samples; `None` samples are ignored. Raises `MeasurementFrozenError` (a `DMMMeasurementLostError`).

| Signal | Setting (samples / epsilon) | Notes |
|---|---|---|
| Current | `FROZEN_CURRENT_SAMPLES`=60 / `FROZEN_CURRENT_EPSILON_A`=0.0 | Only judged while `|I| >= FROZEN_CURRENT_MIN_ACTIVE_A` (0.01 A) |
| Voltage | `FROZEN_VOLTAGE_SAMPLES`=60 / `FROZEN_VOLTAGE_EPSILON_V`=0.0 | Charge: skipped in the CV hold (steady by design). Not applied in Monitor Battery (rest voltage is legitimately flat) |
| NTC voltage | `FROZEN_NTC_SAMPLES`=300 / `FROZEN_NTC_EPSILON_V`=0.0 | Charge, Discharge, Monitor Battery |

**Thresholds are uncalibrated starting values.** Calibrate against `raw_hardware_log`
from real runs; epsilon 0.0 assumes noise on a healthy ADC, which is not guaranteed
for a very stable NTC. `FROZEN_DETECTION_ENABLED` is the kill switch.

### 85.6 Storage protection

- Start gate: `open_storage_guarded()` -> `check_start_free_space()`; below `STORAGE_MIN_FREE_MB_START` (500 MB) the workflow is refused before any hardware is energized (hardware already connected is disconnected).
- Runtime guard: `StorageSpaceGuard.check()` every `STORAGE_CHECK_INTERVAL_S` (30 s): warn once below `STORAGE_WARN_FREE_MB` (300), raise `StorageFailureError` below `STORAGE_ABORT_FREE_MB` (100). Unknown free space is not treated as low.
- Write failure: `_record_measurement()` wraps `sqlite3.Error`/`OSError` into `StorageFailureError` -> standard shutdown.
- Database open failure remains the earlier hardening (Section 42, item 4).
- `raw_hardware_log` never raises and self-disables silently if it cannot write (85.9, gap S-9).
- Thresholds are checked against `Settings.DATA_DIR`'s volume only (not the log directory).

### 85.7 Cancellation and termination

**Ctrl+C**: per-operation `CancellationToken` + `install_sigint_handler()`. Cooperative; checkpoints only between atomic hardware operations; the first press requests cancel, **further presses are ignored (no escalation).** Safe cancel runs `safe_cancel_shutdown()`.

**Everything else** (`utils/termination.py`, installed once at the top of `main()` in `main.py` and `test.py`):

| Event | Mechanism | Grace |
|---|---|---|
| SIGTERM, SIGHUP | `signal.signal` -> spawns termination thread | `TERMINATION_GRACE_S` 8 s |
| Ctrl+Break (Win) | `SetConsoleCtrlHandler` (own OS thread) | 8 s |
| Console close / logoff / system shutdown (Win) | same | `CONSOLE_CLOSE_GRACE_S` 4 s |

Flow: `cancel_all_tokens(reason)` -> wait until every registered `HardwareManager.is_safe()` (relay and SMU disconnected) -> if the grace expires, `emergency_shutdown()` (SMU atexit net, then relay atexit net) -> flush log handlers -> `os._exit(128+n)`.

- `HardwareManager` registers itself (weakref) in `__init__`.
- Windows terminates the process shortly after a close event regardless of the handler; 4 s is a compromise, not a guarantee.
- `is_safe()` means "disconnected", so a SMU left connected because its output could not be verified OFF correctly counts as NOT safe.
- Not exercised against real signals: only logic with fake hardware and a handler-installation smoke test.

### 85.8 Relay architecture and verification

**Abstraction.** `hardware/relay.py::RelayBase` is the contract; `RelayFactory.create(cfg)` selects the driver by `cfg["type"]`:

| type | Class | Role |
|---|---|---|
| `ethernet` | `NumatoRelayMatrix` (`relay_eth.py`) | Production (32 ch, Telnet) |
| `niswitch` | `NIPXIe2569RelayMatrix` (`relay_niswitch.py`) | PXIe-2569, 100 SPST, slot 11. Implemented, **not assigned to any BATTERY_GROUP**, `niswitch` package not installed on the development PC |
| `serial` | `SerialRelay` | Diagnostic only |

Enforced by the base class: `open()`, `close()`, `settle()` cannot be overridden (class-definition `TypeError`); `open_all()` is abstract; `close_all()` raises unless a driver opts in; `RELAY_SETTLE_TIME_S` (2.0 s, never 0) applies after every switch. `close(N)` semantic = force all open -> verify -> close N -> verify N is the ONLY closed relay. Exclusive-select interlock is enforced in each driver, **not** in the base class.

**Conformance suite.** `tests/_relay_conformance.py` (contract mixin, 16 test clauses) run by `tests/test_relay_conformance.py` against: a simulated driver, `NumatoRelayMatrix` over an in-memory firmware model, `NIPXIe2569RelayMatrix` over a faked niswitch session. Includes stuck-closed / stuck-open fault injection and self-tests proving the suite rejects drivers without interlock or with `close_all()`. The fakes' ground truth is independent of `driver.query()`. A new relay driver must pass this suite before use.

**Relay Range Validation** (`test.py::test_relay_range_validation()`, under Functional Validation for each relay matrix): for each relay N in an operator-chosen range: force open -> verify (independent `closed_channels()`) -> close N -> verify N only -> dwell `RELAY_RANGE_VALIDATION_DWELL_S` (2 s, operator watches/listens) -> open -> verify. Stops on first failure; always ends with verified `open_all()`; Ctrl+C cooperative. Per-relay `raw_data` and every driver call land in `raw_hardware_log`. This is the bench check for the 2569 channel-to-relay mapping assumption.

**Startup Safety Sweep.** Iterates `SMU_ASSIGNMENTS` and `RELAY_MATRIX_CONFIGS` (Numato AND enabled niswitch slots). A device that connects and fails verification is fatal in every mode (`SafetyFaultBlocked`, SAFETY FAULT screen, operator acknowledgement, `sys.exit(1)`). A device that cannot connect is logged and reported "PARTIAL" **in every mode, including PRODUCTION** (85.9, gap S-3). Runs only from `test.py`.

**Verification strength.** Numato: readback is `relay readall` of the firmware's commanded state. 2569: `get_relay_position`. Whether either reflects the physical contact is **unconfirmed (bench question)**. SMU: `verify_output_disabled()` trusts the driver's `output_enabled` property. **Stuck-closed (welded) contact detection is NOT implemented** (postponed): no SMU/DMM cross-validation, no isolation check, no independent relay verification. The conformance suite proves the drivers react to a faked stuck contact, not that real hardware reports one.

### 85.9 Open items register

Permanent register of known gaps. IDs are stable and referenced from other sections.

| ID | Item | Status |
|---|---|---|
| S-1 | Relay welded / stuck-closed detection, SMU/DMM cross-validation, isolation check, independent relay verification | Postponed by decision. Not implemented |
| S-2 | Relay/SMU readback reflects commanded, not physical, state | Unverified on hardware |
| S-3 | Startup sweep does not block on an unreachable device in PRODUCTION (log + PARTIAL only); `SYSTEM_MODE` affects only the log level | Behavior differs from documentation of intent |
| S-4 | `main.py` (legacy `TestExecutor` path) has no startup sweep, uses a single hard-wired Numato config, and no watchdog/heartbeat/frozen supervision | Decided: `main.py` is LEGACY and not the recommended operational path; `test.py` is the production entry point. Open: retire or guard `main.py` |
| S-5 | Watchdog/heartbeat/frozen not in Monitor Battery Scan, Proto Test, `test.py` diagnostic loops, legacy `TestExecutor` | Open |
| S-6 | No explicit timeouts on NI-DCPower, NI-DMM, NI-DAQmx calls | Open (watchdog is the only bound) |
| S-7 | Second Ctrl+C ignored; no escalation | Open |
| S-8 | NTC loss (`DAQError`, non-PRESENT) tolerated indefinitely; only frozen NTC is caught | Open (policy decision) |
| S-9 | `logging.disable(logging.CRITICAL)` at import of `test.py` suppresses all CRITICAL shutdown logs when running under `test.py`; `raw_hardware_log` self-disables silently | Open |
| S-10 | Frozen-signal thresholds uncalibrated | Open (needs data) |
| S-11 | Hard kill, BSOD, power loss, native driver crash | Inherent; depends on instrument fail-safe (Numato holds state? 2569 latching? SMU output on card power loss?) - all unverified |
| S-12 | Forced termination may race the operation thread on the same socket/session | Accepted trade-off |
| S-13 | Fault screen `input()` in `disconnect_all()` can delay forced exit | Open |
| S-14 | `main.py` and the `test.py` Monitor workflows install the SIGINT handler before `connect_all()` (Section 13.7); other `test.py` workflows were not audited | Verify per workflow |
| S-15 | Heartbeat/watchdog/storage/termination are unit-tested with fakes only; no bench run | Open |
| S-16 | `stop_reason` not persisted to DB/report; `TIMEOUT` stop reason not wired end to end | Open (pre-existing) |
| S-17 | Free-space check covers `DATA_DIR` only | Open |
| S-18 | Documented "sequence enforced by RelayBase" is not true for the interlock; a new driver could omit it (suite catches it only if the suite is run) | Mitigated by conformance suite |

### 85.10 Assumptions to treat as requirements

1. Relay and SMU readback are trusted as truth for "safe" until S-1/S-2 are resolved.
2. All safety-relevant code paths go through `RelayBase`/`RelayFactory`; no sequence calls Numato native primitives.
3. Exactly one relay closed per matrix at a time; `close_all()` is never valid.
4. `HardwareManager` is the only owner of hardware lifecycle; new entry points must call `install_termination_handlers()` and construct a `HardwareManager` (registration is automatic).
5. Any new long-running loop must pet the watchdog through `_periodic_safety_checks()` or it is unprotected by Layer 3.
6. Any new exception that means "station/hardware down" must be added to `STATION_HARDWARE_EXCEPTIONS`.
7. Storage and bookkeeping failures must never precede hardware safing (`_abort_run()` ordering is a requirement, with a regression test).
8. Relay settle time is global, never zero, never re-implemented by callers.
9. `SYSTEM_MODE` must be PRODUCTION for real cycling (production strictness is only partly enforced, see S-3).
10. Windows is the target OS; POSIX handlers exist but are untested.

### 85.11 Code map

- Modules: `utils/termination.py`, `utils/watchdog.py`, `test_control/storage_guard.py`, `test_control/frozen_signal.py`, `test_control/safety_sweep.py`, `hardware/relay_niswitch.py`; supervision and `run_guarded()`/`_abort_run()` live in `test_control/battery_operation_sequence.py`; `HardwareManager.is_safe()`/`emergency_shutdown()` in `test_control/hardware_manager.py`.
- Errors (`utils/errors.py`): `MeasurementFrozenError` (a `DMMMeasurementLostError`), `RelayCommLostError` (a `RelayError`), `StorageFailureError` and `WatchdogTimeoutError` (both `SafetyViolationError`, members of `STATION_HARDWARE_EXCEPTIONS`).
- Settings: `docs/CONFIGURATION.md`, "Runtime safety supervision".
- Tests: `tests/test_safety_shutdown_phase.py`, `tests/test_relay_conformance.py`, `tests/test_relay_range_validation.py`, `tests/test_startup_safety_sweep.py`. Full suite excludes `tests/test_smu_post_isolation_zeroing.py` and `tests/test_smu_shutdown_sequence_ordering.py`, which need the `nidcpower` package (not installed on the development PC).

## 86. Battery Voltage Provider (Future Architecture) + PSU Sense Validation

**Status:** architecture prepared, NOT active. Charge, Discharge, Monitor Battery, SafetyMonitor, EOC and EOD are unchanged: battery voltage is the DMM (PXI-4065, 2-wire, pre-fuse sense tap, optionally via `SenseRouter`). The PSU's own voltage is only recorded (`smu_measured_v`) and displayed.

### Current flow

`ChargeSequence`/`DischargeSequence`: `v = dmm.measure_dc_voltage()`; `i = smu.measure()["current_a"]`; `safety.check(v, i, ...)`; EOC `v >= voltage_limit_v and abs(i) <= CHARGE_CUTOFF_A`; EOD `v <= cutoff_v`. Pre-enable polarity/presence check also uses the DMM with SMU output disabled. CC/CV transition is not software: the SMU regulates internally against its `voltage_limit` using its sense setting (default LOCAL, never changed by the sequences).

### What the PSU (NI PXI-4130 via NI-DCPower) can provide

- `session.measure(VOLTAGE)` / `measure(CURRENT)`: ADC reading at the point selected by `session.sense` (LOCAL = output terminals, REMOTE = sense terminals). There is no simultaneous local+remote reading; they are separate acquisitions with a sense change between them.
- Requires output enabled/initiated. Not available for the pre-enable check.
- Update rate and accuracy depend on aperture time and range; not characterized on this rack. Compare against the DMM on the bench before relying on it (NI spec sheet for the 4130; not copied here).
- Remote sense compensates only the path between the SMU output and wherever the sense leads land; open/wrong sense leads can cause compliance or uncontrolled output up to the range limit.

Suitability (to be validated, not claimed): safety monitoring - usable only as a plausibility/second source, since it is blind with output disabled; charge control/EOC - plausible if sense lands at the battery side, accuracy to be bench-confirmed; discharge/EOD - same, sink mode behavior with remote sense unvalidated.

### Prepared abstraction (`hardware/voltage_provider.py`, unused by real paths)

`BatteryVoltageProvider.read_voltage()` + `source_name` + `available_with_output_disabled`; `DMMVoltageProvider` (today's behavior, wraps `read_battery_voltage_via_sense`); `PSUSenseVoltageProvider` (raises `NotImplementedError` on purpose).

### Migration path (future, each step bench-validated)

1. Inject a provider into `BatteryOperationSequence` (default `DMMVoltageProvider`) and replace the direct `dmm.measure_dc_voltage()` calls in charge/discharge/monitor/`_safe_final_voltage_reading`; behavior-identical for DMM.
2. Wire SMU sense leads to the battery side, switched per position like the power relay; add `sense` configuration to `SMU._configure_current_source()`.
3. Implement `PSUSenseVoltageProvider` via `smu.measure()` with `sense=REMOTE`.
4. Replace the DMM-only pre-enable polarity/presence check (cannot use PSU sense) with a strategy for DMM-less systems (e.g. brief low-current enable with compliance limit), with its own safety review.
5. Make `dmm` optional in `hardware_for_group()`/`_missing_hardware_roles()`; add provider selection in `BATTERY_GROUPS`.
6. Keep a plausibility check (SMU local vs remote delta, DMM cross-check when present) and `DMM_MEASUREMENT_*`-style failure events for the PSU provider.

### Implemented now: SMU "Sense Voltage Validation" (test.py)

SMU device menu: `[1] Identity Validation  [2] Functional Validation  [3] Sense Voltage Validation`. `_run_hardware_category()` gained an optional `extra_validations` list (default None; other categories unchanged). `_sense_smu()` calls `SMU.measure_sense_comparison()`, which sources `Settings.CHARGE_VOLTAGE_V` twice via `source_dc_voltage_point(..., sense="local"/"remote")` (new optional kwarg, default None = session untouched) and prints PSU set voltage, PSU measured (LOCAL), PSU remote sense (REMOTE), and the difference. A failed REMOTE pass is reported as a WARNING with the local reading still shown, and forces `emergency_output_off()`. Output is verified OFF after every pass. Tests: `tests/test_voltage_provider_and_sense.py`. Not yet run on real hardware.

### Risks of replacing the DMM with PSU sense

No independent cross-check; no pre-enable measurement; lower-accuracy ADC (to be quantified); regulation and measurement share one device (a sense fault affects both control and decision); sense-lead integrity must be monitored; fuse/relay drops are compensated only if the sense leads land battery-side of them.

### Remote sense preparation (configuration point + validation, DISABLED in production)

- `SMU_ASSIGNMENTS[...]["sense_mode"]` (from the `PXI_SLOTS` entry; `None` for every entry today) -> `SMU._sense_mode`. `None` means the session's `sense` property is never touched (NI-DCPower default LOCAL), so charge/discharge/safety/production behavior is unchanged. `"local"`/`"remote"` makes `_configure_current_source()` apply it and verify it by readback. Anything else raises `SMUError` at construction.
- `SMU.query_sense()` (read-only readback) and `SMU.check_remote_sense_accepted()` (output OFF: set REMOTE, commit, read back, restore previous).
- SMU menu `[4] Remote Sense Validation` (`test.py::_remote_sense_smu`): shows configured vs actual sense and whether remote sense is enabled; PASS/FAIL on the PSU accepting REMOTE (verifies card/driver support, not wiring); optional energized no-battery check, PASS if REMOTE tracks LOCAL within `Settings.SMU_SENSE_WIRING_TOLERANCE_V` (50 mV, validation-only), FAIL on a failed/diverging REMOTE reading (open sense leads). It cannot verify that the sense leads land on the intended node; confirm with a handheld DMM. Not yet run on real hardware.
- Still required to actually use remote sense: per-position SMU sense routing (hardware + `SENSE_ROUTING`), `PSUSenseVoltageProvider`, open-sense protection, bench validation. See the migration path above.


## 87. Production Measurement Architecture (CURRENT IMPLEMENTATION)

Confirmed from code (`charge_sequence.py`, `discharge_sequence.py`, `monitor_battery_scan_sequence.py`, `safety_monitor.py`, `hardware/smu.py`) and the PCB design docs (`pcb.md`, `hw/kicad/docs/PINOUT.md`). Remote sense is NOT used in production.

**Voltage source = DMM (MAIN_DMM, PXI-4065, 2-wire DC volts).** Current source = SMU (AUX_SMU_1, PXI-4130) ADC, `smu.measure()["current_a"]`.

| Decision | Voltage | Current |
|---|---|---|
| CC/CV transition | not a software decision: the SMU regulates internally against its `voltage_limit` at its own terminals (sense LOCAL, `sense` never set) | SMU setpoint |
| EOC (`v >= voltage_limit_v and abs(i) <= CHARGE_CUTOFF_A`) | DMM | SMU |
| EOD (`v <= cutoff_v`) | DMM | not used |
| Safety (`SafetyMonitor.check`) | DMM | SMU (NTC for temperature) |
| Polarity/presence pre-check (SMU output OFF) | DMM | n/a |
| Monitor Battery | DMM (open before / closed dwell / open after) | not measured |
| Logging | `voltage_v` = DMM; `dmm_measured_v`, `smu_measured_v` both stored; `current_a` = SMU | |

The SMU's own voltage is recorded and displayed only; no decision uses it.

**DMM measurement point:** the pre-fuse SENSE tap on the BLOSS Hub PCB (`TP_Bx` / `JSx` header; net `/BAT_x/SENSE`, branching off at the fuse input `Fx.pad2`), routed to the DMM through the sense relay (`SENSE_ROUTING[1]` = MATRIX_NUMATO_201 relay 1, logical `sense_channel: 1` for B1). In terms of the four candidates: closest to (1) battery-side voltage; NOT after the fuse (2), NOT after the position relay (3), NOT the PSU output (4). Included in the reading: battery connector and pre-fuse trunk drop (mV at ~1 A) and the cell's own internal-resistance drop under load. Excluded: fuse, position relay (MATRIX_NUMATO_202), PSU harness.

```
Power/current path (SMU current ADC measures here, series):
 SMU 4130 OUT+ -> harness -> position relay (MATRIX_202) -> fuse 2A -> battery+ ; battery- -> V- -> SMU
Voltage path used for decisions (DMM):
 battery+ -> connector -> trunk -> SENSE tap (pre-fuse) -> sense relay (MATRIX_201 ch1) -> DMM 4065
SMU regulation voltage (CC/CV): SMU output terminals (local sense) = V_bat + I*(harness+relay+fuse+trunk)
```

**Consequence:** EOC/EOD/safety are evaluated on battery-side voltage, so path drops do not stop a run early. The CC/CV phase is regulated at the PSU side, so with series resistance the SMU clamps earlier than the battery reaches the target (earlier loss of CC, EOC later or timeout). A ~0.8 ohm path resistance was characterized in an earlier B1 run (see Section 69/72 notes, bench-derived, not re-measured); `(smu_measured_v - dmm_measured_v) / current_a` from stored data gives the live value.

**Not verified from the repository (bench items):** where the DMM LO lands (`V-` power return vs the isolated measurement `GND`); how the DMM is routed to the active position (a single `sense_channel` serves all 8 B1 positions); the end-to-end physical wiring between the `JSx` header and the relay/DMM. The "pre-fuse tap" statement is the PCB design intent as documented, not an end-to-end bench measurement.

## 88. Startup Sweep Policy, Selectable EOC Voltage Source, NTC Loss Policy (CURRENT IMPLEMENTATION)

Three decision points were made configurable. In every case the DEFAULT reproduces the behavior that existed before.

### 88.1 Startup Safety Sweep by mode (`test_control/safety_sweep.py`, `config/system_mode.py`, `utils/startup_faults.py`)

- Relay matrices are swept FIRST, then SMUs, so batteries are isolated before an SMU that cannot be verified off is dealt with. A fault on one device never skips the remaining devices.
- A device that is merely missing/unreachable is tolerated in every mode (logged at the mode's `hardware_failure_log_level`).
- A device that connected but failed verification is always persisted, shown on the SAFETY FAULT screen and acknowledged by the operator (Enter; in a non-interactive run `input()` hits EOF, which is swallowed, so the acknowledgement is automatic).
- `ModePolicy.block_startup_on_sweep_fault`: PRODUCTION = True -> `SafetyFaultBlocked` is raised AFTER every device was swept (hard stop, `test.py` exits 1). DEVELOPMENT / VALIDATION = False -> each fault is recorded in `utils/startup_faults.py`, the banner "BLOCKED: ..." is printed and the application continues.
- Soft block: `utils/group_hardware.py::resolve_group_hardware()` (the one place every workflow resolves a group) refuses a group whose SMU, relay matrix or sense-routing matrix is on the recorded list, before any hardware is touched. A faulted relay matrix blocks EVERY group on that matrix (a relay possibly latched closed can parallel batteries with any other closed relay on the same matrix); the sense matrix is separate from the position matrix.
- Limits: it is a record, not a driver quarantine. The authoritative re-verification still happens on every `HardwareManager.connect_all()`. The record can be stale after a repair until the application is restarted. Diagnostics that use bare drivers (SMU/relay validation menus) are not blocked by it. The sweep closes the SMU session even when output could not be verified OFF (unlike `disconnect_all()`).
- Related shutdown-order fixes: `HardwareManager.disconnect_all()` now persists a safety fault immediately but shows the blocking operator screen only AFTER the relay was opened and the sessions disconnected (the screen helpers never raise); `main.py` keeps its SIGINT handler installed through `disconnect_all()`.

### 88.2 Selectable EOC voltage source (`utils/test_options.py`, `ChargeSequence`)

`test_setpoints["eoc_voltage_source"]`: `"dmm"` (default, not declared by any group) or `"smu"`. Only the end-of-charge comparison `source_v >= charge_voltage_v and abs(i) <= CHARGE_CUTOFF_A` changes. Safety limits, polarity check, frozen-signal check, logging and battery-removal detection always use the DMM. `"smu"` uses the voltage `smu.measure()` already returns each sample (no extra hardware read): with sense LOCAL, the voltage at the SMU terminals, which is what the SMU regulates, so in CV it satisfies the voltage test by construction and EOC reduces to the current criterion. An unknown value is a `GroupConfigurationError` before any hardware is touched. No margin option or compensation exists by design.

Known limits of `"smu"`: a removed battery looks like a completed charge (voltage held at compliance, current to 0) and the removal detector only recognises it after a CC phase at >= 50 % of the commanded current, which B1's resistance-clamped CC may never show; the ADC reading of a regulated voltage can sit a few mV under the setpoint. Not used by any group today.

### 88.3 NTC loss policy (`utils/test_options.py`, `ChargeSequence`/`DischargeSequence`)

`Settings.NTC_LOSS_POLICY` (default `"warn"`) and `NTC_LOSS_MAX_CONSECUTIVE` (10), overridable per group via `test_setpoints["ntc_loss_policy"]` / `["ntc_loss_max_consecutive"]`. Policies: `warn` (keep running, today's behavior), `stop_after_n` (abort after N consecutive bad samples), `abort` (first bad sample). Only a loss AFTER the NTC was seen working in the run counts (a battery with no NTC from the start is the pre-check's concern). An abort raises `NTCLossError` (a `SafetyViolationError`: standard safety shutdown, StopReason SAFETY_VIOLATION). With `warn` the code path runs every sample and never raises. Unchanged: NTC loss logs one WARNING per state transition. Note: the frozen-signal detector (`FROZEN_NTC_SAMPLES`/`EPSILON`) can still abort on an NTC reading stuck at an identical value; those thresholds are uncalibrated.

### 88.4 Other

- `validate_group_test_config` compares `SYSTEM_MODE` through `parse_system_mode` (a lowercase "production" no longer bypasses the validation-timeout gate).
- Forensic export (`DataStorage.open_for_forensic_export`) opens a database that has a non-empty `-wal` file without `immutable=1`, so rows not yet checkpointed (what a crash leaves) are no longer omitted; cleanly closed databases keep `immutable=1` (no new files).
- `scripts/path_resistance.py <run_id>`: read-only estimate of the SMU-terminal-to-DMM-tap series resistance from stored `smu_measured_v`/`dmm_measured_v`/`current_a`.
- Tests: `tests/test_decision_options.py`, `tests/test_startup_safety_sweep.py`, `tests/test_post_workflow_safety_sweep.py`.

---

## 89. Guided Operator Workflow (main.py) (CURRENT IMPLEMENTATION)

`main.py` is a thin entry point: parse arguments, `setup_logging(Settings, console=False)`, `sys.exit(run_guided_session(...))`. The workflow is `test_control/guided_session.py`; it contains no hardware, executor, charge, discharge or monitor logic and does not import `test.py` or the legacy `TestExecutor`.

```
Startup Safety Sweep (run_startup, global)        -> Startup Safety Summary
Hardware Availability Summary                     -> Press ENTER to continue
Select group once (+ Hardware Summary confirm)    -> run_presence_check -> Battery Presence Check screen
run_ntc_check                                     -> NTC Check screen
Execute Test (placeholder)                        -> Session Summary
```

- Shared modules: `startup_flow.py` (`run_startup`), `preflight.py` (`collect_preflight`, silent), `operator_prompts.py`, `group_checks.py` (steps 2-3), `group_scans.py` (cores, called with `verbose=False` so only the guided screens show), `hardware_availability.py` (data: relay matrices and SMUs from the sweep, DMM/DAQ NOT_CHECKED, per-group READY/NOT_READY), renderers `scan_views.py` (presence, NTC) and `session_views.py` (banner, startup, availability, placeholder, session summary), data classes `step_results.py` (`StepResult`, `SessionSummary`).
- Group readiness: a group is NOT_READY when its relay matrix, sense matrix or SMU was unreachable or blocked by the sweep. If no group is ready: PRODUCTION ends the session before any prompt (exit 1); DEVELOPMENT/VALIDATION run the limited workflow (Section 89.2). `resolve_group_hardware()` remains the authoritative refusal.
- Operator/log separation: operator screens use `print`; logging goes to `Settings.LOG_FILE` only (`data/logger.setup(console=False)`). `test.py` keeps `logging.disable(CRITICAL)` and its own console.
- Exit codes: 0 completed, 1 failed/blocked (config error, PRODUCTION sweep block, PRODUCTION with no ready group, group not selected, presence step failed, no battery present, NTC scan did not complete, unexpected error), 2 completed with warnings or limited functionality (reversed polarity, positions without a reading, NTC sensors in fault, limited workflow), 3 cancelled by the operator (Ctrl+C at a prompt or in a step).
- `--channels` is deprecated: a notice is printed and the value is ignored. `--dry-run` runs the offline pre-flight only; `--show-topology` is the unchanged read-only report.
- Not implemented: step 4 (Execute Test). When it is, the NTC warning policy and reversed-polarity positions must gate it. Each step still creates its own run summary (no session identifier links them).
- Retired/bypassed in `main.py`: `HardwareManager` + `TestExecutor.run(channels)` path, `ResultManager` report generation, legacy exit codes 2/3 meaning. The modules remain in the repository.
- Tests: `tests/test_guided_session.py`; `tests/test_main_show_topology.py` and `tests/test_cancellation.py` retargeted.

### 89.1 Status and decisions (2026-10-31)

- Exit codes are fixed by the owner: 0 success, 1 failure/blocked, 2 success with warnings, 3 operator cancellation. Do not collapse warnings into 0.
- P4 (retiring the legacy `TestExecutor` path) is ON HOLD. `main.py` must first be validated on the rack in DEVELOPMENT, VALIDATION and PRODUCTION (startup sweep messages, availability summary, group readiness, ENTER flow, group selection, presence and NTC results, console experience). The legacy code stays as a fallback; no further cleanup unless rack testing finds a real issue.
- Known limitation: DMM and DAQ are NOT CHECKED at startup, so a group can be READY and still fail the presence step (reported as FAILED, exit 1). The presence step reads the DMM without sense routing on B1 (open item M-3, rack validation).

### 89.2 Limited workflow in DEVELOPMENT/VALIDATION (CURRENT IMPLEMENTATION)

Trigger (both conditions): ZERO ready groups AND `ModePolicy.allow_limited_workflow` (`config/system_mode.py`: True for DEVELOPMENT and VALIDATION, False for PRODUCTION). Nothing else triggers it; every other failure keeps its exit code (operator cancel -> 3, DMM failure in the presence step -> 1, NTC scan failure -> 1, PRODUCTION with no ready group -> 1).

Flow: startup summary -> availability summary (each group NOT READY with its reasons) -> "LIMITED WORKFLOW: no group is ready -- hardware steps will not run." -> `Press ENTER to continue...` (Ctrl+C = exit 3) -> Battery Presence Check = SKIPPED and NTC Check = SKIPPED (status `step_results.SKIPPED`, reason shown by the same renderers) -> Execute Test = NOT EXECUTED with the reason -> Session Summary `COMPLETED WITH WARNINGS` -> exit 2. No group is selected, no hardware step runs, and no demo data is shown in `main.py` (demo data belongs only to test.py's UI Test, option 14); only real states are displayed.

Implementation: `guided_session._limited_workflow()`; `SKIPPED` handled in `scan_views._step_state` and `session_views._step_line`; `render_execute_placeholder(out, reason=None)`. Tests: `tests/test_guided_session.py` (DEVELOPMENT, VALIDATION, PRODUCTION strict, cancel, no demo data, trigger only on zero ready groups).

Note: the sweep tolerates a merely missing device in every mode, so PRODUCTION on a machine without hardware reaches the availability summary (sweep PARTIAL) and then ends FAILED (exit 1) instead of being stopped at startup.
