"""Passive original archival is distinct from trusted inline rendering."""
from PIL import Image
from .storage import path_for

ORIGINAL_FORMATS={'.pdf','.step','.stp','.dxf','.dwg','.sldprt','.sldasm','.slddrw','.zip','.glb','.txt',
                  '.dwt','.drwdot','.prtdot','.slddrt',
                  '.doc','.docx','.xls','.xlsx','.ppt','.pptx','.csv','.jpg','.jpeg','.png','.tif','.tiff','.bmp','.webp'}
INLINE_IMAGES={'.png':('PNG','image/png'),'.jpg':('JPEG','image/jpeg'),'.jpeg':('JPEG','image/jpeg'),'.webp':('WEBP','image/webp')}

def validate_image(blob, suffix):
    if suffix not in INLINE_IMAGES or blob.size>30*1024*1024:
        raise ValueError('图片预览支持不超过 30 MB 的 PNG/JPEG/WebP；其他图片请下载原件')
    try:
        with Image.open(path_for(blob)) as image:
            if image.format!=INLINE_IMAGES[suffix][0] or image.width*image.height>40_000_000 or getattr(image,'n_frames',1)!=1:
                raise ValueError('图片格式、像素或帧数超出预览范围')
            image.verify()
    except (OSError,Image.DecompressionBombError) as exc:
        raise ValueError('图片损坏或无法安全预览，请下载原件核对') from exc
    return INLINE_IMAGES[suffix][1]
