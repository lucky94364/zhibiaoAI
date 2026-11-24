"""Serve or work on a copied real synthetic acceptance; no shared DB mutation.

Settings/credentials are loaded only on the backend. Raw replies remain private.
The API never starts model tasks on GET; the separate serial worker owns work.
"""
import argparse, os, shutil, sqlite3, sys, subprocess
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'backend'))
from app.settings import Settings

def main():
    parser=argparse.ArgumentParser();parser.add_argument('mode',choices=['prepare','api','worker']);args=parser.parse_args()
    folder=ROOT/'var/acceptance/s10-live';folder.mkdir(parents=True,exist_ok=True)
    if args.mode=='prepare':
        if (folder/'app.db').exists():raise SystemExit('S10 copy already exists; preserved')
        source=ROOT/'var/acceptance/s09-real-20261123-230102'
        with sqlite3.connect(source/'app.db') as a,sqlite3.connect(folder/'app.db') as b:a.backup(b)
        shutil.copytree(source/'storage',folder/'storage');print('Prepared synthetic-only S10 acceptance copy');return
    os.environ.update(ZB_DATABASE_URL='sqlite:///'+str(folder/'app.db'),ZB_STORAGE_DIR=str(folder/'storage'),ZB_AI_PROVIDER='internal_model',ZB_OCR_PROVIDER='tesseract')
    if args.mode=='api':
        import uvicorn
        from app.main import create_app
        uvicorn.run(create_app(Settings()),host='127.0.0.1',port=8000,access_log=False)
    else:
        from app.tasks.worker import main
        sys.argv=[sys.argv[0]];main()
if __name__=='__main__':main()
