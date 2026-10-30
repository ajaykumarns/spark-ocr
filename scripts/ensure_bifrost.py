"""Register a new local OCR service, or verify ownership of an existing one."""
import argparse,base64,json,subprocess,sys
from pathlib import Path
from urllib.request import Request,urlopen
from register_bifrost import read_env


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--gateway-root',type=Path,required=True)
    parser.add_argument('--service-env',type=Path,required=True)
    parser.add_argument('--provider-template',type=Path,required=True)
    args=parser.parse_args();env=read_env(args.gateway_root/'gateway.env');service=read_env(args.service_env)
    auth='Basic '+base64.b64encode((env['BIFROST_ADMIN_USER']+':'+env['BIFROST_ADMIN_PASSWORD']).encode()).decode()
    def api(path):
        with urlopen(Request('http://127.0.0.1:8081'+path,headers={'Authorization':auth}),timeout=30) as response:return json.load(response)
    providers=api('/api/providers')['providers']
    existing=next((p for p in providers if p.get('name')=='mistral'),None)
    scripts=Path(__file__).parent
    if existing is None:
        subprocess.run([sys.executable,str(scripts/'register_bifrost.py'),
            '--gateway-root',str(args.gateway_root),'--service-env',str(args.service_env),
            '--provider-template',str(args.provider_template)],check=True)
        return
    provider=api('/api/providers/mistral')
    if provider.get('network_config',{}).get('base_url')!='http://127.0.0.1:8097':
        raise RuntimeError('The existing Mistral provider belongs to another service. It was not changed.')
    config=json.loads((args.gateway_root/'data/config.json').read_text())
    keys=config.get('providers',{}).get('mistral',{}).get('keys',[])
    own=[k for k in keys if k.get('name')=='local-ocr' and k.get('value')==service['SPARK_OCR_TOKEN']]
    if len(own)!=1:raise RuntimeError('OCR credentials do not match the existing provider. Existing credentials were kept.')
    clients=api('/api/mcp/clients')['clients']
    matches=[c for c in clients if c.get('config',{}).get('name')=='spark_ocr']
    address=matches[0]['config'].get('connection_string') if len(matches)==1 else None
    # Bifrost returns EnvVar values as objects, even for plain-text URLs.
    if isinstance(address,dict):address=address.get('value')
    if not isinstance(address,str) or address.rstrip('/')!='http://127.0.0.1:8097/mcp':
        raise RuntimeError('The existing OCR MCP registration needs administrator review. Other clients were not changed.')
    subprocess.run([sys.executable,str(scripts/'enable_indra_bifrost.py'),'--gateway-root',str(args.gateway_root)],check=True)
    print(json.dumps({'provider':'mistral','mcp_client':'spark_ocr','status':'existing_registration_verified'}))

if __name__=='__main__':main()
