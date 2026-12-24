"""Finite processing budgets shared by the app, local tools and isolated converter.

This module deliberately has no framework imports. A converter does not load
Django settings, database credentials or the vault.
"""
from dataclasses import dataclass
import os
import re


def seconds(name, default, lower, upper):
    raw = os.environ.get(name, str(default)).strip()
    if not re.fullmatch(r'[0-9]{1,5}', raw) or not lower <= int(raw) <= upper:
        raise ValueError(f'{name} 须为 {lower} 至 {upper} 之间的整数')
    return int(raw)


@dataclass(frozen=True)
class Limits:
    step: int
    render: int
    ocr: int
    pages: int
    extract: int

    @classmethod
    def from_env(cls):
        return cls(
            seconds('EDM_STEP_TIMEOUT_SECONDS', 300, 10, 900),
            seconds('EDM_OCR_RENDER_SECONDS', 30, 1, 90),
            seconds('EDM_OCR_PAGE_SECONDS', 60, 1, 180),
            seconds('EDM_OCR_PAGES_PER_BATCH', 3, 1, 8),
            seconds('EDM_TEXT_EXTRACT_SECONDS', 45, 2, 120),
        )

    @property
    def step_response(self):
        return self.step + 45

    @property
    def step_lease(self):
        # Reserve time for verifying/copying the source and saving the result.
        return self.step_response + 90

    @property
    def index_slice(self):
        # A long document yields to other drawings between finite batches.
        return min(420, self.pages * (self.render + self.ocr))

    @property
    def index_lease(self):
        return self.extract + self.index_slice + 90

    @property
    def step_cpu(self):
        return min(self.step, 300)

    def public(self):
        return {'step_seconds': self.step, 'response_seconds': self.step_response,
                'step_lease_seconds': self.step_lease, 'ocr_seconds': self.ocr,
                'render_seconds': self.render, 'batch_pages': self.pages,
                'batch_seconds': self.index_slice, 'extract_seconds': self.extract,
                'index_lease_seconds': self.index_lease}


def child_env():
    # In particular do not pass PG*, service tokens or the app's secret key.
    keys = {'SYSTEMROOT', 'WINDIR', 'PATH', 'TEMP', 'TMP', 'VIRTUAL_ENV',
            'USERPROFILE', 'LANG', 'LC_ALL', 'TESSDATA_PREFIX', 'DOTPRODUCT'}
    return {**{k:v for k,v in os.environ.items() if k.upper() in keys},
            'OMP_THREAD_LIMIT':'1', 'PYTHONUTF8':'1', 'PYTHONDONTWRITEBYTECODE':'1'}


ATTEMPT_LIMIT = 3


def backoff(attempt):
    return 30 if attempt <= 1 else 90


# Persist and expose only fixed codes and text, never stderr or arbitrary URLs.
MESSAGES = {
    'step_timeout':'三维转换达到本次时限。可检查服务负载或提供较轻的 STEP。',
    'step_busy':'转换服务正在处理其他文件。',
    'step_offline':'暂时联络不到转换服务。',
    'step_limit':'模型超出大小、内存或结构限制。请提供较轻的 STEP。',
    'step_invalid':'STEP 解析失败。请核对文件是否完整或重新导出。',
    'step_result':'转换输出不完整，已经拒绝使用。',
    'step_access':'转换所需的编辑或预览权限已失效。',
    'step_source':'源文件校验未通过。请联系管理员检查文件库。',
    'step_changed':'版本已冻结或任务已失效。',
    'step_lease':'上次转换中断或未能按期完成。',
    'step_config':'转换服务配置异常。请联系管理员核对。',
    'step_io':'无法读写转换所需的临时文件。',
    'step_failed':'三维预览未生成。请核对源文件与服务状态。',
    'text_timeout':'读取文件文字超时。',
    'text_source':'原件校验失败。请联系管理员检查文件库。',
    'text_failed':'暂时无法提取正文，请检查文件内容。',
    'text_lease':'上次正文处理未能按期完成。',
    'ocr_timeout':'扫描页识别超时。已保留其他页面的文字。',
    'ocr_render':'扫描页渲染超时。已保留其他页面的文字。',
    'ocr_config':'未找到可用的本地识别引擎、语言或 PDF 工具。',
    'ocr_failed':'部分扫描页无法识别，请核对原始 PDF。',
    'ocr_limit':'识别结果或页面大小超出处理限制。',
}


class ProcessingError(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(MESSAGES[code])
