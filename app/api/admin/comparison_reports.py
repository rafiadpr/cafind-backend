"""Saved comparison reports shared by the connected and read-only dashboards."""
from typing import Literal

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from app.services import review_comparison as service

router = APIRouter()
DEFAULTS = {
    'sizes': '100,500,1000', 'seed': 42, 'repeats': 3,
    'query': 'tempat nyaman untuk kerja dengan wifi cepat',
}


def report_context(run, latest_run=''):
    if run:
        try:
            service.report_path(run)
        except ValueError:
            raise HTTPException(400, 'ID laporan tidak valid.')

    history = service.history()
    selected = run or latest_run or (history[0]['run_id'] if history else '')
    result = service.read_report(selected)
    defaults = dict(DEFAULTS)
    if result:
        defaults.update(
            sizes=','.join(map(str, result['sizes'])), query=result['query'],
            seed=result['seed'], repeats=result['repeats'],
        )
    return {
        'history': history, 'result': result, 'run_id': selected, 'viewed_run_id': run,
        'defaults': defaults,
        'max_total': max((row['total_seconds_mean'] for row in result['summary']), default=1) if result else 1,
        'completed_label': service.completed_time_wib(result['completed_at']) if result else '',
    }


@router.get('/reports/{run_id}/{kind}')
def download_report(run_id: str, kind: Literal['csv', 'json']):
    try:
        path = service.report_path(run_id, 'summary.csv' if kind == 'csv' else 'result.json')
    except ValueError:
        raise HTTPException(404, 'Laporan tidak ditemukan.')
    if not path.is_file():
        raise HTTPException(404, 'Laporan belum tersedia.')
    return FileResponse(
        path, filename=f'cafind-review-comparison-{run_id[:8]}.{kind}',
        media_type='text/csv' if kind == 'csv' else 'application/json',
    )
