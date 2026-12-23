"""Report outputs must never replace a photo, a Lightroom sidecar or the report's own data."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import prepare_field_test_review as prepare
from trainer2875.contact_sheet import write_contact_sheet_html
from trainer2875.reporting import (
    validate_distinct_output_paths,
    validate_report_regeneration_paths,
    validate_review_output_locations,
    write_text_output,
)
from trainer2875.safeio import OutputDirectory, ReviewRoot


class ProtectOriginalsTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        # Not resolved: on macOS this is /var/..., an alias of /private/var/...
        self.root = Path(temporary.name)

    def original(self, name: str) -> Path:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"original")
        return path

    def test_report_does_not_replace_a_photo_or_sidecar_of_any_type(self) -> None:
        for name in ("a.heic", "a.HEIF", "a.avif", "a.xmp", "a.psd", "a.mov", "a.jxl", "no_extension", "a.HEIC.supplemental-metadata.json"):
            with self.subTest(name=name):
                photo = self.original(name)
                with self.assertRaises(ValueError):
                    write_text_output(photo, "report")
                self.assertEqual(photo.read_bytes(), b"original")

    def test_report_is_not_written_under_a_heic_name(self) -> None:
        with self.assertRaises(ValueError):
            write_text_output(self.root / "new.heic", "report")

    def test_existing_reports_can_still_be_replaced(self) -> None:
        for name in ("a.html", "a.json", "a.md", "a.plist"):
            with self.subTest(name=name):
                report = self.original(name)
                write_text_output(report, "report")
                self.assertEqual(report.read_text(encoding="utf-8"), "report")

    def test_contact_sheet_does_not_replace_a_photo_it_lists(self) -> None:
        photo = self.original("a.avif")
        with self.assertRaises(ValueError):
            write_contact_sheet_html([{"trainer_shot": 1, "source_path": str(photo)}], photo)
        self.assertEqual(photo.read_bytes(), b"original")

    def test_reviewed_folder_is_recognized_in_different_capitals(self) -> None:
        self.original("Pictures/a.jpg")
        other_case = self.root / "pictures"
        if not other_case.exists():
            self.skipTest("this disk treats different capitals as different folders")
        for output in (other_case / "review.html", other_case / "new" / "review.html"):
            with self.subTest(output=output), self.assertRaises(ValueError):
                validate_review_output_locations(self.root / "Pictures", output)

    def test_report_data_is_recognized_through_a_folder_alias(self) -> None:
        report = self.original("review.json")
        alias = report.resolve()
        if alias == report:
            self.skipTest("the temporary folder has no alias here")
        with self.assertRaises(ValueError):
            validate_report_regeneration_paths(report, alias)
        with self.assertRaises(ValueError):
            validate_distinct_output_paths(self.root / "new.html", alias.parent / "new.html")

    def test_report_data_is_recognized_through_a_hard_link(self) -> None:
        report = self.original("review.json")
        linked = self.root / "linked.json"
        linked.hardlink_to(report)
        with self.assertRaises(ValueError):
            validate_report_regeneration_paths(report, linked)

    def test_failed_copy_keeps_a_file_another_copy_job_made(self) -> None:
        source = self.original("source/a.jpg")
        theirs = self.original("destination/shot.jpg")
        with ReviewRoot(source.parent.resolve()) as source_root, OutputDirectory(theirs.parent.resolve()) as destination:
            with self.assertRaises(FileExistsError):
                prepare.copy_source_file(
                    source.resolve(), "shot.jpg", source_root=source_root, destination_root=destination
                )
        self.assertEqual(theirs.read_bytes(), b"original")

    def test_failed_copy_still_removes_its_own_partial_file(self) -> None:
        source = self.original("source/a.jpg")
        target = self.root / "destination"
        target.mkdir()
        with ReviewRoot(source.parent.resolve()) as source_root, OutputDirectory(target.resolve()) as destination:
            with patch.object(prepare, "copy_bounded", side_effect=ValueError("changed")), self.assertRaises(ValueError):
                prepare.copy_source_file(
                    source.resolve(), "shot.jpg", source_root=source_root, destination_root=destination
                )
        self.assertEqual(list(target.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
