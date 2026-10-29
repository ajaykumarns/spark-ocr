"""Add the GPU Kannada model to the existing OCR key. Preserve other config."""
import argparse,base64,json,time
from pathlib import Path
from urllib.request import Request,urlopen
from register_bifrost import atomic,read_env

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--gateway-root',type=Path,required=True)
    args=parser.parse_args();root=args.gateway_root
    env=read_env(root/'gateway.env')
    auth='Basic '+base64.b64encode((env['BIFROST_ADMIN_USER']+':'+env['BIFROST_ADMIN_PASSWORD']).encode()).decode()
    def api(path,body=None,method=None):
        request=Request('http://127.0.0.1:8081'+path,None if body is None else json.dumps(body).encode(),
            headers={'Authorization':auth,'Content-Type':'application/json'},method=method)
        with urlopen(request,timeout=30) as response:
            data=response.read();return json.loads(data) if data else None
    config_path=root/'data/config.json';before=config_path.read_bytes();config=json.loads(before)
    keys=config['providers']['mistral']['keys']
    matches=[k for k in keys if k.get('name')=='local-ocr']
    assert len(matches)==1,'Inspect the existing OCR keys before updating'
    key=matches[0];old=json.loads(json.dumps(key))
    live=api('/api/providers/mistral/keys')['keys']
    assert any(k['id']==key['id'] for k in live),'Static and live OCR keys differ'
    if 'indra-kannada' in key['models']:
        assert any('indra-kannada' in k.get('models',[]) for k in live),'Static and live model lists differ'
        print(json.dumps({'model':'mistral/indra-kannada','status':'already_enabled'}));return
    backup=root/'backups'/('indra-'+str(time.time_ns()));backup.mkdir(mode=0o700,parents=True)
    atomic(backup/'config.json',before)
    key['models'].append('indra-kannada')
    path='/api/providers/mistral/keys/'+key['id'];api(path,key,'PUT')
    try:
        assert config_path.read_bytes()==before,'Gateway config changed during the update'
        atomic(config_path,(json.dumps(config,indent=2)+'\n').encode())
        live=api('/api/providers/mistral/keys')['keys']
        assert any(k['id']==key['id'] and 'indra-kannada' in k.get('models',[]) for k in live)
    except BaseException:
        api(path,old,'PUT')
        if config_path.read_bytes()==(json.dumps(config,indent=2)+'\n').encode():atomic(config_path,before)
        raise
    print(json.dumps({'model':'mistral/indra-kannada','status':'enabled','gateway_restarted':False,'other_providers_preserved':True}))

if __name__=='__main__':main()
