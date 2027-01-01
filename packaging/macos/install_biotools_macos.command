#!/usr/bin/env bash
set -euo pipefail

_SEQFREE_PAUSED=0
on_exit() {
    local rc=$?
    if [ "$rc" -ne 0 ] && [ "${_SEQFREE_PAUSED:-0}" -ne 1 ]; then
        echo ""
        echo "============================================================"
        echo "  [安装中断] 上述命令执行失败（退出码：$rc）。"
        echo "  常见原因：网络连接超时或未安装 Conda/Homebrew。"
        echo "  建议检查网络后重新双击本脚本，或在应用内查看安装引导。"
        echo "============================================================"
        if [ -t 0 ]; then
            read -r -p "按回车键关闭窗口..." _ || true
        fi
    fi
}
trap on_exit EXIT

for d in "/opt/homebrew/bin" "/usr/local/bin" "$HOME/miniforge3/bin" "$HOME/miniconda3/bin" "$HOME/mambaforge/bin" "$HOME/anaconda3/bin" "/opt/homebrew/Caskroom/miniforge/base/bin"; do
    if [ -d "$d" ] && [[ ":$PATH:" != *":$d:"* ]]; then
        export PATH="$d:$PATH"
    fi
done

echo "============================================================"
echo "  SeqFree v3.2.0 macOS 上游生信工具安装向导"
echo "  (fastp / minimap2 / samtools / bcftools / bwa / tabix)"
echo "============================================================"
echo ""
echo "说明：仅在需要直接比对双端 FASTQ / 读取 .bam（基因定位克隆）或启用 minimap2 双基因组对比时需要此步骤。"
echo "VCF 定位克隆、材料对比及原生 NumPy 双基因组对比可直接使用，无需安装以下工具。"
echo ""

if command -v mamba >/dev/null 2>&1 || command -v conda >/dev/null 2>&1; then
    SOLVER="conda"
    if command -v mamba >/dev/null 2>&1; then SOLVER="mamba"; fi
    echo "[方案 A] 检测到 $SOLVER，正在配置 mutmap 生信环境..."
    if "$SOLVER" env list 2>/dev/null | grep -Eq '(^|[[:space:]])mutmap([[:space:]]|$)'; then
        "$SOLVER" install -y -n mutmap -c conda-forge -c bioconda \
            fastp bwa minimap2 samtools bcftools htslib
    else
        "$SOLVER" create -y -n mutmap -c conda-forge -c bioconda \
            fastp bwa minimap2 samtools bcftools htslib
    fi
    "$SOLVER" install -y -n mutmap -c conda-forge -c bioconda minibwa >/dev/null 2>&1 || true
    echo "[完成] 已写入 mutmap 环境！"
elif command -v brew >/dev/null 2>&1; then
    echo "[方案 B] 检测到 Homebrew，正在添加 brewsci/bio 并安装生信工具..."
    brew tap brewsci/bio
    brew install \
        brewsci/bio/fastp \
        brewsci/bio/bwa \
        brewsci/bio/minimap2 \
        brewsci/bio/samtools \
        brewsci/bio/bcftools \
        brewsci/bio/htslib
    echo "[完成] Homebrew 生信工具安装完毕！"
else
    ARCH="$(uname -m)"
    MF_FILE="Miniforge3-MacOSX-${ARCH}.sh"
    echo "[提示] 未检测到 Conda/Mamba 或 Homebrew。"
    echo ""
    echo "推荐方案 1（最省心）：直接双击同目录的「启动_SeqFree.command」，软件会自动通过清华源安装 Miniforge3 并配置环境。"
    echo ""
    echo "推荐方案 2（手动安装 Miniforge3，国内优先清华源）："
    echo "  curl -fsSL https://mirrors.tuna.tsinghua.edu.cn/github-release/conda-forge/miniforge/LatestRelease/${MF_FILE} -o /tmp/miniforge.sh && bash /tmp/miniforge.sh"
    echo "（备用 GitHub 源）："
    echo "  curl -fsSL https://github.com/conda-forge/miniforge/releases/latest/download/${MF_FILE} -o /tmp/miniforge.sh && bash /tmp/miniforge.sh"
    echo "安装完成后重新双击本脚本即可。"
    _SEQFREE_PAUSED=1
    if [ -t 0 ]; then
        read -r -p "按回车键退出..." _ || true
    fi
    exit 1
fi

for d in "$HOME/miniforge3/envs/mutmap/bin" "$HOME/miniconda3/envs/mutmap/bin" "$HOME/mambaforge/envs/mutmap/bin" "$HOME/anaconda3/envs/mutmap/bin" "/opt/homebrew/Caskroom/miniforge/base/envs/mutmap/bin" "/opt/homebrew/bin" "/usr/local/bin"; do
    if [ -d "$d" ] && [[ ":$PATH:" != *":$d:"* ]]; then
        export PATH="$d:$PATH"
    fi
done

echo ""
echo "版本验证："
for tool in fastp bwa minimap2 samtools bcftools tabix; do
    if command -v "$tool" >/dev/null 2>&1; then
        echo "  ✓ $tool: $(command -v "$tool")"
    else
        echo "  ✗ 缺少 $tool"
    fi
done
if command -v minibwa >/dev/null 2>&1; then
    echo "  ✓ minibwa (可选): $(command -v minibwa)"
fi
_SEQFREE_PAUSED=1
if [ -t 0 ]; then
    read -r -p "全部就绪，按回车键关闭..." _ || true
fi
