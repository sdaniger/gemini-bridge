#!/usr/bin/env python3
"""ローカル PC を Gemini Web アプリの公式「カスタムアプリ」(リモート MCP) として公開するサーバー。
タブ n の URL /<token>/<n>/mcp（タブ 1 は /<token>/mcp も可）ごとに、.slots.json の作業フォルダ内のファイル操作と
コマンド実行を Gemini に許可する。起動は app.py から。
"""
import contextvars, itertools, json, os, pathlib, re, secrets, signal, subprocess, tempfile, time

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp_types import ToolAnnotations

HERE = pathlib.Path(__file__).resolve().parent
SLOTS = pathlib.Path(os.environ.get("SLOTS", HERE / ".slots.json"))  # {"タブ番号": "作業フォルダ"}。app.py が書く
SLOT = contextvars.ContextVar("slot", default="1")
PORT = int(os.environ.get("PORT", "8765"))
MAX_OUT = 30000
MAX_FILES = 2000
SKIP = {".git", "node_modules", ".venv", "__pycache__"}
LOG = pathlib.Path(tempfile.gettempdir()) / "gemini-bridge-requests.log"  # 届いたリクエストの記録（秘密パスは書かない）
# Gemini は応答の遅いツール呼び出しを DEADLINE_EXCEEDED で打ち切り「接続の不具合」として扱う（100 秒のコマンドで実測）。
# そのため長いコマンドはこの秒数で一旦返し、続きは command_status で受け取らせる
WAIT = 20
JOBS, JOB_IDS = {}, itertools.count(1)  # job 番号 -> [Popen, 出力ファイル, 読み終えた位置]


def token():
    """URL パスに入れる秘密値。これを知らない者はサーバーに到達できない。"""
    f = HERE / ".token"
    if not f.exists():
        f.write_text(secrets.token_urlsafe(32))
        f.chmod(0o600)
    return f.read_text().strip()


def root():
    """このリクエストのタブの作業フォルダ。毎回読むのでフォルダ変更は再起動なしで効く。"""
    folder = json.loads(SLOTS.read_text()).get(SLOT.get()) if SLOTS.exists() else None
    if not folder or not os.path.isdir(folder):
        raise ToolError(f"タブ {SLOT.get()} の作業フォルダが未設定です。Gemini Bridge のそのタブでフォルダを選んでください")
    return pathlib.Path(folder).resolve()


def safe(rel):
    """Gemini が渡すパスを作業フォルダ内（.git 以外）に限定する。"""
    r = root()
    p = (r / rel).resolve()
    if not p.is_relative_to(r) or ".git" in p.relative_to(r).parts:
        raise ToolError(f"workspace 外または .git のパスは使えません: {rel}")
    return p


server = MCPServer(
    "local-pc",
    instructions="You are a coding agent operating on a local folder chosen by the user. "
    "Explore with list_files/read_file, change files with edit_file (small changes) or write_file (new files), "
    "and verify with run_command (tests, builds, git). All paths are relative to the workspace. "
    "Commands that take longer than about 20 seconds keep running in the background: "
    "poll them with command_status until they report an exit code.",
)
READ = ToolAnnotations(readOnlyHint=True)
WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=True)


@server.tool(annotations=READ)
def list_files(path: str = ".") -> str:
    """List files recursively under a workspace-relative directory (skips .git, node_modules, .venv)."""
    out = []
    r = root()
    for dirpath, dirs, files in os.walk(safe(path)):
        dirs[:] = sorted(d for d in dirs if d not in SKIP)
        for f in sorted(files):
            out.append(str((pathlib.Path(dirpath) / f).relative_to(r)))
            if len(out) >= MAX_FILES:
                return "\n".join(out) + "\n...(truncated)"
    return "\n".join(out)


@server.tool(annotations=READ)
def read_file(path: str) -> str:
    """Read a UTF-8 text file (workspace-relative path)."""
    return safe(path).read_text()


@server.tool(annotations=WRITE)
def write_file(path: str, content: str) -> str:
    """Create or overwrite a file with the full content."""
    p = safe(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content)
    return f"wrote {len(content)} chars to {path}"


@server.tool(annotations=WRITE)
def edit_file(path: str, old: str, new: str) -> str:
    """Replace the exact text `old` with `new` in a file. `old` must occur exactly once."""
    p = safe(path)
    text = p.read_text()
    n = text.count(old)
    if n != 1:
        raise ToolError(f"`old` は 1 回だけ出現する必要があります（{n} 回見つかりました）。前後の行を含めて一意にしてください")
    p.write_text(text.replace(old, new))
    return f"edited {path}"


def kill_tree(p):
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)
    else:
        try:
            os.killpg(p.pid, signal.SIGKILL)  # start_new_session で作ったグループごと（シェルの子孫も）止める
        except ProcessLookupError:
            pass


