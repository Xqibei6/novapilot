from __future__ import annotations

import ast
import asyncio
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from langchain_core.tools import StructuredTool, ToolException
from pydantic import BaseModel, Field

from app.agent.context import AgentRunContext
from app.core.config import get_settings
from app.schemas.chat import ArtifactItem
from app.services.file_service import file_service

BLOCKED_MODULES = {
    "subprocess",
    "socket",
    "ctypes",
    "multiprocessing",
    "shutil",
    "pty",
    "fcntl",
    "winreg",
    "webbrowser",
}

BLOCKED_CALLS = {
    "eval",
    "exec",
    "compile",
    "__import__",
}

BLOCKED_ATTR_CALLS = {
    ("os", "system"),
    ("os", "popen"),
    ("os", "remove"),
    ("os", "unlink"),
    ("os", "rmdir"),
    ("os", "kill"),
    ("os", "execv"),
    ("os", "execl"),
    ("pathlib", "unlink"),
}

FIGURE_MARKER = "__NOVAPILOT_FIGURES__="


class CodeInterpreterInput(BaseModel):
    code: str = Field(
        ...,
        description="要执行的标准 Python 代码。会话上传的附件位于当前工作目录，可直接用相对路径如 './test.csv' 读取；绘图请使用 matplotlib 并调用 plt.show()。",
    )


def _strip_markdown_fences(code: str) -> str:
    cleaned = code.strip()
    match = re.match(r"^```(?:python|py)?\s*\n(.*?)\n?```$", cleaned, flags=re.DOTALL | re.IGNORECASE)
    if match:
        return match.group(1).strip()
    return cleaned


def validate_python_safety(code: str) -> str | None:
    """Lightweight AST guard for personal assistant sandbox (blocks obvious destructive OS calls)."""
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return f"Python 语法错误：{exc}"

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root_mod = alias.name.split(".")[0]
                if root_mod in BLOCKED_MODULES:
                    return f"安全策略禁止导入模块 '{root_mod}'。"
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                root_mod = node.module.split(".")[0]
                if root_mod in BLOCKED_MODULES:
                    return f"安全策略禁止从模块 '{root_mod}' 导入。"
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in BLOCKED_CALLS:
                return f"安全策略禁止调用内置函数 '{node.func.id}'。"
            if isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name):
                pair = (node.func.value.id, node.func.attr)
                if pair in BLOCKED_ATTR_CALLS:
                    return f"安全策略禁止调用 '{pair[0]}.{pair[1]}'。"
    return None


def _build_runner_script(user_code: str, media_session_dir: Path) -> str:
    media_dir_repr = repr(str(media_session_dir))
    user_code_repr = repr(user_code)
    return f"""
import json
import os
import sys
import traceback
from pathlib import Path
from uuid import uuid4

os.environ.setdefault("MPLBACKEND", "Agg")
_MEDIA_DIR = Path({media_dir_repr})
_MEDIA_DIR.mkdir(parents=True, exist_ok=True)
_SAVED_FIGURES = []

try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "PingFang SC", "Noto Sans CJK SC", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False

    def _capture_open_figures():
        for num in list(plt.get_fignums()):
            fig = plt.figure(num)
            filename = f"chart-{{uuid4().hex[:12]}}.png"
            out_path = _MEDIA_DIR / filename
            fig.savefig(out_path, dpi=150, bbox_inches="tight")
            _SAVED_FIGURES.append(filename)
            plt.close(fig)

    plt.show = lambda *args, **kwargs: _capture_open_figures()
except Exception:
    _capture_open_figures = lambda: None

_USER_CODE = {user_code_repr}
_NS = {{"__name__": "__main__"}}
try:
    exec(compile(_USER_CODE, "<code_interpreter>", "exec"), _NS)
finally:
    try:
        _capture_open_figures()
    except Exception:
        pass
    if _SAVED_FIGURES:
        print("\\n{FIGURE_MARKER}" + json.dumps(_SAVED_FIGURES))
"""


