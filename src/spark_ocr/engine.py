"""One shared detector and a bounded cache of language recognizers, CPU only."""
from collections import OrderedDict
import json
import os
from pathlib import Path
import threading
from .documents import InputError,pages,read_document
from .indra_client import IndraGPU

LANGUAGES=('kannada','hindi','tamil','english')
DEFAULT_MODELS={language:('indra-kannada' if language=='kannada' else 'paddleocr-'+language) for language in LANGUAGES}


def select_model(model):
    name=model.removeprefix('mistral/')
    if name=='indra-kannada':return name,'kannada'
    language=name.removeprefix('paddleocr/').removeprefix('paddleocr-')
    if language not in LANGUAGES:raise InputError('Select a supported OCR model.')
    return ('paddleocr-'+language if name.startswith('paddleocr') else DEFAULT_MODELS[language]),language


class Engine:
    def __init__(self):
        self.lock=threading.Lock();self.detector=None;self.recognizers=OrderedDict()
        self.root=Path(os.environ.get('OCR_MODELS_DIR','/models'))
        self.manifest=json.loads(Path(__file__).with_name('models.json').read_text())
        self.indra=IndraGPU()

    def model(self,key):
        from paddleocr import TextDetection,TextRecognition
        spec=self.manifest[key];folder=self.root/key
        if not (folder/'inference.pdiparams').is_file():
            raise RuntimeError('OCR model files are missing. The administrator must run the bootstrap command.')
        cls=TextDetection if key=='detector' else TextRecognition
        return cls(model_name=spec['model'],model_dir=str(folder),device='cpu',
                   enable_mkldnn=False,cpu_threads=int(os.environ.get('OCR_CPU_THREADS','4')))

    def recognize(self,image,language):
        import cv2
        import numpy as np
        if self.detector is None:self.detector=self.model('detector')
        if language not in self.recognizers:
            # Keep at most two recognition runtimes. Model files stay on disk.
            if len(self.recognizers)>=2:self.recognizers.popitem(last=False)
            self.recognizers[language]=self.model(language)
        self.recognizers.move_to_end(language)
        recognizer=self.recognizers[language]
        array=cv2.cvtColor(np.asarray(image),cv2.COLOR_RGB2BGR)
        detection=next(iter(self.detector.predict(array)))
        polygons=detection.get('dt_polys',[])
        ordered=sorted(polygons,key=lambda p:(round(float(np.min(p[:,1]))/15),float(np.min(p[:,0]))))
        lines=[]
        for polygon in ordered:
            points=np.asarray(polygon,dtype='float32')
            if points.shape!=(4,2):continue
            width=max(1,round(max(np.linalg.norm(points[0]-points[1]),np.linalg.norm(points[2]-points[3]))))
            height=max(1,round(max(np.linalg.norm(points[0]-points[3]),np.linalg.norm(points[1]-points[2]))))
            if width*height>16_000_000:raise InputError('A detected text region is too large.')
            destination=np.array([[0,0],[width-1,0],[width-1,height-1],[0,height-1]],dtype='float32')
            crop=cv2.warpPerspective(array,cv2.getPerspectiveTransform(points,destination),(width,height),borderMode=cv2.BORDER_REPLICATE)
            if height>1.5*width:crop=np.rot90(crop).copy()
            result=next(iter(recognizer.predict(crop)))
            if float(result.get('rec_score',0))>=0.3:lines.append(str(result.get('rec_text','')))
        return '\n'.join(lines)

    def process(self,model,document,selection=None):
        selected,language=select_model(model)
        # Includes document decoding and PDF rendering so concurrent requests
        # cannot multiply the service's page buffers or inference runtimes.
        with self.lock:
            data,is_pdf=read_document(document)
            result=[]
            for index,image,text,dimensions in pages(data,is_pdf,selection):
                try:
                    markdown=text if text is not None else (self.indra.recognize(image) if selected=='indra-kannada' else self.recognize(image,language))
                    result.append({'index':index,'markdown':markdown,'images':[],'dimensions':dimensions})
                finally:
                    if image is not None:image.close()
            return {'model':selected,'pages':result,'usage_info':{'pages_processed':len(result),'doc_size_bytes':len(data)}}
