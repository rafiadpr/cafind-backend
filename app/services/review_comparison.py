"""Isolated experiment jobs and safe access to their completed reports."""
import json
from datetime import datetime,timedelta,timezone
from pathlib import Path
import re
import uuid

from app.ml_paths import ML_DIR
from app.services.ml_jobs import MLJobs, ROOT

DIRECTORY=ROOT/'.runtime/ml-comparisons'
comparison_jobs=MLJobs(DIRECTORY,ML_DIR/'scripts/compare_review_sizes.py')


def parse_sizes(text):
    try:
        values=sorted(set(int(n) for n in re.split(r'[\s,]+',text.strip()) if n))
    except ValueError:
        raise ValueError('Ukuran sampel harus bilangan bulat, dipisahkan koma atau spasi.')
    if not values or len(values)>8 or any(n<10 or n>10000 for n in values):
        raise ValueError('Gunakan 1 sampai 8 ukuran, masing-masing 10 sampai 10000 ulasan.')
    return values


def report_path(run_id, filename='result.json'):
    if not re.fullmatch(r'[a-f0-9]{32}',run_id or '') or filename not in ('result.json','summary.csv'):
        raise ValueError('ID laporan tidak valid.')
    return DIRECTORY/'runs'/run_id/filename


def read_report(run_id):
    if not run_id:return None
    try:
        path=report_path(run_id)
        result=json.loads(path.read_text(encoding='utf-8'))
        if result.get('status')!='completed':return None
        return result
    except (ValueError,FileNotFoundError,json.JSONDecodeError):
        return None


def completed_time_wib(value):
    try:
        stamp=datetime.fromisoformat(value.replace('Z','+00:00'))
        if stamp.tzinfo is None:stamp=stamp.replace(tzinfo=timezone.utc)
        return stamp.astimezone(timezone(timedelta(hours=7))).strftime('%d/%m/%Y %H:%M WIB')
    except (ValueError,TypeError,AttributeError):
        return 'Waktu tidak tersedia'


def history():
    records=[]
    root=DIRECTORY/'runs'
    if root.exists():
        for path in sorted(root.glob('*/result.json'),key=lambda p:p.stat().st_mtime,reverse=True)[:10]:
            result=read_report(path.parent.name)
            if result:
                records.append({'run_id':path.parent.name,'sizes':result['sizes'],
                    'completed_at':result['completed_at'],'completed_label':completed_time_wib(result['completed_at']),'query':result['query']})
    return records


def start_comparison(sizes,query,seed,repeats,settings):
    run_id=uuid.uuid4().hex
    args=['--sizes',*[str(n) for n in sizes],'--seed',str(seed),'--repeats',str(repeats),
          '--batch-size','32','--query',query,'--output-dir',str(DIRECTORY/'runs'/run_id)]
    return comparison_jobs.start(32,query,settings.DATABASE_URL,settings.ADMIN_API_KEY,
        settings.ML_PYTHON,runner_args=args,
        metadata={'run_id':run_id,'sizes':sizes,'seed':seed,'repeats':repeats})
