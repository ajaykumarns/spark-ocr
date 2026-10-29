"""Render known multilingual printed text and test the deployed API."""
import base64,io,json,os,time,unicodedata,subprocess,tempfile
from pathlib import Path
from urllib.request import Request,urlopen
from PIL import Image,ImageDraw,ImageFont,features

SAMPLES={
    'kannada':('ಕನ್ನಡ ಭಾಷೆಯ ಪಠ್ಯ ಪರೀಕ್ಷೆ','NotoSansKannada-Regular.ttf'),
    'hindi':('हिन्दी भाषा का पाठ परीक्षण','NotoSansDevanagari-Regular.ttf'),
    'tamil':('தமிழ் மொழி உரை சோதனை','NotoSansTamil-Regular.ttf'),
    'english':('English document OCR test 12345','NotoSans-Regular.ttf')}


def fixture(language):
    text,fontname=SAMPLES[language]
    if not features.check_feature('raqm'):
        # Linux ARM64 Pillow wheels can lack complex text shaping. Pango uses
        # HarfBuzz to render valid Indic glyphs rather than unshaped test text.
        families={'kannada':'Noto Sans Kannada','hindi':'Noto Sans Devanagari',
                  'tamil':'Noto Sans Tamil','english':'Noto Sans'}
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'fixture.png'
            subprocess.run(['pango-view','--no-display','--font='+families[language]+' 44',
                            '--text='+text,'--margin=40','--dpi=144','--output='+str(path)],check=True)
            data=path.read_bytes();image=Image.open(io.BytesIO(data)).convert('RGB')
        return image,data,text
    path=next(Path('/usr/share/fonts').rglob(fontname))
    image=Image.new('RGB',(1600,300),'white')
    draw=ImageDraw.Draw(image);font=ImageFont.truetype(str(path),58)
    draw.text((60,75),text,font=font,fill='black',language={'kannada':'kn','hindi':'hi','tamil':'ta','english':'en'}[language])
    output=io.BytesIO();image.save(output,format='PNG')
    return image,output.getvalue(),text


def normalized(text):return ''.join(c for c in unicodedata.normalize('NFC',text) if not c.isspace())


def cer(expected,actual):
    expected,actual=normalized(expected),normalized(actual)
    row=list(range(len(actual)+1))
    for i,a in enumerate(expected,1):
        current=[i]
        for j,b in enumerate(actual,1):current.append(min(current[-1]+1,row[j]+1,row[j-1]+(a!=b)))
        row=current
    return round(row[-1]/max(1,len(expected)),4)


def request(language,data,mime='image/png',selection=None):
    kind='document_url' if mime=='application/pdf' else 'image_url'
    model='indra-kannada' if language=='kannada' else 'paddleocr-'+language
    body={'model':'mistral/'+model,'document':{'type':kind,kind:'data:'+mime+';base64,'+base64.b64encode(data).decode()}}
    if selection is not None:body['pages']=selection
    headers={'Content-Type':'application/json'}
    if os.environ.get('OCR_TEST_DIRECT')=='1':headers['Authorization']='Bearer '+os.environ['SPARK_OCR_TOKEN']
    start=time.monotonic()
    with urlopen(Request(os.environ['OCR_TEST_BASE'].rstrip('/')+'/v1/ocr',data=json.dumps(body).encode(),headers=headers),timeout=300) as response:
        result=json.load(response)
    return result,round(time.monotonic()-start,3)


def main():
    results={};images=[]
    for language in SAMPLES:
        image,data,expected=fixture(language);images.append(image)
        result,elapsed=request(language,data)
        actual='\n'.join(page['markdown'] for page in result['pages'])
        score=cer(expected,actual)
        results[language]={'expected':expected,'actual':actual,'character_error_rate':score,'seconds':elapsed}
        print(json.dumps({language:results[language]},ensure_ascii=False),flush=True)
    pdf=io.BytesIO();images[3].save(pdf,format='PDF',save_all=True,append_images=[images[3]])
    result,elapsed=request('english',pdf.getvalue(),'application/pdf',[1])
    assert [p['index'] for p in result['pages']]==[1]
    results['scanned_pdf_page_selection']={'passed':True,'seconds':elapsed,'text':result['pages'][0]['markdown']}
    passed=all(results[lang]['character_error_rate']<=0.25 for lang in SAMPLES)
    report={'synthetic_printed_fixture_checks_passed':passed,'results':results,
            'scope':'Clean rendered font samples only. These results do not establish accuracy on real user documents.'}
    if os.environ.get('OCR_TEST_OUTPUT'):Path(os.environ['OCR_TEST_OUTPUT']).write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    assert passed,'A language failed the printed fixture check'
    print(json.dumps(report,ensure_ascii=False),flush=True)


if __name__=='__main__':main()
