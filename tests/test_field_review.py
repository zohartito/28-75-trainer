from __future__ import annotations

import unittest
from collections import Counter
from itertools import product
from pathlib import Path

from trainer2875.field_review import (
    ALLOWED_DEVELOP_KEYS,
    build_adobe_mcp_handoff,
    image_quality_breakdown,
    image_quality_score,
    recommended_set,
)
from trainer2875.field_review_cli import build_field_review_summary

SCORE_TERMS = ["status", "tone", "contrast", "highlight_clip", "shadow_clip", "orientation"]


class FieldReviewTests(unittest.TestCase):
    def test_explicit_empty_handoff_selection_is_preserved(self) -> None:
        review = {"items": [candidate(1, "wide"), candidate(2, "tight")]}
        self.assertTrue(build_adobe_mcp_handoff(review, slug="test")["selection"]["recommended_set"])
        handoff = build_adobe_mcp_handoff(review, slug="test", recommended_shots=[])
        self.assertEqual(handoff["selection"]["recommended_set"], [])
        self.assertEqual(handoff["shoot"]["recommended_count"], 0)
        self.assertTrue(all(not photo["recommended"] for photo in handoff["photos"]))

    def test_recommended_set_spreads_role_picks_across_the_full_shoot(self) -> None:
        reviewed = []
        for role, shots in {
            "wide": [1, 2, 3, 30, 31, 32],
            "massing": [4, 5, 6],
            "facade": [7, 8, 9, 40, 41, 42],
            "tight": [10, 11, 12, 50, 51, 52],
        }.items():
            for shot in shots:
                reviewed.append(candidate(shot, role))

        selected = recommended_set(reviewed)

        self.assertEqual(len(selected), 12)
        self.assertNotEqual(selected, [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12])
        self.assertTrue(any(shot >= 30 for shot in selected if shot in {1, 2, 3, 30, 31, 32}))
        self.assertTrue(any(shot >= 40 for shot in selected if shot in {7, 8, 9, 40, 41, 42}))
        self.assertTrue(any(shot >= 50 for shot in selected if shot in {10, 11, 12, 50, 51, 52}))

    def test_adobe_mcp_handoff_is_planned_and_catalog_unresolved(self) -> None:
        items = []
        for role, shots in {
            "wide": [15, 30, 36],
            "massing": [16, 21, 43],
            "facade": [7, 27, 39],
            "tight": [23, 31, 54],
        }.items():
            for shot in shots:
                items.append(candidate(shot, role, status="candidate"))

        handoff = build_adobe_mcp_handoff(
            {"items": items},
            slug="field-test",
            recommended_shots=[7, 15, 16, 21, 23, 27, 30, 31, 36, 39, 43, 54],
            stale_recommended_sets=[[1, 7, 11, 13, 14, 15, 17, 18, 19, 20, 21, 25]],
        )

        recommended = [photo for photo in handoff["photos"] if photo["recommended"]]
        self.assertEqual(handoff["status"], "planned")
        self.assertEqual(len(recommended), 12)
        self.assertEqual(
            Counter(photo["role"] for photo in recommended),
            {
                "wide_context": 3,
                "massing_medium": 3,
                "facade_detail_context": 3,
                "tight_detail_compression": 3,
            },
        )
        self.assertTrue(all(photo["uuid"] is None for photo in handoff["photos"]))
        self.assertTrue(all(photo["catalog_path"] is None for photo in handoff["photos"]))
        self.assertTrue(all(photo["status"] == "planned" for photo in handoff["photos"]))
        self.assertTrue(all(photo["edit_intent"]["status"] == "planned" for photo in recommended))
        for photo in recommended:
            self.assertLessEqual(set(photo["edit_intent"]["develop_settings_planned"]), ALLOWED_DEVELOP_KEYS)

    def test_recommended_unknown_role_stays_planned_without_crashing(self) -> None:
        item = candidate(99, "tight")
        item["role"] = "unknown"
        item["metadata"]["focal_length"] = None

        handoff = build_adobe_mcp_handoff({"items": [item]}, slug="field-test", recommended_shots=[99])

        photo = handoff["photos"][0]
        self.assertTrue(photo["recommended"])
        self.assertEqual(photo["role"], "unknown")
        self.assertEqual(photo["edit_intent"]["status"], "planned")
        self.assertLessEqual(set(photo["edit_intent"]["develop_settings_planned"]), ALLOWED_DEVELOP_KEYS)


