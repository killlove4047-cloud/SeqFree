#!/usr/bin/env bash
set -euo pipefail
# @@@TITLE@@@
# 生成时间：@@@CREATED@@@
# 输入类型：@@@DATA_DESC@@@
# 分析模式：@@@MODE@@@
# 输出 BAM、索引、质控报告与保留 GT:AD:ADF:ADR 的 VCF。使用 bash 运行。
@@@CONFIG@@@

if [ "${WSL_TARGET:-false}" = true ]; then
    echo "@@UPSTAGE:check@@ WSL 已接收脚本，正在加载环境并核对输入"
else
    echo "@@UPSTAGE:check@@ 本机 Bash 已接收脚本，正在加载环境并核对输入"
fi

for d in "/opt/homebrew/bin" "/usr/local/bin"; do
    if [ -d "$d" ] && [[ ":$PATH:" != *":$d:"* ]]; then
        export PATH="$d:$PATH"
    fi
done
for root in "$HOME/miniforge3" "$HOME/miniconda3" "$HOME/mambaforge" "$HOME/anaconda3" "/opt/homebrew/Caskroom/miniforge/base"; do
    if [ -d "$root/envs/$CONDA_ENV/bin" ] && [[ ":$PATH:" != *":$root/envs/$CONDA_ENV/bin:"* ]]; then
        export PATH="$root/envs/$CONDA_ENV/bin:$PATH"
    fi
    if [ -f "$root/etc/profile.d/conda.sh" ]; then
        source "$root/etc/profile.d/conda.sh"
        if conda activate "$CONDA_ENV" >/dev/null 2>&1; then break; fi
    fi
done
export LC_ALL=C
START=$SECONDS
IS_DARWIN=false
if [ "$(uname -s 2>/dev/null || echo Linux)" = "Darwin" ]; then IS_DARWIN=true; fi
HAS_FLOCK=false
if command -v flock >/dev/null 2>&1; then HAS_FLOCK=true; fi
HELD_LOCK_DIRS=()

file_size() {
    local sz=""
    if [ "$IS_DARWIN" = true ]; then
        sz=$(stat -Lf '%z' "$1" 2>/dev/null || true)
    else
        sz=$(stat -Lc '%s' "$1" 2>/dev/null || true)
    fi
    if ! [[ "$sz" =~ ^[0-9]+$ ]]; then
        sz=$(wc -c < "$1" 2>/dev/null | tr -d '[:space:]' || echo 0)
    fi
    echo "${sz:-0}"
}
file_mtime() {
    local ts=""
    if [ "$IS_DARWIN" = true ]; then
        ts=$(stat -Lf '%m' "$1" 2>/dev/null || true)
    else
        ts=$(stat -Lc '%Y' "$1" 2>/dev/null || true)
    fi
    if [[ "$ts" =~ ^[0-9]+$ ]]; then echo "$ts"; else echo 0; fi
}
file_sig_line() {
    if [ "$IS_DARWIN" = true ]; then
        stat -Lf '%N|%z|%m|%i' -- ${1+"$@"}
    else
        stat -Lc '%n|%s|%y|%i' -- ${1+"$@"}
    fi
}
sha256_hash() {
    if command -v sha256sum >/dev/null 2>&1; then
        sha256sum | awk '{print $1}'
    elif command -v shasum >/dev/null 2>&1; then
        shasum -a 256 | awk '{print $1}'
    else
        openssl dgst -sha256 | awk '{print $NF}'
    fi
}
abs_path() {
    if command -v realpath >/dev/null 2>&1; then
        realpath "$1"
    elif command -v python3 >/dev/null 2>&1; then
        python3 -c 'import os,sys; print(os.path.realpath(sys.argv[1]))' "$1"
    elif [ -d "$1" ]; then
        (cd "$1" && pwd -P)
    else
        (cd "$(dirname "$1")" && printf '%s/%s\n' "$(pwd -P)" "$(basename "$1")")
    fi
}
disk_free_mb() {
    df -Pk "$1" 2>/dev/null | awk 'NR==2 {print int($4/1024)}'
}
sum_file_mb() {
    local total=0 f sz
    for f in ${1+"$@"}; do
        [ -n "$f" ] && [ -e "$f" ] || continue
        sz=$(file_size "$f")
        total=$((total + sz))
    done
    echo $(( total/1048576 + 1 ))
}
acquire_lock_dir() {
    local ldir="$1.d" nonblock="${2:-0}" tries=0 owner_pid
    while ! mkdir "$ldir" 2>/dev/null; do
        if [ -f "$ldir/pid" ]; then
            owner_pid=$(cat "$ldir/pid" 2>/dev/null || true)
            if [[ "$owner_pid" =~ ^[0-9]+$ ]] && ! kill -0 "$owner_pid" 2>/dev/null; then
                rm -rf -- "$ldir" 2>/dev/null || true
                continue
            fi
        fi
        if [ "$nonblock" = "1" ]; then return 1; fi
        sleep 0.2
        tries=$((tries + 1))
        if (( tries >= 18000 )); then return 1; fi
    done
    printf '%s\n' "$$" > "$ldir/pid" 2>/dev/null || true
    HELD_LOCK_DIRS+=("$ldir")
    return 0
}
release_lock_dir() {
    local ldir="$1.d"
    rm -rf -- "$ldir" 2>/dev/null || true
}
CAPTURE_MODE="${CAPTURE_MODE:-wgs}"
TARGET_BED="${TARGET_BED:-}"
TARGET_BED_SOURCE="${TARGET_BED_SOURCE:-}"
SKIP_MARKDUP="${SKIP_MARKDUP:-false}"
ALLOW_MULTIALLELIC="${ALLOW_MULTIALLELIC:-false}"
MPILEUP_MAX_DEPTH="${MPILEUP_MAX_DEPTH:-500}"
REF_CHECK_MB=0
if [ -f "$REF_FASTA" ]; then
    REF_CHECK_MB=$(file_size "$REF_FASTA")
    REF_CHECK_MB=$((REF_CHECK_MB/1048576 + 1))
    case "$REF_FASTA" in *.gz|*.bgz) REF_CHECK_MB=$((REF_CHECK_MB*3)) ;; esac
fi
if [ "$ALIGNER" = "auto" ]; then
    if (( REF_CHECK_MB >= 1000 )) && command -v bwa >/dev/null 2>&1; then
        ALIGNER="bwa"
        echo "[大基因组内存保护] 检测到参考基因组约 ${REF_CHECK_MB} MB (>= 1000 MB)，自动选用内存恒定的 bwa mem。"
    elif command -v minibwa >/dev/null 2>&1; then
        ALIGNER="minibwa"
    elif command -v bwa >/dev/null 2>&1; then
        ALIGNER="bwa"
    else
        ALIGNER="bwa-mem2"
    fi
elif [ "$ALIGNER" = "minibwa" ] && (( REF_CHECK_MB >= 1000 )) && [ "${ALLOW_LARGE_MINIBWA:-0}" != "1" ] && command -v bwa >/dev/null 2>&1; then
    echo "[大基因组内存保护] 检测到参考基因组约 ${REF_CHECK_MB} MB (>= 1000 MB)，为防止 minibwa 在 15 GB WSL2 环境下内存增长引发 OOM，已自动切换为 bwa mem（如需强行使用 minibwa 可设 ALLOW_LARGE_MINIBWA=1）。"
    ALIGNER="bwa"
fi
echo "@@UPSTAGE:check@@ 检查输入、线程和内存预算，$DATA_TYPE / $ALIGNER"
tools=(samtools bcftools tabix "$ALIGNER")
if [ "$RUN_FASTP" = true ]; then tools+=(fastp); fi
for tool in "${tools[@]}"; do
    command -v "$tool" >/dev/null || { echo "[ERROR] 缺少 $tool，请检查 $CONDA_ENV 环境" >&2; exit 1; }
done
REQ_FILES=("$REF_FASTA" "$S2_R1" "$S2_R2")
TWO_NEW=false
if [ "$SINGLE_BULK_MODE" != true ]; then
    if [ -n "$S1_REUSED_BAM" ]; then
        REQ_FILES+=("$S1_REUSED_BAM")
    else
        REQ_FILES+=("$S1_R1" "$S1_R2")
        TWO_NEW=true
    fi
fi
for f in "${REQ_FILES[@]}"; do
    if [[ ! -f "$f" || ! -s "$f" || ! -r "$f" ]]; then
        echo "[ERROR] WSL 无法读取输入文件或文件为空 $f。请检查原文件及对应盘符是否已挂载。" >&2
        exit 1
    fi
done
if [[ "$WSL_TARGET" = true ]] && command -v mountpoint >/dev/null &&\
   [[ "$OUT_DIR" =~ ^(/mnt/[A-Za-z])(/|$) ]] && ! mountpoint -q -- "${BASH_REMATCH[1]}"; then
    echo "[ERROR] 工作盘未挂载到 WSL，无法写入 $OUT_DIR。请检查盘符挂载或改选工作盘。" >&2
    exit 1
fi
mkdir -p "$OUT_DIR"/{ref,clean_fastq,qc/fastp,qc/bam,bam,vcf,logs} || {
    echo "[ERROR] 无法创建工作目录 $OUT_DIR。请检查磁盘空间和写入权限。" >&2
    exit 1
}
OUT_DIR=$(abs_path "$OUT_DIR")
if [ "$HAS_FLOCK" = true ]; then
    exec 9>"$OUT_DIR/.phenobsa.lock" || { echo "[ERROR] 工作目录不可写 $OUT_DIR" >&2; exit 1; }
    flock -n 9 || { echo "[ERROR] 另一任务正在使用此输出目录，请更换目录或稍后重试。" >&2; exit 1; }
else
    acquire_lock_dir "$OUT_DIR/.phenobsa.lock" 1 || { echo "[ERROR] 另一任务正在使用此输出目录，请更换目录或稍后重试。" >&2; exit 1; }
fi
# Never trust a stale, malformed or unavailable TMPDIR inherited from a launcher.
FAST_TMP_ROOT=""
if ! LOCAL_LOG_DIR=$(mktemp -d /tmp/phenobsa-logs.XXXXXXXX 2>/dev/null); then
    LOCAL_LOG_DIR=$(mktemp -d "$OUT_DIR/logs/job.XXXXXXXX") || {
        echo "[ERROR] 无法创建临时日志目录，请检查工作盘空间和权限 $OUT_DIR/logs" >&2
        exit 1
    }
    echo "[临时目录] Linux 临时目录不可用，日志已切换到工作盘。"
