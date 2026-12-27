from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock

import SampleData
import slicer

from DentalSegmentator import DentalSegmentatorWidget
from DentalSegmentatorLib import SegmentationWidget, Signal, ExportFormat
from .Utils import (
    DentalSegmentatorTestCase, get_test_multi_label_path, get_test_multi_label_path_with_segments_1_3_5,
    load_test_CT_volume
)


class MockLogic:
    def __init__(self):
        self.inferenceFinished = Signal()
        self.errorOccurred = Signal("str")
        self.progressInfo = Signal("str")
        self.startSegmentation = MagicMock()
        self.stopSegmentation = MagicMock()
        self.setParameter = MagicMock()
        self.waitForSegmentationFinished = MagicMock()
        self.loadSegmentation = MagicMock()
        self.loadSegmentation.side_effect = self.load_segmentation

    @staticmethod
    def load_segmentation():
        return slicer.util.loadSegmentation(get_test_multi_label_path())

    @staticmethod
    def load_segmentation_partial():
        return slicer.util.loadSegmentation(get_test_multi_label_path_with_segments_1_3_5())


class SegmentationWidgetTestCase(DentalSegmentatorTestCase):
    def setUp(self):
        super().setUp()
        self.logic = MockLogic()
        self.node = load_test_CT_volume()

        self.widget = SegmentationWidget(logic=self.logic)
        self.widget.inputSelector.setCurrentNode(self.node)
        self.widget.show()
        slicer.app.processEvents()

    def test_can_be_displayed(self):
        slicer.app.processEvents()

    def test_can_run_segmentation(self):
        slicer.app.processEvents()
        self.assertTrue(self.widget.applyButton.isEnabled())
        self.assertTrue(self.widget.inputSelector.isEnabled())
        self.assertTrue(self.widget.segmentationNodeSelector.isEnabled())
        self.assertFalse(self.widget.stopButton.isVisible())

        self.widget.applyButton.click()
        slicer.app.processEvents()
        self.assertFalse(self.widget.applyButton.isVisible())
        self.assertFalse(self.widget.inputSelector.isEnabled())
        self.assertFalse(self.widget.segmentationNodeSelector.isEnabled())
        self.assertTrue(self.widget.stopButton.isVisible())

        self.logic.startSegmentation.assert_called_once_with(self.node)
        self.logic.inferenceFinished()
        slicer.app.processEvents()

        self.assertTrue(self.widget.applyButton.isVisible())
        self.assertTrue(self.widget.inputSelector.isEnabled())
        self.assertTrue(self.widget.segmentationNodeSelector.isEnabled())
        self.assertFalse(self.widget.stopButton.isVisible())
        self.logic.loadSegmentation.assert_called_once()

    def test_can_kill_segmentation(self):
        self.widget.applyButton.click()
        self.logic.startSegmentation.assert_called_once()

        self.widget.stopButton.click()
        self.logic.stopSegmentation.assert_called_once()
        self.logic.waitForSegmentationFinished.assert_called_once()
        self.assertTrue(self.widget.applyButton.isVisible())
        self.assertFalse(self.widget.stopButton.isVisible())

    def test_loading_replaces_existing_segmentation_node(self):
        self.logic.inferenceFinished()
        slicer.app.processEvents()
        self.logic.inferenceFinished()
        slicer.app.processEvents()
        self.assertEqual(self.logic.loadSegmentation.call_count, 2)
        self.assertEqual(len(list(slicer.mrmlScene.GetNodesByClass("vtkMRMLSegmentationNode"))), 1)

    def test_loading_sets_correct_segment_names(self):
        self.logic.inferenceFinished()
        slicer.app.processEvents()
        node = self.widget.getCurrentSegmentationNode()
        self.assertIsNotNone(node)

        exp_names = {"Maxilla & Upper Skull", "Mandible", "Upper Teeth", "Lower Teeth", "Mandibular canal"}
        segmentation = node.GetSegmentation()
        segmentIds = [segmentation.GetNthSegmentID(i) for i in range(segmentation.GetNumberOfSegments())]
        segmentNames = {segmentation.GetSegment(segmentId).GetName() for segmentId in segmentIds}
        self.assertEqual(segmentNames, exp_names)

    def test_loading_sets_correct_names_when_segmentation_has_missing_segments(self):
        self.logic.loadSegmentation.side_effect = self.logic.load_segmentation_partial
        self.logic.inferenceFinished()
        slicer.app.processEvents()
        node = self.widget.getCurrentSegmentationNode()
        self.assertIsNotNone(node)

        exp_names = {"Maxilla & Upper Skull", "Upper Teeth", "Mandibular canal"}
        segmentation = node.GetSegmentation()
        segmentIds = [segmentation.GetNthSegmentID(i) for i in range(segmentation.GetNumberOfSegments())]
        segmentNames = {segmentation.GetSegment(segmentId).GetName() for segmentId in segmentIds}
        self.assertEqual(segmentNames, exp_names)

    def test_can_export_segmentation_to_file(self):
        self.logic.inferenceFinished()
        slicer.app.processEvents()
        self.widget.objCheckBox.setChecked(True)
        self.widget.stlCheckBox.setChecked(True)
        self.widget.niftiCheckBox.setChecked(True)
        self.widget.gltfCheckBox.setChecked(True)
        allFormats = self.widget.getSelectedExportFormats()
        self.assertEqual(
            allFormats,
            ExportFormat.NIFTI | ExportFormat.STL | ExportFormat.OBJ | ExportFormat.GLTF
        )

        with TemporaryDirectory() as tmp:
            self.widget.exportSegmentation(self.widget.getCurrentSegmentationNode(), tmp, allFormats)
            slicer.app.processEvents()

            tmpPath = Path(tmp)
            self.assertEqual(len(list(tmpPath.glob("*.stl"))), 5)
            self.assertEqual(len(list(tmpPath.glob("*.obj"))), 1)
            self.assertEqual(len(list(tmpPath.glob("*.nii.gz"))), 1)
            self.assertEqual(len(list(tmpPath.glob("*.gltf"))), 1)

    def test_synchronises_segmentation_selector_to_processed_volume(self):
        self.assertIsNone(self.widget.getCurrentSegmentationNode())
        self.logic.inferenceFinished()
        slicer.app.processEvents()
        self.assertIsNotNone(self.widget.getCurrentSegmentationNode())

        otherNode = SampleData.SampleDataLogic().downloadMRHead()
        self.widget.inputSelector.setCurrentNode(otherNode)
        self.assertIsNone(self.widget.getCurrentSegmentationNode())

        self.widget.inputSelector.setCurrentNode(self.node)
        self.assertIsNotNone(self.widget.getCurrentSegmentationNode())

    def test_handles_deleted_segmentations(self):
        self.logic.inferenceFinished()
        slicer.app.processEvents()

        otherNode = SampleData.SampleDataLogic().downloadMRHead()
        self.widget.inputSelector.setCurrentNode(otherNode)
        slicer.app.processEvents()

        self.widget.inputSelector.setCurrentNode(self.node)
        slicer.app.processEvents()
        slicer.mrmlScene.RemoveNode(self.widget.getCurrentSegmentationNode())

        self.widget.inputSelector.setCurrentNode(otherNode)
        slicer.app.processEvents()
        self.widget.inputSelector.setCurrentNode(self.node)
        slicer.app.processEvents()
        self.assertIsNone(self.widget.getCurrentSegmentationNode())

    def test_handles_cleared_scene(self):
        prev_node = self.widget.segmentEditorNode
        slicer.mrmlScene.Clear()
        slicer.app.processEvents()
        self.widget.inputSelector.setCurrentNode(SampleData.SampleDataLogic().downloadMRHead())
        self.widget.applyButton.click()
        slicer.app.processEvents()
        self.logic.inferenceFinished()
        slicer.app.processEvents()
        self.assertTrue(self.widget.applyButton.isVisible())
        self.assertNotEqual(prev_node, self.widget.segmentEditorWidget)

    def test_clearing_scene_mid_inference_stops_inference(self):
        self.widget.applyButton.click()
        slicer.app.processEvents()
        slicer.mrmlScene.Clear()
        slicer.app.processEvents()
        self.assertTrue(self.widget.applyButton.isVisible())
        self.logic.stopSegmentation.assert_called_once()

    def test_segment_editor_shortcuts_are_only_enabled_when_module_is_entered(self):
        editor = MagicMock()
        self.widget.segmentEditorWidget = editor
        moduleWidget = MagicMock(segmentationWidget=self.widget)

        DentalSegmentatorWidget.enter(moduleWidget)
        editor.installKeyboardShortcuts.assert_called_once_with()
        editor.uninstallKeyboardShortcuts.assert_not_called()

        DentalSegmentatorWidget.exit(moduleWidget)
        editor.setActiveEffect.assert_called_once_with(None)
        editor.uninstallKeyboardShortcuts.assert_called_once_with()

    def test_toggle_layout(self):
        layoutManager = slicer.app.layoutManager()
        layoutManager.setLayout(slicer.vtkMRMLLayoutNode.SlicerLayoutFourUpView)
        viewNode = layoutManager.threeDWidget(0).mrmlViewNode()
        defaultViewNode = slicer.vtkMRMLViewNode()

        self.assertFalse(self.widget.toggleLayoutButton.isChecked())
        self.assertEqual(layoutManager.layout, slicer.vtkMRMLLayoutNode.SlicerLayoutFourUpView)

        # Toggle on
        self.widget.toggleLayoutButton.click()
        slicer.app.processEvents()
        self.assertTrue(self.widget.toggleLayoutButton.isChecked())
        self.assertEqual(layoutManager.layout, slicer.vtkMRMLLayoutNode.SlicerLayoutConventionalWidescreenView)
        self.assertEqual(viewNode.GetBackgroundColor(), (1.0, 1.0, 1.0))
        self.assertEqual(viewNode.GetBackgroundColor2(), (1.0, 1.0, 1.0))
        self.assertEqual(viewNode.GetBoxVisible(), 0)
        self.assertEqual(viewNode.GetAxisLabelsVisible(), 0)

        # Toggle off restores previous layout and default 3D view properties
        self.widget.toggleLayoutButton.click()
        slicer.app.processEvents()
        self.assertFalse(self.widget.toggleLayoutButton.isChecked())
        self.assertEqual(layoutManager.layout, slicer.vtkMRMLLayoutNode.SlicerLayoutFourUpView)
        self.assertEqual(viewNode.GetBackgroundColor(), defaultViewNode.GetBackgroundColor())
        self.assertEqual(viewNode.GetBackgroundColor2(), defaultViewNode.GetBackgroundColor2())
        self.assertEqual(viewNode.GetBoxVisible(), defaultViewNode.GetBoxVisible())
        self.assertEqual(viewNode.GetAxisLabelsVisible(), defaultViewNode.GetAxisLabelsVisible())

    def test_toggle_layout_preserves_user_changed_layout_when_toggled_back(self):
        layoutManager = slicer.app.layoutManager()
        layoutManager.setLayout(slicer.vtkMRMLLayoutNode.SlicerLayoutFourUpView)

        self.widget.toggleLayoutButton.click()
        slicer.app.processEvents()
        self.assertEqual(layoutManager.layout, slicer.vtkMRMLLayoutNode.SlicerLayoutConventionalWidescreenView)

        layoutManager.setLayout(slicer.vtkMRMLLayoutNode.SlicerLayoutOneUp3DView)
        self.widget.toggleLayoutButton.click()
        slicer.app.processEvents()
        self.assertEqual(layoutManager.layout, slicer.vtkMRMLLayoutNode.SlicerLayoutOneUp3DView)
