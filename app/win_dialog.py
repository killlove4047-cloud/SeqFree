"""Windows 原生文件/目录选择弹窗与资源管理器交互工具。"""

import os
import subprocess
import sys
import threading
from typing import Any, Optional

_DIALOG_LOCK = threading.Lock()


def _build_win32_filter(flt: str) -> str:
    """将 'Label|*.ext|All|*.*' 转为 Win32 GetOpenFileNameW 所需的 NUL 分隔过滤串。"""
    parts = [p for p in (flt or "").split("|") if p is not None]
    if len(parts) < 2 or len(parts) % 2 != 0:
        return "All files (*.*)\0*.*\0\0"
    return "\0".join(parts) + "\0\0"


def _win32_open_dialog(
    *,
    title: str,
    flt: str,
    initial_dir: str = "",
    multiselect: bool = False,
) -> Optional[list[str]]:
    """通过 Win32 comdlg32.GetOpenFileNameW 直接拉起原生文件选择框（零 PowerShell 冷启动延迟）。"""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    class OPENFILENAMEW(ctypes.Structure):
        _fields_ = [
            ("lStructSize", wintypes.DWORD),
            ("hwndOwner", wintypes.HWND),
            ("hInstance", wintypes.HINSTANCE),
            ("lpstrFilter", wintypes.LPCWSTR),
            ("lpstrCustomFilter", wintypes.LPWSTR),
            ("nMaxCustFilter", wintypes.DWORD),
            ("nFilterIndex", wintypes.DWORD),
            ("lpstrFile", wintypes.LPWSTR),
            ("nMaxFile", wintypes.DWORD),
            ("lpstrFileTitle", wintypes.LPWSTR),
            ("nMaxFileTitle", wintypes.DWORD),
            ("lpstrInitialDir", wintypes.LPCWSTR),
            ("lpstrTitle", wintypes.LPCWSTR),
            ("Flags", wintypes.DWORD),
            ("nFileOffset", wintypes.WORD),
            ("nFileExtension", wintypes.WORD),
            ("lpstrDefExt", wintypes.LPCWSTR),
            ("lCustData", wintypes.LPARAM),
            ("lpfnHook", ctypes.c_void_p),
            ("lpTemplateName", wintypes.LPCWSTR),
            ("pvReserved", ctypes.c_void_p),
            ("dwReserved", wintypes.DWORD),
            ("FlagsEx", wintypes.DWORD),
        ]

    OFN_ALLOWMULTISELECT = 0x00000200
    OFN_EXPLORER = 0x00080000
    OFN_FILEMUSTEXIST = 0x00001000
    OFN_PATHMUSTEXIST = 0x00000800
    OFN_NOCHANGEDIR = 0x00000008

    result_box: dict[str, Any] = {"files": None, "err": None}

    def _run_sta() -> None:
        ole32 = None
        co_inited = False
        try:
            ole32 = ctypes.windll.ole32
            hr = ole32.CoInitializeEx(None, 0x2)  # COINIT_APARTMENTTHREADED
            co_inited = hr in (0, 1)
            user32 = ctypes.windll.user32
            comdlg32 = ctypes.windll.comdlg32
            buf_size = 65536 if multiselect else 4096
            buf = ctypes.create_unicode_buffer(buf_size)
            flt_buf = ctypes.create_unicode_buffer(_build_win32_filter(flt))

            ofn = OPENFILENAMEW()
            ofn.lStructSize = ctypes.sizeof(OPENFILENAMEW)
            ofn.hwndOwner = user32.GetForegroundWindow() or None
            ofn.lpstrFilter = ctypes.cast(flt_buf, wintypes.LPCWSTR)
            ofn.nFilterIndex = 1
            ofn.lpstrFile = ctypes.cast(buf, wintypes.LPWSTR)
            ofn.nMaxFile = buf_size
            ofn.lpstrInitialDir = initial_dir if (initial_dir and os.path.isdir(initial_dir)) else None
            ofn.lpstrTitle = title
            flags = OFN_EXPLORER | OFN_FILEMUSTEXIST | OFN_PATHMUSTEXIST | OFN_NOCHANGEDIR
            if multiselect:
                flags |= OFN_ALLOWMULTISELECT
            ofn.Flags = flags

            ok = comdlg32.GetOpenFileNameW(ctypes.byref(ofn))
            if not ok:
                err_code = comdlg32.CommDlgExtendedError()
                if err_code != 0:
                    result_box["err"] = RuntimeError(f"CommDlgExtendedError={err_code}")
                else:
                    result_box["files"] = []
                return

            if not multiselect:
                val = buf.value.strip()
                result_box["files"] = [val] if val else []
                return

            raw = ctypes.wstring_at(buf, buf_size)
            parts = raw.split("\0")
            directory = parts[0] if parts else ""
            if not directory:
                result_box["files"] = []
            elif len(parts) > 1 and parts[1]:
                out_files = []
                for name in parts[1:]:
                    if not name:
                        break
                    out_files.append(os.path.join(directory, name))
                result_box["files"] = out_files
            else:
                result_box["files"] = [directory]
        except Exception as exc:
            result_box["err"] = exc
        finally:
            if co_inited and ole32 is not None:
                try:
                    ole32.CoUninitialize()
                except Exception:
                    pass

    th = threading.Thread(target=_run_sta, name="phenobsa-win32-dlg", daemon=True)
    th.start()
    th.join(timeout=300)
    if result_box["err"] is not None:
        raise result_box["err"]
    return result_box["files"]