class ScoreBreakdownTests(unittest.TestCase):
    def test_breakdown_sums_to_pre_breakdown_scores_on_boundary_and_cap_fixtures(self) -> None:
        # Expected totals were produced by the pre-breakdown image_quality_score (commit 71f10db).
        fixtures = [
            ({}, 0.0),
            ({"status": "warn"}, -8.0),
            ({"status": "ok", "image_analysis": {"tone": "balanced", "contrast": 120}}, 8.0),
            ({"image_analysis": {"tone": "flat", "contrast": 220}}, 4.0),
            ({"image_analysis": {"tone": "dark", "contrast": 240}}, -2.0),
            ({"image_analysis": {"tone": "bright", "contrast": 241}}, -3.0),
            ({"image_analysis": {"contrast": 119.999}}, 0.0),
            ({"image_analysis": {"highlight_clip_pct": 10}}, -5.0),
            ({"image_analysis": {"highlight_clip_pct": 100}}, -5.0),
            ({"image_analysis": {"shadow_clip_pct": 15}}, -4.5),
            ({"image_analysis": {"shadow_clip_pct": 100}}, -4.5),
            ({"image_analysis": {"highlight_clip_pct": 0.3, "shadow_clip_pct": 0.7}}, -0.36),
            ({"image_analysis": {"highlight_clip_pct": 0.0013, "shadow_clip_pct": 0.0017}}, -0.001),
            ({"status": "ok", "metadata": {"orientation": "vertical"}, "image_analysis": {"tone": "balanced", "contrast": 150, "highlight_clip_pct": 3.3, "shadow_clip_pct": 7.1}}, 5.22),
        ]
        for item, expected in fixtures:
            with self.subTest(item=item):
                breakdown = image_quality_breakdown(item)
                self.assertEqual([term["term"] for term in breakdown["terms"]], SCORE_TERMS)
                self.assertEqual(image_quality_score(item), expected)
                self.assertEqual(breakdown["total"], expected)
                self.assertEqual(round(sum(term["contribution"] for term in breakdown["terms"]), 3), expected)

    def test_breakdown_matches_legacy_scorer_across_input_grid(self) -> None:
        for status, tone, contrast, highlight, shadow, orientation in product(
            [None, "ok", "warn", "candidate"],
            [None, "balanced", "flat", "bright", "dark", "odd"],
            [None, 0, 119.5, 120, 220, 240, 240.5, 255],
            [None, 0, 0.1, 9.99, 10, 55.5],
            [None, 0, 0.7, 14.9, 15, 99],
            [None, "vertical", "horizontal"],
        ):
            stats = {"tone": tone, "contrast": contrast, "highlight_clip_pct": highlight, "shadow_clip_pct": shadow}
            item = {"status": status, "image_analysis": stats, "metadata": {"orientation": orientation}}
            breakdown = image_quality_breakdown(item)
            legacy = legacy_image_quality_score(item)
            self.assertEqual(breakdown["total"], legacy)
            self.assertEqual(round(sum(term["contribution"] for term in breakdown["terms"]), 3), legacy)
            missing = {term["term"]: term["input_missing"] for term in breakdown["terms"]}
            self.assertEqual(missing["contrast"], contrast is None)
            self.assertEqual(missing["shadow_clip"], shadow is None)

    def test_breakdown_still_rejects_invalid_numeric_inputs(self) -> None:
        for stats in ({"contrast": 256}, {"highlight_clip_pct": -1}, {"shadow_clip_pct": float("nan")}, {"contrast": True}):
            with self.subTest(stats=stats), self.assertRaises(ValueError):
                image_quality_breakdown({"image_analysis": stats})

    def test_summary_explains_every_item_without_changing_spread_selection(self) -> None:
        items = []
        for shot, role in enumerate(["wide"] * 4 + ["massing"] * 3 + ["facade"] * 3 + ["tight"] * 3, start=1):
            items.append(candidate(shot, role))
        items[1]["image_analysis"]["highlight_clip_pct"] = 4
        items.append(candidate(14, "wide", status="warn"))
        items[-1]["image_analysis"].pop("contrast")
        selected = recommended_set(items)
        # Wide buckets are [1], [2], [3, 4]: clipped shot 2 still wins its own bucket, while
        # higher-scoring shot 3 ties shot 4 and the later shot wins.
        self.assertEqual(selected, [1, 2, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13])

        summary = build_field_review_summary(
            {"items": items}, review_path=Path("review.json"), slug="s", recommended_shots=selected
        )

        self.assertEqual(summary["recommended_set"], selected)
        evidence = summary["ranking_evidence"]
        self.assertEqual(evidence["version"], "ranking_evidence_v1")
        self.assertIn("not pixel-derived", evidence["input_provenance"])
        self.assertIn("not a global ranking", evidence["selection_scope"])
        self.assertIn("later shot", evidence["selection_scope"])
        self.assertEqual([row["trainer_shot"] for row in evidence["items"]], [item["plan"]["shot"] for item in items])
        for row, item in zip(evidence["items"], items):
            terms = row["score"]["terms"]
            self.assertEqual([term["term"] for term in terms], SCORE_TERMS)
            self.assertEqual(row["score"]["total"], legacy_image_quality_score(item))
            self.assertEqual(round(sum(term["contribution"] for term in terms), 3), row["score"]["total"])
            self.assertEqual(row["recommended"], row["trainer_shot"] in selected)
        by_shot = {row["trainer_shot"]: row for row in evidence["items"]}
        self.assertEqual(by_shot[2]["score"]["terms"][3]["contribution"], -2.0)
        self.assertEqual(by_shot[2]["score"]["terms"][3]["input_field"], "image_analysis.highlight_clip_pct")
        self.assertGreater(by_shot[3]["score"]["total"], by_shot[2]["score"]["total"])
        self.assertFalse(by_shot[3]["recommended"])
        self.assertFalse(by_shot[14]["eligible"])
        self.assertTrue(by_shot[14]["score"]["terms"][2]["input_missing"])


