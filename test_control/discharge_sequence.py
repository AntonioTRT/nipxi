"""
Discharge Sequence -- built on BatteryOperationSequence
(test_control/battery_operation_sequence.py), the target execution
architecture for battery charge/discharge/cycle work (see
docs/architecture.md Section 35 "Revised Roadmap"). This is the official
path forward for Discharge Battery -- not a second workflow architecture
alongside TestExecutor/BatteryTestSequence/DischargeCycle.

Harvested from test_control/discharge_cycle.py::DischargeCycle (see
docs/architecture.md Section 33 "ChargeCycle / DischargeCycle Harvest
Plan"), KEPT/MIGRATED unchanged in shape:
    - EOD logic: v <= cutoff_v (simple voltage-cutoff check -- CC-only
      discharge has no CV/taper phase).
    - PSU sequencing: set_discharge_mode() -> output_enable() -> sampling
      loop -> emergency_output_off() in a try/finally that starts
      immediately after output_enable() (covers the stabilization wait,
      per the fix in docs/architecture.md Section 27).
    - battery_cfg setpoint resolution + SafetyMonitor.set_battery_limits()
      + mode="discharge" passed into every safety.check() call.

Discharge Cutoff Policy (docs/architecture.md Section 30) -- applied from
the start, not retrofitted:
    Discharge target = cycle objective (where this discharge intends to
    stop). Battery minimum voltage = absolute safety floor. The floor
    ALWAYS has priority. The effective cutoff used for EOD detection is
    clamped to max(target, floor) -- the system must never discharge below
    the battery's own voltage_min_v, regardless of what any target says.
    Today's BATTERY_CONFIGS entries define only one voltage
    (voltage_min_v), so target and floor are numerically identical for
    HUB/SB -- the clamp exists so a future battery type whose target and
    floor differ (or a misconfiguration) can never discharge past the
    floor. SafetyMonitor.check(mode="discharge") remains the authoritative
    abort path on every sample regardless of where this cutoff sits; the
    clamp is a defensive measure, not the primary safety mechanism.

NOT carried forward from DischargeCycle (see the Harvest Plan section
above): `daq.read_all_batteries()` telemetry (docs/architecture.md Section
31 "Telemetry Source Strategy" -- DMM is the active telemetry source, DAQ
mapping remains unapproved and this work must not be blocked by it) and
TestExecutor/BatteryTestSequence orchestration coupling.

Battery type is a REQUIRED, explicit parameter (`battery_cfg`) -- never
inferred from channel/group/position/relay.

`battery_cfg` (BATTERY_CONFIGS[type]) vs. `test_setpoints`
(BATTERY_GROUPS[group]["test_setpoints"]) -- two different things, per the
Battery Group Test Configuration Architecture (see docs/architecture.md):
`battery_cfg` supplies only the safety floor/SafetyMonitor limits, never
the commanded setpoint. `test_setpoints` supplies the actual commanded
discharge current and target cutoff -- already validated by the caller
(utils/validators.py::validate_group_test_config()) before this class is
constructed. This class trusts that validation; it does not repeat it.

Temperature: `ntc_channel` (this position's own BATTERY_GROUPS[group]
["positions"][...]["daq_ntc_ch"], resolved by the caller), read via
`self.daq` --
HardwareManager's "ntc_daq" role (see docs/architecture.md "Dual DAQ
Ownership Model") and charge_sequence.py's identical rationale. Fed into
the same safety.check() call below that already enforces voltage/current
-- temp_c was always a real, checked parameter, just never supplied a
non-None value until now.

Timeout: a discharge timeout here raises NIPXITimeoutError, classified as
StopReason.TIMEOUT (not the generic FAILED) -- see charge_sequence.py's
module docstring for the identical rationale, and docs/architecture.md
"Timeout Traceability".

Reverse Polarity Protection: see charge_sequence.py's module docstring --
identical pre-output-enable DMM sanity check here, before
set_discharge_mode()/output_enable().

Post-Run Diagnostic Classification (Test Mode only, informational) -- see
charge_sequence.py's identical rationale and test_control/
battery_diagnostics.py::classify_discharge_behavior(). An empty position
sinking current from an open circuit drives voltage toward the SMU's
compliance floor almost immediately, tripping the undervoltage safety
check -- `analysis_result` (NORMAL_DISCHARGE_BEHAVIOR/
POSSIBLY_EMPTY_POSITION) distinguishes that from a genuine discharge,
purely additively, never touching stop_reason/result.

Battery Removal During Discharge -- deliberately has NO equivalent to
ChargeSequence's real-time "Battery Removal During Charge Detection" (see
that module's docstring and docs/architecture.md "Battery Removal During
Charge Detection"). A battery removed mid-discharge leaves the SMU
sinking commanded current from an open circuit, which drives voltage
sharply NEGATIVE toward the SMU's own compliance floor (symmetric
compliance around `compliance_voltage_v` above) -- far below
`battery_cfg["voltage_min_v"]`. `self.safety.check(v, i, t_c,
mode="discharge")`'s undervoltage branch, which runs BEFORE the `v <=
cutoff_v` EOD check on every sample (see the loop below), already catches
this as a SafetyViolationError before EOD ever has a chance to evaluate
-- discharge was already safe against this exact scenario, confirmed by
code review, before any new detection was added for charge.
"""

