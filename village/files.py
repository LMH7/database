import mimetypes
import uuid
import zipfile
from pathlib import Path
from PIL import Image
from django.conf import settings
from django.core.exceptions import ValidationError
from . import models as m
from .services import audit

def upload_attachment(form,obj,actor):
    upload=form.cleaned_data['file'];ext=Path(upload.name).suffix.lower()
    allowed={'.jpg':'image/jpeg','.jpeg':'image/jpeg','.png':'image/png','.webp':'image/webp','.pdf':'application/pdf',
             '.xlsx':'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet','.docx':'application/vnd.openxmlformats-officedocument.wordprocessingml.document','.mp4':'video/mp4'}
    if ext not in allowed:raise ValidationError('支持 JPG/PNG/WebP、PDF、DOCX、XLSX 和 MP4，不允许可执行文件或网页。')
    if upload.size>settings.MAX_ATTACHMENT_SIZE:raise ValidationError('附件不得超过50MB。')
    prefix=upload.read(20);upload.seek(0)
    try:
        if ext in ['.jpg','.jpeg','.png','.webp']:
            with Image.open(upload) as im:im.verify()
            upload.seek(0)
            with Image.open(upload) as im:
                if im.width*im.height>40_000_000:raise ValidationError('图片像素过大。')
        elif ext=='.pdf' and not prefix.startswith(b'%PDF-'):raise ValidationError('PDF文件内容不正确。')
        elif ext=='.mp4' and prefix[4:8]!=b'ftyp':raise ValidationError('MP4文件内容不正确。')
        elif ext in ['.docx','.xlsx']:
            with zipfile.ZipFile(upload) as z:
                expected='word/document.xml' if ext=='.docx' else 'xl/workbook.xml'
                if expected not in z.namelist() or sum(f.file_size for f in z.infolist())>100*1024*1024:raise ValidationError('Office文件内容不正确或解压后过大。')
    except (OSError,ValueError,zipfile.BadZipFile) as e:raise ValidationError('无法识别文件内容。') from e
    upload.seek(0)
    category=form.cleaned_data['category']
    if category=='整改后照片' and ext not in ['.jpg','.jpeg','.png','.webp']:raise ValidationError('整改后照片必须为图片。')
    original=Path(upload.name).name;upload.name=uuid.uuid4().hex+ext
    att=m.Attachment.objects.create(model=obj._meta.model_name,object_id=obj.pk,category=category,caption=form.cleaned_data['caption'],original_name=original,file=upload,mime=allowed[ext],uploader=actor)
    audit(actor,'上传附件',att);return att
