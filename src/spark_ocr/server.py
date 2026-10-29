"""Mistral-compatible OCR API and Streamable HTTP MCP in one process."""
from contextlib import asynccontextmanager
import hmac
import os
from typing import Literal
import httpx
from fastapi import FastAPI,Request
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel,ConfigDict,Field,StrictInt,model_validator
from starlette.concurrency import run_in_threadpool
from mcp.server.fastmcp import FastMCP
from .documents import InputError
from .engine import Engine,LANGUAGES,DEFAULT_MODELS,select_model


class Document(BaseModel):
    model_config=ConfigDict(extra='forbid')
    type:Literal['document_url','image_url']
    document_url:str|None=None
    image_url:str|None=None

    @model_validator(mode='after')
    def correct_url(self):
        url=getattr(self,self.type)
        other=self.image_url if self.type=='document_url' else self.document_url
        if not url or other is not None:raise ValueError('Give exactly one URL that matches document.type.')
        return self


class OCRRequest(BaseModel):
    model_config=ConfigDict(extra='forbid')
    model:str
    document:Document
    pages:list[StrictInt]|None=Field(default=None,min_length=1,max_length=20)
    id:str|None=None
    include_image_base64:bool|None=False
    image_limit:int|None=None
    image_min_size:int|None=None
    table_format:str|None=None
    extract_header:bool|None=False
    extract_footer:bool|None=False
    bbox_annotation_format:object|None=None
    document_annotation_format:object|None=None
    document_annotation_prompt:str|None=None

    @model_validator(mode='after')
    def supported_subset(self):
        try:select_model(self.model)
        except InputError:raise ValueError('Unsupported OCR language model.') from None
        unsupported=['include_image_base64','image_limit','image_min_size','table_format','extract_header','extract_footer',
                     'bbox_annotation_format','document_annotation_format','document_annotation_prompt']
        if any(getattr(self,k) not in (None,False) for k in unsupported):
            raise ValueError('This provider supports text extraction and page selection. Image extraction, table formatting, and annotations are not supported.')
        return self


def create_app(engine=None,token=None,gateway=None):
    token=token or os.environ.get('SPARK_OCR_TOKEN','')
    if not token:raise RuntimeError('Set SPARK_OCR_TOKEN before starting the service.')
    gateway=gateway or os.environ.get('OCR_BIFROST_URL','')
    engine=engine or Engine()
    mcp=FastMCP('spark-ocr',stateless_http=True,json_response=True,streamable_http_path='/')

    @mcp.tool()
    async def extract_document_text(document_url:str,language:Literal['kannada','hindi','tamil','english'],
                                    pages:list[int]|None=None)->dict:
        """Extract original text from printed pages, PDFs, and screenshots through Bifrost.

        Give a public document URL or a base64 data URL. Local file paths are not
        server paths; use the document-ocr skill helper to send local files.
        Select the main language. Page numbers are zero-based. This tool does
        not translate text, generate summaries, or reconstruct table structure.
        """
        if not gateway:raise ValueError('The administrator must configure OCR_BIFROST_URL.')
        kind='image_url' if document_url.startswith('data:image/') else 'document_url'
        body={'model':'mistral/'+DEFAULT_MODELS[language],'document':{'type':kind,kind:document_url}}
        if pages is not None:body['pages']=pages
        async with httpx.AsyncClient(timeout=300,trust_env=False) as client:
            response=await client.post(gateway.rstrip('/')+'/v1/ocr',json=body)
        if response.status_code!=200:raise ValueError('OCR request failed with HTTP '+str(response.status_code)+'. Check the document and page selection.')
        return response.json()

    mcp_app=mcp.streamable_http_app()

    @asynccontextmanager
    async def lifespan(_):
        async with mcp.session_manager.run():yield

    app=FastAPI(title='Spark OCR',version='0.2.0',lifespan=lifespan)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_,error):
        # Pydantic's default error body echoes the input, which may contain an
        # entire private document as base64. Return locations and messages only.
        return JSONResponse({'message':'Invalid OCR request.','errors':[
            {'location':list(item['loc']),'message':item['msg']} for item in error.errors()]},status_code=422)

    @app.middleware('http')
    async def authorization(request,call_next):
        if request.url.path not in ('/health','/openapi.json','/docs','/redoc'):
            if not hmac.compare_digest(request.headers.get('authorization',''),'Bearer '+token):
                return JSONResponse({'message':'Authentication required.','type':'authentication_error'},status_code=401)
        if request.method in ('POST','PUT','PATCH'):
            length=request.headers.get('content-length','')
            if not length.isdecimal():return JSONResponse({'message':'Content-Length is required.'},status_code=411)
            if int(length)>28*1024*1024:return JSONResponse({'message':'Request exceeds 28 MiB.'},status_code=413)
        return await call_next(request)

    @app.get('/health')
    async def health():return {'status':'ok','service':'spark-ocr','version':'0.2.0','languages':list(LANGUAGES)}

    @app.get('/v1/models')
    async def models():
        data=[{'id':'paddleocr-'+lang,'object':'model','owned_by':'paddleocr','name':'PaddleOCR '+lang.title(),
               'description':'CPU text extraction. Use /v1/ocr.','capabilities':{'ocr':True}} for lang in LANGUAGES]
        data.append({'id':'indra-kannada','object':'model','owned_by':'indra','name':'Indra Kannada',
                     'description':'GPU text extraction. Use /v1/ocr.','capabilities':{'ocr':True}})
        return {'object':'list','data':data}

    @app.post('/v1/ocr')
    async def ocr(body:OCRRequest):
        try:
            return await run_in_threadpool(engine.process,body.model,body.document.model_dump(exclude_none=True),body.pages)
        except InputError as error:return JSONResponse({'message':str(error),'type':'invalid_request_error'},status_code=400)
        except Exception:
            # Do not send documents, remote URLs, or runtime diagnostics to logs.
            return JSONResponse({'message':'The local OCR engine could not process this document. Ask the human to check the OCR service.',
                                 'type':'service_unavailable'},status_code=503)

    app.mount('/mcp',mcp_app)
    return app