import time

import config.devices as dev_cfg
from config.settings import Settings
from hardware.temperature import NTCPresence, classify_ntc_presence, ntc_voltage_to_celsius
from utils.errors import NTCLossError
from utils.test_options import NTCLossTracker, resolve_ntc_loss_policy
from test_control.battery_operation_sequence import BatteryOperationSequence, _ChargeDischargeStats
from test_control.safety_monitor import SafetyMonitor
from utils.cancellation import check_cancellation, interruptible_sleep
from utils.errors import (
    DAQError, DMMMeasurementLostError, NIPXITimeoutError, SafetyViolationError, ReversePolarityError,
    SMUStateVerificationError,
)
from utils.event_format import EventType, format_event
from utils.safety_fault import (
    acknowledge_safety_fault, display_safety_fault_screen, extract_verification_result,
    report_safety_fault,
)


class DischargeSequence(BatteryOperationSequence):
    def __init__(self, smu, dmm, relay, safety: SafetyMonitor, storage, settings: Settings, daq=None,
                 group_name=None, ntc_daq_name=None, sense_router=None, sense_channel=None):
        # `daq` -- see charge_sequence.py::ChargeSequence.__init__()'s
        # identical comment (this group's NTC DAQ; DMM/SMU remain the
        # voltage/current telemetry source). `ntc_daq_name` -- see the same
        # comment for its display-only purpose (operator-facing NTC block,
        # docs/architecture.md Section 58). `sense_router`/`sense_channel`
        # -- see ChargeSequence.__init__()'s identical comment (FUTURE
        # PLANNED ARCHITECTURE, both default to None, reproducing today's
        # direct-DMM-wiring behavior for every group that doesn't configure
        # a sense_channel).
        super().__init__(smu=smu, relay=relay, safety=safety, storage=storage, settings=settings,
                          source="discharge_battery", dmm=dmm, daq=daq, group_name=group_name,
                          sense_router=sense_router, sense_channel=sense_channel)
        self.ntc_daq_name = ntc_daq_name

    def run(self, channel: int, relay_address: int, battery_cfg: dict,
            test_setpoints: dict, ntc_channel: str = None, token=None) -> bool:
        """
        Run one complete CC discharge on `channel`/`relay_address`.

        `battery_cfg` (a config/devices.py BATTERY_CONFIGS[...] entry --
        REQUIRED) supplies only the SafetyMonitor's absolute safety floor --
        never the commanded setpoint (see module docstring). `test_setpoints`
        (a config/devices.py BATTERY_GROUPS[group]["test_setpoints"] entry --
        REQUIRED, already validated by the caller via utils/validators.py::
        validate_group_test_config()) supplies the actual commanded
        discharge current and target cutoff. `ntc_channel` (optional --
        this position's BATTERY_GROUPS[group]["positions"][...]
        ["daq_ntc_ch"]) enables real temperature acquisition into the
        existing safety check; omitted,
        temperature stays "N/A" exactly as before.

        Returns True once EOD is reached. Raises SafetyViolationError,
        RelayError, NIPXITimeoutError, or OperationCancelledError on any
        abnormal exit -- all handled by run_guarded().
        """
        self.log.info("Discharge Sequence starting. Channel: %d  Relay: %d", channel, relay_address)
        run_number = self._run_number()

        current_a = test_setpoints["discharge_current_a"]
        # Optional NTC loss policy (utils/test_options.py); default "warn" = unchanged behavior.
        ntc_policy, ntc_max_consecutive = resolve_ntc_loss_policy(test_setpoints, self.s)
        ntc_loss = NTCLossTracker(ntc_policy, ntc_max_consecutive)
        floor_v = battery_cfg["voltage_min_v"]
        target_v = test_setpoints["discharge_cutoff_v"]  # cycle objective, set by the group's
                                                          # test recipe -- see module docstring's
                                                          # Discharge Cutoff Policy.
        # SMU compliance ceiling -- DELIBERATELY NOT cutoff_v. NI-DCPower's
        # default compliance mode is SYMMETRIC: a DC_CURRENT session's
        # voltage_limit sets a +/-voltage_limit window, not a one-sided
        # floor. A real battery starts discharge near voltage_max_v (e.g.
        # 4.2V) -- if voltage_limit were set to the low EOD cutoff (~3.0V),
        # the SMU would sit in voltage compliance (unable to actually sink
        # the commanded current) for virtually the entire discharge, only
        # able to sink freely once voltage happened to fall inside +/-3.0V
        # -- by which point EOD would already have triggered. Using
        # voltage_max_v keeps the whole real discharge voltage range
        # (cutoff_v..voltage_max_v) inside the compliance window instead.
        # cutoff_v below remains the EOD *detection* threshold only -- a
        # separate concern from this SMU compliance parameter. Confirmed
        # against nidcpower's real (simulate=True) driver: default
        # compliance_limit_symmetry is SYMMETRIC. See docs/architecture.md
        # Section 37.
        compliance_voltage_v = battery_cfg["voltage_max_v"]
        self.safety.set_battery_limits(battery_cfg)
        last_ntc_state = None  # throttles repeated NTC-fault/absent event_log noise to one entry per transition

        # The safety floor always has priority -- never let the discharge
        # target sit below it. Defensive clamp; SafetyMonitor.check()
        # below remains the authoritative abort path regardless.
        cutoff_v = max(target_v, floor_v)
        if target_v < floor_v:
            self.log.warning(
                "Channel %d: discharge target %.3f V is below the safety floor "
                "%.3f V -- using the floor as the effective cutoff.",
                channel, target_v, floor_v,
            )

        # Test Mode diagnostic classification ONLY (see
        # test_control/battery_diagnostics.py) -- see charge_sequence.py's
        # identical rationale. Accumulates the SAME voltage_v/current_a
        # samples the loop below already computes, never a second read.
        stats = _ChargeDischargeStats()
        run_start_time = time.monotonic()

        def _diagnostic_fields():
            return self._discharge_diagnostic_fields(
                stats, commanded_current_a=current_a, battery_cfg=battery_cfg,
                duration_s=time.monotonic() - run_start_time,
            )

        def _run_discharge():
            check_cancellation(token)
            self.relay.close(relay_address)
            self.storage.log_event(
                level="INFO", source="discharge_battery", channel=channel, relay=relay_address,
                message=f"Relay {relay_address} activated -- discharging started "
                        f"({current_a:.3f} A sink, {compliance_voltage_v:.3f} V SMU compliance, "
                        f"{cutoff_v:.3f} V EOD cutoff)",
            )
            self.storage.log_event(
                level="INFO", source="discharge_battery", channel=channel, relay=relay_address,
                message=format_event(
                    EventType.RELAY_CLOSE, relay_matrix_name=self.relay.name, relay_address=relay_address,
                ),
            )
            self.storage.record_execution_state(channel=channel, relay=relay_address, state="ACTIVE")

            # Sense-channel connect -- see charge_sequence.py's identical
            # rationale and docs/architecture.md "Future Architecture:
            # Battery Sense Routing". None for every group today (pure
            # no-op); connects ONCE for the whole operation, guaranteed to
            # disconnect via the try/finally below on every exit path.
            if self.sense_channel is not None:
                self.sense_router.connect(self.sense_channel)
                sense_route = dev_cfg.SENSE_ROUTING.get(self.sense_channel, {})
                self.storage.log_event(
                    level="INFO", source="discharge_battery", channel=channel, relay=relay_address,
                    message=format_event(
                        EventType.MATRIX_ROUTE_APPLIED,
                        matrix_name=sense_route.get("relay_matrix"), matrix_channel=sense_route.get("relay"),
                        source="DMM", destination=f"channel_{self.sense_channel}",
                    ),
                )
            try:
                # Pre-output-enable reverse-polarity sanity check -- Relay
                # Selection -> Battery Voltage Measurement (DMM) -> Sanity
                # Validation -> SMU Enable. See ChargeSequence.run()'s identical
                # rationale and BatteryOperationSequence._check_battery_polarity().
                # No separate relay-settle sleep here -- self.relay.close() above
                # already blocked for Settings.RELAY_SETTLE_TIME_S (the single
                # global relay settling/dead-time constant, enforced in
                # RelayBase.open()/close(), hardware/relay.py) before returning.
                pre_enable_v = self.dmm.measure_dc_voltage()

                # Captured BEFORE _check_battery_polarity() below -- see
                # charge_sequence.py's identical rationale (must always be
                # persisted, including on a ReversePolarityError raised by that
                # very check; taken with the SMU output still disabled, before
                # compliance can mask an empty position as looking like a real,
                # present cell). Reuses pre_enable_v itself, no new read.
                stats.initial_voltage_v = pre_enable_v

                self._check_battery_polarity(pre_enable_v, channel=channel, relay_address=relay_address)

                self.smu.set_discharge_mode(current_a=current_a, voltage_limit_v=compliance_voltage_v)
                self.smu.output_enable()
                self.storage.log_event(
                    level="INFO", source="discharge_battery", channel=channel, relay=relay_address,
                    message=format_event(
                        EventType.SMU_OUTPUT_ENABLED, device=self.smu.model,
                        resource=self.smu.resource, channel=channel,
                    ),
                )

                nonlocal last_ntc_state
                try:
                    interruptible_sleep(self.s.STABILIZATION_S, token=token)

                    t_start = time.monotonic()
                    dt = 1.0 / self.s.SAMPLE_RATE_HZ
                    # Per-group validation override -- see charge_sequence.py's
                    # identical rationale and docs/architecture.md "Configurable
                    # Validation Timeout". Already validated by
                    # validate_group_test_config() before this sequence was
                    # constructed.
                    discharge_timeout_s = test_setpoints.get("discharge_timeout_s", self.s.DISCHARGE_TIMEOUT_S)
                    # Display-only -- shown on the execution screen alongside
                    # discharge_timeout_s above (see test_control/
                    # execution_screen.py and charge_sequence.py's identical
                    # rationale). Never used for any timeout/EOC/EOD decision
                    # in this sequence.
                    charge_timeout_s = test_setpoints.get("charge_timeout_s", self.s.CHARGE_TIMEOUT_S)

                    # Standardized Hardware Event Logging -- DMM_MEASUREMENT_
                    # FAILED/_RECOVERED -- see charge_sequence.py's identical
                    # rationale and docs/architecture.md "Standardized
                    # Hardware Event Logging".
                    consecutive_dmm_failures = 0

                    while True:
                        check_cancellation(token)
                        self._periodic_safety_checks(channel=channel, relay_address=relay_address)

                        elapsed = time.monotonic() - t_start
                        if elapsed > discharge_timeout_s:
                            raise NIPXITimeoutError(
                                f"Channel {channel}: discharge timeout after {elapsed:.0f}s (EOD not reached)"
                            )

                        # Telemetry: DMM for voltage, SMU's own ADC readback for
                        # current -- see charge_sequence.py's identical rationale.
                        smu_reading = self.smu.measure()
                        try:
                            dmm_v = self.dmm.measure_dc_voltage()
                        except Exception as e:
                            consecutive_dmm_failures += 1
                            self.storage.log_event(
                                level="WARNING", source="discharge_battery", channel=channel, relay=relay_address,
                                message=format_event(
                                    EventType.DMM_MEASUREMENT_FAILED, device=self.dmm.model,
                                    resource=self.dmm.resource, attempt=consecutive_dmm_failures,
                                    max_attempts=self.s.DMM_MEASUREMENT_MAX_CONSECUTIVE_FAILURES,
                                    error=str(e),
                                ),
                            )
                            if consecutive_dmm_failures >= self.s.DMM_MEASUREMENT_MAX_CONSECUTIVE_FAILURES:
                                raise DMMMeasurementLostError(
                                    f"Channel {channel}: DMM measurement failed "
                                    f"{consecutive_dmm_failures} consecutive times -- {e}"
                                ) from e
                            interruptible_sleep(dt, token=token)
                            continue
                        if consecutive_dmm_failures > 0:
                            self.storage.log_event(
                                level="INFO", source="discharge_battery", channel=channel, relay=relay_address,
                                message=format_event(
                                    EventType.DMM_MEASUREMENT_RECOVERED, device=self.dmm.model,
                                    resource=self.dmm.resource, after_failures=consecutive_dmm_failures,
                                ),
                            )
                            consecutive_dmm_failures = 0
                        v = dmm_v
                        i = smu_reading["current_a"]
                        stats.add(v, i)

                        t_c = None
                        presence = None
                        ntc_v = None
                        ntc_ok = None   # None = NTC not monitored this sample (see NTCLossTracker)
                        if self.daq is not None and ntc_channel is not None:
                            try:
                                ntc_v = self.daq.read_channel(ntc_channel)
                                presence = classify_ntc_presence(ntc_v)
                                ntc_ok = presence == NTCPresence.PRESENT
                                if presence == NTCPresence.PRESENT:
                                    t_c = ntc_voltage_to_celsius(ntc_v)
                                elif presence != last_ntc_state:
                                    self.storage.log_event(
                                        level="WARNING", source="discharge_battery",
                                        channel=channel, relay=relay_address,
                                        message=f"NTC reading {presence} -- temperature monitoring degraded",
                                    )
                                last_ntc_state = presence
                            except DAQError as e:
                                ntc_ok = False
                                if last_ntc_state != "fault":
                                    self.storage.log_event(
                                        level="WARNING", source="discharge_battery",
                                        channel=channel, relay=relay_address,
                                        message=f"NTC read failed -- {e}",
                                    )
                                last_ntc_state = "fault"

                        # NTC loss policy -- never aborts with the default "warn" policy.
                        if ntc_loss.update(ntc_ok):
                            raise NTCLossError(
                                f"Channel {channel}: NTC lost for {ntc_loss.consecutive_bad} consecutive "
                                f"samples (ntc_loss_policy={ntc_loss.policy!r})"
                            )

                        self._frozen_check_samples(
                            v=v, i=i, ntc_v=ntc_v, channel=channel, relay_address=relay_address,
                        )
                        status = self.safety.check(v, i, t_c, mode="discharge")
                        if not status.safe:
                            raise SafetyViolationError(f"Channel {channel}: {status.reason}")

                        self._record_measurement(
                            position_in_group=channel,
                            test_type="discharge", channel=channel, relay=relay_address,
                            phase_detail="CC_DISCHARGE", voltage_v=v, current_a=i, temp_c=t_c,
                            smu_measured_v=smu_reading["voltage_v"], smu_measured_i=i,
                            dmm_measured_v=dmm_v,
                        )
                        self._render_frame(
                            test_type="discharge", channel=channel, relay_address=relay_address,
                            run_number=run_number, state="ACTIVE", phase_detail="CC_DISCHARGE",
                            elapsed_s=time.monotonic() - run_start_time,
                            smu_voltage=smu_reading["voltage_v"], smu_current=i, dmm_voltage=dmm_v,
                            battery_voltage=v, battery_current=i, battery_temp=t_c,
                            charge_timeout_s=charge_timeout_s, discharge_timeout_s=discharge_timeout_s,
                            ntc_device=self.ntc_daq_name, ntc_resource=getattr(self.daq, "resource", None),
                            ntc_channel=ntc_channel, ntc_status=presence,
                        )

                        # End of discharge: voltage at/below the (floor-clamped)
                        # cutoff. Harvested unchanged from DischargeCycle.run().
                        if v <= cutoff_v:
                            self.log.info("Discharge complete on channel %d (V=%.3f)", channel, v)
                            break

                        interruptible_sleep(dt, token=token)
                finally:
                    shutdown_trace_event = self._shutdown_trace_logger(channel=channel, relay_address=relay_address)
                    verification_result = {"value": None}

                    def on_event(message, _trace=shutdown_trace_event, _result=verification_result):
                        result = extract_verification_result(message)
                        if result is not None:
                            _result["value"] = result
                        _trace(message)

                    smu_disabled_ok = self.smu.emergency_output_off(
                        f"end of discharge sequence on channel {channel}", on_event=on_event,
                    )
                    if not smu_disabled_ok:
                        self.log.critical(
                            "Channel %d: PMU output could not be verified OFF after discharge sequence.",
                            channel,
                        )
                    self._safe_log_event(
                        level="INFO" if smu_disabled_ok else "CRITICAL",
                        source="discharge_battery", channel=channel, relay=relay_address,
                        message=format_event(
                            EventType.SMU_OUTPUT_DISABLED, device=self.smu.model,
                            resource=self.smu.resource, channel=channel,
                            verified=smu_disabled_ok,
                        ),
                    )

                # Escalate failed shutdown verification to STATION_FAULT --
                # see charge_sequence.py::ChargeSequence.run()'s identical
                # block for the full rationale (same policy, same reuse of
                # SMUStateVerificationError/existing STATION_HARDWARE_EXCEPTIONS
                # classification, same reason ordering).
                if not smu_disabled_ok:
                    relay_state = "VERIFIED OPEN"
                    try:
                        self.relay.open_all()
                    except Exception:
                        relay_state = "UNVERIFIED -- open_all() failed"
                    fault_reason = (
                        f"Channel {channel}: SMU output could not be verified OFF after "
                        f"discharge sequence (verification_result="
                        f"{verification_result['value']})."
                    )
                    fault_id = report_safety_fault(
                        reason=fault_reason, source_method="emergency_output_off",
                        context="in_run_escalation", device_name=getattr(self.smu, "name", self.smu.resource),
                        device_type="SMU", position=channel, run_id=self.storage.run_id,
                        verification_result=verification_result["value"], storage=self.storage,
                        settings=self.s,
                    )
                    display_safety_fault_screen(smu_state="UNKNOWN", relay_state=relay_state, reason=fault_reason)
                    acknowledge_safety_fault(
                        fault_id=fault_id, storage=self.storage, run_id=self.storage.run_id, settings=self.s,
                    )
                    raise SMUStateVerificationError(fault_reason)

                # Relay open only AFTER the PMU output is confirmed off (the
                # finally above) -- never switch a relay while current might
                # still be flowing. The only way execution reaches here without
                # having raised is EOD (the `break` above) -- every other exit
                # (timeout/safety violation/cancellation/unexpected error)
                # raises and is handled by run_guarded()'s safety.emergency_stop()/
                # safe_cancel_shutdown(), which already force-open every relay.
                # Without this, a successfully completed discharge would leave
                # the relay closed indefinitely -- found during review, see
                # docs/architecture.md Section 37.
                self.relay.open(relay_address)
                self.storage.log_event(
                    level="INFO", source="discharge_battery", channel=channel, relay=relay_address,
                    message=f"Relay {relay_address} deactivated -- discharge complete",
                )
                self.storage.log_event(
                    level="INFO", source="discharge_battery", channel=channel, relay=relay_address,
                    message=format_event(
                        EventType.RELAY_OPEN, relay_matrix_name=self.relay.name, relay_address=relay_address,
                    ),
                )
                # Post-isolation defense-in-depth, not safety-critical -- the
                # battery is already isolated by the relay.open() above, so
                # this cannot affect it either way. Wrapped defensively even
                # though zero_output_setpoint_best_effort() itself never
                # raises -- this step must never prevent a completed discharge
                # from returning normally. See docs/architecture.md
                # "Post-Isolation SMU Setpoint Zeroing".
                try:
                    self.smu.zero_output_setpoint_best_effort(
                        f"end of discharge sequence on channel {channel}", on_event=on_event,
                    )
                except Exception as e:
                    self.log.warning("Channel %d: post-isolation setpoint-zeroing raised "
                                      "unexpectedly (non-critical): %s", channel, e)
                return True
            finally:
                if self.sense_channel is not None:
                    try:
                        self.sense_router.disconnect(self.sense_channel)
                        sense_route = dev_cfg.SENSE_ROUTING.get(self.sense_channel, {})
                        self.storage.log_event(
                            level="INFO", source="discharge_battery", channel=channel, relay=relay_address,
                            message=format_event(
                                EventType.MATRIX_ROUTE_CLEARED,
                                matrix_name=sense_route.get("relay_matrix"), matrix_channel=sense_route.get("relay"),
                                source="DMM", destination=f"channel_{self.sense_channel}",
                            ),
                        )
                    except Exception as e:
                        self.log.warning(
                            "Channel %d: sense-channel disconnect raised unexpectedly "
                            "(non-critical): %s", channel, e,
                        )

        completed = self.run_guarded(
            _run_discharge, channel=channel, relay_address=relay_address,
            label="Discharge Battery", verb="discharging",
            cancel_message="Discharging stopped by operator",
            extra_run_summary_fields_fn=_diagnostic_fields,
        )
        self.complete(
            channel=channel, relay_address=relay_address,
            log_message=f"Discharge complete on channel {channel} (EOD reached)",
            **_diagnostic_fields(),
        )
        return completed
