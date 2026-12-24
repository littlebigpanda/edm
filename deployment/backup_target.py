"""Path checks and atomic state writes for the application. Host integration is site-specific."""
import json
import os
import re
from uuid import uuid4


def components(value):
    if not isinstance(value,str) or len(value)>180:
        raise ValueError('请填写有效子目录')
    parts=value.split('/')
    if len(parts)>6 or any(not re.fullmatch(r'[\w\u4e00-\u9fff][\w .()（）\u4e00-\u9fff-]{0,63}',p)
                           or p.endswith((' ','.')) or len(p.encode())>180 for p in parts):
        raise ValueError('请填写 1–6 层相对目录，用 / 分隔，禁止绝对路径、隐藏目录或上级路径')
    return parts


def write_json(path,data):
    temp=path.parent/(uuid4().hex+'.tmp')
    with temp.open('x',encoding='utf-8') as fp:
        json.dump(data,fp,ensure_ascii=False)
        fp.flush()
        os.fsync(fp.fileno())
    os.replace(temp,path)
