"""Check the GPU Kannada API with printed pages, a crop, and a scanned PDF."""
import base64,io,json,os,subprocess,tempfile,time,unicodedata
from pathlib import Path
from urllib.request import Request,urlopen
from PIL import Image

TEXT='ಕನ್ನಡ ಭಾಷೆಯ ಪಠ್ಯ ಪರೀಕ್ಷೆ\nಇದು ಒಂದು ಸರಳ ವಾಕ್ಯ.\nಭಾರತ ಮತ್ತು ಕರ್ನಾಟಕ\nದಿನಾಂಕ 29-10-2026 ಮೊತ್ತ 12345'
MIXED='ಕನ್ನಡ ಭಾಷೆಯ ಪಠ್ಯ ಪರೀಕ್ಷೆ\nEnglish invoice number 12345\nದಿನಾಂಕ 29-10-2026 ಮೊತ್ತ 12345'

def fixture(text,page=True):
    with tempfile.TemporaryDirectory() as directory:
        path=Path(directory)/'fixture.png'
        subprocess.run(['pango-view','--no-display','--font=Noto Sans Kannada '+('32' if page else '44'),
            '--text='+text,'--margin=40','--dpi=144','--output='+str(path)],check=True)
        source=Image.open(path).convert('RGB')
        if not page:return source
        result=Image.new('RGB',(1654,2339),'white');result.paste(source,(110,110));source.close();return result

def normal(text):return ''.join(c for c in unicodedata.normalize('NFC',text) if not c.isspace())

def error_rate(expected,actual):
    a,b=normal(expected),normal(actual);row=list(range(len(b)+1))
    for i,x in enumerate(a,1):
        current=[i]
        for j,y in enumerate(b,1):current.append(min(current[-1]+1,row[j]+1,row[j-1]+(x!=y)))
        row=current
    return round(row[-1]/max(1,len(a)),4)

def request(data,mime='image/png',pages=None):
    kind='document_url' if mime=='application/pdf' else 'image_url'
    body={'model':'mistral/indra-kannada','document':{'type':kind,kind:'data:'+mime+';base64,'+base64.b64encode(data).decode()}}
    if pages is not None:body['pages']=pages
    headers={'Content-Type':'application/json'}
    if os.environ.get('OCR_TEST_DIRECT')=='1':headers['Authorization']='Bearer '+os.environ['SPARK_OCR_TOKEN']
    start=time.monotonic()
    with urlopen(Request(os.environ['OCR_TEST_BASE'].rstrip('/')+'/v1/ocr',json.dumps(body).encode(),headers=headers),timeout=300) as response:result=json.load(response)
    return result,round(time.monotonic()-start,3)

def main():
    results=[]
    for name,expected,page in [('full_page',TEXT,True),('mixed',MIXED,True),('original_crop',TEXT.splitlines()[0],False)]:
        image=fixture(expected,page);out=io.BytesIO();image.save(out,format='PNG');image.close()
        result,seconds=request(out.getvalue());actual='\n'.join(p['markdown'] for p in result['pages'])
        row={'name':name,'expected':expected,'actual':actual,'character_error_rate':error_rate(expected,actual),'seconds':seconds}
        if page:assert normal(actual)==normal(expected),row
        results.append(row)
    first=Image.new('RGB',(1654,2339),'white');second=fixture(TEXT)
    pdf=io.BytesIO();first.save(pdf,format='PDF',save_all=True,append_images=[second],resolution=200);first.close();second.close()
    result,seconds=request(pdf.getvalue(),'application/pdf',[1]);actual=result['pages'][0]['markdown']
    assert [p['index'] for p in result['pages']]==[1]
    assert error_rate(TEXT,actual)<=0.1,actual
    results.append({'name':'scanned_pdf_page_selection','character_error_rate':error_rate(TEXT,actual),'actual':actual,'seconds':seconds,'passed':True})
    report={'engine':'indra-kannada','results':results,'scope':'Synthetic printed samples only. Cropped screenshots can contain stray characters.'}
    if os.environ.get('OCR_TEST_OUTPUT'):Path(os.environ['OCR_TEST_OUTPUT']).write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(report,ensure_ascii=False),flush=True)

if __name__=='__main__':main()
