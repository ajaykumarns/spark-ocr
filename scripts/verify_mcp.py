"""Verify real discovery and OCR invocation through the Bifrost MCP gateway."""
import asyncio,base64,io,json,os,time
from pathlib import Path
from PIL import Image,ImageDraw,ImageFont
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client


async def main():
    text='English document OCR test 12345'
    image=Image.new('RGB',(1500,250),'white')
    font=ImageFont.truetype(str(next(Path('/usr/share/fonts').rglob('NotoSans-Regular.ttf'))),56)
    ImageDraw.Draw(image).text((50,70),text,font=font,fill='black')
    output=io.BytesIO();image.save(output,format='PNG')
    url=os.environ['OCR_BIFROST_URL'].rstrip('/')+'/mcp'
    async with streamablehttp_client(url) as (reader,writer,_):
        async with ClientSession(reader,writer) as session:
            await session.initialize()
            tools=await session.list_tools()
            tool=next(t for t in tools.tools if 'extract_document_text' in t.name)
            start=time.monotonic()
            result=await session.call_tool(tool.name,{'document_url':'data:image/png;base64,'+base64.b64encode(output.getvalue()).decode(),
                                                     'language':'english'})
            assert not result.isError,'MCP tool returned an error'
            assert text in result.model_dump_json(),'MCP response did not contain the known text'
            report={'mcp_tool':tool.name,'discovery':'passed','invocation':'passed','known_text_matched':True,
                    'seconds':round(time.monotonic()-start,3)}
            if os.environ.get('OCR_MCP_TEST_OUTPUT'):Path(os.environ['OCR_MCP_TEST_OUTPUT']).write_text(json.dumps(report,indent=2)+'\n')
            print(json.dumps(report),flush=True)


if __name__=='__main__':asyncio.run(main())
