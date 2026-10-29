import base64,io,json,unittest
from unittest.mock import patch
from PIL import Image
from fastapi.testclient import TestClient
from spark_ocr.documents import InputError,read_document,pages,page_indices,public_addresses
from spark_ocr.server import create_app
from spark_ocr.engine import Engine


def image_url():
    out=io.BytesIO();Image.new('RGB',(80,40),'white').save(out,format='PNG')
    return 'data:image/png;base64,'+base64.b64encode(out.getvalue()).decode()


class FakeEngine:
    def process(self,model,document,selection):
        return {'model':model,'pages':[{'index':0,'markdown':'ಕನ್ನಡ हिन्दी தமிழ் English'}]}


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.client=TestClient(create_app(engine=FakeEngine(),token='test-token',gateway='http://bifrost.invalid'))
        self.headers={'Authorization':'Bearer test-token'}
        self.body={'model':'kannada','document':{'type':'image_url','image_url':image_url()}}

    def test_authentication_is_required(self):
        self.assertEqual(self.client.post('/v1/ocr',json=self.body).status_code,401)
        self.assertEqual(self.client.get('/mcp/').status_code,401)
        self.assertEqual(self.client.get('/health').status_code,200)

    def test_unicode_ocr_response(self):
        response=self.client.post('/v1/ocr',json=self.body,headers=self.headers)
        self.assertEqual(response.status_code,200)
        self.assertIn('ಕನ್ನಡ',response.json()['pages'][0]['markdown'])

    def test_unsupported_features_do_not_silently_succeed(self):
        for feature,value in [('include_image_base64',True),('table_format','html'),('document_annotation_prompt','Summarize')]:
            response=self.client.post('/v1/ocr',json={**self.body,feature:value},headers=self.headers)
            self.assertEqual(response.status_code,422)

    def test_language_and_document_shape_are_validated(self):
        for body in [{**self.body,'model':'unknown'},
                     {**self.body,'document':{'type':'image_url','document_url':'https://example.com/a'}},
                     {**self.body,'pages':[True]}, {**self.body,'pages':[]}]:
            self.assertEqual(self.client.post('/v1/ocr',json=body,headers=self.headers).status_code,422)

    def test_validation_errors_do_not_echo_document_bytes(self):
        body={**self.body,'model':'unknown'}
        response=self.client.post('/v1/ocr',json=body,headers=self.headers)
        self.assertEqual(response.status_code,422)
        self.assertNotIn(self.body['document']['image_url'],response.text)

    def test_model_discovery_lists_four_languages(self):
        data=self.client.get('/v1/models',headers=self.headers).json()['data']
        self.assertEqual({m['id'] for m in data},{'indra-kannada','paddleocr-kannada','paddleocr-hindi','paddleocr-tamil','paddleocr-english'})


class DocumentTests(unittest.TestCase):
    def test_base64_image_is_decoded(self):
        data,is_pdf=read_document({'type':'image_url','image_url':image_url()})
        self.assertFalse(is_pdf)
        result=list(pages(data,is_pdf))
        self.assertEqual(result[0][1].size,(80,40));result[0][1].close()

    def test_bad_base64_and_non_document_urls_are_rejected(self):
        for value in ['data:image/png;base64,@@@','data:text/html;base64,WA==','file:///etc/passwd']:
            with self.assertRaises(InputError):read_document({'type':'image_url','image_url':value})

    def test_pdf_type_must_be_document(self):
        value='data:application/pdf;base64,'+base64.b64encode(b'%PDF-1.7').decode()
        with self.assertRaises(InputError):read_document({'type':'image_url','image_url':value})

    def test_private_dns_targets_are_rejected(self):
        for ip in ['127.0.0.1','10.0.0.1','169.254.169.254','100.64.0.1','::1']:
            with patch('socket.getaddrinfo',return_value=[(None,None,None,None,(ip,443))]):
                with self.assertRaises(InputError):public_addresses('example.com',443)

    def test_page_limits_and_ranges(self):
        self.assertEqual(page_indices([2,0],3),[2,0])
        for selection in [[],[1,1],[-1],[3],[True]]:
            with self.assertRaises(InputError):page_indices(selection,3)
        with self.assertRaises(InputError):page_indices(None,21)

    def test_scanned_pdf_page_selection(self):
        out=io.BytesIO();first=Image.new('RGB',(80,40),'white');second=Image.new('RGB',(80,40),'black')
        first.save(out,format='PDF',save_all=True,append_images=[second])
        result=list(pages(out.getvalue(),True,[1]))
        self.assertEqual([r[0] for r in result],[1]);self.assertIsNone(result[0][2]);result[0][1].close()


class EngineRoutingTests(unittest.TestCase):
    def test_kannada_uses_gpu_and_reports_its_engine(self):
        engine=Engine()
        with patch.object(engine.indra,'recognize',return_value='ಕನ್ನಡ') as gpu, \
             patch.object(engine,'recognize',side_effect=AssertionError('Paddle must not run')):
            result=engine.process('mistral/indra-kannada',{'type':'image_url','image_url':image_url()})
            self.assertEqual(result['model'],'indra-kannada')
            self.assertEqual(result['pages'][0]['markdown'],'ಕನ್ನಡ')
            gpu.assert_called_once()

    def test_gpu_failure_does_not_fall_back_to_cpu(self):
        engine=Engine()
        with patch.object(engine.indra,'recognize',side_effect=RuntimeError('CUDA failed')), \
             patch.object(engine,'recognize') as cpu:
            with self.assertRaises(RuntimeError):
                engine.process('kannada',{'type':'image_url','image_url':image_url()})
            cpu.assert_not_called()

    def test_other_languages_keep_the_existing_engine(self):
        engine=Engine()
        with patch.object(engine.indra,'recognize') as gpu, \
             patch.object(engine,'recognize',return_value='हिन्दी') as paddle:
            result=engine.process('mistral/paddleocr-hindi',{'type':'image_url','image_url':image_url()})
            self.assertEqual(result['model'],'paddleocr-hindi')
            paddle.assert_called_once();gpu.assert_not_called()


if __name__=='__main__':unittest.main()
