"""Bounded image/PDF inputs. URL connections use validated, pinned IPs."""
import base64
import binascii
import http.client
import io
import ipaddress
import math
import socket
import ssl
from urllib.parse import urlsplit,urljoin
from PIL import Image,UnidentifiedImageError

MAX_BYTES=20*1024*1024
MAX_PIXELS=16_000_000
MAX_PAGES=20
MIMES={'application/pdf','image/png','image/jpeg','image/webp','image/tiff'}


class InputError(ValueError):pass


def public_addresses(host,port):
    try:addresses=list(dict.fromkeys(item[4][0] for item in socket.getaddrinfo(host,port,type=socket.SOCK_STREAM)))
    except OSError:raise InputError('The document host could not be resolved.') from None
    if not addresses or any(not ipaddress.ip_address(ip).is_global for ip in addresses):
        raise InputError('Document URLs must resolve to public addresses. Send private documents as base64 data URLs.')
    return addresses


def download(url):
    for _ in range(4):
        target=urlsplit(url)
        if target.scheme not in ('https','http') or not target.hostname or target.username or target.password or target.fragment:
            raise InputError('Use an HTTP(S) document URL without credentials or a fragment.')
        try:port=target.port or (443 if target.scheme=='https' else 80)
        except ValueError:raise InputError('Invalid document URL port.') from None
        if port not in (80,443):raise InputError('Document URLs must use port 80 or 443.')
        addresses=public_addresses(target.hostname,port)
        connection=None
        try:
            # Connect to the checked IP, while retaining the real TLS name and
            # Host header. A second DNS lookup cannot redirect into the LAN.
            transport=socket.create_connection((addresses[0],port),timeout=20)
            if target.scheme=='https':
                connection=http.client.HTTPSConnection(target.hostname,port,timeout=20)
                connection.sock=ssl.create_default_context().wrap_socket(transport,server_hostname=target.hostname)
            else:
                connection=http.client.HTTPConnection(target.hostname,port,timeout=20);connection.sock=transport
            connection.request('GET',target.path or '/' if not target.query else (target.path or '/')+'?'+target.query,
                               headers={'User-Agent':'spark-ocr/0.1','Accept':'application/pdf,image/*'})
            response=connection.getresponse()
            if response.status in (301,302,303,307,308):
                location=response.getheader('Location')
                if not location:raise InputError('Document redirect has no destination.')
                url=urljoin(url,location);continue
            if response.status!=200:raise InputError('The document server did not return HTTP 200.')
            data=response.read(MAX_BYTES+1)
            if len(data)>MAX_BYTES:raise InputError('The document exceeds the 20 MiB limit.')
            return data
        except (OSError,http.client.HTTPException):raise InputError('The document could not be downloaded.') from None
        finally:
            if connection:connection.close()
    raise InputError('Too many document redirects.')


def read_document(document):
    kind=document['type'];url=document[kind]
    if url.startswith('data:'):
        header,sep,encoded=url.partition(',')
        if not sep or not header.endswith(';base64') or header[5:-7] not in MIMES:
            raise InputError('Use a base64 PDF, PNG, JPEG, WebP, or TIFF data URL.')
        if len(encoded)>4*((MAX_BYTES+2)//3):raise InputError('The document exceeds the 20 MiB limit.')
        try:data=base64.b64decode(encoded,validate=True)
        except (binascii.Error,ValueError):raise InputError('Invalid base64 document.') from None
    else:data=download(url)
    if not data or len(data)>MAX_BYTES:raise InputError('The document is empty or exceeds 20 MiB.')
    if data.startswith(b'%PDF-'):
        if kind!='document_url':raise InputError('Send PDFs with document.type=document_url.')
        return data,True
    return data,False


def page_indices(selection,total):
    indices=list(range(total)) if selection is None else selection
    if not indices or len(indices)>MAX_PAGES:raise InputError('Select 1 to 20 pages per request.')
    if len(set(indices))!=len(indices) or any(type(i) is not int or i<0 or i>=total for i in indices):
        raise InputError('Page indices must be unique, zero-based, and inside the document.')
    return indices


def pages(data,is_pdf,selection=None):
    if is_pdf:
        import pypdfium2 as pdfium
        try:document=pdfium.PdfDocument(data)
        except Exception:raise InputError('The PDF could not be opened. Encrypted PDFs are not supported.') from None
        try:
            for index in page_indices(selection,len(document)):
                page=document[index]
                try:
                    textpage=page.get_textpage()
                    try:text=textpage.get_text_range().strip()
                    finally:textpage.close()
                    width,height=page.get_size()
                    if len(text)>=30:
                        yield index,None,text,{'width':round(width),'height':round(height),'dpi':72}
                        continue
                    scale=min(200/72,math.sqrt(MAX_PIXELS/(width*height)))
                    bitmap=page.render(scale=scale)
                    try:image=bitmap.to_pil().convert('RGB')
                    finally:bitmap.close()
                    yield index,image,None,{'width':image.width,'height':image.height,'dpi':round(scale*72)}
                finally:page.close()
        finally:document.close()
    else:
        try:
            with Image.open(io.BytesIO(data)) as source:
                for index in page_indices(selection,getattr(source,'n_frames',1)):
                    source.seek(index)
                    if source.width*source.height>MAX_PIXELS:raise InputError('An image exceeds the 16 megapixel limit.')
                    from PIL import ImageOps
                    image=ImageOps.exif_transpose(source).convert('RGB')
                    yield index,image,None,{'width':image.width,'height':image.height,'dpi':0}
        except (UnidentifiedImageError,OSError,Image.DecompressionBombError):
            raise InputError('The image could not be opened safely.') from None
