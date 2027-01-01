#!/usr/bin/env bash
set -euo pipefail

APP_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$APP_DIR"

SEQFREE_LAUNCHING=0
trap 'rc=$?; if [ "$rc" -ne 0 ] && [ "${SEQFREE_LAUNCHING:-0}" -eq 0 ]; then echo ""; echo "[错误] SeqFree 启动中断（退出码 $rc），请查看上方报错信息。"; read -r -p "按回车键关闭窗口..." _; fi' EXIT

# 避免调用苹果系统 /usr/bin/python3 占位符，防止触发 macOS 命令行开发者工具弹窗
is_apple_stub_python() {
    local p="$1"
    case "$p" in
        /usr/bin/python|/usr/bin/python3|/usr/bin/python3.*) return 0 ;;
    esac
    return 1
}

pick_python() {
    local cand resolved ver
    for cand in \
        /opt/homebrew/opt/python@3.12/bin/python3.12 \
        /opt/homebrew/opt/python@3.11/bin/python3.11 \
        /opt/homebrew/opt/python@3.13/bin/python3.13 \
        /opt/homebrew/opt/python@3.10/bin/python3.10 \
        /opt/homebrew/bin/python3.12 /opt/homebrew/bin/python3.11 /opt/homebrew/bin/python3.13 /opt/homebrew/bin/python3.10 /opt/homebrew/bin/python3 \
        /usr/local/bin/python3.12 /usr/local/bin/python3.11 /usr/local/bin/python3.13 /usr/local/bin/python3.10 /usr/local/bin/python3 \
        /Library/Frameworks/Python.framework/Versions/3.12/bin/python3 \
        /Library/Frameworks/Python.framework/Versions/3.11/bin/python3 \
        /Library/Frameworks/Python.framework/Versions/3.13/bin/python3 \
        /Library/Frameworks/Python.framework/Versions/3.10/bin/python3 \
        "$HOME/miniforge3/bin/python3" "$HOME/miniconda3/bin/python3" "$HOME/mambaforge/bin/python3" "$HOME/anaconda3/bin/python3" \
        /opt/homebrew/Caskroom/miniforge/base/bin/python3 \
        python3.12 python3.11 python3.13 python3.10 python3; do
        resolved=""
        case "$cand" in
            /*)
                if [ -x "$cand" ]; then
                    resolved="$cand"
                fi
                ;;
            *)
                resolved="$(command -v "$cand" 2>/dev/null || true)"
                ;;
        esac
        if [ -z "$resolved" ] || [ ! -x "$resolved" ]; then
            continue
        fi
        if is_apple_stub_python "$resolved"; then
            continue
        fi
        ver="$("$resolved" -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")' 2>/dev/null || true)"
        case "$ver" in
            3.10|3.11|3.12|3.13)
                printf '%s\n' "$resolved"
                return 0
                ;;
        esac
    done
    return 1
}

venv_deps_ready() {
    local py="$1"
    [ -x "$py" ] && "$py" -c "import fastapi, uvicorn, pydantic, matplotlib, numpy, pandas" >/dev/null 2>&1
}

# 优先复用跨版本固定共享虚拟环境 ~/.seqfree/venv-3.1（升级解压新版后直接秒开，不再重装）
VENV_DIR="${SEQFREE_VENV_DIR:-$HOME/.seqfree/venv-3.1}"
PY_VENV="$VENV_DIR/bin/python"
LEGACY_PY="$APP_DIR/.venv/bin/python"

if ! venv_deps_ready "$PY_VENV" && [ -z "${SEQFREE_VENV_DIR:-}" ] && venv_deps_ready "$LEGACY_PY"; then
    VENV_DIR="$APP_DIR/.venv"
    PY_VENV="$LEGACY_PY"
fi

if ! venv_deps_ready "$PY_VENV"; then
    echo "============================================================"
    echo "  SeqFree v3.2.0 (macOS) 首次启动环境准备"
    echo "  共享虚拟环境：$VENV_DIR"
    echo "  提示：仅首次需约 1–3 分钟（支持断网续装），后续更新或重启均秒开！"
    echo "============================================================"

    bootstrap_miniforge_python() {
        local arch fname mf_root sh_tmp tuna_url ustc_url official_url u downloaded
        arch="$(uname -m)"
        if [ "$arch" = "arm64" ]; then
            fname="Miniforge3-MacOSX-arm64.sh"
        else
            fname="Miniforge3-MacOSX-x86_64.sh"
        fi
        mf_root="$HOME/miniforge3"
        sh_tmp="/tmp/SeqFree-${fname}"
        tuna_url="https://mirrors.tuna.tsinghua.edu.cn/github-release/conda-forge/miniforge/LatestRelease/${fname}"
        ustc_url="https://mirrors.ustc.edu.cn/github-release/conda-forge/miniforge/LatestRelease/${fname}"
        official_url="https://github.com/conda-forge/miniforge/releases/latest/download/${fname}"

        echo "[自动引导] 未检测到 Python 3.10–3.13，正在自动安装轻量化 Miniforge3 (${arch})（无需 sudo 密码）..." >&2
        local urls=()
        if curl -fsSLI --connect-timeout 8 --max-time 8 "$tuna_url" >/dev/null 2>&1; then
            urls=("$tuna_url" "$ustc_url" "$official_url")
        elif curl -fsSLI --connect-timeout 8 --max-time 8 "$ustc_url" >/dev/null 2>&1; then
            urls=("$ustc_url" "$tuna_url" "$official_url")
        else
            urls=("$official_url" "$tuna_url" "$ustc_url")
        fi
        downloaded=0
        for u in "${urls[@]}"; do
            echo "[下载] $u" >&2
            if curl -fL --retry 2 --connect-timeout 15 "$u" -o "$sh_tmp" >&2 && [ -s "$sh_tmp" ]; then
                downloaded=1
                break
            fi
        done
        if [ "$downloaded" -ne 1 ]; then
            rm -f "$sh_tmp"
            return 1
        fi
        if [ -d "$mf_root" ]; then
            bash "$sh_tmp" -b -u -p "$mf_root" >&2 || { rm -f "$sh_tmp"; return 1; }
        else
            bash "$sh_tmp" -b -p "$mf_root" >&2 || { rm -f "$sh_tmp"; return 1; }
        fi
        rm -f "$sh_tmp"
        if [ -x "$mf_root/bin/python3" ]; then
            printf '%s\n' "$mf_root/bin/python3"
            return 0
        fi
        return 1
    }

    # 若共享虚拟环境存在但解释器软链已失效，自动清理后重建
    if [ -e "$VENV_DIR" ] && { [ ! -x "$PY_VENV" ] || ! "$PY_VENV" -m pip --version >/dev/null 2>&1; }; then
        echo "[1/3] 检测到损坏的旧虚拟环境，正在自动清理并重建：$VENV_DIR ..."
        rm -rf "$VENV_DIR"
    fi

    if [ ! -x "$PY_VENV" ]; then
        if ! BASE_PY="$(pick_python)"; then
            if ! BASE_PY="$(bootstrap_miniforge_python)"; then
                echo "[错误] 未检测到 Python 3.10–3.13，且自动下载 Miniforge3 失败（请检查网络连接）。"
                echo "请手动在终端安装 Python 3.12（Apple Silicon / Intel Mac 通用）："
                echo "  brew install python@3.12"
                echo "或前往 https://www.python.org/downloads/macos/ 下载安装包。"
                exit 1
            fi
        fi
        echo "[1/3] 使用 $BASE_PY 创建固定共享虚拟环境：$VENV_DIR ..."
        mkdir -p "$(dirname "$VENV_DIR")"
        "$BASE_PY" -m venv "$VENV_DIR"
    else
        echo "[1/3] 检测到已有虚拟环境但缺少运行依赖，正在自动补齐安装（断网续装）..."
    fi

    echo "[2/3] 正在探测最快 PyPI 镜像（超时 8 秒，清华/阿里/中科大/官方自动兜底）..."
    TUNA_PYPI="https://pypi.tuna.tsinghua.edu.cn/simple"
    ALIYUN_PYPI="https://mirrors.aliyun.com/pypi/simple"
    USTC_PYPI="https://mirrors.ustc.edu.cn/pypi/simple"
    OFFICIAL_PYPI="https://pypi.org/simple"

    probe_pypi_mirror() {
        local base="$1"
        curl -fsSLI --connect-timeout 8 --max-time 8 "${base}/pip/" >/dev/null 2>&1 \
            || curl -fsSLI --connect-timeout 8 --max-time 8 "${base}/" >/dev/null 2>&1
    }

    PYPI_CANDIDATES=()
    if probe_pypi_mirror "$TUNA_PYPI"; then
        echo "  → 已选定首选镜像：清华 PyPI（备选：阿里 / 中科大 / 官方）"
        PYPI_CANDIDATES=("$TUNA_PYPI" "$ALIYUN_PYPI" "$USTC_PYPI" "$OFFICIAL_PYPI")
    elif probe_pypi_mirror "$ALIYUN_PYPI"; then
        echo "  → 已选定首选镜像：阿里云 PyPI（备选：中科大 / 清华 / 官方）"
        PYPI_CANDIDATES=("$ALIYUN_PYPI" "$USTC_PYPI" "$TUNA_PYPI" "$OFFICIAL_PYPI")
    elif probe_pypi_mirror "$USTC_PYPI"; then
        echo "  → 已选定首选镜像：中科大 PyPI（备选：阿里 / 清华 / 官方）"
        PYPI_CANDIDATES=("$USTC_PYPI" "$ALIYUN_PYPI" "$TUNA_PYPI" "$OFFICIAL_PYPI")
    else
        echo "  → 国内镜像探测超时，优先使用官方 PyPI（备选：清华 / 阿里 / 中科大）"
        PYPI_CANDIDATES=("$OFFICIAL_PYPI" "$TUNA_PYPI" "$ALIYUN_PYPI" "$USTC_PYPI")
    fi

    echo "[2/3] 正在安装核心预编译依赖（--prefer-binary，仅首次需约 1–3 分钟，请耐心等候）..."
    PIP_INSTALLED=0
    for idx_url in "${PYPI_CANDIDATES[@]}"; do
        echo "  → 尝试安装源：$idx_url"
        "$PY_VENV" -m pip install --upgrade --prefer-binary --timeout 30 --retries 2 -i "$idx_url" pip >/dev/null 2>&1 || true
        if "$PY_VENV" -m pip install --prefer-binary --timeout 30 --retries 3 -i "$idx_url" \
            "fastapi>=0.115.0" "uvicorn>=0.32.0" "pydantic>=2.7.0" \
            "matplotlib>=3.8.0" "numpy>=1.26.0" "pandas>=2.1.0"; then
            PIP_INSTALLED=1
            break
        fi
        echo "  [提示] 当前镜像安装失败，自动切换下一个备用镜像重试..."
    done

    if [ "$PIP_INSTALLED" -ne 1 ] || ! venv_deps_ready "$PY_VENV"; then
        echo "[错误] 全部 PyPI 镜像均未能完成依赖安装，请检查网络或代理设置后双击重试（已下载部分会自动续装）。"
        exit 1
    fi
    echo "[3/3] 环境准备完成！以后无论更新解压多少次新版，均将直接复用 $VENV_DIR 秒开！"
else
    echo "[秒开] 已复用共享虚拟环境：$VENV_DIR"
fi

for d in \
    "$HOME/miniforge3/envs/mutmap/bin" \
    "$HOME/miniconda3/envs/mutmap/bin" \
    "$HOME/mambaforge/envs/mutmap/bin" \
    "$HOME/anaconda3/envs/mutmap/bin" \
    "/opt/homebrew/Caskroom/miniforge/base/envs/mutmap/bin" \
    "/opt/homebrew/bin" \
    "/usr/local/bin"; do
    if [ -d "$d" ] && [[ ":$PATH:" != *":$d:"* ]]; then
        export PATH="$d:$PATH"
    fi
done

chmod +x "$APP_DIR/app/upstream_fast.sh" 2>/dev/null || true

echo "正在启动 SeqFree v3.2.0 本地工作台..."
SEQFREE_LAUNCHING=1
exec "$PY_VENV" -m app.main ${1+"$@"}
