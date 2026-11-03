r"""Render and routing smoke checks without a database or network sockets.

Run: ..\backend\.venv\Scripts\python.exe verify_dashboard.py
"""
import os
import unittest
import json
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

os.environ.setdefault('DATABASE_URL', 'postgresql+asyncpg://test:test@127.0.0.1:5432/test')
os.environ.setdefault('ADMIN_API_KEY', 'local-test-key')

from starlette.requests import Request
from preview import app as demo_app, cafes, reviews, templates
from app.main import app
from app.api.admin.web import dashboard, admin_reviews_page
from app.api.admin.ml import start_ml
from app.services.ml_jobs import MLJobs, JobBusy, supervise, write_state, ROOT, SCRIPT
from fastapi import HTTPException
from sqlalchemy.dialects import postgresql


def request(path):
    return Request({'type': 'http', 'method': 'GET', 'path': path,
        'headers': [], 'scheme': 'http', 'server': ('localhost', 8001), 'query_string': b''})


def finish(coroutine):
    """Fake DB coroutines resolve immediately, so no socket-based event loop is needed."""
    try:
        coroutine.send(None)
    except StopIteration as result:
        return result.value
    finally:
        coroutine.close()
    raise AssertionError('Unexpected external async work')


class DashboardChecks(unittest.TestCase):
    def test_dashboard_database_aggregates_and_empty_database(self):
        for cafe_stats, review_stats, distribution in [((5, 4.7), (14, 9), [(5.0, 6), (4.0, 8)]), ((0, None), (0, 0), [])]:
            db = SimpleNamespace(execute=AsyncMock(side_effect=[
                SimpleNamespace(one=lambda: cafe_stats),
                SimpleNamespace(one=lambda: review_stats),
                SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: [])),
                SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: [])),
                SimpleNamespace(all=lambda: distribution),
            ]))
            response = finish(dashboard(request('/admin'), db))
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.context['total_reviews'], review_stats[0])
            self.assertEqual(response.context['processed_reviews'], review_stats[1])
            self.assertEqual(response.context['distribution'][0][1], 6 if distribution else 0)
            self.assertIn('Belum ada kafe', response.body.decode())

    def test_forms_render_correct_actions_and_escape_content(self):
        malicious = SimpleNamespace(**vars(cafes[0]))
        malicious.name = '<script>alert("x")</script>'
        for name, context, action in [
            ('cafes.html', {'cafes': [malicious]}, f'/admin/cafes/{malicious.id}/edit'),
            ('reviews.html', {'cafes': cafes, 'reviews': reviews}, f'/admin/reviews/{reviews[0].id}/edit'),
        ]:
            html = templates.get_template(name).render(request=request('/admin/' + name[:-5]), demo=False, **context)
            self.assertIn(action, html)
            self.assertIn('data-delete', html)
            self.assertNotIn('<script>alert', html)
            self.assertIn('method="post"', html)
        for name in ('cafes.html', 'reviews.html'):
            html = templates.get_template(name).render(request=request('/admin'), demo=True, cafes=[], reviews=[])
            self.assertIn('data-no-results', html)
            self.assertIn('disabled', html)

    def test_demo_has_no_mutating_routes(self):
        for route in demo_app.routes:
            self.assertFalse(set(getattr(route, 'methods', [])) & {'POST', 'PUT', 'PATCH', 'DELETE'})

    def test_app_routes_and_static_assets(self):
        routes = {getattr(route, 'path', '') for route in app.routes}
        routes.update(app.openapi()['paths'])
        self.assertTrue({'/', '/admin', '/admin/cafes', '/admin/reviews', '/static', '/health'} <= routes)

    def test_reviews_fetch_only_requested_page_with_database_filters(self):
        db = SimpleNamespace(execute=AsyncMock(side_effect=[
            SimpleNamespace(scalar_one=lambda: 8123),
            SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: reviews[:2])),
            SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: cafes)),
        ]))
        response = finish(admin_reviews_page(request('/admin/reviews'), db,
            page=3, page_size=20, q='kopi%_', status='pending'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['pagination']['total'], 8123)
        self.assertEqual(response.context['pagination']['start'], 41)
        statements = [call.args[0].compile(dialect=postgresql.dialect()) for call in db.execute.call_args_list]
        self.assertEqual(len(statements), 3)
        self.assertEqual(statements[1].params['param_1'], 20)
        self.assertEqual(statements[1].params['param_2'], 40)
        self.assertIn('reviews.published_at DESC, reviews.id DESC', str(statements[1]))
        self.assertIn('reviews.is_processed IS false', str(statements[0]))
        self.assertTrue(all('kopi/%/_' in query.params.values() for query in statements[:2]))
        html = response.body.decode()
        self.assertEqual(html.count('data-review-row'), 2)
        self.assertEqual(html.count('/edit"'), 2)
        self.assertIn('page=4', html)
        self.assertNotIn('data-search', html)

    def test_reviews_empty_database_and_out_of_range_page(self):
        for total, expected_page, offset in [(0, 1, 0), (25, 2, 20)]:
            db = SimpleNamespace(execute=AsyncMock(side_effect=[
                SimpleNamespace(scalar_one=lambda: total),
                SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: [])),
                SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: [])),
            ]))
            response = finish(admin_reviews_page(request('/admin/reviews'), db, page=9999))
            self.assertEqual(response.context['pagination']['page'], expected_page)
            statement = db.execute.call_args_list[1].args[0].compile()
            self.assertEqual(statement.params['param_2'], offset)
            self.assertEqual(response.body.decode().count('data-review-row'), 0)


