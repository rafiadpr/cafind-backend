"""Check the standalone ML contracts without changing the real database/index."""
import builtins
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

os.environ.setdefault('DATABASE_URL', 'postgresql+asyncpg://test:test@127.0.0.1:5432/test')
os.environ.setdefault('ADMIN_API_KEY', 'local-test-key')

from app.ml_paths import ML_DIR, _use_ml_checkout

_use_ml_checkout()
from scripts import run_absa_and_sbert as runner
from src.absa_pipeline import process_reviews_and_save_to_db
from src.sbert_embedder import SBERTModelManager


class DatabaseSyncTests(unittest.IsolatedAsyncioTestCase):
    async def test_runner_loads_backend_environment_before_importing_models(self):
        original_import = builtins.__import__

        def check_import(name, *args, **kwargs):
            if name == 'app.db.models':
                load.assert_called_once_with(runner.BACKEND_DIR / '.env')
                raise RuntimeError('stop before database access')
            return original_import(name, *args, **kwargs)

        with patch('dotenv.load_dotenv') as load, patch('builtins.__import__', side_effect=check_import):
            with self.assertRaisesRegex(RuntimeError, 'stop before database access'):
                await runner.run_pipeline()

    async def test_sync_saves_aspects_and_marks_reviews_with_raw_text_fallback(self):
        reviews = [SimpleNamespace(id=uuid4(), cafe_id=uuid4(), text=text,
                                   raw_text=raw, is_processed=False)
                   for text, raw in [('wifi cepat', ''), ('', 'harga mahal'), ('', '')]]
        session = SimpleNamespace(
            execute=AsyncMock(return_value=Mock(scalars=lambda: Mock(all=lambda: reviews))),
            add_all=Mock(), commit=AsyncMock())
        stats = await process_reviews_and_save_to_db(session, batch_size=1)
        self.assertEqual(stats, {'processed_reviews': 3, 'inserted_aspects': 2})
        self.assertTrue(all(review.is_processed for review in reviews))
        saved = [row for call in session.add_all.call_args_list for row in call.args[0]]
        self.assertEqual([(row.review_id, row.aspect.value, row.sentiment.value) for row in saved],
                         [(reviews[0].id, 'facility', 'positive'), (reviews[1].id, 'price', 'negative')])
        self.assertEqual(session.commit.await_count, 3)

    async def test_empty_database_does_not_commit(self):
        session = SimpleNamespace(
            execute=AsyncMock(return_value=Mock(scalars=lambda: Mock(all=lambda: []))),
            commit=AsyncMock())
        self.assertEqual(await process_reviews_and_save_to_db(session),
                         {'processed_reviews': 0, 'inserted_aspects': 0})
        session.commit.assert_not_awaited()

    async def test_runner_releases_database_on_processing_failure(self):
        engine = Mock(dispose=AsyncMock())
        session = Mock()
        context = Mock(__aenter__=AsyncMock(return_value=session),
                       __aexit__=AsyncMock(return_value=False))
        with patch.object(runner, 'get_async_engine', return_value=engine), \
             patch('sqlalchemy.ext.asyncio.async_sessionmaker', return_value=Mock(return_value=context)), \
             patch('src.absa_pipeline.process_reviews_and_save_to_db', AsyncMock(side_effect=RuntimeError('test failure'))):
            with self.assertRaisesRegex(RuntimeError, 'test failure'):
                await runner.run_pipeline()
        engine.dispose.assert_awaited_once()


class RunnerTests(unittest.TestCase):
    def test_backend_arguments_select_database_pipeline(self):
        with patch.object(sys, 'argv', ['runner', '--batch-size', '25', '--query', 'wifi']), \
             patch.object(runner, 'run_pipeline', new_callable=AsyncMock) as run:
            runner.main()
        run.assert_awaited_once_with(batch_size=25, test_query='wifi')
        self.assertEqual(runner.ML_DIR, ML_DIR)
        self.assertEqual(runner.BACKEND_DIR, ML_DIR.parent / 'cafind-backend')

    def test_json_preview_still_builds_searchable_index(self):
        import numpy as np
        encoder = Mock()
        encoder.encode.side_effect = lambda texts, **kwargs: np.array([[1., 0.] for _ in texts])
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(SBERTModelManager, 'get_model', return_value=encoder):
            results = runner.run_preview([
                {'cafe_id': 'a', 'name': 'Cafe A', 'reviews': ['wifi cepat tapi harga mahal']}
            ], 'wifi', directory, aspect='facility')
            self.assertEqual([row['cafe_id'] for row in results], ['a'])
            self.assertEqual(results[0]['absa_profile'], {'facility': 'positive', 'price': 'negative'})
            self.assertTrue((Path(directory) / 'cafe_embeddings.npy').is_file())


if __name__ == '__main__':
    unittest.main()
