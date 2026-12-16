import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

os.environ.setdefault('DATABASE_URL', 'postgresql+asyncpg://test:test@127.0.0.1:5432/test')
os.environ.setdefault('ADMIN_API_KEY', 'local-test-key')

from app import ml_paths
from app.api.admin.ml import artifact_info


class MLPathTests(unittest.TestCase):
    def test_runner_and_artifacts_use_one_selected_checkout(self):
        from app.services.ml_jobs import PROJECT_ROOT, SCRIPT
        self.assertEqual(SCRIPT, ml_paths.ML_DIR / 'scripts/run_absa_and_sbert.py')
        self.assertEqual(ml_paths.ML_DIR, ml_paths.BACKEND_ROOT.parent / 'cafind-machine-learning')
        self.assertEqual(PROJECT_ROOT, ml_paths.ML_DIR)
        self.assertEqual(ml_paths.ML_DATA_DIR, ml_paths.ML_DIR / 'data/processed')
        self.assertTrue(SCRIPT.is_file())

    def test_engine_resolves_standalone_source_and_index(self):
        selected = ml_paths.ML_DIR
        package = types.ModuleType('src')
        package.__path__ = [str(selected / 'src')]
        module = types.ModuleType('src.sbert_embedder')
        module.SemanticVibeEngine = Mock()
        entries = [entry for entry in sys.path if entry != str(selected)]
        with patch.object(sys, 'path', entries), \
             patch.dict(sys.modules, {'src': package, 'src.sbert_embedder': module}):
            result = ml_paths.create_semantic_engine()
            self.assertEqual(sys.path[0], str(selected))
            module.SemanticVibeEngine.assert_called_once_with(
                embeddings_path=selected / 'data/processed/cafe_embeddings.npy',
                id_map_path=selected / 'data/processed/cafe_id_map.json',
            )
            self.assertIs(result, module.SemanticVibeEngine.return_value)

    def test_standalone_modules_supply_backend_interfaces(self):
        from app.services.review_comparison import comparison_jobs
        pipeline = ml_paths.create_absa_pipeline()
        engine = ml_paths.create_semantic_engine()
        self.assertEqual(pipeline.__class__.__module__, 'src.absa_pipeline')
        self.assertEqual(engine.embeddings_path, ml_paths.ML_DATA_DIR / 'cafe_embeddings.npy')
        self.assertTrue(callable(engine.search_vibe))
        self.assertTrue(callable(engine.build_and_save_index))
        self.assertEqual(comparison_jobs.script, ml_paths.ML_DIR / 'scripts/compare_review_sizes.py')
        self.assertTrue(comparison_jobs.script.is_file())

    def test_artifact_metadata_reads_selected_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / 'cafe_id_map.json').write_text('[]', encoding='utf-8')
            with patch('app.api.admin.ml.ML_DATA_DIR', path):
                data = {record['name']: record for record in artifact_info()}
            self.assertFalse(data['cafe_embeddings.npy']['exists'])
            self.assertTrue(data['cafe_id_map.json']['exists'])
            self.assertEqual(data['cafe_id_map.json']['size'], 2)


if __name__ == '__main__':
    unittest.main()
