import os
os.environ.setdefault('DATABASE_URL','postgresql+asyncpg://test:test@127.0.0.1:5432/test')
os.environ.setdefault('ADMIN_API_KEY','local-test-key')
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock,DEFAULT,Mock,patch
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.admin import comparison
from app.db.database import get_db
from app.services import review_comparison as service
from app.services.ml_jobs import MLJobs,supervise,write_state

app=FastAPI();app.include_router(comparison.router)


class ComparisonAPITests(unittest.TestCase):
    def setUp(self):
        db=SimpleNamespace(execute=AsyncMock(return_value=SimpleNamespace(scalar_one=lambda:2000)))
        async def fake_db():yield db
        app.dependency_overrides[get_db]=fake_db
        self.client=TestClient(app)
        self.payload={'sizes':'100,500,1000','query':'wifi cepat','seed':'42','repeats':'3'}

    def tearDown(self):app.dependency_overrides.clear()

    def test_csrf_input_limits_and_insufficient_data(self):
        self.assertEqual(self.client.post('/admin/ml/compare/start',data=self.payload).status_code,403)
        headers={'X-Cafind-Request':'dashboard','Origin':'https://other.example'}
        self.assertEqual(self.client.post('/admin/ml/compare/start',data=self.payload,headers=headers).status_code,403)
        for sizes in ['0','10001','abc','2500']:
            response=self.client.post('/admin/ml/compare/start',data=dict(self.payload,sizes=sizes),headers={'X-Cafind-Request':'dashboard'})
            self.assertEqual(response.status_code,400,response.text)
        response=self.client.post('/admin/ml/compare/start',data=dict(self.payload,repeats='6'),headers={'X-Cafind-Request':'dashboard'})
        self.assertEqual(response.status_code,422)

    def test_valid_start_forwards_exact_sample_sizes(self):
        with patch.object(comparison.jobs,'snapshot',return_value={'busy':False}), \
             patch.object(service,'start_comparison',return_value={'status':'queued'}) as start:
            response=self.client.post('/admin/ml/compare/start',data=self.payload,headers={'X-Cafind-Request':'dashboard'})
        self.assertEqual(response.status_code,202,response.text)
        self.assertEqual(start.call_args.args[:4],([100,500,1000],'wifi cepat',42,3))

    def test_paths_cannot_escape_reports_and_incomplete_report_is_not_exposed(self):
        for run_id in ['../secret','C:/secret','a'*31,'g'*32]:
            with self.assertRaises(ValueError):service.report_path(run_id)
        with tempfile.TemporaryDirectory() as directory,patch.object(service,'DIRECTORY',Path(directory)):
            rid='a'*32
            self.assertIsNone(service.read_report(rid))
            self.assertEqual(self.client.get('/admin/ml/compare/reports/'+rid+'/csv').status_code,404)

    def test_detached_supervisor_preserves_argument_arrays(self):
        with tempfile.TemporaryDirectory() as directory:
            manager=MLJobs(directory,Path(__file__))
            manager.lock_file.write_text('running')
            args=['--sizes','100','500','--query','wifi; echo never']
            write_state(manager.state_file,{'status':'queued','stage':0,'batch_size':32,'query':'wifi','runner_args':args})
            process=Mock(pid=123,stdout=iter(['--- STEP 4: Done ---\n']))
            process.wait.return_value=0
            with patch('app.services.ml_jobs.subprocess.Popen',return_value=process) as popen:
                supervise(directory,'python',str(Path(__file__)))
            self.assertEqual(popen.call_args.args[0],['python','-u',str(Path(__file__)),*args])
            self.assertNotIn('shell',popen.call_args.kwargs)
            self.assertEqual(manager.snapshot()['status'],'completed')

    def test_supervisor_exit_before_start_releases_job_lock(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = MLJobs(directory, Path(__file__))
            manager.lock_file.write_text('running', encoding='utf-8')
            write_state(manager.state_file, {'id': 'current', 'status': 'queued'})
            supervisor = Mock()
            supervisor.wait.return_value = 1

            manager._watch_supervisor(supervisor, 'previous')
            self.assertTrue(manager.snapshot()['busy'])
            manager._watch_supervisor(supervisor, 'current')

            state = manager.snapshot()
            self.assertEqual(state['status'], 'failed')
            self.assertEqual(state['exit_code'], 1)
            self.assertFalse(state['busy'])

    def test_state_retries_when_a_reader_blocks_replacement(self):
        replace = os.replace
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'latest.json'
            write_state(path, {'status': 'running'})
            with patch('app.services.ml_jobs.os.replace', wraps=replace,
                       side_effect=[PermissionError('file is in use'), DEFAULT]) as atomic_replace:
                write_state(path, {'status': 'completed'})
            self.assertEqual(json.loads(path.read_text(encoding='utf-8')), {'status': 'completed'})
            self.assertEqual(atomic_replace.call_count, 2)
            self.assertEqual(list(Path(directory).glob('*.tmp')), [])


if __name__=='__main__':unittest.main()
