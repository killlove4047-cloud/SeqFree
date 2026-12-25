"""WSL control scripts. Only fixed switches and the distro travel as arguments."""

from __future__ import annotations

import shlex


def bash_command(distro: str = "", wsl_exe: str = "wsl") -> list[str]:
    cmd = [wsl_exe]
    if distro.strip():
        cmd.extend(["-d", distro.strip()])
    return cmd + ["--exec", "bash", "--noprofile", "--norc", "-s", "--"]


def bash_input(source: str) -> bytes:
    if not isinstance(source, str):
        raise ValueError("上游 WSL 脚本内容为空，无法启动 FASTQ 流程。")
    source = source.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    if not source.strip() or "\x00" in source:
        raise ValueError("WSL 脚本为空或含空字符，已停止启动。")
    # Bash parses the whole group before executing it. Child commands (and
    # conda hooks) get EOF, never the script text. Do not put the group in an
    # if/|| context as that would disable the upstream script's errexit.
    return ("{\n" + source.rstrip("\n") + "\n} </dev/null\n").encode("utf-8")


def stop_input(pid_file: str) -> bytes:
    # Old PID files can survive a reboot. Require the matching open lock
    # descriptor from upstream_fast.sh before signalling a process tree.
    return bash_input("pid_file=" + shlex.quote(pid_file) + "\n" + r'''
pid=$(cat -- "$pid_file" 2>/dev/null) || exit 0
[[ "$pid" =~ ^[1-9][0-9]*$ ]] && (( pid > 1 )) || exit 0
owns_job() {
    [[ -r "$pid_file" && "$(< "$pid_file")" = "$pid" &&
       "/proc/$pid/fd/9" -ef "$(dirname -- "$pid_file")/.phenobsa.lock" ]]
}
killtree() {
    local c
    for c in $(pgrep -P "$1" 2>/dev/null); do killtree "$c" "$2"; done
    kill -"$2" "$1" 2>/dev/null || true
}
# Check the lock even if the old leader exited first and a child is
# still writing files. Never signal an unrelated or recycled PID.
wait_free() {
    local lock
    lock="$(dirname -- "$pid_file")/.phenobsa.lock"
    [[ -f "$lock" ]] || return 0
    flock -w 5 "$lock" true || exit 73
}
if ! owns_job; then wait_free; exit 0; fi
killtree "$pid" TERM
for ((i=0; i<20; i++)); do
    owns_job || break
    sleep 0.1
done
if owns_job; then killtree "$pid" KILL; fi
wait_free
''')
