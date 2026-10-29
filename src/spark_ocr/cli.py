import argparse,json,os
from pathlib import Path


def bootstrap():
    from huggingface_hub import snapshot_download
    manifest=json.loads(Path(__file__).with_name('models.json').read_text())
    root=Path(os.environ.get('OCR_MODELS_DIR','/models'))
    for key,spec in manifest.items():
        snapshot_download(repo_id=spec.get('repository') or 'PaddlePaddle/'+spec['model'],revision=spec['revision'],
                          local_dir=root/key,allow_patterns=spec.get('files',['inference.json','inference.pdiparams','inference.yml','config.json']),
                          ignore_patterns=spec.get('ignore',[]))
        print('Prepared '+key,flush=True)


def main():
    parser=argparse.ArgumentParser();parser.add_argument('action',choices=['serve','bootstrap'])
    parser.add_argument('--host',default='127.0.0.1');parser.add_argument('--port',type=int,default=8097)
    args=parser.parse_args()
    if args.action=='bootstrap':return bootstrap()
    import uvicorn
    from .server import create_app
    uvicorn.run(create_app(),host=args.host,port=args.port,access_log=False,log_level='warning')
