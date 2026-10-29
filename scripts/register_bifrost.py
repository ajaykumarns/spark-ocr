#!/usr/bin/env python3
"""Add only the local OCR provider, MCP client, and public OCR route."""
import argparse,base64,copy,json,os,shutil,subprocess,tempfile,time,uuid
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError


def read_env(path):
    return dict(line.split('=',1) for line in path.read_text().splitlines() if '=' in line and not line.startswith('#'))


def atomic(path,data):
    descriptor,name=tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(descriptor,'wb') as output:output.write(data)
        os.chmod(name,0o600);os.replace(name,path)
    finally:Path(name).unlink(missing_ok=True)


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--gateway-root',type=Path,required=True)
    parser.add_argument('--service-env',type=Path,required=True)
    parser.add_argument('--provider-template',type=Path,required=True)
    parser.add_argument('--base',default='http://127.0.0.1:8081')
    parser.add_argument('--nginx-container',default='garuda-inference')
    args=parser.parse_args();root=args.gateway_root
    env=read_env(root/'gateway.env');service=read_env(args.service_env)
    auth='Basic '+base64.b64encode((env['BIFROST_ADMIN_USER']+':'+env['BIFROST_ADMIN_PASSWORD']).encode()).decode()
    def api(path,body=None,method=None):
        request=Request(args.base+path,data=None if body is None else json.dumps(body).encode(),method=method,
                        headers={'Authorization':auth,'Content-Type':'application/json'})
        try:
            with urlopen(request,timeout=60) as response:
                raw=response.read();return json.loads(raw) if raw else {}
        except HTTPError as error:
            # The API can echo configuration. Never print a service secret.
            detail=error.read(4096).decode(errors='replace')
            for value in list(env.values())+list(service.values()):
                if len(value)>3:detail=detail.replace(value,'[redacted]')
            raise RuntimeError('Bifrost '+path+' returned HTTP '+str(error.code)+': '+detail) from None
    assert api('/api/version')=='v2.3.2','Review registration compatibility with this gateway version first'
    current=api('/api/providers')['providers']
    assert not any(p.get('name')=='mistral' for p in current),'An OCR provider already exists; inspect it before changing it'
    clients=api('/api/mcp/clients')['clients']
    assert not any(c.get('config',{}).get('name')=='spark_ocr' for c in clients),'An OCR MCP client already exists'
    config_path=root/'data/config.json';nginx_path=root/'nginx.conf'
    original_config=config_path.read_bytes();original_nginx=nginx_path.read_bytes()
    backup=root/'backups'/('ocr-'+str(time.time_ns()));backup.mkdir(parents=True,mode=0o700)
    (backup/'config.json').write_bytes(original_config);(backup/'nginx.conf').write_bytes(original_nginx)
    provider=json.loads(args.provider_template.read_text());key=provider.pop('keys')[0]
    key['value']=service['SPARK_OCR_TOKEN'];key['id']=str(uuid.uuid4())
    client={'client_id':str(uuid.uuid4()),'name':'spark_ocr','connection_type':'http',
            'connection_string':'http://127.0.0.1:8097/mcp/','auth_type':'headers',
            'headers':{'Authorization':'Bearer '+service['SPARK_OCR_TOKEN']},
            'tools_to_execute':['extract_document_text'],'is_ping_available':True,'allow_by_default':True}
    provider_created=False;client_created=False;files_changed=False
    try:
        api('/api/providers',provider);provider_created=True
        api('/api/providers/mistral/keys',key)
        api('/api/mcp/client',client);client_created=True
        # Keep private restart configuration in sync with the live DB. Preserve
        # every existing provider and MCP policy, including excluded tools.
        assert config_path.read_bytes()==original_config,'Static gateway config changed during registration'
        config=json.loads(original_config)
        entry=copy.deepcopy(provider);entry.pop('provider');entry['keys']=[key]
        config.setdefault('providers',{})['mistral']=entry
        config.setdefault('mcp',{}).setdefault('client_configs',[]).append(client)
        text=original_nginx.decode()
        needle='chat/completions|completions|responses|images/generations'
        assert text.count(needle)==2,'Review the public inference allowlists before modifying them'
        text=text.replace(needle,'chat/completions|completions|responses|ocr|images/generations')
        atomic(config_path,(json.dumps(config,indent=2)+'\n').encode())
        atomic(nginx_path,text.encode());files_changed=True
        subprocess.run(['sudo','-n','docker','exec',args.nginx_container,'nginx','-t'],check=True)
        subprocess.run(['sudo','-n','docker','exec',args.nginx_container,'nginx','-s','reload'],check=True)
        row=api('/api/providers/mistral')
        mcp=next(c for c in api('/api/mcp/clients')['clients'] if c.get('config',{}).get('name')=='spark_ocr')
        assert mcp.get('state')=='healthy','The OCR MCP client is not healthy'
        result={'provider':'mistral','mcp_client':'spark_ocr','mcp_client_id':client['client_id'],
                'mcp_state':mcp['state'],'tools':[t['name'] for t in mcp.get('tools',[])],
                'gateway_restarted':False,'nginx_reloaded':True,'other_providers_preserved':True}
        (backup/'registration.json').write_text(json.dumps(result,indent=2)+'\n')
        print(json.dumps(result))
    except BaseException:
        if files_changed:
            atomic(config_path,original_config);atomic(nginx_path,original_nginx)
            subprocess.run(['sudo','-n','docker','exec',args.nginx_container,'nginx','-s','reload'],check=False)
        if client_created:api('/api/mcp/client/'+client['client_id'],method='DELETE')
        if provider_created:api('/api/providers/mistral',method='DELETE')
        raise


if __name__=='__main__':main()