def _execute_code_sync(
    code: str,
    workspace_dir: Path,
    media_session_dir: Path,
    timeout_sec: int,
    cancelled: threading.Event,
) -> tuple[int, str, str, list[str]]:
    runner_script = _build_runner_script(code, media_session_dir)
    with tempfile.NamedTemporaryFile(
        mode="w",
        suffix=".py",
        encoding="utf-8",
        delete=False,
        dir=str(workspace_dir),
        prefix="_novapilot_run_",
    ) as tmp:
        tmp.write(runner_script)
        tmp_path = Path(tmp.name)

    try:
        proc = subprocess.Popen(
            [sys.executable, "-I", "-X", "utf8", str(tmp_path)],
            env={k: v for k, v in os.environ.items() if k.upper() in {
                "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "TMPDIR", "PATH", "HOME", "USERPROFILE",
                "APPDATA", "LOCALAPPDATA", "LANG", "MPLCONFIGDIR", "PROGRAMDATA", "PROGRAMFILES",
            }},
            cwd=str(workspace_dir),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        deadline = time.monotonic() + timeout_sec
        with proc:
            while True:
                remaining = deadline - time.monotonic()
                if cancelled.is_set() or remaining <= 0:
                    proc.kill()
                    proc.communicate()
                    reason = "已停止生成。" if cancelled.is_set() else f"代码执行超时（超过 {timeout_sec} 秒），已自动终止。"
                    return -1, "", reason, []
                try:
                    stdout, stderr = proc.communicate(timeout=min(remaining, 0.25))
                    break
                except subprocess.TimeoutExpired:
                    continue
        figures: list[str] = []

        cleaned_lines: list[str] = []
        for line in stdout.splitlines():
            if line.startswith(FIGURE_MARKER):
                try:
                    names = json.loads(line[len(FIGURE_MARKER) :])
                    if isinstance(names, list):
                        figures.extend(name for name in names if isinstance(name, str)
                                       and re.fullmatch(r"chart-[a-f0-9]{12}\.png", name)
                                       and (media_session_dir / name).is_file())
                except json.JSONDecodeError:
                    pass
            else:
                cleaned_lines.append(line)

        return proc.returncode, "\n".join(cleaned_lines).strip(), stderr.strip(), figures
    finally:
        tmp_path.unlink(missing_ok=True)


def make_code_interpreter_tool(ctx: AgentRunContext) -> StructuredTool:
    async def _run_python(code: str) -> str:
        clean_code = _strip_markdown_fences(code)
        if not clean_code:
            raise ToolException("未提供可执行的 Python 代码。")

        safety_err = validate_python_safety(clean_code)
        if safety_err:
            raise ToolException(safety_err)

        settings = get_settings()
        workspace_dir = file_service.get_workspace_dir(ctx.conversation_id)
        media_session_dir = settings.media_dir / ctx.conversation_id
        media_session_dir.mkdir(parents=True, exist_ok=True)

        cancelled = threading.Event()
        try:
            returncode, stdout, stderr, figures = await asyncio.to_thread(
                _execute_code_sync, clean_code, workspace_dir, media_session_dir,
                settings.code_interpreter_timeout, cancelled,
            )
        except asyncio.CancelledError:
            cancelled.set()
            raise

        image_urls: list[str] = []
        for fname in figures:
            url = f"/media/{ctx.conversation_id}/{fname}"
            image_urls.append(url)
            ctx.artifacts.append(
                ArtifactItem(
                    type="image",
                    url=url,
                    title=fname,
                    code=clean_code,
                )
            )

        if not figures and returncode == 0:
            ctx.artifacts.append(
                ArtifactItem(
                    type="code",
                    title="Python 执行代码",
                    code=clean_code,
                )
            )

        parts: list[str] = []
        if stdout:
            parts.append(f"标准输出：\n{stdout[:4000]}")
        if image_urls:
            parts.append(f"已成功生成 {len(image_urls)} 张图表并自动附加到回复中：{', '.join(image_urls)}")
        if stderr:
            parts.append(f"错误/警告输出：\n{stderr[:2000]}")
        if not parts:
            parts.append("代码已成功执行（无控制台输出）。" if returncode == 0 else f"执行失败（退出码 {returncode}）。")

        result = "\n\n".join(parts)
        if returncode != 0:
            raise ToolException(result)
        return result

    return StructuredTool.from_function(
        coroutine=_run_python,
        name="code_interpreter",
        description=(
            "在本机 Python 子进程执行代码，使用 pandas、numpy、matplotlib 进行数据分析与绘图。"
            "会话上传的 CSV/Excel/TXT 等文件位于当前目录，可直接用相对路径读取。"
        ),
        args_schema=CodeInterpreterInput,
    )
