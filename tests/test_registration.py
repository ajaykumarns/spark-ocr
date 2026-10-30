import io,json,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import ensure_bifrost

class RegistrationTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);(self.root/'data').mkdir()
        (self.root/'gateway.env').write_text('BIFROST_ADMIN_USER=admin\nBIFROST_ADMIN_PASSWORD=test-password\n')
        self.env=self.root/'service.env';self.env.write_text('SPARK_OCR_TOKEN=test-token\n')
        self.config={'providers':{'mistral':{'keys':[{'name':'local-ocr','value':'test-token'}]},'other':{'preserve':True}}}
        (self.root/'data/config.json').write_text(json.dumps(self.config))
        self.args=['ensure_bifrost','--gateway-root',str(self.root),'--service-env',str(self.env),'--provider-template',str(self.root/'template.json')]
    def invoke(self,rows):
        with patch.object(sys,'argv',self.args),patch('ensure_bifrost.urlopen',side_effect=[io.BytesIO(json.dumps(row).encode()) for row in rows]),patch('ensure_bifrost.subprocess.run') as run:
            ensure_bifrost.main();return run.call_args_list
    def test_fresh_registration_uses_existing_installer(self):
        calls=self.invoke([{'providers':[]}]);self.assertIn('register_bifrost.py',calls[0].args[0][1])
    def test_existing_owned_registration_is_preserved(self):
        before=(self.root/'data/config.json').read_bytes()
        for address in ['http://127.0.0.1:8097/mcp/',{'value':'http://127.0.0.1:8097/mcp/','type':'plain_text'}]:
            with self.subTest(address_format=type(address).__name__):
                calls=self.invoke([{'providers':[{'name':'mistral'}]},{'network_config':{'base_url':'http://127.0.0.1:8097'}},{'clients':[{'config':{'name':'spark_ocr','connection_string':address}}]}])
                self.assertIn('enable_indra_bifrost.py',calls[0].args[0][1]);self.assertEqual(before,(self.root/'data/config.json').read_bytes())
    def test_unrelated_mistral_provider_is_not_modified(self):
        with self.assertRaisesRegex(RuntimeError,'another service'):
            self.invoke([{'providers':[{'name':'mistral'}]},{'network_config':{'base_url':'https://unrelated.example'}}])
    def test_different_ocr_credentials_are_not_overwritten(self):
        self.env.write_text('SPARK_OCR_TOKEN=changed-token\n')
        with self.assertRaisesRegex(RuntimeError,'credentials'):
            self.invoke([{'providers':[{'name':'mistral'}]},{'network_config':{'base_url':'http://127.0.0.1:8097'}}])

if __name__=='__main__':unittest.main()
