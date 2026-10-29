"""Verify real discovery and OCR invocation through the Bifrost MCP gateway."""
import asyncio,base64,io,json,os,time,subprocess,tempfile
from pathlib import Path
from PIL import Image,ImageDraw,ImageFont
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client


async def main():
    language=os.environ.get('OCR_MCP_TEST_LANGUAGE','english')
    text='English document OCR test 12345'
    image=Image.new('RGB',(1500,250),'white')
    font=ImageFont.truetype(str(next(Path('/usr/share/fonts').rglob('NotoSans-Regular.ttf'))),56)
    ImageDraw.Draw(image).text((50,70),text,font=font,fill='black')
    if language=='kannada':
        text='ಕನ್ನಡ ಭಾಷೆಯ ಪಠ್ಯ ಪರೀಕ್ಷೆ\nಇದು ಒಂದು ಸರಳ ವಾಕ್ಯ.\nಭಾರತ ಮತ್ತು ಕರ್ನಾಟಕ\nದಿನಾಂಕ 29-10-2026 ಮೊತ್ತ 12345'
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'fixture.png'
            subprocess.run(['pango-view','--no-display','--font=Noto Sans Kannada 32','--text='+text,
                '--margin=40','--dpi=144','--output='+str(path)],check=True)
            rendered=Image.open(path).convert('RGB');image=Image.new('RGB',(1654,2339),'white');image.paste(rendered,(110,110))
    output=io.BytesIO();image.save(output,format='PNG')
    url=os.environ['OCR_BIFROST_URL'].rstrip('/')+'/mcp'
    async with streamablehttp_client(url) as (reader,writer,_):
        async with ClientSession(reader,writer) as session:
            await session.initialize()
            tools=await session.list_tools()
            tool=next(t for t in tools.tools if 'extract_document_text' in t.name)
            start=time.monotonic()
            result=await session.call_tool(tool.name,{'document_url':'data:image/png;base64,'+base64.b64encode(output.getvalue()).decode(),
                                                     'language':language})
            assert not result.isError,'MCP tool returned an error'
            payload=result.structuredContent
            if not isinstance(payload,dict) or 'pages' not in payload:
                payload=next(json.loads(block.text) for block in result.content if block.type=='text')
            actual='\n'.join(page['markdown'] for page in payload['pages'])
            assert actual.strip()==text,'MCP response did not match the known text'
            if language=='kannada':assert payload.get('model','').endswith('indra-kannada')
            report={'mcp_tool':tool.name,'language':language,'model':payload.get('model'),'discovery':'passed','invocation':'passed','known_text_matched':True,
                    'seconds':round(time.monotonic()-start,3)}
            if os.environ.get('OCR_MCP_TEST_OUTPUT'):Path(os.environ['OCR_MCP_TEST_OUTPUT']).write_text(json.dumps(report,indent=2)+'\n')
            print(json.dumps(report),flush=True)


if __name__=='__main__':asyncio.run(main())