def legacy_image_quality_score(item: dict) -> float:
    """Frozen copy of the pre-breakdown scorer used as the regression oracle."""
    stats = item.get("image_analysis") or {}
    metadata = item.get("metadata") or {}
    score = 0.0
    if item.get("status") == "warn":
        score -= 8.0
    elif item.get("status") == "ok":
        score += 1.0
    tone = stats.get("tone")
    if tone == "balanced":
        score += 5.0
    elif tone == "flat":
        score += 2.0
    elif tone in {"bright", "dark"}:
        score -= 2.0
    contrast = stats.get("contrast")
    if contrast is not None:
        if 120 <= contrast <= 220:
            score += 2.0
        elif contrast > 240:
            score -= 1.0
    if stats.get("highlight_clip_pct") is not None:
        score -= min(stats["highlight_clip_pct"], 10.0) * 0.5
    if stats.get("shadow_clip_pct") is not None:
        score -= min(stats["shadow_clip_pct"], 15.0) * 0.3
    if metadata.get("orientation") == "vertical":
        score += 1.0
    return round(score, 3)


def candidate(shot: int, role: str, *, status: str = "candidate") -> dict:
    return {
        "plan": {"shot": shot},
        "role": role,
        "status": status,
        "source": f"/shoot/DSC{shot:05d}.ARW",
        "metadata": {
            "filename": f"{shot:02d}_DSC{shot:05d}.arw",
            "focal_length": {"wide": 28, "massing": 35, "facade": 50, "tight": 75}[role],
            "orientation": "horizontal",
            "camera": "Sony",
            "lens": "28-75mm",
        },
        "image_analysis": {
            "available": True,
            "tone": "balanced",
            "contrast": 150,
            "highlight_clip_pct": 0,
            "shadow_clip_pct": 0,
        },
        "notes": [f"{role} candidate"],
    }


if __name__ == "__main__":
    unittest.main()