_FILTERS = {
    "vcf": "VCF 变异文件 (*.vcf;*.vcf.gz;*.vcf.bgz)|*.vcf;*.vcf.gz;*.vcf.bgz|所有文件 (*.*)|*.*",
    "fastq": "FASTQ 原始测序文件 (*.fastq;*.fq;*.fastq.gz;*.fq.gz)|*.fastq;*.fq;*.fastq.gz;*.fq.gz|所有文件 (*.*)|*.*",
    "bam": "已比对野生型 BAM 文件 (*.bam)|*.bam|所有文件 (*.*)|*.*",
    "transgene_sample": "待检株系测序/比对文件 (*.fq.gz;*.fastq.gz;*.fq;*.fastq;*.bam;*.sam;*.sam.gz)|*.fq.gz;*.fastq.gz;*.fq;*.fastq;*.bam;*.sam;*.sam.gz|所有文件 (*.*)|*.*",
    "fasta": "参考基因组 FASTA (*.fa;*.fasta;*.fna;*.fa.gz;*.fasta.gz)|*.fa;*.fasta;*.fna;*.fa.gz;*.fasta.gz|所有文件 (*.*)|*.*",
    "vector": "T-DNA 载体序列 (*.fa;*.fasta;*.fna;*.fa.gz;*.fasta.gz;*.gb;*.gbk;*.genbank)|*.fa;*.fasta;*.fna;*.fa.gz;*.fasta.gz;*.gb;*.gbk;*.genbank|所有文件 (*.*)|*.*",
    "gff": "基因注释 GFF3/GTF (*.gff;*.gff3;*.gtf;*.gff.gz;*.gff3.gz;*.gtf.gz)|*.gff;*.gff3;*.gtf;*.gff.gz;*.gff3.gz;*.gtf.gz|所有文件 (*.*)|*.*",
    "bed": "捕获靶区 BED 文件 (*.bed;*.bed.gz)|*.bed;*.bed.gz|所有文件 (*.*)|*.*",
    "csv": "克隆基因表格 (*.csv;*.tsv;*.txt)|*.csv;*.tsv;*.txt|所有文件 (*.*)|*.*",
}

_TITLES = {
    "vcf": "选择 VCF / VCF.GZ 变异文件",
    "fastq": "选择 FASTQ / FQ.GZ 测序文件",
    "bam": "选择可复用的已比对野生型 BAM 文件",
    "transgene_sample": "选择待检株系文件 (.fq.gz / .bam / .sam)",
    "fasta": "选择参考基因组 FASTA 文件",
    "vector": "选择 T-DNA 载体序列 (.fasta / .gb / .gbk)",
    "gff": "选择基因注释 GFF3 / GTF 文件",
    "bed": "选择外显子 / 靶向捕获区域 BED 文件",
    "csv": "选择自定义克隆基因功能表 (CSV / TSV)",
    "folder": "选择输出目录",
}


