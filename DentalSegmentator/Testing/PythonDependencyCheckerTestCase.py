import io
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

import qt
import requests

from DentalSegmentatorLib.PythonDependencyChecker import PythonDependencyChecker, hasInternetConnection
from .Utils import DentalSegmentatorTestCase

NEW_URL = "https://github.com/new/weights.zip"
OLD_URL = "https://github.com/old/weights.zip"


def createWeightsArchive(fileName="Dataset/dataset.json") -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as f:
        f.writestr(fileName, "new")
    return buffer.getvalue()


class PythonDependencyCheckerTestCase(DentalSegmentatorTestCase):
    def setUp(self):
        super().setUp()
        tmpDir = TemporaryDirectory()
        self.addCleanup(tmpDir.cleanup)
        self.weightFolder = Path(tmpDir.name) / "ML"
        self.errorDisplay = MagicMock()
        self.deps = PythonDependencyChecker(
            destWeightFolder=self.weightFolder,
            hasInternetConnectionF=MagicMock(return_value=True),
            errorDisplayF=self.errorDisplay
        )
        self.deps.getLatestReleaseUrl = MagicMock(return_value=NEW_URL)

        # Install outdated weights
        dataset = self.weightFolder / "Dataset" / "dataset.json"
        dataset.parent.mkdir(parents=True)
        dataset.write_text("old")
        self.deps.writeDownloadInfoURL(OLD_URL)

    def downloadWeights(self, content):
        response = MagicMock()
        response.iter_content.return_value = [content]
        with patch("requests.Session.get", return_value=response):
            return self.deps.downloadWeights(MagicMock())

    def assertCurrentWeights(self, content, url):
        self.assertEqual(self.deps.getDatasetPath().read_text(), content)
        self.assertEqual(self.deps.getLastDownloadedWeights(), url)

    def test_download_replaces_current_weights(self):
        self.assertTrue(self.downloadWeights(createWeightsArchive()))
        self.assertCurrentWeights("new", NEW_URL)
        self.errorDisplay.assert_not_called()

    def test_failed_download_keeps_current_weights(self):
        invalidArchives = {
            "truncated": createWeightsArchive()[:-10],
            "corrupted": createWeightsArchive().replace(b"new", b"bad"),
            "no model": createWeightsArchive("readme.txt"),
        }
        for name, content in invalidArchives.items():
            with self.subTest(name):
                self.errorDisplay.reset_mock()
                self.assertFalse(self.downloadWeights(content))
                self.assertCurrentWeights("old", OLD_URL)
                self.errorDisplay.assert_called_once()

    def test_failed_extraction_does_not_leave_partial_weights(self):
        def extractPartially(_, folder):
            (Path(folder) / "dataset.json").write_text("partial")
            raise OSError("No space left on device")

        with patch("zipfile.ZipFile.extractall", autospec=True, side_effect=extractPartially):
            self.assertFalse(self.downloadWeights(createWeightsArchive()))
        self.assertTrue(self.deps.areWeightsMissing())
        self.errorDisplay.assert_called_once()

    def test_unavailable_release_url_keeps_current_weights(self):
        self.deps.getLatestReleaseUrl.return_value = None
        self.assertFalse(self.deps.downloadWeights(MagicMock()))
        self.assertCurrentWeights("old", OLD_URL)
        self.errorDisplay.assert_called_once()

    def test_new_weights_are_only_downloaded_when_user_accepts(self):
        yes, no = qt.QMessageBox.Yes, qt.QMessageBox.No
        for answer, expDownload in [(no, False), (yes, True)]:
            with self.subTest(expDownload=expDownload):
                self.deps.downloadWeights = MagicMock(return_value=True)
                messageBox = MagicMock(Yes=yes, No=no)
                messageBox.question.return_value = answer
                with patch.object(qt, "QMessageBox", messageBox):
                    self.assertTrue(self.deps.downloadWeightsIfNeeded(MagicMock()))
                self.assertEqual(self.deps.downloadWeights.called, expDownload)

    def test_weights_are_up_to_date_when_github_is_unreachable(self):
        del self.deps.getLatestReleaseUrl
        with patch("github.Github.get_repo", side_effect=requests.ReadTimeout()):
            self.assertFalse(self.deps.areWeightsOutdated())

    def test_connection_timeout_is_reported_as_no_connection(self):
        with patch("requests.get", side_effect=requests.ReadTimeout()):
            self.assertFalse(hasInternetConnection())
