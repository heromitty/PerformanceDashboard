import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, call, patch

from streamlit.testing.v1 import AppTest

import app
import data_loader


def dashboard():
    import app
    app.main()


class NavigationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.data = root / "SanitizedData"
        for name in ("SANITIZED_DATA_ROOT", "GRAPH_CACHE_ROOT", "HEATMAP_CACHE_ROOT", "STATISTICS_CACHE_ROOT"):
            self.enterContext(patch.object(app, name, root / getattr(app, name).name))
        for number, levels in [(1, ["L_Old"]), (2, ["L_Stage01", "L_Stage02"]), (3, ["L_Stage01"])]:
            folder = self.data / f"Rev{number}_test"
            folder.mkdir(parents=True)
            for level in levels:
                (folder / f"{level}-test.csv").touch()
        self.at = AppTest.from_function(dashboard, default_timeout=15)
        for name in ("load_frame_data", "calculate_statistics", "calculate_statistics_cache",
                     "calculate_over_budget_statistics", "save_statistics_cache"):
            guard = self.enterContext(patch.object(data_loader, name, side_effect=AssertionError))
            self.addCleanup(guard.assert_not_called)
        self.run_app()

    def run_app(self):
        self.at.run()
        self.assertFalse(self.at.exception)

    def open_level(self, level):
        self.at.button(key="detail:" + level).click()
        self.run_app()
        self.assertEqual(self.at.header[0].value, level)
        self.assertFalse(self.at.selectbox)
        self.assertFalse(self.at.radio)
        self.assertEqual(self.at.button[0].label, "戻る")

    def back(self):
        self.at.button[0].click()
        self.run_app()

    def revisions(self):
        return [box.value for box in self.at.selectbox]

    def test_overview_height(self):
        levels = [f"L_{i:03}" for i in range(100)]
        folder = self.data / "Rev1_test"
        (folder / "L_Old-test.csv").unlink()
        for level in levels:
            (folder / f"{level}-test.csv").touch()
        for revision, expected in [(3, ["L_Stage01"]), (1, levels),
                                   (2, ["L_Stage01", "L_Stage02"])]:
            with patch.object(app.st, "dataframe", wraps=app.st.dataframe) as table:
                self.at.selectbox[0].select(f"Rev{revision}_test").run()
            self.assertFalse(self.at.exception)
            self.assertEqual(list(self.at.dataframe[0].value.index), expected)
            self.assertEqual(table.call_args.kwargs["height"], "content")

    def test_overview_height_limit_and_empty(self):
        with patch.object(app.st, "dataframe") as table, patch.object(app.st, "info") as info:
            app._render_overview({}, {}, "Mean")
            info.assert_called_once()
            table.assert_not_called()
            for count, height in [(30, "content"), (284, "content"), (285, 10013), (300, 10538)]:
                items = dict.fromkeys(map(str, range(count)))
                app._render_overview(items, {}, "Mean")
                self.assertEqual(len(table.call_args.args[0].data), count)
                self.assertEqual(table.call_args.kwargs["height"], height)

    def test_navigation(self):
        at = self.at
        self.assertEqual(self.revisions(), ["Rev3_test", "Rev2_test"])
        self.assertEqual(at.radio[0].value, "Mean")
        levels = ["L_Old", "L_Stage01", "L_Stage02"]
        self.assertEqual([h.value for h in at.subheader], levels)
        self.assertEqual([b.key for b in at.button], ["detail:" + level for level in levels])
        self.assertEqual(len({app._level_anchor(x) for x in levels + ["日本語 / #"]}), 4)
        at.selectbox[0].select("Rev2_test").run()
        self.assertEqual(self.revisions(), ["Rev2_test", "Rev2_test"])
        at.selectbox[1].select("Rev3_test").run()
        at.radio[0].set_value("Max").run()
        self.open_level("L_Stage01")
        self.back()
        self.assertIn("#" + app._level_anchor("L_Stage01"), at.markdown[0].value)
        self.assertEqual(self.revisions(), ["Rev2_test", "Rev3_test"])
        self.assertEqual(at.radio[0].value, "Max")
        self.open_level("L_Stage02")
        self.assertEqual(at.dataframe[0].value.iloc[0, 1], "N/A")
        self.back()
        at.selectbox[0].select("Rev3_test").run()
        self.open_level("L_Stage01")
        self.back()
        self.assertEqual(self.revisions(), ["Rev3_test", "Rev3_test"])

    def test_deleted_revisions(self):
        self.open_level("L_Stage02")
        (self.data / "Rev3_test").rename(self.data / "removed")
        self.run_app()
        self.assertIn("Rev3_test", self.at.text[0].value)
        self.back()
        self.assertEqual(self.revisions(), ["Rev2_test", "Rev2_test"])
        self.open_level("L_Stage02")
        (self.data / "Rev2_test").rename(self.data / "removed2")
        self.back()
        self.assertEqual(self.revisions(), ["Rev1_test", None])
        self.assertTrue(self.at.selectbox[1].disabled)
        self.assertFalse(self.at.markdown and "移動" in self.at.markdown[0].value)
        self.open_level("L_Old")
        (self.data / "Rev1_test").rename(self.data / "removed1")
        self.run_app()
        self.back()
        self.assertTrue(self.at.warning)

    def test_read_scope(self):
        with patch.object(Path, "is_file", return_value=False) as exists, patch.object(app.st, "image") as image:
            self.run_app()
            exists.assert_not_called()
            image.assert_not_called()
        with patch.object(app, "_render_revision_trends") as trends, patch.object(
            app, "_load_stats", return_value=None
        ) as load, patch.object(Path, "is_file", return_value=True) as files, patch.object(
            app.st, "image"
        ) as image:
            self.open_level("L_Stage01")
            trends.assert_not_called()
            self.assertEqual([app._measurement_key(c.args[0]) for c in load.call_args_list],
                             [("Rev2_test", "L_Stage01"), ("Rev3_test", "L_Stage01")])
            self.assertIn("2件", self.at.warning[0].value)
            expected = [
                root / rev / ("L_Stage01" + suffix + ".png")
                for root, suffix in [(app.GRAPH_CACHE_ROOT, ""), (app.HEATMAP_CACHE_ROOT, "-FrameTime"),
                                     (app.HEATMAP_CACHE_ROOT, "-GameThreadTime"),
                                     (app.HEATMAP_CACHE_ROOT, "-RenderThreadTime"),
                                     (app.HEATMAP_CACHE_ROOT, "-GPUTime")]
                for rev in ("Rev3_test", "Rev2_test")
            ]
            self.assertEqual(image.call_args_list, [call(str(p), width="stretch") for p in expected])
            self.assertEqual(files.call_count, 10)
            self.assertIn("Rev2_test", self.at.text[3].value)
            self.assertEqual([m.value for m in self.at.markdown],
                             ["**FrameTime**", "**GameThread**", "**RenderThread**", "**GPU**"])

    def test_missing_and_same_revision(self):
        for level, count in [("L_Old", 0), ("L_Stage02", 1), ("L_Stage01", 2)]:
            with patch.object(app, "_load_stats", return_value=None) as load:
                self.open_level(level)
                self.assertEqual(load.call_count, count)
                self.assertEqual(len(self.at.warning), int(bool(count)))
                self.assertEqual(len(self.at.info), int(not count))
                self.assertEqual(sum(t.value == "N/A" for t in self.at.text), 10)
            self.back()
        self.at.selectbox[1].select("Rev3_test").run()
        with patch.object(app, "_load_stats", return_value=None) as load:
            self.open_level("L_Stage01")
            load.assert_called_once()

    def test_partial_heatmap(self):
        missing = app.HEATMAP_CACHE_ROOT / "Rev3_test" / "L_Stage01-GameThreadTime.png"
        with patch.object(Path, "is_file", autospec=True, side_effect=lambda path: path != missing), patch.object(
            app.st, "image"
        ) as image:
            self.open_level("L_Stage01")
            self.assertEqual(image.call_count, 9)
            self.assertEqual(sum(t.value == "N/A" for t in self.at.text), 1)
            self.assertTrue(image.call_args.args[0].endswith("L_Stage01-GPUTime.png"))

    def test_missing_image_and_read_failure(self):
        left, right = MagicMock(), MagicMock()
        with patch.object(app.st, "columns", return_value=(left, right)), patch.object(
            app.st, "image", side_effect=[OSError(), None]
        ) as image, patch.object(app.st, "warning") as warning, patch.object(app.st, "text") as text:
            app._render_cached_image(None, Path(__file__))
            text.assert_called_once_with("N/A")
            warning.assert_called_once()
            app._render_cached_image(Path(__file__), None)
            self.assertEqual(image.call_count, 2)
            self.assertEqual(text.call_count, 2)
            self.assertEqual(left.__enter__.call_count, 2)
            self.assertEqual(right.__enter__.call_count, 2)