def report(job, wait):
    """最大 wait 秒待ち、前回からの新しい出力と、終わっていれば終了コードを返す。"""
    p, out, pos = JOBS[job]
    try:
        p.wait(timeout=wait)
    except subprocess.TimeoutExpired:
        pass
    with open(out, "rb") as f:
        f.seek(pos)
        text = f.read().decode(errors="replace")[-MAX_OUT:]
        JOBS[job][2] = f.tell()
    if p.poll() is None:
        return (f"still running (job {job}). Call command_status(job={job}) to wait for more output, "
                f"or command_status(job={job}, kill=true) to stop it.\n{text}")
    del JOBS[job]
    try:
        os.unlink(out)
    except OSError:  # Windows でコマンドが残した子プロセスがまだ開いている場合。一時フォルダに残るだけ
        pass
    return f"exit {p.returncode}\n{text}"


@server.tool(annotations=WRITE)
def run_command(command: str, timeout_sec: int = WAIT) -> str:
    """Run a shell command in the workspace root and return exit code and combined output (tail).
    If it is still running after timeout_sec (at most 20) seconds it keeps running and a job number is returned
    for command_status."""
    fd, out = tempfile.mkstemp(prefix="gemini-bridge-")
    # 出力はパイプでなくファイルへ: & で残った子プロセスがパイプを握って応答が返らなくなるのを防ぐ。
    # stdin はサーバーの寿命綱のパイプなので渡さない
    with os.fdopen(fd, "wb") as f:
        p = subprocess.Popen(command, shell=True, cwd=root(), stdin=subprocess.DEVNULL, stdout=f,
                             stderr=subprocess.STDOUT, start_new_session=True)
    job = next(JOB_IDS)
    JOBS[job] = [p, out, 0]
    return report(job, max(0, min(timeout_sec, WAIT)))


@server.tool(annotations=WRITE)
def command_status(job: int, kill: bool = False) -> str:
    """Wait up to 20 more seconds for a command started by run_command; return its new output and, once finished,
    its exit code. kill=true stops the command and its child processes."""
    if job not in JOBS:
        raise ToolError(f"job {job} はありません（終了を報告済みか、サーバーが再起動しました）")
    if kill:
        kill_tree(JOBS[job][0])
    return report(job, WAIT)


def asgi():
    tok = token()
    app = server.streamable_http_app(
        streamable_http_path=f"/{tok}/mcp",
        stateless_http=True,
        # トンネル経由だと Host がトンネルのドメインになるため無効化。秘密パスが認証の役目を担う
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )
    tab_path = re.compile(rf"/{re.escape(tok)}/(\d+)/mcp")

    async def route(scope, receive, send):
        if scope["type"] == "http":
            # stateless ではサーバー発のメッセージを送れず GET の SSE は ping だけで開きっぱなしになる。仕様どおり 405 で断る
            if scope["method"] == "GET":
                await send({"type": "http.response.start", "status": 405, "headers": [(b"allow", b"POST")]})
                await send({"type": "http.response.body", "body": b""})
                return
            # /<token>/<n>/mcp をタブ n として /<token>/mcp に寄せる。毎回 set（同じ接続の前のリクエストの値を残さない）
            m = tab_path.fullmatch(scope["path"])
            SLOT.set(m[1] if m else "1")
            if m:
                scope = {**scope, "path": f"/{tok}/mcp", "raw_path": f"/{tok}/mcp".encode()}
            # 「Gemini から届いているか・何秒かかったか」を後から調べられるように 1 リクエスト 1 行で記録する
            t0, body, status = time.time(), [b""], [0]

            async def rx():
                msg = await receive()
                body[0] += msg.get("body", b"")
                return msg

            async def tx(msg):
                if msg["type"] == "http.response.start":
                    status[0] = msg["status"]
                await send(msg)

            try:
                await app(scope, rx, tx)
            finally:
                try:
                    req = json.loads(body[0])
                    what = req.get("method", "?") + (" " + req["params"]["name"] if req.get("method") == "tools/call" else "")
                except (ValueError, KeyError, TypeError, AttributeError):
                    what = "?"
                with LOG.open("a") as f:
                    f.write(f"{time.strftime('%m-%d %H:%M:%S', time.localtime(t0))} tab {SLOT.get()} {what}"
                            f" -> {status[0] or 'no response'} {time.time() - t0:.1f}s"
                            f" {scope['path'].replace(tok, '<token>')}\n")
            return
        await app(scope, receive, send)

    return route


if __name__ == "__main__":
    import atexit, sys, threading, uvicorn

    def kill_jobs():  # サーバーが止まったら、続きを受け取れなくなった実行中コマンドも止める
        for p, _, _ in list(JOBS.values()):
            kill_tree(p)

    def exit_with_parent():
        # 親（core.py）は stdin をパイプでつないでいる。親がどう終わってもパイプが閉じて EOF になるので、
        # 孤児としてコマンドを受け続けない（Windows は親が死んでも getppid が変わらないためこの方式）
        sys.stdin.read()
        kill_jobs()
        os._exit(0)

    atexit.register(kill_jobs)
    threading.Thread(target=exit_with_parent, daemon=True).start()
    uvicorn.run(asgi(), host="127.0.0.1", port=PORT, log_level="warning")
