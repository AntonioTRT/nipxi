"""
Tests for the optional per-group decision-strategy keys (utils/test_options.py:
eoc_voltage_source, ntc_loss_policy), the case-insensitive PRODUCTION gate in
utils/validators.py, and the Startup Safety Sweep soft block
(utils/startup_faults.py + utils/group_hardware.py).

The invariant under test: a group that declares none of the new keys behaves
exactly as before (DMM for EOC, NTC loss only warned about).
"""

import unittest

import config.devices as dev_cfg
from config.settings import Settings
from utils import startup_faults
from utils.errors import GroupConfigurationError
from utils.group_hardware import resolve_group_hardware
from utils.test_options import (
    NTCLossTracker, resolve_eoc_voltage_source, resolve_ntc_loss_policy, select_eoc_voltage,
)
from utils.validators import validate_group_test_config


class EocVoltageSourceTests(unittest.TestCase):
    def test_default_is_dmm(self):
        self.assertEqual(resolve_eoc_voltage_source({}), "dmm")
        self.assertEqual(resolve_eoc_voltage_source(None), "dmm")

    def test_dmm_selects_dmm_voltage_and_smu_selects_smu_voltage(self):
        self.assertEqual(select_eoc_voltage("dmm", 3.9, 4.0), 3.9)
        self.assertEqual(select_eoc_voltage("smu", 3.9, 4.0), 4.0)

    def test_unknown_source_is_rejected(self):
        with self.assertRaises(ValueError):
            resolve_eoc_voltage_source({"eoc_voltage_source": "kelvin"})

    def test_b1_current_config_uses_dmm(self):
        self.assertEqual(resolve_eoc_voltage_source(dev_cfg.BATTERY_GROUPS["B1"]["test_setpoints"]), "dmm")


class NtcLossPolicyTests(unittest.TestCase):
    def test_default_is_warn_and_never_aborts(self):
        policy, n = resolve_ntc_loss_policy({}, Settings)
        self.assertEqual(policy, "warn")
        tracker = NTCLossTracker(policy, n)
        tracker.update(True)
        self.assertFalse(any(tracker.update(False) for _ in range(1000)))

    def test_abort_policy_aborts_on_first_loss_after_being_seen_working(self):
        t = NTCLossTracker("abort", 5)
        self.assertFalse(t.update(True))
        self.assertTrue(t.update(False))

    def test_stop_after_n_needs_n_consecutive_bad_samples(self):
        t = NTCLossTracker("stop_after_n", 3)
        t.update(True)
        self.assertFalse(t.update(False))
        self.assertFalse(t.update(False))
        self.assertTrue(t.update(False))

    def test_good_sample_resets_the_consecutive_count(self):
        t = NTCLossTracker("stop_after_n", 3)
        t.update(True)
        t.update(False)
        t.update(False)
        t.update(True)
        self.assertFalse(t.update(False))
        self.assertFalse(t.update(False))

    def test_an_ntc_never_seen_working_is_not_a_mid_run_loss(self):
        t = NTCLossTracker("abort", 1)
        self.assertFalse(any(t.update(False) for _ in range(10)))

    def test_unmonitored_samples_are_ignored(self):
        t = NTCLossTracker("abort", 1)
        t.update(True)
        self.assertFalse(t.update(None))

    def test_invalid_values_rejected(self):
        with self.assertRaises(ValueError):
            resolve_ntc_loss_policy({"ntc_loss_policy": "ignore"}, Settings)
        with self.assertRaises(ValueError):
            resolve_ntc_loss_policy({"ntc_loss_max_consecutive": 0}, Settings)
        with self.assertRaises(ValueError):
            resolve_ntc_loss_policy({"ntc_loss_max_consecutive": True}, Settings)


class _MutatesB1(unittest.TestCase):
    def setUp(self):
        self._sp = dict(dev_cfg.BATTERY_GROUPS["B1"]["test_setpoints"])
        self._mode = Settings.SYSTEM_MODE
        self.addCleanup(self._restore)

    def _restore(self):
        dev_cfg.BATTERY_GROUPS["B1"]["test_setpoints"] = self._sp
        Settings.SYSTEM_MODE = self._mode

    def _set(self, **overrides):
        sp = dict(self._sp)
        sp.update(overrides)
        dev_cfg.BATTERY_GROUPS["B1"]["test_setpoints"] = sp


