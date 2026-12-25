"""常数内存流式 JSON 数组对象解析器（供多模块共用，避免大结果文件全量 json.load OOM）。"""

from __future__ import annotations

import json
from typing import Any, Iterator


def iter_json_array_objects(path: str, chunk_size: int = 262144) -> Iterator[dict[str, Any]]:
    """按块流式遍历 JSON 数组文件中的顶层 dict 对象，内存占用与文件总大小无关。"""
    decoder = json.JSONDecoder()
    buf = ""
    pos = 0
    started = False
    eof = False
    with open(path, "r", encoding="utf-8") as fh:
        while True:
            while True:
                n = len(buf)
                while pos < n and buf[pos] in " \t\r\n":
                    pos += 1
                if pos < n:
                    break
                chunk = fh.read(chunk_size)
                if not chunk:
                    eof = True
                    break
                buf = chunk
                pos = 0
            if eof and pos >= len(buf):
                return
            if not started:
                if buf[pos] != "[":
                    raise ValueError(f"Expected JSON array in {path}")
                pos += 1
                started = True
                continue
            ch = buf[pos]
            if ch == "]":
                return
            if ch == ",":
                pos += 1
                continue
            while True:
                try:
                    obj, end_pos = decoder.raw_decode(buf, pos)
                    pos = end_pos
                    if isinstance(obj, dict):
                        yield obj
                    break
                except json.JSONDecodeError:
                    if eof:
                        raise
                    chunk = fh.read(chunk_size)
                    if not chunk:
                        eof = True
                    else:
                        buf = buf[pos:] + chunk
                        pos = 0
