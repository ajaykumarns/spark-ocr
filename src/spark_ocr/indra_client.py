"""One GPU worker stays warm. The Engine lock serializes its input/output."""
import json
import os
from pathlib import Path
import select
import struct
import subprocess


class IndraGPU:
    def __init__(self):self.process=None

    def close(self):
        if self.process is not None:
            self.process.kill();self.process.wait(timeout=10)
            self.process.stdin.close();self.process.stdout.close()
            self.process=None

    def read(self):
        if not select.select([self.process.stdout],[],[],120)[0]:
            raise RuntimeError('Indra GPU request timed out.')
        line=self.process.stdout.readline(1024*1024)
        if not line.endswith(b'\n'):raise RuntimeError('Invalid Indra response.')
        return json.loads(line)

    def recognize(self,image):
        try:
            if self.process is None or self.process.poll() is not None:
                self.close()
                python=os.environ.get('OCR_INDRA_PYTHON','/opt/indra/bin/python')
                self.process=subprocess.Popen([python,str(Path(__file__).with_name('indra_worker.py'))],
                    stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
                status=self.read()
                if status!={'ready':True,'engine':'indra','device':'cuda'}:
                    raise RuntimeError('Indra did not start on CUDA.')
            gray=image.convert('L')
            try:
                self.process.stdin.write(struct.pack('!II',gray.width,gray.height))
                self.process.stdin.write(gray.tobytes());self.process.stdin.flush()
            finally:gray.close()
            result=self.read()
            if not isinstance(result.get('text'),str):raise RuntimeError('Invalid Indra text.')
            return result['text']
        except Exception:
            self.close();raise