class ValidatorTests(_MutatesB1):
    def test_unknown_eoc_source_rejected_before_hardware(self):
        self._set(eoc_voltage_source="bogus")
        with self.assertRaises(GroupConfigurationError):
            validate_group_test_config("B1")

    def test_unknown_ntc_policy_rejected(self):
        self._set(ntc_loss_policy="bogus")
        with self.assertRaises(GroupConfigurationError):
            validate_group_test_config("B1")

    def test_valid_options_accepted(self):
        self._set(eoc_voltage_source="smu", ntc_loss_policy="stop_after_n", ntc_loss_max_consecutive=5)
        validate_group_test_config("B1")

    def test_production_gate_is_case_insensitive(self):
        self._set(charge_timeout_s=3600)
        Settings.SYSTEM_MODE = "production"
        with self.assertRaises(GroupConfigurationError):
            validate_group_test_config("B1")


class StartupSweepSoftBlockTests(unittest.TestCase):
    def setUp(self):
        startup_faults.clear()
        self.addCleanup(startup_faults.clear)

    def test_no_faults_blocks_nothing(self):
        self.assertEqual(startup_faults.blocked_reasons_for_group("B1"), [])
        self.assertIsNotNone(resolve_group_hardware("B1", required_roles=("relay_matrix",)))

    def test_smu_fault_blocks_a_group_using_that_smu(self):
        smu = dev_cfg.BATTERY_GROUPS["B1"]["smu"]
        startup_faults.record("SMU", smu, "not verified OFF")
        messages = []
        self.assertIsNone(resolve_group_hardware("B1", on_fail=messages.append))
        self.assertIn("BLOCKED", messages[0])

    def test_relay_matrix_fault_blocks_every_group_on_that_matrix(self):
        matrix = dev_cfg.BATTERY_GROUPS["B1"]["relay_matrix"]
        startup_faults.record("RELAY", matrix, "open_all failed")
        for group, grp in dev_cfg.BATTERY_GROUPS.items():
            if grp.get("relay_matrix") == matrix:
                self.assertTrue(startup_faults.blocked_reasons_for_group(group), group)

    def test_sense_matrix_fault_blocks_the_group_that_routes_sense_through_it(self):
        sense_matrix = dev_cfg.SENSE_ROUTING[dev_cfg.BATTERY_GROUPS["B1"]["sense_channel"]]["relay_matrix"]
        startup_faults.record("RELAY", sense_matrix, "open_all failed")
        self.assertTrue(startup_faults.blocked_reasons_for_group("B1"))

    def test_unrelated_fault_does_not_block_the_group(self):
        startup_faults.record("SMU", "SOME_OTHER_SMU", "x")
        self.assertEqual(startup_faults.blocked_reasons_for_group("B1"), [])


class PathResistanceTests(unittest.TestCase):
    def test_charge_and_discharge_samples(self):
        from scripts.path_resistance import path_resistance_samples
        rows = [
            {"test_type": "charge", "smu_measured_v": 4.0, "dmm_measured_v": 3.6, "current_a": 0.5},
            {"test_type": "discharge", "smu_measured_v": 3.2, "dmm_measured_v": 3.6, "current_a": -0.5},
            {"test_type": "charge", "smu_measured_v": 4.0, "dmm_measured_v": 3.9, "current_a": 0.01},   # below min
            {"test_type": "monitor_scan", "smu_measured_v": 4.0, "dmm_measured_v": 3.6, "current_a": 0.5},
            {"test_type": "charge", "smu_measured_v": None, "dmm_measured_v": 3.6, "current_a": 0.5},
        ]
        samples = path_resistance_samples(rows)
        self.assertEqual(len(samples), 2)
        self.assertAlmostEqual(samples[0], 0.8)
        self.assertAlmostEqual(samples[1], 0.8)


class ReadonlyUriTests(unittest.TestCase):
    def test_clean_database_stays_immutable_and_wal_data_is_not_ignored(self):
        import os
        import tempfile
        from data.storage import _readonly_uri
        with tempfile.TemporaryDirectory() as d:
            db = os.path.join(d, "x.db")
            self.assertTrue(_readonly_uri(db).endswith("&immutable=1"))
            open(db + "-wal", "wb").close()                      # empty WAL: still clean
            self.assertTrue(_readonly_uri(db).endswith("&immutable=1"))
            with open(db + "-wal", "wb") as f:
                f.write(b"x" * 64)                               # committed-but-uncheckpointed data
            self.assertNotIn("immutable", _readonly_uri(db))


if __name__ == "__main__":
    unittest.main()
