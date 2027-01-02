"""Command approval metadata shared by the service and native host."""
import os
import re
import shlex

PREFIX = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.+-]{0,63}", re.ASCII)
SHELL_SYNTAX = frozenset("|&;<>`$(){}[]*?~#\\\n\r")
HIGH_RISK = {
    "bash", "sh", "dash", "zsh", "fish", "env", "eval", "exec", "source",
    "sudo", "su", "doas", "rm", "dd", "mkfs", "shutdown", "poweroff", "reboot",
    "kill", "pkill", "killall", "systemctl", "chmod", "chown", "curl", "wget",
    "ssh", "scp", "sftp", "npm", "npx", "yarn", "pnpm", "pip", "pip3", "uv",
    "cargo", "go", "make", "cmake",
    "python", "python3", "py", "node", "deno", "bun", "perl", "ruby", "php", "lua",
}

_GIT_SAFE_SUBCOMMANDS = frozenset({"status", "log", "diff", "show", "rev-parse", "describe"})
_GIT_HIGH_RISK_FLAGS = (
    "-c", "-C", "--exec-path", "--config-env", "--exec",
    "--upload-pack", "--receive-pack", "--git-dir", "--work-tree",
    "--ext-diff", "--textconv",
)
_WINDOWS_EXEC_EXTS = (".exe", ".cmd", ".bat", ".com", ".ps1", ".vbs", ".js", ".wsf", ".msi")


def _strip_win_exec_ext(token: str) -> str:
    low = token.lower()
    for ext in _WINDOWS_EXEC_EXTS:
        if low.endswith(ext):
            return low[: -len(ext)]
    return low


def _is_high_risk_git(words):
    rest = words[1:]
    if not rest:
        return True
    for w in rest:
        if w.startswith(("-c", "-C")):
            return True
        if any(w == flag or w.startswith(flag + "=") for flag in _GIT_HIGH_RISK_FLAGS):
            return True
    subcmd = next((w for w in rest if not w.startswith("-")), "")
    return subcmd not in _GIT_SAFE_SUBCOMMANDS


WINDOWS_HIGH_RISK = set("""
pwsh powershell powershell_ise cmd del erase rd rmdir rm ri format diskpart reg regedit
schtasks icacls cacls takeown iex invoke-expression invoke-command remove-item clear-content
remove-itemproperty start-process saps start rundll32 regsvr32 wscript cscript mshta
stop-computer restart-computer stop-process kill sp sc bcdedit
iwr invoke-webrequest irm invoke-restmethod set-content add-content out-file
invoke-item ii start-job set-item wsl net netsh taskkill robocopy xcopy attrib cipher subst mklink
certutil bitsadmin msiexec forfiles pcalua msdt wmic ssh scp sftp
npm npx yarn pnpm pip pip3 uv cargo dotnet go make cmake msbuild gradle mvn
python python3 py node deno bun perl ruby php lua
""".split())


def windows_prefix(command):
    # Only this literal subset of PowerShell has a shareable prefix. Quotes
    # may group ordinary arguments, while backslashes remain path separators.
    if any(not (ch.isalnum() or ch in "_./:\\-+=' \"\t") for ch in command):
        return None
    lexer = shlex.shlex(command, posix=True)
    lexer.whitespace_split = True
    lexer.escape = ""
    try:
        words = list(lexer)
    except ValueError:
        return None
    if not words or not PREFIX.fullmatch(words[0]) or not command.lstrip().startswith(words[0]):
        return None
    name = _strip_win_exec_ext(words[0])
    if name in WINDOWS_HIGH_RISK | HIGH_RISK or (name == "git" and _is_high_risk_git(words)):
        return None
    return words[0]


def command_prefix(command):
    if os.name == "nt":
        return windows_prefix(command)
    if any(char in SHELL_SYNTAX or (ord(char) < 32 and char != "\t") for char in command):
        return None
    try:
        words = shlex.split(command, comments=False)
    except ValueError:
        return None
    if not words or not PREFIX.fullmatch(words[0]):
        return None
    prefix = words[0]
    executable = prefix.casefold()
    if executable in HIGH_RISK or executable.startswith("mkfs.") or (executable == "git" and _is_high_risk_git(words)):
        return None
    return prefix


def valid_prefixes(value):
    return (
        isinstance(value, list)
        and len(value) <= 64
        and all(isinstance(item, str) and command_prefix(item) == item for item in value)
        and len(set(value)) == len(value)
    )


def command_allow_options(prefix, prefixes):
    options = []
    if prefix is not None and prefix not in prefixes and len(prefixes) < 64:
        options.append({"decision": "allow_similar", "label": f"允许同类 ({prefix})", "prefix": prefix})
    options.append({
        "decision": "allow_all", "label": "允许所有命令",
        "hint": "该连接以后可在本项目发起任意命令，按你的本机系统账号权限运行。",
    })
    return options
