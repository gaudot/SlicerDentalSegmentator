import json
import tempfile
import zipfile
from pathlib import Path
from typing import Optional, Callable

import qt
import slicer


def hasInternetConnection(timeOut_sec=2) -> bool:
    """
    Check if user has access to the internet.
    """
    import requests
    try:
        requests.get("https://www.google.com", timeout=timeOut_sec)
        return True
    except requests.RequestException:
        return False


class PythonDependencyChecker:
    """
    Class responsible for installing the Modules dependencies and downloading the model weights.
    """

    def __init__(
            self,
            repoPath: Optional[str] = None,
            destWeightFolder: Optional[Path] = None,
            hasInternetConnectionF: Optional[Callable[[], bool]] = None,
            errorDisplayF=None
    ):
        """
        :param repoPath: Optional path to the github repository from which the weights will be downloaded from.
        :param destWeightFolder: Optional path to where the weights will be saved.
        :param hasInternetConnectionF: Optional function returning True when internet connection is available, False
            otherwise.
        :param errorDisplayF: Optional function used to display error information.
        """
        from .SegmentationWidget import SegmentationWidget
        self.dependencyChecked = False
        self.destWeightFolder = Path(destWeightFolder or SegmentationWidget.nnUnetFolder())
        self.repo_path = repoPath or "gaudot/SlicerDentalSegmentator"
        self.hasInternetConnectionF = hasInternetConnectionF or hasInternetConnection
        self.errorDisplay = errorDisplayF or slicer.util.errorDisplay
        self._ensurePipDependencies()

    def downloadWeightsIfNeeded(self, progressCallback):
        if self.areWeightsMissing():
            return self.downloadWeights(progressCallback)

        elif self.areWeightsOutdated():
            ret = qt.QMessageBox.question(
                None,
                "New weights are available",
                "New weights are available. Would you like to download them?"
            )
            if ret == qt.QMessageBox.Yes:
                return self.downloadWeights(progressCallback)
        return True

    def areWeightsMissing(self):
        return self.getDatasetPath() is None

    def getLatestReleaseUrl(self) -> str | None:
        try:
            from github import Github, GithubException
            from requests import RequestException
        except ImportError:
            return None

        try:
            g = Github()
            repo = g.get_repo(self.repo_path)
            assets = [asset for release in repo.get_releases() for asset in release.get_assets()]
            return assets[0].browser_download_url
        except (GithubException, RequestException, IndexError):
            return None

    def areWeightsOutdated(self) -> bool:
        """
        :returns: True if weights information are missing or internet connection is available and weights information
            don't match the ones on the GitHub page. False otherwise.
        """
        if not self.getWeightDownloadInfoPath().exists():
            return self.areWeightsMissing()

        if not self.hasInternetConnectionF():
            return False

        latestUrl = self.getLatestReleaseUrl()
        if latestUrl is None:
            return False

        return self.getLastDownloadedWeights() != latestUrl

    def getDestWeightFolder(self):
        return self.destWeightFolder

    def getDatasetPath(self):
        try:
            return next(self.destWeightFolder.rglob("dataset.json"))
        except StopIteration:
            return None

    def getWeightDownloadInfoPath(self):
        return self.destWeightFolder / "download_info.json"

    def getLastDownloadedWeights(self):
        if not self.getWeightDownloadInfoPath().exists():
            return None

        with open(self.getWeightDownloadInfoPath(), "r") as f:
            return json.loads(f.read()).get("download_url")

    def downloadWeights(self, progressCallback) -> bool:
        """
        Downloads the weights from the GitHub page and replaces the content of the weight folder.
        If the download fails or the archive is invalid, keeps the current weights unchanged.

        :returns: True if download was successful. False in case of no internet or failure during download.
        """
        import shutil
        import requests

        progressCallback("Downloading model weights...")
        if not self.hasInternetConnectionF():
            self.errorDisplay(
                "Failed to download weights (no internet connection). "
                "Please retry or manually install them to proceed.\n"
                "To manually install the weights, please refer to the documentation here :\n"
                "https://github.com/gaudot/SlicerDentalSegmentator",
            )
            return False

        try:
            download_url = self.getLatestReleaseUrl()
            if download_url is None:
                raise RuntimeError("Failed to get the weights download URL from GitHub.")

            session = requests.Session()
            response = session.get(download_url, stream=True, timeout=30)
            response.raise_for_status()

            with tempfile.TemporaryDirectory() as tmpDir:
                zipPath = Path(tmpDir) / download_url.split("/")[-1]
                with open(zipPath, "wb") as f:
                    for chunk in response.iter_content(1024 * 1024):
                        f.write(chunk)

                # Only remove the current weights once the new archive is complete
                self.checkWeightsArchive(zipPath)
                if self.destWeightFolder.exists():
                    shutil.rmtree(self.destWeightFolder)
                self.destWeightFolder.mkdir(parents=True, exist_ok=True)
                self.extractWeightsToWeightsFolder(zipPath)

            self.writeDownloadInfoURL(download_url)
            return True
        except Exception:  # noqa
            import traceback
            self.errorDisplay(
                "Failed to download weights. Please retry or manually install them to proceed.\n"
                "To manually install the weights, please refer to the documentation here :\n"
                "https://github.com/gaudot/SlicerDentalSegmentator",
                detailedText=traceback.format_exc()
            )
            return False

    @staticmethod
    def checkWeightsArchive(zipPath):
        """
        Raises an exception if the archive is not a zip file, is corrupted or doesn't contain any model.
        """
        with zipfile.ZipFile(zipPath, "r") as f:
            corruptedFile = f.testzip()
            hasModel = any(Path(name).name == "dataset.json" for name in f.namelist())
        if corruptedFile is not None:
            raise zipfile.BadZipFile(f"Corrupted file in weights archive: {corruptedFile}")
        if not hasModel:
            raise RuntimeError("No dataset.json file found in weights archive.")

    def extractWeightsToWeightsFolder(self, zipPath):
        """
        Extracts the archive to the weight folder. If the extraction fails, removes the partially extracted weights so
        that they are downloaded again on next run.
        """
        import shutil

        try:
            with zipfile.ZipFile(zipPath, "r") as f:
                f.extractall(self.destWeightFolder)
        except Exception:
            shutil.rmtree(self.destWeightFolder, ignore_errors=True)
            raise

    def writeDownloadInfoURL(self, download_url):
        self.getWeightDownloadInfoPath().write_text(json.dumps({"download_url": download_url}))

    def _ensurePipDependencies(self):
        if not self.hasInternetConnectionF():
            return

        try:
            import github  # noqa
            return
        except ImportError:
            pass

        try:
            slicer.util.pip_install("PyGithub")
        except Exception as e:
            _errorMsg = (
                "Failed to install PyGithub.\n"
                "Downloading the weights from Github is currently not available.\n\n"
                f"\nInstall error: {e}")
            self.errorDisplay(_errorMsg)