_TITLES_EN = {
    "vcf": "Select variants (VCF / VCF.GZ)",
    "fastq": "Select sequencing reads (FASTQ / FQ.GZ)",
    "bam": "Select a previously aligned wild-type BAM file",
    "transgene_sample": "Select plant line FASTQ or BAM/SAM",
    "fasta": "Select a reference genome (FASTA)",
    "vector": "Select a T-DNA vector sequence (.fasta / .gb / .gbk)",
    "gff": "Select a gene annotation (GFF3 / GTF)",
    "bed": "Select target capture regions (BED)",
    "csv": "Select a custom gene table (CSV / TSV)",
    "folder": "Select output directory",
}


def _local_filter(value: str, language: str) -> str:
    # Translate only human-readable filter names, retaining the exact wildcards.
    if language == "en":
        for source, target in (
            ("基因组分析附件", "Genomic data"), ("已比对野生型 BAM 文件", "Wild-type BAM"),
            ("已比对野生型 BAM", "Wild-type BAM"), ("VCF 变异文件", "VCF variants"),
            ("FASTQ 原始测序文件", "FASTQ reads"), ("参考基因组 FASTA", "Reference FASTA"),
            ("T-DNA 载体序列", "T-DNA vector sequence"),
            ("基因注释 GFF3/GTF", "Gene annotations GFF3/GTF"),
            ("待检株系测序/比对文件", "Plant line FASTQ / BAM / SAM"),
            ("捕获靶区 BED 文件", "Target capture BED"),
            ("克隆基因表格", "Gene tables"), ("所有文件", "All files"),
        ):
            value = value.replace(source, target)
    return value


def _ps_escape(text: str) -> str:
    return text.replace("'", "''")


def _as_escape(text: str) -> str:
    return str(text or "").replace("\\", "\\\\").replace('"', '\\"')