fi
export TMPDIR="$LOCAL_LOG_DIR"
sync_local_logs() {
    (
        shopt -s nullglob
        files=("$LOCAL_LOG_DIR"/*.log "$LOCAL_LOG_DIR"/*.clog)
        if (( ${#files[@]} )); then cp -f -- "${files[@]}" "$OUT_DIR/logs/"; fi
    )
}
cleanup_fast_tmp() {
    rm -f -- "$OUT_DIR/.phenobsa.pid"
    rm -f -- "$OUT_DIR/bam"/*.partial* "$OUT_DIR/clean_fastq"/*.partial.gz 2>/dev/null || true
    if [ "${KEEP_CLEAN:-false}" != true ] && [ -d "$OUT_DIR/clean_fastq" ]; then
        rmdir -- "$OUT_DIR/clean_fastq" 2>/dev/null || true
    fi
    if [ -n "${TMP_BASE:-}" ] && [ -d "$TMP_BASE" ]; then
        rm -f -- "$TMP_BASE"/*.tmp_sort*.bam "$TMP_BASE"/*.tmp_markdup* 2>/dev/null || true
    fi
    if sync_local_logs; then
        rm -rf -- "$LOCAL_LOG_DIR"
    else
        echo "[提示] 未能复制全部日志，原始日志保留于 $LOCAL_LOG_DIR" >&2
    fi
    if [ -n "$FAST_TMP_ROOT" ]; then rm -rf -- "$FAST_TMP_ROOT"; fi
    local ld
    for ld in "${HELD_LOCK_DIRS[@]+"${HELD_LOCK_DIRS[@]}"}"; do
        [ -n "$ld" ] && rm -rf -- "$ld" 2>/dev/null || true
    done
}
dump_error_diagnostics() {
    local rc=$1
    echo "[ERROR] 上游处理失败，退出码 $rc，行号 ${BASH_LINENO[0]:-?}" >&2
    df -h "$OUT_DIR" /tmp >&2 || true
    if command -v free >/dev/null 2>&1; then
        free -h >&2 || true
    elif [ "$IS_DARWIN" = true ] && command -v vm_stat >/dev/null 2>&1; then
        vm_stat >&2 || true
    fi
    for lf in "$LOCAL_LOG_DIR"/*.log "$LOCAL_LOG_DIR"/*.clog; do
        if [ -s "$lf" ]; then echo "--- $(basename "$lf") ---" >&2; tail -n 8 "$lf" >&2 || true; fi
    done
    exit "$rc"
}
trap cleanup_fast_tmp EXIT
echo "$$" > "$OUT_DIR/.phenobsa.pid"
set -E
trap 'rc=$?; if (( BASH_SUBSHELL == 0 )); then dump_error_diagnostics "$rc"; fi' ERR

# Keep a single CPU budget for mapping, concurrent samples and variant calling.
HOST_NPROC=$(nproc 2>/dev/null || sysctl -n hw.ncpu 2>/dev/null || echo 1)
if [ -r /sys/fs/cgroup/cpu.max ]; then
    read -r quota period < /sys/fs/cgroup/cpu.max
    if [[ "$quota" =~ ^[0-9]+$ ]] && (( period > 0 )); then
        cap=$(( (quota+period-1)/period ))
        if (( cap > 0 && cap < HOST_NPROC )); then HOST_NPROC=$cap; fi
    fi
fi
CPU=$HOST_NPROC
if (( REQ_THREADS > 0 && REQ_THREADS < CPU )); then CPU=$REQ_THREADS; fi
if (( CPU < 1 )); then CPU=1; fi
available_mb() {
    local mb max current cache spare
    if [ "$IS_DARWIN" = true ]; then
        local ps free_pg tot_b
        ps=$(vm_stat 2>/dev/null | awk '/page size of/ {for(i=1;i<=NF;i++) if($i~/^[0-9]+$/) print $i; exit}')
        ps=${ps:-4096}
        free_pg=$(vm_stat 2>/dev/null | awk -F: '/^Pages (free|inactive|speculative|purgeable):/ {gsub(/[^0-9]/,"",$2); s+=$2} END{print s+0}')
        if [[ "$free_pg" =~ ^[0-9]+$ ]] && (( free_pg > 0 )); then
            mb=$(( free_pg * ps / 1048576 ))
        else
            tot_b=$(sysctl -n hw.memsize 2>/dev/null || echo 0)
            mb=$(( tot_b > 0 ? tot_b / 2 / 1048576 : 4096 ))
        fi
        echo "$(( mb>0 ? mb : 0 ))"
        return
    fi
    mb=$(awk '/^MemAvailable:/ {print int($2/1024)}' /proc/meminfo 2>/dev/null || true)
    if ! [[ "$mb" =~ ^[0-9]+$ ]]; then mb=2048; fi
    if [ -r /sys/fs/cgroup/memory.max ] && [ -r /sys/fs/cgroup/memory.current ]; then
        max=$(< /sys/fs/cgroup/memory.max)
        if [[ "$max" =~ ^[0-9]+$ ]]; then
            current=$(< /sys/fs/cgroup/memory.current)
            cache=$(awk '/^inactive_file / {print $2}' /sys/fs/cgroup/memory.stat 2>/dev/null || echo 0)
            spare=$(( (max-current+cache)/1048576 ))
            if (( spare < mb )); then mb=$spare; fi
        fi
    fi
    echo "$(( mb>0 ? mb : 0 ))"
}
AVAIL_RAM_MB=$(available_mb)
# Avoid putting both samples' temporary blocks on a small WSL backing disk.
INPUT_MB=$(sum_file_mb "${REQ_FILES[@]}")
# 上报输入测序数据总体积（不含参考基因组），供界面估算真实进度与剩余时间。
FASTQ_INPUT_MB=$(sum_file_mb "${REQ_FILES[@]:1}")
echo "@@UPMETA:input_mb=${FASTQ_INPUT_MB}@@"
est_fastq_spill_mb() {
    local total=0 f sz mb
    for f in ${1+"$@"}; do
        [ -n "$f" ] && [ -f "$f" ] || continue
        sz=$(file_size "$f")
        mb=$(( sz/1048576 + 1 ))
        case "$f" in
            *.gz|*.bgz) total=$(( total + mb*15/10 )) ;;
            *)          total=$(( total + mb*6/10 )) ;;
        esac
    done
    echo "$total"
}
S1_SPILL_MB=0
if [ "$TWO_NEW" = true ]; then S1_SPILL_MB=$(est_fastq_spill_mb "$S1_R1" "$S1_R2"); fi
S2_SPILL_MB=$(est_fastq_spill_mb "$S2_R1" "$S2_R2")
if [ "$TWO_NEW" = true ] && [ "$PARALLEL_SAMPLES" = true ]; then
    NEED_TMP_MB=$(( (S1_SPILL_MB + S2_SPILL_MB) * 12 / 10 + 2048 ))
else
    MAX_SPILL_MB=$(( S1_SPILL_MB > S2_SPILL_MB ? S1_SPILL_MB : S2_SPILL_MB ))
    NEED_TMP_MB=$(( MAX_SPILL_MB * 12 / 10 + 2048 ))
fi
if [ "$USE_NATIVE_FAST_TMP" = true ] && [ -w /tmp ]; then
    tmp_free=$(disk_free_mb /tmp || true)
    if [[ "$tmp_free" =~ ^[0-9]+$ ]] && (( tmp_free > NEED_TMP_MB )); then
        if ! FAST_TMP_ROOT=$(mktemp -d /tmp/phenobsa-sort.XXXXXXXX 2>/dev/null); then
            FAST_TMP_ROOT=""
            echo "[临时目录] 无法创建 Linux 排序目录，改用工作盘。"
        fi
    fi
fi
TMP_BASE=${FAST_TMP_ROOT:-$OUT_DIR/bam}
export TMPDIR="$TMP_BASE"

# Verify every index component against the FASTA and serialize builders on shared references.
echo "@@UPSTAGE:index@@ @@@STEP_INDEX@@@ 准备参考基因组索引"
REF_REAL=$(abs_path "$REF_FASTA")
REF_MB=$(( $(file_size "$REF_REAL")/1048576+1 ))
REF_DIR=$(dirname "$REF_REAL")
REF_LINK="$REF_REAL"
# WSL2 下 /mnt/<盘符> 走 9P 跨系统文件协议，随机读写比原生 ext4 慢数倍。
# 空间允许时把参考基因组及其比对索引缓存到 Linux 原生 ext4，后续任务永久复用。
if [ "${USE_WSL_REF_CACHE:-false}" = true ] && [[ "$REF_REAL" == /mnt/* ]]; then
    cache_root="${HOME:-/tmp}/.cache/phenobsa_ref"
    if mkdir -p "$cache_root" 2>/dev/null; then
        ext4_free=$(disk_free_mb "$cache_root")
        if [[ "$ext4_free" =~ ^[0-9]+$ ]] && (( ext4_free > REF_MB*8+4096 )); then
            ref_sig=$(file_sig_line "$REF_REAL" | sha256_hash | cut -c1-16)
            cache_dir="$cache_root/$ref_sig"
            cache_fa="$cache_dir/$(basename "$REF_REAL")"
            mkdir -p "$cache_dir"
            if [ "$HAS_FLOCK" = true ]; then
                exec 7>"$cache_dir/.copy.lock"
                flock 7
            else
                acquire_lock_dir "$cache_dir/.copy.lock" 0
            fi
            if [ ! -s "$cache_dir/.copied.done" ] || [ "$(file_size "$cache_fa")" != "$(file_size "$REF_REAL")" ]; then
                rm -f "$cache_dir/.copied.done"
                if cp -f "$REF_REAL" "$cache_fa.partial"; then
                    mv -f "$cache_fa.partial" "$cache_fa"
                    date -u > "$cache_dir/.copied.done"
                else
                    rm -f "$cache_fa.partial"
                fi
            fi
            if [ "$HAS_FLOCK" = true ]; then
                exec 7>&-
            else
                release_lock_dir "$cache_dir/.copy.lock"
            fi
            if [ -s "$cache_dir/.copied.done" ] && [ -s "$cache_fa" ]; then
                REF_LINK="$cache_fa"
                REF_DIR="$cache_dir"
                echo "[原生索引缓存] 已启用 WSL2 ext4 参考索引缓存：$REF_LINK"
            fi
        fi
    fi
fi
case "$ALIGNER" in
    minibwa) suffixes=(l2b mbw); RESERVE_MB=$((1700+REF_MB*3)) ;;
    bwa-mem2) suffixes=(0123 amb ann bwt.2bit.64 pac); RESERVE_MB=$((2250+REF_MB*5)) ;;
    bwa) suffixes=(amb ann bwt pac sa); RESERVE_MB=$((1500+REF_MB*25/10)) ;;
esac
ref_check() {
    local ext
    for ext in ${1+"$@"}; do
        [[ -s "$REF_LINK.$ext" && ! "$REF_REAL" -nt "$REF_LINK.$ext" ]] || return 1
    done
}
src_idx_fresh() {
    local s=$1
    [ -s "$s" ] || return 1
    if [ ! "$REF_REAL" -nt "$s" ]; then return 0; fi
    local ref_ts src_ts
    ref_ts=$(file_mtime "$REF_REAL")
    src_ts=$(file_mtime "$s")
    (( ref_ts - src_ts <= 600 ))
}
if [ "$REF_LINK" != "$REF_REAL" ] && ! ref_check fai "$ALIGNER.done" "${suffixes[@]}"; then
    if [ "$HAS_FLOCK" = true ]; then
        exec 8>"$REF_LINK.phenobsa.lock"
        flock 8
    else
        acquire_lock_dir "$REF_LINK.phenobsa.lock" 0
    fi
    if ! ref_check fai && src_idx_fresh "$REF_REAL.fai"; then
        if cp -f "$REF_REAL.fai" "$REF_LINK.fai.partial" && mv -f "$REF_LINK.fai.partial" "$REF_LINK.fai"; then
            touch "$REF_LINK.fai"
        else
            rm -f "$REF_LINK.fai.partial"
        fi
    fi
    if ! ref_check "$ALIGNER.done" "${suffixes[@]}"; then
        all_sib=true
        for ext in "${suffixes[@]}"; do
            src_idx_fresh "$REF_REAL.$ext" || { all_sib=false; break; }
        done
        if [ "$all_sib" = true ]; then
            import_ok=true
            for ext in "${suffixes[@]}"; do
                if cp -f "$REF_REAL.$ext" "$REF_LINK.$ext.partial" && mv -f "$REF_LINK.$ext.partial" "$REF_LINK.$ext"; then
                    touch "$REF_LINK.$ext"
                else
                    rm -f "$REF_LINK.$ext.partial"
                    import_ok=false
                    break
                fi
            done
            if [ "$import_ok" = true ]; then
                date -u > "$REF_LINK.$ALIGNER.done"
                echo "[预建索引导入] 检测到同目录已有完整的 $ALIGNER 索引，已自动导入 WSL2 缓存，免重新建索引！"
            fi
        fi
    fi
    if [ "$HAS_FLOCK" = true ]; then
        exec 8>&-
    else
        release_lock_dir "$REF_LINK.phenobsa.lock"
    fi
fi
# 普通 gzip 压缩的 FASTA（非 BGZF）会导致 samtools faidx 失败；提前检测并解压到工作目录，续跑可直接复用索引
if [[ "$REF_LINK" == *.gz || "$REF_LINK" == *.bgz ]]; then
    is_bgzf=false
    if command -v bgzip >/dev/null 2>&1 && bgzip -t "$REF_LINK" >/dev/null 2>&1; then
        if [ "$(od -An -tx1 -N4 "$REF_LINK" 2>/dev/null | tr -d ' \n')" = "1f8b0804" ] && \
           [ "$(od -An -tx1 -j12 -N2 "$REF_LINK" 2>/dev/null | tr -d ' \n')" = "4243" ]; then
            is_bgzf=true
        fi
    fi
    if [ "$is_bgzf" = false ]; then
        plain_fa="$OUT_DIR/ref/$(basename "${REF_LINK%.gz}" .bgz)"
        [[ "$plain_fa" == *.fa || "$plain_fa" == *.fasta || "$plain_fa" == *.fna ]] || plain_fa="${plain_fa}.fa"
        if [ ! -s "$plain_fa" ] || [ "$REF_REAL" -nt "$plain_fa" ]; then
            echo "[参考序列] 检测到普通 gzip 压缩的 FASTA（非 BGZF），正在自动解压至工作目录以便建索引..."
            gzip -dc "$REF_LINK" > "$plain_fa.tmp" && mv -f "$plain_fa.tmp" "$plain_fa"
        else
            echo "[参考序列] 复用已解压的参考序列：$plain_fa"
        fi
        REF_LINK="$plain_fa"
        REF_REAL="$plain_fa"
        REF_DIR=$(dirname "$REF_LINK")
    fi
fi
if ! ref_check fai "$ALIGNER.done" "${suffixes[@]}"; then
    ref_free=$(disk_free_mb "$REF_DIR")
    if [ ! -w "$REF_DIR" ] || (( ref_free < REF_MB*6+1024 )); then
        ref_key=$(printf '%s' "$REF_REAL" | sha256_hash | cut -c1-16)
        REF_LINK="$OUT_DIR/ref/$ref_key.fa"
        if [ ! -e "$REF_LINK" ] || { [ -L "$REF_LINK" ] && [ ! "$REF_REAL" -ef "$REF_LINK" ]; }; then
            ln -sf "$REF_REAL" "$REF_LINK" || cp -f "$REF_REAL" "$REF_LINK"
        elif [ ! -L "$REF_LINK" ] && [ "$REF_REAL" -nt "$REF_LINK" ]; then
            cp -f "$REF_REAL" "$REF_LINK"
        fi
    fi
    if [ "$HAS_FLOCK" = true ]; then
        exec 8>"$REF_LINK.phenobsa.lock"
        if ! flock -n 8; then
            echo "[索引] 其他任务正在构建同一参考的索引，等待完成后复用。"
            flock 8
        fi
    else
        if ! acquire_lock_dir "$REF_LINK.phenobsa.lock" 1; then
            echo "[索引] 其他任务正在构建同一参考的索引，等待完成后复用。"
            acquire_lock_dir "$REF_LINK.phenobsa.lock" 0
        fi
    fi
    if ! ref_check fai; then
        samtools faidx "$REF_LINK"
    fi
    if ! ref_check "$ALIGNER.done" "${suffixes[@]}"; then
        rm -f "$REF_LINK.$ALIGNER.done"
        case "$ALIGNER" in
            minibwa)
                IDX=(minibwa index -t "$CPU")
                idx_help=$(minibwa index --help 2>&1 || true)
                if (( REF_MB*19+768 > AVAIL_RAM_MB )) && printf '%s\n' "$idx_help" | grep -Eq ' -l +low-memory'; then
                    IDX+=(-l)
                    echo "[索引] 可用内存较少，使用 minibwa 低内存建索引。"
                fi ;;
            bwa-mem2) IDX=(bwa-mem2 index) ;;
            bwa) IDX=(bwa index) ;;
        esac
        "${IDX[@]}" "$REF_LINK" 2>&1 | tee "$LOCAL_LOG_DIR/ref_index.log"
        ref_check "${suffixes[@]}" || { echo "[ERROR] 比对索引不完整" >&2; exit 1; }
        date -u > "$REF_LINK.$ALIGNER.done"
    fi
    if [ "$HAS_FLOCK" = true ]; then
        exec 8>&-
    else
        release_lock_dir "$REF_LINK.phenobsa.lock"
    fi
else
    echo "[索引复用] 已核验 $ALIGNER 索引"
fi
BAM_EXT=bai
VCF_EXT=tbi
if awk '$2 >= 536870912 {large=1} END{exit !large}' "$REF_LINK.fai"; then
    BAM_EXT=csi
    VCF_EXT=csi
fi
INDEX_END=$SECONDS
AVAIL_RAM_MB=$(available_mb)
if [ "$RUN_FASTP" = true ]; then RESERVE_MB=$((RESERVE_MB+1200)); fi
# Reserve the index, read batches, fastp buffers and operating-system headroom before sorting.
JOBS=1
if [ "$TWO_NEW" = true ] && [ "$PARALLEL_SAMPLES" = true ] &&
   (( CPU >= 8 && AVAIL_RAM_MB >= 1024+2*(RESERVE_MB+896) )); then
    JOBS=2
fi
SLOT=$((CPU/JOBS))
REMAIN_MB=$(( (AVAIL_RAM_MB-768)/JOBS - RESERVE_MB ))
SORT_THREADS=$(( SLOT>=16 ? 4 : (SLOT>=8 ? 3 : (SLOT>=4 ? 2 : 1)) ))
while (( SORT_THREADS > 1 && REMAIN_MB < SORT_THREADS*320 )); do SORT_THREADS=$((SORT_THREADS-1)); done
SAFE_SORT_MB=$(( REMAIN_MB*70/100/SORT_THREADS ))
MAX_SORT_MB=3072
if [ "$WSL_TARGET" = true ]; then
    if (( AVAIL_RAM_MB <= 10240 )); then
        MAX_SORT_MB=256
    else
        MAX_SORT_MB=512
    fi
fi
if (( SAFE_SORT_MB > MAX_SORT_MB )); then SAFE_SORT_MB=$MAX_SORT_MB; fi
if (( SAFE_SORT_MB < 64 )); then SAFE_SORT_MB=64; fi
if [[ "$SORT_MEM" =~ ^([1-9][0-9]*)([MG])$ ]]; then
    limit=${BASH_REMATCH[1]}
    if [ "${BASH_REMATCH[2]}" = G ]; then limit=$((limit*1024)); fi
    if (( SAFE_SORT_MB > limit )); then SAFE_SORT_MB=$limit; fi
fi
SAFE_SORT_MEM="${SAFE_SORT_MB}M"
IO_THREADS=$(( SLOT>=12 ? 3 : (SLOT>=5 ? 2 : (SLOT>=2 ? 1 : 0)) ))
# The mapping phase dominates CPU use. Sorting/encoding peak after mapping.
THREADS=$SLOT
# Multiple fastp stdout writers may reorder read pairs, which can slightly change mpileup depth capping.
# Strict-order mode keeps one writer; the default uses several threads so fastp does not starve the aligner.
FASTP_THREADS=1
STREAM=false
if [ "$RUN_FASTP" = true ] && [ "$KEEP_CLEAN" != true ] && (( REMAIN_MB >= 256 )); then
    STREAM=true
fi
if [ "$STREAM" = true ] && [ "${FASTP_STRICT_ORDER:-false}" != true ]; then
    FASTP_THREADS=$(( SLOT>=8 ? 4 : (SLOT>=4 ? 2 : 1) ))
fi
PIPE_THREADS=$(( SLOT>=8 ? 2 : 1 ))
if [ "$RUN_FASTP" = true ] && [ "$STREAM" = false ]; then
    FASTP_THREADS=$((SLOT<8 ? SLOT : 8))
fi
echo "[调度] CPU $CPU/$HOST_NPROC · 可用 ${AVAIL_RAM_MB} MiB · $JOBS 路样本 · 每路比对 $THREADS 线程 · 排序 ${SORT_THREADS}×$SAFE_SORT_MEM · fastp 流式 $STREAM · 排序目录 $TMP_BASE"
{
    echo "Generated: $(date -u)"
    echo "DataType: $DATA_TYPE | RunFastp: $RUN_FASTP | Aligner: $ALIGNER | SingleBulk: $SINGLE_BULK_MODE | ReuseWtBam: ${S1_REUSED_BAM:-none}"
    echo "CPU: $CPU | AvailRAM_MB: $AVAIL_RAM_MB | Jobs: $JOBS | MapThreads: $THREADS | SortThreads: $SORT_THREADS | SafeSortMem: $SAFE_SORT_MEM"
    echo "FastpStream: $STREAM | KeepClean: $KEEP_CLEAN | WorkDir: $OUT_DIR"
    echo "Sample1Name: $S1_NAME | Sample1Bam: ${S1_BAM_STEM:-$S1_NAME} | Sample1R1: ${S1_R1:-none}"
    echo "Sample2Name: $S2_NAME | Sample2Bam: ${S2_BAM_STEM:-$S2_NAME} | Sample2R1: ${S2_R1:-none}"
    echo "RefFasta: $REF_FASTA"
    ls -lh -- "${REQ_FILES[@]}"
} > "$OUT_DIR/qc/input_fastq_audit.txt"

# Metadata-only resume keys avoid another read through multi-GB input files.
# Only records published by a completed run of this pipeline are eligible.
signature() { file_sig_line ${1+"$@"} | sha256_hash; }
put_key() { printf '%s\n' "$2" > "$1.new"; mv -f "$1.new" "$1"; }
matches_key() { [[ -s "$1" && "$(< "$1")" = "$2" ]]; }
ref_stamp=$(signature "$REF_REAL" "$(command -v "$ALIGNER")" "$(command -v samtools)")
qc_stamp="bypass"
if [ "$RUN_FASTP" = true ]; then qc_stamp=$(signature "$(command -v fastp)"); fi

# Use one fastp option list for both the streamed and the saved-FASTQ route.
run_qc() {
    fastp -i "$RAW_R1" -I "$RAW_R2" ${1+"$@"} \
        -q 20 -l 50 --cut_front --cut_tail --cut_window_size 4 --cut_mean_quality 15 \
        --detect_adapter_for_pe -w "$FASTP_THREADS" \
        -h "$QC_PREFIX.fastp.html" -j "$QC_PREFIX.fastp.json" 2> "$LOCAL_LOG_DIR/$SM.fastp.log"
}
_verify_inputs_online() {
    local f mnt sz
    for f in ${1+"$@"}; do
        [ -n "$f" ] || continue
        if command -v mountpoint >/dev/null 2>&1 && [[ "$f" =~ ^(/mnt/[A-Za-z])(/|$) ]]; then
            mnt="${BASH_REMATCH[1]}"
            if ! mountpoint -q -- "$mnt"; then
                echo "[ERROR] 输入数据所在硬盘已断开或未挂载：$f（可能外置硬盘已被拔出）" >&2
                return 1
            fi
        fi
        if [[ ! -f "$f" || ! -s "$f" || ! -r "$f" ]]; then
            echo "[ERROR] 输入数据所在硬盘已断开或文件不可读：$f（可能外置硬盘已被拔出）" >&2
            return 1
        fi
        sz=$(file_size "$f")
        if ! [[ "$sz" =~ ^[0-9]+$ ]] || (( sz <= 0 )); then
            echo "[ERROR] 无法读取输入文件大小（可能硬盘已断开）：$f" >&2
            return 1
        fi
    done
    return 0
}

_should_use_fifo_prefetch() {
    [ "${ENABLE_FIFO_PREFETCH:-1}" != "0" ] || return 1
    # 低内存 WSL2（如 16GB 宿主机 / 8-12GB WSL2）禁用 dd FIFO 预读，避免 9P/DrvFs ENOMEM 与 SIGPIPE(141)
    if [ "${WSL_TARGET:-false}" = true ] && (( ${AVAIL_RAM_MB:-0} < 14336 )); then
        return 1
    fi
    command -v mkfifo >/dev/null 2>&1 || return 1
    command -v dd >/dev/null 2>&1 || return 1
    case "$IN_R1:$IN_R2" in
        /mnt/*:/mnt/*) ;;
        *) return 1 ;;
    esac
    case "$IN_R1" in *.gz|*.bgz|*.bz2|*.xz) return 1 ;; esac
    case "$IN_R2" in *.gz|*.bgz|*.bz2|*.xz) return 1 ;; esac
    local sz1 sz2
    sz1=$(file_size "$IN_R1")
    sz2=$(file_size "$IN_R2")
    (( sz1 >= 52428800 && sz2 >= 52428800 ))
}

map_reads() {
    if [ "$STREAM" = true ]; then
        case "$ALIGNER" in
            minibwa) run_qc --stdout | minibwa map -t "$THREADS" "$REF_LINK" - ;;
            bwa|bwa-mem2) run_qc --stdout | "$ALIGNER" mem -p -t "$THREADS" "$REF_LINK" - ;;
        esac
    elif _should_use_fifo_prefetch; then
        local f1="$LOCAL_LOG_DIR/fifo_r1_${SM}_$$" f2="$LOCAL_LOG_DIR/fifo_r2_${SM}_$$"
        local bs="${FIFO_PREFETCH_BS:-256K}"
        local p_r1 p_r2 arc=0 r1_rc=0 r2_rc=0
        rm -f "$f1" "$f2"
        mkfifo "$f1" "$f2"
        dd if="$IN_R1" bs="$bs" status=none 2>>"$LOCAL_LOG_DIR/$SM.prefetch.log" > "$f1" & p_r1=$!
        dd if="$IN_R2" bs="$bs" status=none 2>>"$LOCAL_LOG_DIR/$SM.prefetch.log" > "$f2" & p_r2=$!
        case "$ALIGNER" in
            minibwa) minibwa map -t "$THREADS" "$REF_LINK" "$f1" "$f2" || arc=$? ;;
            bwa|bwa-mem2) "$ALIGNER" mem -t "$THREADS" "$REF_LINK" "$f1" "$f2" || arc=$? ;;
        esac
        wait "$p_r1" || r1_rc=$?
        wait "$p_r2" || r2_rc=$?
        rm -f "$f1" "$f2"
        if (( r1_rc != 0 || r2_rc != 0 )) && grep -Eiq 'Cannot allocate memory' "$LOCAL_LOG_DIR/$SM.prefetch.log" 2>/dev/null; then
            echo "[ERROR] 检测到 $SM 在 WSL2 预读阶段内存不足（9P ENOMEM）。可关闭并行任务、释放内存后点击「从断点继续」。" >&2
        fi
        if (( arc != 0 )); then return "$arc"; fi
        if (( r1_rc != 0 && r2_rc != 0 )); then
            # 优先返回非 SIGPIPE(141) 的真实读取错误码，避免次生管道中断掩盖根因
            if (( r1_rc != 141 )); then return "$r1_rc"; fi
            if (( r2_rc != 141 )); then return "$r2_rc"; fi
        fi
        if (( r1_rc != 0 )); then return "$r1_rc"; fi
        if (( r2_rc != 0 )); then return "$r2_rc"; fi
    else
        case "$ALIGNER" in
            minibwa) minibwa map -t "$THREADS" "$REF_LINK" "$IN_R1" "$IN_R2" ;;
            bwa|bwa-mem2) "$ALIGNER" mem -t "$THREADS" "$REF_LINK" "$IN_R1" "$IN_R2" ;;
        esac
    fi
}

process_sample() {
    local SM=$1 RAW_R1=$2 RAW_R2=$3 IN_R1=$2 IN_R2=$3 BAM_STEM=${4:-$1}
    local FINAL_BAM="$OUT_DIR/bam/$BAM_STEM.markdup.bam" QC_PREFIX="$OUT_DIR/qc/fastp/$SM"
    local STATS="$OUT_DIR/qc/bam/$SM" TMP_PREFIX="$TMP_BASE/$SM.tmp"
    local CLN_R1="$OUT_DIR/clean_fastq/$SM.clean.R1.fq.gz" CLN_R2="$OUT_DIR/clean_fastq/$SM.clean.R2.fq.gz"
    local PART="$FINAL_BAM.partial" KEY="$FINAL_BAM.complete" BEGIN=$SECONDS
    local input_stamp qc_key bam_key
    input_stamp=$(signature "$RAW_R1" "$RAW_R2")
    qc_key="qc2|$qc_stamp|$input_stamp"
    bam_key="map2|$ref_stamp|$qc_key|$ALIGNER|$KEEP_CLEAN|$BAM_EXT|$SKIP_MARKDUP"
    if [ -s "$FINAL_BAM" ] && [ -s "$FINAL_BAM.$BAM_EXT" ] && [ -s "$STATS.flagstat.txt" ] &&
       matches_key "$KEY" "$bam_key|$(signature "$FINAL_BAM" "$FINAL_BAM.$BAM_EXT")" &&
       { [ "$RUN_FASTP" != true ] || { [ -s "$QC_PREFIX.fastp.json" ] && [ -s "$QC_PREFIX.fastp.html" ]; }; } &&
       { [ "$KEEP_CLEAN" != true ] || { [ -s "$CLN_R1" ] && [ -s "$CLN_R2" ]; }; } &&
       samtools quickcheck -v "$FINAL_BAM"; then
        if [ "$RUN_FASTP" = true ] && [ "$KEEP_CLEAN" != true ]; then
            rm -f -- "$CLN_R1" "$CLN_R2" "$CLN_R1.partial.gz" "$CLN_R2.partial.gz" "$QC_PREFIX.saved" 2>/dev/null || true
        fi
        echo "[续跑跳过] $SM 的比对输入和完整性检查通过"
        return 0
    fi
    rm -f "$KEY" "$PART" "$PART.bai" "$PART.csi" "${TMP_PREFIX}_sort"*.bam "${TMP_PREFIX}_markdup"*
    if [ "$STREAM" = true ]; then
        echo "@@UPSTAGE:fastp@@ @@@STEP_QC@@@ $SM 质控后通过管道送入比对器，不写中间 FASTQ"
    elif [ "$RUN_FASTP" = true ]; then
        if [ "$KEEP_CLEAN" = true ]; then
            echo "@@UPSTAGE:fastp@@ @@@STEP_QC@@@ $SM 分步质控，保留清洗后的 FASTQ"
        else
            echo "@@UPSTAGE:fastp@@ @@@STEP_QC@@@ $SM 内存余量有限，改为分步质控（比对完成后自动清理中间 FASTQ）"
        fi
        if [ -s "$CLN_R1" ] && [ -s "$CLN_R2" ] && [ -s "$QC_PREFIX.fastp.json" ] && [ -s "$QC_PREFIX.fastp.html" ] &&
           matches_key "$QC_PREFIX.saved" "$qc_key|$(signature "$CLN_R1" "$CLN_R2")"; then
            echo "[续跑跳过] $SM 已完成清洗"
        else
            rm -f "$QC_PREFIX.saved"
            run_qc -z 1 -o "$CLN_R1.partial.gz" -O "$CLN_R2.partial.gz"
            test -s "$CLN_R1.partial.gz"
            test -s "$CLN_R2.partial.gz"
            mv -f "$CLN_R1.partial.gz" "$CLN_R1"
            mv -f "$CLN_R2.partial.gz" "$CLN_R2"
            put_key "$QC_PREFIX.saved" "$qc_key|$(signature "$CLN_R1" "$CLN_R2")"
        fi
        IN_R1=$CLN_R1
        IN_R2=$CLN_R2
    else
        echo "[Clean Data 直连 / fastp 关闭] $SM 直接读取双端 FASTQ"
    fi
    _verify_inputs_online "$RAW_R1" "$RAW_R2" "$IN_R1" "$IN_R2" || return 1
    local in_r1_sz in_r2_sz
    in_r1_sz=$(file_size "$IN_R1")
    in_r2_sz=$(file_size "$IN_R2")
    if [ "$SKIP_MARKDUP" = true ]; then
        echo "@@UPSTAGE:align@@ @@@STEP_ALIGN@@@ $SM 使用 $ALIGNER 比对并排序（扩增子模式已跳过 PCR 去重）"
        {
            map_reads 2> >(tee "$LOCAL_LOG_DIR/$SM.align.log" | awk -v sm="$SM" '
                /mapped [0-9]+ bp/ {
                    for (i=1; i<=NF; i++) if ($i=="mapped") { bp += $(i+1); break }
                    if (++n==1 || n%5==0) {printf "[比对进度] %s %.2f Gb\n",sm,bp/1e9; fflush()}
                }
                /\[M::process\] read [0-9]+ sequences \([0-9]+ bp\)/ {
                    if (match($0, /\(([0-9]+) bp\)/)) {
                        bp += substr($0, RSTART+1, RLENGTH-5) + 0
                        if (++n==1 || n%5==0) {printf "[比对进度] %s %.2f Gb\n",sm,bp/1e9; fflush()}
                    }
                }' >&3) \
            | samtools fixmate -@ "$PIPE_THREADS" -u -m - - 2> "$LOCAL_LOG_DIR/$SM.fixmate.log" \
            | samtools sort -u -m "$SAFE_SORT_MEM" -@ "$SORT_THREADS" -T "${TMP_PREFIX}_sort" - 2> "$LOCAL_LOG_DIR/$SM.sort.log" \
            | samtools view -b -@ "$IO_THREADS" -f 2 -F 2048 -1 --write-index \
                -o "/dev/stdout##idx##$PART.$BAM_EXT" - 2> "$LOCAL_LOG_DIR/$SM.view.log" \
            | tee "$PART" \
            | samtools flagstat -@ "$PIPE_THREADS" - > "$STATS.flagstat.partial" 2> "$LOCAL_LOG_DIR/$SM.flagstat.log"
        } 3>&1
    else
        echo "@@UPSTAGE:align@@ @@@STEP_ALIGN@@@ $SM 使用 $ALIGNER 比对、排序、去重并同步建索引"
        # /dev/stdout##idx## lets HTSlib index the exact BGZF bytes written to tee.
        # Every data consumer is a member of the pipefail pipeline, including flagstat.
        {
            map_reads 2> >(tee "$LOCAL_LOG_DIR/$SM.align.log" | awk -v sm="$SM" '
                /mapped [0-9]+ bp/ {
                    for (i=1; i<=NF; i++) if ($i=="mapped") { bp += $(i+1); break }
                    if (++n==1 || n%5==0) {printf "[比对进度] %s %.2f Gb\n",sm,bp/1e9; fflush()}
                }
                /\[M::process\] read [0-9]+ sequences \([0-9]+ bp\)/ {
                    if (match($0, /\(([0-9]+) bp\)/)) {
                        bp += substr($0, RSTART+1, RLENGTH-5) + 0
                        if (++n==1 || n%5==0) {printf "[比对进度] %s %.2f Gb\n",sm,bp/1e9; fflush()}
                    }
                }' >&3) \
            | samtools fixmate -@ "$PIPE_THREADS" -u -m - - 2> "$LOCAL_LOG_DIR/$SM.fixmate.log" \
            | samtools sort -u -m "$SAFE_SORT_MEM" -@ "$SORT_THREADS" -T "${TMP_PREFIX}_sort" - 2> "$LOCAL_LOG_DIR/$SM.sort.log" \
            | samtools markdup -@ "$PIPE_THREADS" -u -r -f "$STATS.markdup.stats" -T "${TMP_PREFIX}_markdup" - - 2> "$LOCAL_LOG_DIR/$SM.markdup.log" \
            | samtools view -b -@ "$IO_THREADS" -f 2 -F 2048 -1 --write-index \
                -o "/dev/stdout##idx##$PART.$BAM_EXT" - 2> "$LOCAL_LOG_DIR/$SM.view.log" \
            | tee "$PART" \
            | samtools flagstat -@ "$PIPE_THREADS" - > "$STATS.flagstat.partial" 2> "$LOCAL_LOG_DIR/$SM.flagstat.log"
        } 3>&1
    fi
    samtools quickcheck -v "$PART"
    test -s "$PART.$BAM_EXT"
    test -s "$STATS.flagstat.partial"
    _verify_inputs_online "$RAW_R1" "$RAW_R2" "$IN_R1" "$IN_R2" || return 1
    local cur_r1_sz cur_r2_sz
    cur_r1_sz=$(file_size "$IN_R1")
    cur_r2_sz=$(file_size "$IN_R2")
    if (( cur_r1_sz != in_r1_sz || cur_r2_sz != in_r2_sz )); then
        echo "[ERROR] 检测到 $SM 输入文件在比对期间发生变化或中断（原 ${in_r1_sz}/${in_r2_sz} B，现 ${cur_r1_sz}/${cur_r2_sz} B）。" >&2
        return 1
    fi
    if grep -Eiq 'Input/output error|No such device|Stale file handle|unexpected end of file|truncated|corrupt|Failed to read|gzip:.*error|Cannot allocate memory|Out of memory' \
        "$LOCAL_LOG_DIR/$SM.align.log" "$LOCAL_LOG_DIR/$SM.fastp.log" "$LOCAL_LOG_DIR/$SM.prefetch.log" 2>/dev/null; then
        echo "[ERROR] 检测到 $SM 读取过程中发生磁盘 I/O 中断或文件截断，已中止分析。" >&2
        return 1
    fi
    local total_in_sz=$((in_r1_sz + in_r2_sz))
    if (( total_in_sz >= 52428800 )); then
        local mapped_bp
        mapped_bp=$(awk '
            /mapped [0-9]+ bp/ { for (i=1; i<=NF; i++) if ($i=="mapped") { bp += $(i+1); break } }
            /\[M::process\] read [0-9]+ sequences \([0-9]+ bp\)/ {
                if (match($0, /\(([0-9]+) bp\)/)) bp += substr($0, RSTART+1, RLENGTH-5) + 0
            }
            END { printf "%.0f\n", bp+0 }
        ' "$LOCAL_LOG_DIR/$SM.align.log" 2>/dev/null || echo 0)
        if [[ "$mapped_bp" =~ ^[0-9]+$ ]] && (( mapped_bp > 0 )); then
            case "$IN_R1" in
                *.gz|*.bgz)
                    if (( mapped_bp * 2 < total_in_sz )); then
                        echo "[ERROR] 检测到 $SM 实际读取碱基数（${mapped_bp} bp）远低于压缩输入预期（${total_in_sz} B），可能中途拔盘或文件截断！" >&2
                        return 1
                    fi ;;
                *)
                    if (( mapped_bp * 10 < total_in_sz )); then
                        echo "[ERROR] 检测到 $SM 实际读取碱基数（${mapped_bp} bp）远低于输入文件大小（${total_in_sz} B），可能中途拔盘或文件截断！" >&2
                        return 1
                    fi ;;
            esac
        fi
    fi
    if [ "$RUN_FASTP" = true ]; then test -s "$QC_PREFIX.fastp.json"; test -s "$QC_PREFIX.fastp.html"; fi
    if grep -Eq 'different number of records|failed to parse the (first )?FASTA/FASTQ|paired reads have different names' "$LOCAL_LOG_DIR/$SM.align.log"; then
        echo "[ERROR] $SM 输入不完整或双端不匹配，请检查 R1/R2。" >&2
        return 1
    fi
    if ! awk 'NR==1 && $1+$3>0 {ok=1}END{exit !ok}' "$STATS.flagstat.partial"; then
        echo "[ERROR] $SM 未得到有效的成对比对记录，请检查数据、参考序列和质控报告。" >&2
        return 1
    fi
    rm -f "$FINAL_BAM.bai" "$FINAL_BAM.csi"
    mv -f "$PART" "$FINAL_BAM"
    mv -f "$PART.$BAM_EXT" "$FINAL_BAM.$BAM_EXT"
    touch -r "$FINAL_BAM" "$FINAL_BAM.$BAM_EXT" 2>/dev/null || touch "$FINAL_BAM.$BAM_EXT" 2>/dev/null || true
    mv -f "$STATS.flagstat.partial" "$STATS.flagstat.txt"
    rm -f "${TMP_PREFIX}_sort"*.bam "${TMP_PREFIX}_markdup"* 2>/dev/null || true
    if ensure_ref_dict && [ -s "$REF_LINK.dict" ]; then
        awk -F'\t' '/^@SQ/ {sn=ln=m5=""; for(i=2;i<=NF;i++) {if($i~/^SN:/) sn=substr($i,4); if($i~/^LN:/) ln=substr($i,4); if($i~/^M5:/) m5=substr($i,4)} if(sn!="") print sn "\t" ln "\t" m5}' "$REF_LINK.dict" > "$FINAL_BAM.refdict" || true
    fi
    put_key "$KEY" "$bam_key|$(signature "$FINAL_BAM" "$FINAL_BAM.$BAM_EXT")"
    if [ "$RUN_FASTP" = true ] && [ "$KEEP_CLEAN" != true ]; then
        rm -f -- "$CLN_R1" "$CLN_R2" "$CLN_R1.partial.gz" "$CLN_R2.partial.gz" "$QC_PREFIX.saved" 2>/dev/null || true
    fi
    echo "[完成] $SM 比对与质控用时 $((SECONDS-BEGIN)) 秒，$FINAL_BAM"
}

ensure_ref_dict() {
    if [ ! -s "$REF_LINK.dict" ] || [ "$REF_LINK" -nt "$REF_LINK.dict" ]; then
        # Concurrent samples must not truncate or publish each other's dictionary.
        local draft
        draft=$(mktemp "$REF_LINK.dict.XXXXXXXX") || return 1
        if ! samtools dict "$REF_LINK" > "$draft" 2>/dev/null || [ ! -s "$draft" ] ||
           ! mv -f -- "$draft" "$REF_LINK.dict"; then
            rm -f -- "$draft"
            return 1
        fi
    fi
    return 0
}

BAM1="$OUT_DIR/bam/${S1_BAM_STEM:-$S1_NAME}.markdup.bam"
BAM2="$OUT_DIR/bam/${S2_BAM_STEM:-$S2_NAME}.markdup.bam"
if [ "$SINGLE_BULK_MODE" = true ]; then
    BAM1=""
    echo "[单样本] 仅处理 $S2_NAME"
elif [ -n "$S1_REUSED_BAM" ]; then
    echo "@@UPSTAGE:align@@ 正在核对复用 BAM 的染色体名称、顺序、长度、M5 指纹和索引"
    samtools quickcheck -v "$S1_REUSED_BAM"
    samtools view -H "$S1_REUSED_BAM" | awk -F'\t' '/^@SQ/ {
        sn=ln=""; for(i=2;i<=NF;i++) {if($i~/^SN:/) sn=substr($i,4); if($i~/^LN:/) ln=substr($i,4)}
        print sn "\t" ln
    }' > "$LOCAL_LOG_DIR/wt.dict"
    cut -f1,2 "$REF_LINK.fai" > "$LOCAL_LOG_DIR/ref.dict"
    cmp -s "$LOCAL_LOG_DIR/wt.dict" "$LOCAL_LOG_DIR/ref.dict" ||
        { echo "[ERROR] 复用 BAM 与参考序列字典不一致。请核对参考基因组版本。" >&2; exit 1; }
    if ensure_ref_dict && [ -s "$REF_LINK.dict" ]; then
        awk -F'\t' '/^@SQ/ {sn=ln=m5=""; for(i=2;i<=NF;i++) {if($i~/^SN:/) sn=substr($i,4); if($i~/^LN:/) ln=substr($i,4); if($i~/^M5:/) m5=substr($i,4)} if(sn!="") print sn "\t" ln "\t" m5}' "$REF_LINK.dict" > "$LOCAL_LOG_DIR/ref.m5"
        samtools view -H "$S1_REUSED_BAM" | awk -F'\t' '/^@SQ/ {
            sn=ln=m5=""; for(i=2;i<=NF;i++) {if($i~/^SN:/) sn=substr($i,4); if($i~/^LN:/) ln=substr($i,4); if($i~/^M5:/) m5=substr($i,4)}
            if(m5!="") print sn "\t" ln "\t" m5
        }' > "$LOCAL_LOG_DIR/wt.m5"
        if [ -s "$LOCAL_LOG_DIR/wt.m5" ]; then
            cmp -s "$LOCAL_LOG_DIR/wt.m5" "$LOCAL_LOG_DIR/ref.m5" ||
                { echo "[ERROR] 复用 BAM 的参考序列 M5 指纹与当前参考基因组不一致！请核对参考基因组版本。" >&2; exit 1; }
        elif [ -s "$S1_REUSED_BAM.refdict" ]; then
            cmp -s "$S1_REUSED_BAM.refdict" "$LOCAL_LOG_DIR/ref.m5" ||
                { echo "[ERROR] 复用 BAM 伴随 .refdict 的参考序列 M5 指纹与当前参考基因组不一致！" >&2; exit 1; }
        else
            echo "[警告] 外部复用 BAM 头部不含 @SQ M5 序列指纹且无 .refdict 伴随文件，仅完成染色体名称/顺序/长度校验，请确认与当前参考基因组序列一致。"
        fi
    fi
    BAM1="$S1_REUSED_BAM"
    idx_ok=false
    bam_ts=$(file_mtime "$BAM1")
    for idx in "$BAM1.$BAM_EXT" "${BAM1%.bam}.$BAM_EXT" "$BAM1.csi" "${BAM1%.bam}.csi"; do
        if [[ -s "$idx" ]]; then
            idx_ts=$(file_mtime "$idx")
            if [[ ! "$BAM1" -nt "$idx" ]] || (( bam_ts - idx_ts <= 15 )); then
                idx_ok=true
                break
            fi
        fi
    done
    if [ "$idx_ok" = false ]; then
        BAM1="$OUT_DIR/bam/$S1_NAME.reused.bam"
        ln -sf "$(abs_path "$S1_REUSED_BAM")" "$BAM1"
        rm -f "$BAM1.bai" "$BAM1.csi"
        if [ "$BAM_EXT" = csi ]; then
            samtools index -c -@ "$IO_THREADS" "$BAM1"
        else
            samtools index -@ "$IO_THREADS" "$BAM1"
        fi
    fi
    echo "[复用] 跳过 $S1_NAME 比对"
fi
if (( JOBS == 2 )); then
    process_sample "$S1_NAME" "$S1_R1" "$S1_R2" "${S1_BAM_STEM:-$S1_NAME}" & p1=$!
    process_sample "$S2_NAME" "$S2_R1" "$S2_R2" "${S2_BAM_STEM:-$S2_NAME}" & p2=$!
    # Reap both children before cleaning temporary directories or starting variant calling.
    rc=0
    wait "$p1" || rc=$?
    wait "$p2" || rc=$?
    if (( rc != 0 )); then (exit "$rc"); fi
else
    if [ "$TWO_NEW" = true ]; then process_sample "$S1_NAME" "$S1_R1" "$S1_R2" "${S1_BAM_STEM:-$S1_NAME}"; fi
    process_sample "$S2_NAME" "$S2_R1" "$S2_R2" "${S2_BAM_STEM:-$S2_NAME}"
fi
ALIGN_END=$SECONDS
sync_local_logs || echo "[提示] 日志回传失败，结束时将重试。" >&2
echo "[计时] 质控与比对阶段共 $((ALIGN_END-INDEX_END)) 秒"

# Keep the sample and reference order fixed, even when work finishes out of order.
FINAL_VCF="$OUT_DIR/vcf/${VCF_FILENAME:-mutmap_input.vcf.gz}"
CHUNKS=""
if [ "$SINGLE_BULK_MODE" = true ]; then BAM_ARGS=("$BAM2"); else BAM_ARGS=("$BAM1" "$BAM2"); fi
_verify_inputs_online "$REF_REAL" "${BAM_ARGS[@]}" || exit 1
target_bed_sig="none"
if [ -n "$TARGET_BED" ] && [ -s "$TARGET_BED" ]; then target_bed_sig=$(signature "$TARGET_BED"); fi
call_key=$(signature "$REF_REAL" "${BAM_ARGS[@]}" "$(command -v bcftools)")
call_key="vcf3|$call_key|$MIN_MQ|$MIN_BQ|$ADJUST_MQ|$SKIP_INDELS|$VCF_EXT|$CAPTURE_MODE|$MPILEUP_MAX_DEPTH|$target_bed_sig"
if [ "${ALLOW_MULTIALLELIC:-false}" = true ]; then call_key="$call_key|multi=true"; fi
# call_variants DEST FORMAT BCFTOOLS_THREADS LOG_BASE [mpileup region args...]
# Every call writes to its own log files so parallel chunks never interleave messages.
call_variants() {
    local dest=$1 fmt=$2 n=$3 lb=$4
    shift 4
    local extra=()
    if [ "$SKIP_INDELS" = true ]; then extra+=(-I); fi
    local BAM_ARGS=("$BAM1" "$BAM2")
    if [ "$SINGLE_BULK_MODE" = true ]; then BAM_ARGS=("$BAM2"); fi
    local max_d="${MPILEUP_MAX_DEPTH:-500}"
    local alt_expr="N_ALT==1"
    if [ "${ALLOW_MULTIALLELIC:-false}" = true ]; then alt_expr="N_ALT>=1"; fi
    if [ "$max_d" = "500" ]; then
        bcftools mpileup ${1+"$@"} -a AD,ADF,ADR -B -d 500 \
            -q "$MIN_MQ" -Q "$MIN_BQ" -C "$ADJUST_MQ" ${extra[@]+"${extra[@]}"} \
            --ignore-RG -Ou -f "$REF_LINK" "${BAM_ARGS[@]}" 2>> "$lb.mpileup.clog" \
        | bcftools call -vm -Ou 2>> "$lb.call.clog" \
        | bcftools filter --threads "$n" -i "INFO/MQ>=$MIN_MQ && $alt_expr" \
            "$fmt" -o "$dest" 2>> "$lb.filter.clog"
    else
        bcftools mpileup ${1+"$@"} -a AD,ADF,ADR -B -d "$max_d" \
            -q "$MIN_MQ" -Q "$MIN_BQ" -C "$ADJUST_MQ" ${extra[@]+"${extra[@]}"} \
            --ignore-RG -Ou -f "$REF_LINK" "${BAM_ARGS[@]}" 2>> "$lb.mpileup.clog" \
        | bcftools call -vm -Ou 2>> "$lb.call.clog" \
        | bcftools filter --threads "$n" -i "INFO/MQ>=$MIN_MQ && $alt_expr" \
            "$fmt" -o "$dest" 2>> "$lb.filter.clog"
    fi
}
# call_one_chunk IDX BED_FILE LABEL: one equal-length genomic block, written atomically so it can resume.
call_one_chunk() {
    local idx=$1 bed=$2 label=$3 chunk="$CHUNKS/$1.bcf"
    local digest=""
    if [ -s "$chunk" ] && [ -f "$chunk.done" ]; then
        # Old plans used an empty marker. Decode those blocks once before
        # trusting them. New markers bind a block to its exact bytes.
        if [ ! -s "$chunk.done" ] && bcftools view -Ou -o /dev/null "$chunk" 2>/dev/null; then
            sha256_hash < "$chunk" > "$chunk.done.new"
            mv -f "$chunk.done.new" "$chunk.done"
        fi
        if [ -s "$chunk.done" ] && digest=$(sha256_hash < "$chunk") &&
           [[ -n "$digest" && "$digest" = "$(awk '{print $1}' "$chunk.done")" ]]; then
            echo "[变异检测进度] ($((10#$idx))/$N_CHUNKS) 区块编号 $label 已复用"
            return 0
        fi
        echo "[续跑检查] 变异区块 $label 校验未通过，重新计算。"
    fi
    rm -f "$chunk.done" "$chunk.tmp"
    if ! call_variants "$chunk.tmp" -Ob 0 "$LOCAL_LOG_DIR/chunk_$idx" -R "$bed"; then
        echo "[ERROR] 变异检测区块 $label 失败，日志末尾：" >&2
        local lf
        for lf in "$LOCAL_LOG_DIR/chunk_$idx".*.clog; do
            if [ -s "$lf" ]; then tail -n 5 "$lf" >&2 || true; fi
        done
        return 1
    fi
    mv -f "$chunk.tmp" "$chunk"
    test -s "$chunk"
    sha256_hash < "$chunk" > "$chunk.done.new"
    mv -f "$chunk.done.new" "$chunk.done"
    echo "[变异检测进度] ($((10#$idx))/$N_CHUNKS) 区块编号 $label 完成"
}
echo "@@UPSTAGE:call@@ @@@STEP_CALL@@@ 执行变异检测"
if [ -s "$FINAL_VCF" ] && [ -s "$FINAL_VCF.$VCF_EXT" ] &&
   matches_key "$FINAL_VCF.complete" "$call_key|$(signature "$FINAL_VCF" "$FINAL_VCF.$VCF_EXT")"; then
    echo "[续跑跳过] VCF 与输入及参数匹配"
else
    rm -f "$FINAL_VCF.complete"
    N_CONTIGS=$(wc -l < "$REF_LINK.fai")
    GENOME_BP=$(awk -F'\t' '{s+=$2}END{printf "%.0f",s+0}' "$REF_LINK.fai")
    LONGEST_BP=$(awk -F'\t' '$2>m{m=$2}END{printf "%.0f",m+0}' "$REF_LINK.fai")
    CALL_JOBS=$(( CPU<32 ? CPU : 32 ))
    cap=$(( $(available_mb)/1024 ))
    if (( CALL_JOBS>cap )); then CALL_JOBS=$cap; fi
    ACTIVE_TARGET_BED=""
    TARGET_TOTAL_BP=0
    if [ "$CAPTURE_MODE" = "exome" ] && [ -n "$TARGET_BED" ] && [ -s "$TARGET_BED" ]; then
        ACTIVE_TARGET_BED="$OUT_DIR/ref/active_targets.bed"
        awk -F'\t' 'NR==FNR{len[$1]=$2+0; next} $1 in len {s=$2+0; e=$3+0; if(s<0) s=0; if(e>len[$1]) e=len[$1]; if(e>s) printf "%s\t%.0f\t%.0f\n",$1,s,e}' \
            "$REF_LINK.fai" "$TARGET_BED" > "$ACTIVE_TARGET_BED.tmp"
        mv -f "$ACTIVE_TARGET_BED.tmp" "$ACTIVE_TARGET_BED"
        TARGET_TOTAL_BP=$(awk -F'\t' '{s+=($3-$2)}END{printf "%.0f",s+0}' "$ACTIVE_TARGET_BED")
        if (( TARGET_TOTAL_BP <= 0 )); then
            echo "[外显子预警] 捕获 BED 与参考基因组染色体命名不匹配，已自动回退全基因组变异检出，请核对 BED 版本。"
            rm -f "$ACTIVE_TARGET_BED"
            ACTIVE_TARGET_BED=""
        fi
    fi
    N_CHUNKS=0
    PACK=1
    if (( CALL_JOBS>=2 )); then
        mkdir -p "$OUT_DIR/vcf/chunks"
        PLAN_FILE="$OUT_DIR/vcf/chunks/plan_$(printf '%s' "$call_key" | sha256_hash | cut -c1-16).env"
        saved_plan=()
        if [ -s "$PLAN_FILE" ]; then
            while IFS= read -r _pl || [ -n "$_pl" ]; do saved_plan+=("$_pl"); done < "$PLAN_FILE"
        fi
        if [[ ${#saved_plan[@]} -eq 2 && "${saved_plan[0]}" =~ ^TARGET_BP=[1-9][0-9]{0,9}$ &&
              "${saved_plan[1]}" =~ ^PACK=[01]$ ]]; then
            TARGET_BP=${saved_plan[0]#*=}
            PACK=${saved_plan[1]#*=}
        elif [ -n "$ACTIVE_TARGET_BED" ] && (( TARGET_TOTAL_BP > 0 )); then
            TARGET_BP=$(( TARGET_TOTAL_BP/(CALL_JOBS*3) ))
            if (( TARGET_BP<500000 )); then TARGET_BP=500000; fi
            if (( TARGET_BP>5000000 )); then TARGET_BP=5000000; fi
            printf 'TARGET_BP=%s\nPACK=%s\n' "$TARGET_BP" "$PACK" > "$PLAN_FILE.new"
            mv -f -- "$PLAN_FILE.new" "$PLAN_FILE"
        else
            # Equal-length blocks (2-10 Mb) remove the long-chromosome tail and the old 64-contig limit.
            if (( GENOME_BP<=500000 )); then
                TARGET_BP=$LONGEST_BP; PACK=0
            else
                TARGET_BP=$(( GENOME_BP/(CALL_JOBS*3) ))
                if (( TARGET_BP<2000000 )); then TARGET_BP=2000000; fi
                if (( TARGET_BP>10000000 )); then TARGET_BP=10000000; fi
            fi
            printf 'TARGET_BP=%s\nPACK=%s\n' "$TARGET_BP" "$PACK" > "$PLAN_FILE.new"
            mv -f -- "$PLAN_FILE.new" "$PLAN_FILE"
        fi
        CHUNKS="$OUT_DIR/vcf/chunks/$(printf '%s' "$call_key|$TARGET_BP|$PACK" | sha256_hash | cut -c1-20)"
        mkdir -p "$CHUNKS"
        rm -f "$CHUNKS"/*.bed "$CHUNKS/tasks.tsv" "$CHUNKS/list.txt"
        if [ -n "$ACTIVE_TARGET_BED" ] && (( TARGET_TOTAL_BP > 0 )); then
            N_CHUNKS=$(awk -F'\t' -v T="$TARGET_BP" -v D="$CHUNKS" '
                function flush_bed() {
                    if (nseg > 0) {
                        close(bed)
                        lab = first " (+" nseg " regions)"
                        printf "%05d\t%s\t%s\n", idx, bed, lab > (D "/tasks.tsv")
                        nseg = 0; acc = 0
                    }
                }
                {
                    if (nseg == 0) {
                        idx++
                        bed = sprintf("%s/%05d.bed", D, idx)
                        first = $1 ":" $2 "-" $3
                    }
                    printf "%s\t%s\t%s\n", $1, $2, $3 >> bed
                    nseg++; acc += ($3 - $2)
                    if (acc >= T) flush_bed()
                }
                END { flush_bed(); print idx + 0 }' "$ACTIVE_TARGET_BED")
        else
            # BED blocks keep FASTA order. Long contigs are cut into windows; short ones are packed together.
            N_CHUNKS=$(awk -F'\t' -v T="$TARGET_BP" -v D="$CHUNKS" -v PACK="$PACK" '
                function close_cur() {
                    if (nseg > 0) {
                        close(bed)
                        lab = first
                        if (nseg > 1) lab = lab "(+" (nseg-1) " contigs)"
                        printf "%05d\t%s\t%s\n", idx, bed, lab > (D "/tasks.tsv")
                        nseg = 0; acc = 0
                    }
                }
                {
                    name = $1; len = $2 + 0
                    if (len > T) {
                        close_cur()
                        for (s = 0; s < len; s += T) {
                            e = s + T; if (e > len) e = len
                            idx++
                            b = sprintf("%s/%05d.bed", D, idx)
                            printf "%s\t%.0f\t%.0f\n", name, s, e > b
                            close(b)
                            printf "%05d\t%s\t%s:%.0f-%.0f\n", idx, b, name, s+1, e > (D "/tasks.tsv")
                        }
                    } else {
                        if (nseg == 0) {
                            idx++
                            bed = sprintf("%s/%05d.bed", D, idx)
                            first = name
                        }
                        printf "%s\t0\t%.0f\n", name, len >> bed
                        nseg++; acc += len
                        if (PACK == 0 || acc >= T) close_cur()
                    }
                }
                END { close_cur(); print idx + 0 }' "$REF_LINK.fai")
        fi
    fi
    if (( CALL_JOBS>=2 && N_CHUNKS>=2 )); then
        if (( CALL_JOBS>N_CHUNKS )); then CALL_JOBS=$N_CHUNKS; fi
        if [ -n "$ACTIVE_TARGET_BED" ] && (( TARGET_TOTAL_BP > 0 )); then
            t_mb=$(awk -v bp="$TARGET_TOTAL_BP" 'BEGIN{printf "%.2f", bp/1e6}')
            t_pct=$(awk -v bp="$TARGET_TOTAL_BP" -v g="$GENOME_BP" 'BEGIN{printf "%.2f", (g>0 ? bp*100.0/g : 0)}')
            echo "[外显子捕获] 靶区总长 ${t_mb} Mb（约占基因组 ${t_pct}%），切分 $N_CHUNKS 个靶区区块，$CALL_JOBS 路并行（深度上限 -d ${MPILEUP_MAX_DEPTH}）"
        else
            echo "[变异检测] 基因组 $GENOME_BP bp / $N_CONTIGS 条序列，切分 $N_CHUNKS 个区块，$CALL_JOBS 路并行"
        fi
        export -f call_one_chunk call_variants sha256_hash
        export CHUNKS LOCAL_LOG_DIR REF_LINK BAM1 BAM2 SINGLE_BULK_MODE MIN_MQ MIN_BQ ADJUST_MQ SKIP_INDELS MPILEUP_MAX_DEPTH ALLOW_MULTIALLELIC N_CHUNKS
        awk -F'\t' '{printf "%s%c%s%c%s%c",$1,0,$2,0,$3,0}' "$CHUNKS/tasks.tsv" \
            | xargs -0 -P "$CALL_JOBS" -n 3 bash -euo pipefail -c 'call_one_chunk "$1" "$2" "$3"' _
        printf '%s\n' "$CHUNKS/"*.bcf > "$CHUNKS/list.txt"
        test "$(wc -l < "$CHUNKS/list.txt")" -eq "$N_CHUNKS"
        bcftools concat --threads "$IO_THREADS" -f "$CHUNKS/list.txt" -Oz -o "$FINAL_VCF.tmp" \
            2> "$LOCAL_LOG_DIR/bcftools_concat.log"
        for part in mpileup call filter; do
            cat "$LOCAL_LOG_DIR"/chunk_*."$part".clog > "$LOCAL_LOG_DIR/bcftools_$part.log" 2>/dev/null || true
        done
        rm -f "$LOCAL_LOG_DIR"/chunk_*.clog
    else
        if [ -n "$CHUNKS" ]; then rm -rf -- "$CHUNKS"; CHUNKS=""; fi
        if [ -n "$ACTIVE_TARGET_BED" ] && (( TARGET_TOTAL_BP > 0 )); then
            call_variants "$FINAL_VCF.tmp" -Oz "$IO_THREADS" "$LOCAL_LOG_DIR/bcftools" -R "$ACTIVE_TARGET_BED"
        else
            call_variants "$FINAL_VCF.tmp" -Oz "$IO_THREADS" "$LOCAL_LOG_DIR/bcftools"
        fi
        for part in mpileup call filter; do
            mv -f "$LOCAL_LOG_DIR/bcftools.$part.clog" "$LOCAL_LOG_DIR/bcftools_$part.log" 2>/dev/null || true
        done
    fi
    # 将 VCF 样本列从本机 BAM 路径重命名为简洁的样本名，提升可移植性
    if [ -n "${S2_NAME:-}" ] && command -v bcftools >/dev/null 2>&1; then
        rehead_list="$OUT_DIR/vcf/.reheader_samples.txt"
        if [ "$SINGLE_BULK_MODE" = true ]; then
            printf '%s\n' "$S2_NAME" > "$rehead_list"
        else
            printf '%s\n%s\n' "${S1_NAME:-WT}" "$S2_NAME" > "$rehead_list"
        fi
        if bcftools reheader -s "$rehead_list" -o "$FINAL_VCF.rehead.tmp" "$FINAL_VCF.tmp" 2>/dev/null; then
            mv -f "$FINAL_VCF.rehead.tmp" "$FINAL_VCF.tmp"
        else
            rm -f "$FINAL_VCF.rehead.tmp"
        fi
        rm -f "$rehead_list"
    fi
    if [ "$VCF_EXT" = tbi ]; then
        tabix -f -p vcf "$FINAL_VCF.tmp"
    else
        tabix -C -f -p vcf "$FINAL_VCF.tmp"
    fi
    test -s "$FINAL_VCF.tmp.$VCF_EXT"
    rm -f "$FINAL_VCF.tbi" "$FINAL_VCF.csi"
    mv -f "$FINAL_VCF.tmp" "$FINAL_VCF"
    mv -f "$FINAL_VCF.tmp.$VCF_EXT" "$FINAL_VCF.$VCF_EXT"
    put_key "$FINAL_VCF.complete" "$call_key|$(signature "$FINAL_VCF" "$FINAL_VCF.$VCF_EXT")"
    if [ -n "$CHUNKS" ]; then rm -rf -- "$CHUNKS"; fi
fi

{
    printf 'index_sec\tqc_align_sec\tcall_sec\ttotal_sec\tcpu\tsamples_parallel\tmap_threads_each\tsort_mem_each\tfastp_stream\n'
    printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$((INDEX_END-START))" "$((ALIGN_END-INDEX_END))" \
        "$((SECONDS-ALIGN_END))" "$((SECONDS-START))" "$CPU" "$JOBS" "$THREADS" "$SAFE_SORT_MEM" "$STREAM"
} > "$OUT_DIR/qc/performance.tsv"
if [ "$CAPTURE_MODE" = "exome" ] && [ -n "${ACTIVE_TARGET_BED:-}" ] && [ -s "$ACTIVE_TARGET_BED" ]; then
    (
        set +e
        qc_json="$OUT_DIR/qc/exome_qc.json"
        g_bp=$(awk -F'\t' '{s+=$2}END{printf "%.0f",s+0}' "$REF_LINK.fai")
        t_bp=$(awk -F'\t' '{s+=($3-$2)}END{printf "%.0f",s+0}' "$ACTIVE_TARGET_BED")
        t_pct=$(awk -v t="$t_bp" -v g="$g_bp" 'BEGIN{printf "%.2f", (g>0 ? t*100.0/g : 0)}')
        qc_samples=""
        add_exome_sample_qc() {
            local lbl=$1 bam=$2
            [ -s "$bam" ] || return 0
            local tot on_t cov_stats
            tot=$(samtools view -@ "$IO_THREADS" -c -F 4 "$bam" 2>/dev/null || echo 0)
            on_t=$(samtools view -@ "$IO_THREADS" -c -F 4 -L "$ACTIVE_TARGET_BED" "$bam" 2>/dev/null || echo 0)
            cov_stats=$(samtools bedcov "$ACTIVE_TARGET_BED" "$bam" 2>/dev/null | awk -F'\t' '
                {len=$3-$2; if(len>0){tb+=len; cov+=$4; d=$4/len; if(d>=10) ge10+=len; if(d>=20) ge20+=len} }
                END{
                    md=(tb>0 ? cov/tb : 0);
                    p10=(tb>0 ? ge10*100.0/tb : 0);
                    p20=(tb>0 ? ge20*100.0/tb : 0);
                    printf "%.2f\t%.2f\t%.2f", md, p10, p20
                }')
            IFS=$'\t' read -r md p10 p20 <<< "${cov_stats:-0.00	0.00	0.00}"
            local on_pct
            on_pct=$(awk -v o="$on_t" -v t="$tot" 'BEGIN{printf "%.2f", (t>0 ? o*100.0/t : 0)}')
            local item
            item=$(printf '{"label":"%s","total_mapped":%s,"on_target":%s,"on_target_pct":%s,"mean_depth":%s,"pct_ge_10x":%s,"pct_ge_20x":%s}' \
                "$lbl" "${tot:-0}" "${on_t:-0}" "${on_pct:-0}" "${md:-0}" "${p10:-0}" "${p20:-0}")
            if [ -z "$qc_samples" ]; then qc_samples="$item"; else qc_samples="$qc_samples,$item"; fi
            echo "[外显子 QC] $lbl: 靶区命中率 ${on_pct}% | 靶区均深 ${md}x | >=10x ${p10}% | >=20x ${p20}%"
        }
        if [ "$SINGLE_BULK_MODE" != true ] && [ -n "${BAM1:-}" ]; then
            add_exome_sample_qc "${S1_NAME:-WT}" "$BAM1"
        fi
        add_exome_sample_qc "${S2_NAME:-Mutant}" "$BAM2"
        printf '{"capture_mode":"exome","source":"%s","target_bp":%s,"genome_bp":%s,"target_genome_pct":%s,"skip_markdup":%s,"mpileup_max_depth":%s,"samples":[%s]}\n' \
            "${TARGET_BED_SOURCE:-unknown}" "${t_bp:-0}" "${g_bp:-0}" "${t_pct:-0}" "${SKIP_MARKDUP:-false}" "${MPILEUP_MAX_DEPTH:-2000}" "$qc_samples" > "$qc_json.tmp" && mv -f "$qc_json.tmp" "$qc_json"
    ) || true
fi
echo "@@UPSTAGE:done@@ @@@STEP_DONE@@@ $DATA_TYPE 上游完成，共 $((SECONDS-START)) 秒"
echo "VCF $FINAL_VCF"
if [ "$SINGLE_BULK_MODE" = true ]; then echo "样本 $S2_NAME"; else echo "样本顺序 $S1_NAME / $S2_NAME"; fi
