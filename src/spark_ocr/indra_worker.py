"""Persistent GPU worker. Its isolated environment has ONNX GPU, not Paddle."""
import json
import os
from pathlib import Path
import struct
import sys


def main():
    import indra_ocr
    import numpy as np
    import onnxruntime as ort

    ort.preload_dlls(directory='')
    if 'CUDAExecutionProvider' not in ort.get_available_providers():
        raise RuntimeError('Indra requires CUDA.')
    reader=indra_ocr.load(path=Path(os.environ.get('OCR_MODELS_DIR','/models'))/'indra',
        threads=int(os.environ.get('OCR_CPU_THREADS','4')),mode='ocr',
        providers=[('CUDAExecutionProvider',{'gpu_mem_limit':268435456,
            'arena_extend_strategy':'kSameAsRequested','cudnn_conv_algo_search':'HEURISTIC','use_tf32':0}),
            'CPUExecutionProvider'])
    runtime=reader.ocr
    sessions=[runtime.det,runtime.rec,runtime.order,runtime.orient,runtime.script]
    sessions.extend(item[0] for item in runtime.groups.values())
    for session in sessions:
        if session is None:continue
        if 'CUDAExecutionProvider' not in session.get_providers():
            raise RuntimeError('Indra CUDA initialization failed. CPU fallback is disabled.')
        session.disable_fallback()
    print(json.dumps({'ready':True,'engine':'indra','device':'cuda'}),flush=True)
    stream=sys.stdin.buffer
    while True:
        header=stream.read(8)
        if not header:break
        if len(header)!=8:raise ValueError('Incomplete image header.')
        width,height=struct.unpack('!II',header)
        size=width*height
        if not 0<size<=16_000_000:raise ValueError('Image size exceeds the service limit.')
        data=stream.read(size)
        if len(data)!=size:raise ValueError('Incomplete image.')
        page=reader.ocr(np.frombuffer(data,dtype=np.uint8).reshape(height,width))
        print(json.dumps({'text':page.text},ensure_ascii=False),flush=True)


if __name__=='__main__':main()