def open_native_file_dialog(kind: str = "vcf", initial_dir: Optional[str] = None, language: str = "zh") -> Optional[str]:
    """调用本地原生文件/文件夹选择框（支持 Windows 与 macOS）。"""
    if sys.platform == "darwin":
        if not _DIALOG_LOCK.acquire(blocking=False):
            return None
        try:
            title = _TITLES_EN.get(kind, "Select file") if language == "en" else _TITLES.get(kind, "选择文件")
            init_dir = initial_dir if (initial_dir and os.path.isdir(initial_dir)) else ""
            loc_clause = f' default location POSIX file "{_as_escape(init_dir)}"' if init_dir else ""
            if kind == "folder":
                as_script = (
                    'tell current application to activate\n'
                    f'POSIX path of (choose folder with prompt "{_as_escape(title)}"{loc_clause})'
                )
            else:
                as_script = (
                    'tell current application to activate\n'
                    f'POSIX path of (choose file with prompt "{_as_escape(title)}"{loc_clause})'
                )
            proc = subprocess.run(
                ["osascript", "-e", as_script],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=300,
            )
            if proc.returncode != 0:
                return None
            selected = (proc.stdout or "").strip()
            if kind == "folder" and len(selected) > 1:
                selected = selected.rstrip("/")
            return selected or None
        except Exception:
            return None
        finally:
            _DIALOG_LOCK.release()
    if sys.platform != "win32":
        return None
    if not _DIALOG_LOCK.acquire(blocking=False):
        return None
    try:
        title = _TITLES_EN.get(kind, "Select file") if language == "en" else _TITLES.get(kind, "选择文件")
        init_dir = initial_dir if (initial_dir and os.path.isdir(initial_dir)) else ""

        if kind == "folder":
            ps_script = f"""
Add-Type -AssemblyName System.Windows.Forms
[System.Windows.Forms.Application]::EnableVisualStyles()
$owner = New-Object System.Windows.Forms.Form
$owner.TopMost = $true
$owner.StartPosition = 'CenterScreen'
$owner.Width = 1
$owner.Height = 1
$owner.ShowInTaskbar = $false
$owner.Opacity = 0
$owner.Show()
$owner.Activate()
$dlg = New-Object System.Windows.Forms.FolderBrowserDialog
$dlg.Description = '{_ps_escape(title)}'
if ('{_ps_escape(init_dir)}' -ne '') {{ $dlg.SelectedPath = '{_ps_escape(init_dir)}' }}
$res = $dlg.ShowDialog($owner)
$owner.Close()
$owner.Dispose()
if ($res -eq [System.Windows.Forms.DialogResult]::OK) {{
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
    Write-Output $dlg.SelectedPath
}}
"""
        else:
            flt = _FILTERS.get(kind, "所有文件 (*.*)|*.*")
            local_flt = _local_filter(flt, language)
            try:
                fast_res = _win32_open_dialog(
                    title=title,
                    flt=local_flt,
                    initial_dir=init_dir,
                    multiselect=False,
                )
                if fast_res is not None:
                    return fast_res[0] if fast_res else None
            except Exception:
                pass
            ps_script = f"""
Add-Type -AssemblyName System.Windows.Forms
[System.Windows.Forms.Application]::EnableVisualStyles()
$owner = New-Object System.Windows.Forms.Form
$owner.TopMost = $true
$owner.StartPosition = 'CenterScreen'
$owner.Width = 1
$owner.Height = 1
$owner.ShowInTaskbar = $false
$owner.Opacity = 0
$owner.Show()
$owner.Activate()
$dlg = New-Object System.Windows.Forms.OpenFileDialog
$dlg.Title = '{_ps_escape(title)}'
$dlg.Filter = '{_ps_escape(local_flt)}'
$dlg.RestoreDirectory = $true
if ('{_ps_escape(init_dir)}' -ne '') {{ $dlg.InitialDirectory = '{_ps_escape(init_dir)}' }}
$res = $dlg.ShowDialog($owner)
$owner.Close()
$owner.Dispose()
if ($res -eq [System.Windows.Forms.DialogResult]::OK) {{
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
    Write-Output $dlg.FileName
}}
"""

        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-STA", "-Command", ps_script],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=300,
                creationflags=creationflags,
                env=env,
            )
            selected = (proc.stdout or "").strip()
            return selected if selected else None
        except Exception:
            return None
    finally:
        _DIALOG_LOCK.release()


