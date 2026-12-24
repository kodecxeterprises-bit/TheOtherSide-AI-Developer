import unittest

from backend.character_pipeline import pipeline_status


class CharacterPipelineTests(unittest.TestCase):
    def test_status_is_free_first_and_reports_supported_formats(self):
        status = pipeline_status()
        self.assertTrue(status["ok"])
        self.assertIn(".fbx", status["supported_inputs"])
        self.assertIn(".glb", status["supported_outputs"])
        self.assertTrue(any("stylized procedural starter" in item for item in status["limitations"]))
        self.assertTrue(any("starter meshes" in item for item in status["capabilities"]))
        self.assertTrue(any("armature" in item.lower() for item in status["capabilities"]))
        self.assertTrue(any("production skinning" in item.lower() for item in status["limitations"]))


if __name__ == "__main__":
    unittest.main()
