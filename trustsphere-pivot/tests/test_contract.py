from __future__ import annotations

import unittest

from trustsphere_pivot.contract import reason_codes, validate_queue_row


def valid_row() -> dict[str, object]:
    return {
        "regulatory_exposure_band": "CRITICAL",
        "urgency_band": "BREACHED",
        "monetary_exposure_band": "TOP_5_PERCENT",
        "unresolved_entity_flag": False,
        "related_alert_count": 2,
    }


class ContractTests(unittest.TestCase):
    def test_reasons_are_operational_and_explainable(self) -> None:
        self.assertEqual(
            reason_codes(valid_row()),
            [
                "CRITICAL_REGULATORY_EXPOSURE",
                "SLA_BREACHED",
                "TOP_5_PERCENT_AMOUNT",
                "CONSOLIDATION_CANDIDATE",
            ],
        )

    def test_predictive_and_outcome_fields_are_rejected(self) -> None:
        row = valid_row()
        row["resolution_code"] = "TRUE_POSITIVE"
        with self.assertRaises(ValueError):
            validate_queue_row(row)

    def test_legacy_score_is_rejected(self) -> None:
        row = valid_row()
        row["overall_risk_score"] = 99
        with self.assertRaises(ValueError):
            validate_queue_row(row)

    def test_unknown_band_is_rejected(self) -> None:
        row = valid_row()
        row["regulatory_exposure_band"] = "VERY_RISKY"
        with self.assertRaises(ValueError):
            validate_queue_row(row)


if __name__ == "__main__":
    unittest.main()