def open_native_multi_file_dialog(initial_dir: Optional[str] = None, title: Optional[str] = None, language: str = "zh") -> list[str]:
    """调用本地原生多选文件框，一次性框选双端 FASTQ / VCF / GFF3 / FASTA（大文件零拷贝直挂载）。"""
    if sys.platform == "darwin":
        if not _DIALOG_LOCK.acquire(blocking=False):
            return []
        try:
            init_dir = initial_dir if (initial_dir and os.path.isdir(initial_dir)) else ""
            default_title = ("Select input files (Cmd / Shift to select R1/R2, VCF, GFF3 or FASTA)"
                             if language == "en" else "选择分析附件（支持按 Cmd / Shift 一次多选 R1/R2、VCF、GFF3、FASTA）")
            dlg_title = (title or default_title).strip()
            loc_clause = f' default location POSIX file "{_as_escape(init_dir)}"' if init_dir else ""
            as_script = (
                'tell current application to activate\n'
                f'set chosenFiles to choose file with prompt "{_as_escape(dlg_title)}"{loc_clause} with multiple selections allowed\n'
                'if class of chosenFiles is not list then set chosenFiles to {chosenFiles}\n'
                'set outList to {}\n'
                'repeat with f in chosenFiles\n'
                '    set end of outList to POSIX path of f\n'
                'end repeat\n'
                'set AppleScript\'s text item delimiters to linefeed\n'
                'return outList as text'
            )
            proc = subprocess.run(
                ["osascript", "-e", as_script],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=300,
            )
            if proc.returncode != 0:
                return []
            return [ln.strip() for ln in (proc.stdout or "").splitlines() if ln.strip()]
        except Exception:
            return []
        finally:
            _DIALOG_LOCK.release()
    if sys.platform != "win32":
        return []
    if not _DIALOG_LOCK.acquire(blocking=False):
        return []
    try:
        init_dir = initial_dir if (initial_dir and os.path.isdir(initial_dir)) else ""
        default_title = ("Select input files (Ctrl / Shift to select R1/R2, VCF, GFF3 or FASTA)"
                         if language == "en" else "选择分析附件（支持按 Ctrl / Shift 一次多选 R1/R2、VCF、GFF3、FASTA）")
        dlg_title = (title or default_title).strip()
        flt = (
            "基因组分析附件 (*.fq.gz;*.fastq.gz;*.bam;*.sam;*.sam.gz;*.vcf;*.vcf.gz;*.gff3;*.gff;*.gtf;*.fa;*.fasta)"
            "|*.fq.gz;*.fastq.gz;*.fq;*.fastq;*.bam;*.sam;*.sam.gz;*.vcf;*.vcf.gz;*.vcf.bgz;*.gff3;*.gff;*.gtf;*.gff3.gz;*.fa;*.fasta;*.fna"
            "|Clean / Raw FASTQ (*.fq.gz;*.fastq.gz)|*.fq.gz;*.fastq.gz;*.fq;*.fastq"
            "|已比对野生型 BAM (*.bam)|*.bam"
            "|VCF 变异文件 (*.vcf;*.vcf.gz)|*.vcf;*.vcf.gz;*.vcf.bgz"
            "|所有文件 (*.*)|*.*"
        )
        local_flt = _local_filter(flt, language)
        try:
            fast_res = _win32_open_dialog(
                title=dlg_title,
                flt=local_flt,
                initial_dir=init_dir,
                multiselect=True,
            )
            if fast_res is not None:
                return fast_res
        except Exception:
            pass
        ps_script = f"""
Add-Type -AssemblyName System.Windows.Forms
[System.Windows.Forms.Application]::EnableVisualStyles()
$owner = New-Object System.Windows.Forms.Form
$owner.TopMost = $true
$owner.StartPosition = 'CenterScreen'
$owner.Width = 1
$owner.Height = 1
$owner.ShowInTaskbar = $false
$owner.Opacity = 0
$owner.Show()
$owner.Activate()
$dlg = New-Object System.Windows.Forms.OpenFileDialog
$dlg.Title = '{_ps_escape(dlg_title)}'
$dlg.Filter = '{_ps_escape(local_flt)}'
$dlg.Multiselect = $true
$dlg.RestoreDirectory = $true
if ('{_ps_escape(init_dir)}' -ne '') {{ $dlg.InitialDirectory = '{_ps_escape(init_dir)}' }}
$res = $dlg.ShowDialog($owner)
$owner.Close()
$owner.Dispose()
if ($res -eq [System.Windows.Forms.DialogResult]::OK) {{
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
    foreach ($f in $dlg.FileNames) {{ Write-Output $f }}
}}
"""
        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-STA", "-Command", ps_script],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=300,
                creationflags=creationflags,
                env=env,
            )
            return [ln.strip() for ln in (proc.stdout or "").splitlines() if ln.strip()]
        except Exception:
            return []
    finally:
        _DIALOG_LOCK.release()


def open_in_explorer(path: str) -> bool:
    """在本地文件管理器中打开指定目录，或定位到指定文件（支持 Windows / macOS / Linux）。"""
    if not path or not os.path.exists(path):
        return False
    norm = os.path.normpath(os.path.abspath(path))
    try:
        if sys.platform == "win32":
            if os.path.isfile(norm):
                subprocess.Popen(["explorer", "/select,", norm])
            else:
                os.startfile(norm)  # type: ignore[attr-defined]
            return True
        elif sys.platform == "darwin":
            if os.path.isfile(norm):
                subprocess.Popen(["open", "-R", norm])
            else:
                subprocess.Popen(["open", norm])
            return True
        elif sys.platform.startswith("linux"):
            target_dir = os.path.dirname(norm) if os.path.isfile(norm) else norm
            subprocess.Popen(["xdg-open", target_dir])
            return True
    except Exception:
        return False
    return False
