"""
Optional per-group test_setpoints keys that select HOW a decision is made,
resolved in one place so the validator and the sequences agree. Every key
is optional and every default reproduces the behavior the system had
before the key existed -- a group that declares none of them behaves
exactly as before.

eoc_voltage_source   which voltage ChargeSequence compares against the CV
                     target for end-of-charge ("dmm" default, "smu").
                     Safety limits, polarity check, frozen-signal check,
                     logging and battery-removal detection always use the
                     DMM regardless. "smu" is the SMU's own measured
                     voltage at whatever sense point the SMU session uses
                     (LOCAL today = its output terminals, i.e. the voltage
                     the SMU itself regulates) -- see docs/architecture.md
                     "Selectable EOC Voltage Source" for its limits.

ntc_loss_policy      what to do when a battery's NTC is lost mid-run
                     ("warn" default = keep running, today's behavior;
                     "stop_after_n" = abort after ntc_loss_max_consecutive
                     consecutive bad samples; "abort" = abort on the first
                     bad sample). Global defaults: Settings.NTC_LOSS_POLICY
                     / Settings.NTC_LOSS_MAX_CONSECUTIVE.

Pure logic, no hardware or config imports.
"""

from __future__ import annotations

EOC_SOURCE_DMM = "dmm"
EOC_SOURCE_SMU = "smu"
EOC_VOLTAGE_SOURCES = (EOC_SOURCE_DMM, EOC_SOURCE_SMU)

NTC_POLICY_WARN = "warn"
NTC_POLICY_STOP_AFTER_N = "stop_after_n"
NTC_POLICY_ABORT = "abort"
NTC_LOSS_POLICIES = (NTC_POLICY_WARN, NTC_POLICY_STOP_AFTER_N, NTC_POLICY_ABORT)


def resolve_eoc_voltage_source(test_setpoints) -> str:
    """The group's EOC voltage source ("dmm" when not declared). Raises ValueError on an unknown name."""
    source = (test_setpoints or {}).get("eoc_voltage_source", EOC_SOURCE_DMM)
    if source not in EOC_VOLTAGE_SOURCES:
        raise ValueError(f"unknown eoc_voltage_source {source!r} (expected one of {EOC_VOLTAGE_SOURCES})")
    return source


def select_eoc_voltage(source: str, dmm_v: float, smu_v: float) -> float:
    """The voltage the EOC test uses, given an already-validated source."""
    return smu_v if source == EOC_SOURCE_SMU else dmm_v


def resolve_ntc_loss_policy(test_setpoints, settings) -> tuple:
    """(policy, max_consecutive) -- group override, else Settings, else ("warn", 10)."""
    setpoints = test_setpoints or {}
    policy = setpoints.get("ntc_loss_policy", getattr(settings, "NTC_LOSS_POLICY", NTC_POLICY_WARN))
    n = setpoints.get("ntc_loss_max_consecutive", getattr(settings, "NTC_LOSS_MAX_CONSECUTIVE", 10))
    if policy not in NTC_LOSS_POLICIES:
        raise ValueError(f"unknown ntc_loss_policy {policy!r} (expected one of {NTC_LOSS_POLICIES})")
    if isinstance(n, bool) or not isinstance(n, int) or n < 1:
        raise ValueError(f"ntc_loss_max_consecutive must be an integer >= 1, got {n!r}")
    return policy, n


class NTCLossTracker:
    """
    Counts consecutive bad NTC samples AFTER the NTC has been seen working in
    this run (a battery with no NTC fitted from the start is the pre-check's
    concern, not a mid-run "loss"). update() returns True when the policy says
    the run must abort; with the default "warn" policy it never does.
    """

    def __init__(self, policy: str = NTC_POLICY_WARN, max_consecutive: int = 10):
        self.policy = policy
        self.max_consecutive = max_consecutive
        self.seen_good = False
        self.consecutive_bad = 0

    def update(self, ok) -> bool:
        """`ok`: True = valid reading, False = fault/absent/read error, None = NTC not monitored this sample."""
        if ok is None:
            return False
        if ok:
            self.seen_good = True
            self.consecutive_bad = 0
            return False
        if not self.seen_good:
            return False
        self.consecutive_bad += 1
        if self.policy == NTC_POLICY_ABORT:
            return True
        if self.policy == NTC_POLICY_STOP_AFTER_N:
            return self.consecutive_bad >= self.max_consecutive
        return False