class MLChecks(unittest.TestCase):
    def test_repository_runner_path(self):
        self.assertEqual(ROOT, Path(__file__).resolve().parent)
        self.assertEqual(SCRIPT, ROOT.parent / 'machine_learning/scripts/run_absa_and_sbert.py')
        self.assertTrue(SCRIPT.is_file())

    def test_detached_supervisor_executes_a_stub_script(self):
        # This exercises process launch and persistence without importing ML or a DB.
        with tempfile.TemporaryDirectory(prefix='cafind-ml-') as directory:
            script = Path(directory) / 'stub.py'
            script.write_text("print('--- STEP 1: ABSA ---', flush=True)\nprint('--- STEP 4: Verify ---', flush=True)\n", encoding='utf-8')
            jobs = MLJobs(Path(directory) / 'state', script)
            jobs.start(10, 'test', 'postgresql+asyncpg://unused', 'unused')
            deadline = time.monotonic() + 20
            while jobs.snapshot()['busy'] and time.monotonic() < deadline:
                time.sleep(0.1)
            result = MLJobs(jobs.directory).snapshot()
            self.assertFalse(result['busy'], result)
            self.assertEqual(result['status'], 'completed', result)
            self.assertEqual(result['stage'], 4)
            self.assertIn('STEP 4', result['log'])

    def test_runner_start_uses_fixed_arguments_and_blocks_duplicate_jobs(self):
        with tempfile.TemporaryDirectory(prefix='cafind-ml-') as directory:
            jobs = MLJobs(Path(directory) / 'state', Path(__file__))
            with patch('app.services.ml_jobs.subprocess.Popen') as popen:
                state = jobs.start(20, 'kopi; echo test', 'postgresql+asyncpg://fake', 'test')
                self.assertEqual(state['status'], 'queued')
                args, kwargs = popen.call_args
                self.assertNotIn('shell', kwargs)
                self.assertEqual(kwargs['env']['DATABASE_URL'], 'postgresql+asyncpg://fake')
                self.assertEqual(json.loads(jobs.state_file.read_text())['query'], 'kopi; echo test')
                with self.assertRaises(JobBusy):
                    jobs.start(20, 'another', 'postgresql+asyncpg://fake', 'test')
                self.assertEqual(popen.call_count, 1)

    def test_supervisor_success_failure_redaction_and_lock_cleanup(self):
        for code in (0, 1):
            with tempfile.TemporaryDirectory(prefix='cafind-ml-') as directory:
                jobs = MLJobs(directory, Path(__file__))
                jobs.lock_file.write_text('running')
                write_state(jobs.state_file, {'status': 'queued', 'stage': 0, 'batch_size': 10, 'query': 'kopi'})
                process = Mock(pid=123, stdout=iter(['--- STEP 1: ABSA ---\n',
                    '--- STEP 3: SBERT ---\n', 'postgresql+asyncpg://user:secret@localhost/db\n']))
                process.wait.return_value = code
                with patch('app.services.ml_jobs.subprocess.Popen', return_value=process) as popen:
                    supervise(directory, 'python', str(Path(__file__)))
                result = jobs.snapshot()
                self.assertEqual(result['status'], 'completed' if code == 0 else 'failed')
                self.assertEqual(result['stage'], 3)
                self.assertEqual(result['exit_code'], code)
                self.assertFalse(result['busy'])
                self.assertNotIn('secret', result['log'])
                self.assertIn('--batch-size', popen.call_args.args[0])

    def test_launch_failure_releases_lock(self):
        with tempfile.TemporaryDirectory(prefix='cafind-ml-') as directory:
            jobs = MLJobs(directory, Path(__file__))
            with patch('app.services.ml_jobs.subprocess.Popen', side_effect=OSError('failed')):
                with self.assertRaises(OSError):
                    jobs.start(20, 'kopi', 'postgresql+asyncpg://fake', 'test')
            self.assertFalse(jobs.snapshot()['busy'])
            self.assertEqual(jobs.snapshot()['status'], 'failed')

    def test_cross_site_start_is_rejected(self):
        for headers in ([], [(b'x-cafind-request', b'dashboard'), (b'origin', b'https://other.example')]):
            req = request('/admin/ml/start')
            req.scope['headers'] = headers
            with patch('app.api.admin.ml.jobs.start') as start:
                with self.assertRaises(HTTPException) as failure:
                    start_ml(req, batch_size=20, query='kopi')
                self.assertEqual(failure.exception.status_code, 403)
                start.assert_not_called()

    def test_ml_page_render_and_bounded_log(self):
        from preview import ml_page
        response = finish(ml_page(request('/admin/ml')))
        self.assertIn('Jalankan ABSA', response.body.decode())
        self.assertIn('ml-initial', response.body.decode())
        with tempfile.TemporaryDirectory(prefix='cafind-ml-') as directory:
            jobs = MLJobs(directory)
            jobs.log_file.write_text(('line\n' * 20000), encoding='utf-8')
            self.assertLess(len(jobs.snapshot()['log'].encode()), 66000)


if __name__ == '__main__':
    unittest.main(verbosity=2)
