"""
Code Execution Sandbox Service for Progeni Atlas.
Handles candidate code execution, AST security validation, test harness injection,
and isolated execution via Judge0 CE or local sandboxed processes.
"""

import os
import re
import sys
import ast
import json
import time
import uuid
import logging
import tempfile
import subprocess
import shutil
import traceback
from flask import jsonify

logger = logging.getLogger("progeni_atlas.services.code_execution")


def _is_production_env() -> bool:
    """Return True when running in production environment."""
    app_env = (os.environ.get("APP_ENV") or os.environ.get("FLASK_ENV") or "development").strip().lower()
    return app_env in ("production", "prod")


def _is_development_env() -> bool:
    """Host subprocess execution is allowed only in non-deployed environments.

    ``test`` is included because the unit suite exercises the fallback with
    ``APP_ENV=test`` (conftest) and has no real candidate traffic; production,
    staging and every other deployed environment stay blocked.
    """
    app_env = (os.environ.get("APP_ENV") or os.environ.get("FLASK_ENV") or "development").strip().lower()
    return app_env in ("development", "dev", "local", "test", "testing")


def _judge0_configured() -> bool:
    try:
        from sandbox import judge0_client as j0
        return bool(j0.configured())
    except Exception:
        return False


def _require_judge0_outside_development() -> None:
    """Fail startup outside development when no isolated sandbox is configured.

    Host subprocess execution is not a sandbox; a deployment without Judge0 must
    not boot and silently expose the application host to candidate code.
    """
    if _is_development_env():
        return
    if not _judge0_configured():
        raise RuntimeError(
            "JUDGE0_URL must point at a real isolated sandbox outside development; "
            "refusing to start with host code execution available."
        )


def ensure_sandbox_configured() -> None:
    """Enforce isolated Judge0 sandbox outside development/testing."""
    _require_judge0_outside_development()

try:
    import resource as _resource
except ImportError:
    _resource = None

from core.db import get_mongo_db
from core.security import _authenticate_request, resolve_user
from core.http_utils import generic_500


def _posix_preexec() -> None:
    """Best-effort POSIX resource-limit preexec for the candidate sandbox."""
    if _resource is None:
        return

    def _set(limit, soft, hard):
        try:
            _resource.setrlimit(limit, (soft, hard))
        except Exception:
            pass

    _set(_resource.RLIMIT_AS if hasattr(_resource, "RLIMIT_AS") else _resource.RLIMIT_VMEM,
         2 * 1024 * 1024 * 1024, 2 * 1024 * 1024 * 1024)
    _set(_resource.RLIMIT_CPU, 4, 4)
    _set(_resource.RLIMIT_NOFILE, 64, 64)
    _set(_resource.RLIMIT_FSIZE, 10 * 1024 * 1024, 10 * 1024 * 1024)
    try:
        os.setsid()
    except Exception:
        pass


_POSIX_PREEXEC = _posix_preexec if os.name == "posix" else None


def _get_sandboxed_env(tmpdir: str) -> dict:
    """
    Construct a strictly isolated, leak-proof execution environment.
    Strips all sensitive host environment variables (JWT_SECRET, MONGO_URI, API keys, etc.)
    so untrusted candidate code cannot leak secrets or read infrastructure configuration.
    """
    safe_path = os.environ.get("PATH", "")
    safe_system_root = os.environ.get("SYSTEMROOT", "C:\\Windows")
    safe_comspec = os.environ.get("COMSPEC", "C:\\Windows\\system32\\cmd.exe")
    safe_windir = os.environ.get("WINDIR", "C:\\Windows")

    return {
        "PATH": safe_path,
        "SYSTEMROOT": safe_system_root,
        "COMSPEC": safe_comspec,
        "WINDIR": safe_windir,
        "TEMP": tmpdir,
        "TMP": tmpdir,
        "PYTHONPATH": "",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONUNBUFFERED": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "NODE_ENV": "sandbox",
    }


def _build_marked_exec_code(code: str, problem: dict, language: str):
    """Append the randomized test harness with per-run markers.

    The marker makes ``[PASSED]`` unforgeable — candidate code cannot guess
    the uuid prefix, so only the real harness can print markers. Returns
    ``(exec_code, marker)``.
    """
    is_python = language.startswith("python") or language in ("py", "python3")
    harness_key = "python" if is_python else "javascript"
    test_harness = (problem.get("testHarness") or {}).get(harness_key, "")
    marker = uuid.uuid4().hex[:12]
    # Always append: a candidate pasting the (visible) harness must not be able
    # to suppress the marked copy that actually decides pass/fail.
    if test_harness:
        marked_harness = re.sub(r"\bPASSED\b", f"{marker}_PASS", test_harness)
        marked_harness = re.sub(r"\bFAILED\b", f"{marker}_FAIL", marked_harness)
        exec_code = f"{code}\n\n# --- Test Verification Harness ---\n{marked_harness}"
    else:
        exec_code = code
    return exec_code, marker


MAX_CODE_CHARS = 100_000
MAX_STDIN_CHARS = 65_536


def validate_code_security(code: str, language: str) -> tuple[bool, str | None]:
    """Validate submitted candidate code against dangerous operations before execution."""
    if not isinstance(code, str):
        code = "" if code is None else str(code)
    clean_code = re.sub(r"/\*[\s\S]*?\*/|//.*", "", code)
    lang = str(language or "").lower().strip()

    if lang in ("python", "py", "python3"):
        py_forbidden_modules = {
            "os", "sys", "subprocess", "socket", "urllib", "requests", "http",
            "shutil", "pathlib", "ctypes", "multiprocessing", "threading",
            "importlib", "builtins", "__builtin__", "signal", "pty", "commands",
            "posix", "nt", "winreg", "pickle", "shelve", "marshal", "venv",
        }
        py_forbidden_builtins = {
            "eval", "exec", "compile", "__import__", "open", "breakpoint",
            "memoryview", "globals", "locals",
        }

        try:
            tree = ast.parse(code)
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        top_mod = alias.name.split(".")[0]
                        if top_mod in py_forbidden_modules:
                            return False, f"Importing module '{alias.name}' is restricted in the interview sandbox."
                elif isinstance(node, ast.ImportFrom):
                    if node.module:
                        top_mod = node.module.split(".")[0]
                        if top_mod in py_forbidden_modules:
                            return False, f"Importing from module '{node.module}' is restricted in the interview sandbox."
                elif isinstance(node, ast.Call):
                    if isinstance(node.func, ast.Name) and node.func.id in py_forbidden_builtins:
                        return False, f"Calling built-in function '{node.func.id}()' is restricted in the interview sandbox."
                elif isinstance(node, ast.Attribute) and node.attr.startswith("__") and node.attr.endswith("__"):
                    if node.attr in ("__subclasses__", "__bases__", "__class__", "__globals__", "__builtins__", "__import__"):
                        return False, f"Dunder attribute '{node.attr}' traversal is restricted in the interview sandbox."
        except SyntaxError:
            pass

    elif lang in ("javascript", "typescript", "js", "ts"):
        js_forbidden = re.compile(
            r"\b(process|child_process|fs|require|eval|Function|global|globalThis|__dirname|__filename|import\s*\(|fetch|XMLHttpRequest|WebSocket|Worker)\b",
            re.IGNORECASE
        )
        match = js_forbidden.search(clean_code)
        if match:
            return False, f"Operation '{match.group(0)}' is restricted in the JavaScript interview sandbox."

    elif lang in ("cpp", "c++", "c"):
        cpp_forbidden = re.compile(
            r"(#\s*include\s*[<\"].*(fstream|filesystem|sys/|windows\.h|unistd\.h|cstdlib|winsock|pthread|stdio\.h|cstdio|fcntl\.h).*?[>\"]|\b(system|popen|fork|exec[lvp]*|socket|connect|remove|rename|fopen|freopen|tmpfile|getenv|putenv|setenv|kill|signal|syscall|__asm__|asm|WinExec|CreateProcess[AW]?|ShellExecute[AW]?|URLDownloadToFile[AW]?|LoadLibrary[AW]?|GetProcAddress)\b)",
            re.IGNORECASE
        )
        match = cpp_forbidden.search(clean_code)
        if match:
            return False, f"System header or call '{match.group(0)}' is restricted in the C++ interview sandbox."

    elif lang in ("java",):
        java_forbidden = re.compile(
            r"\b(java\.io\.(File|RandomAccessFile)|java\.nio\.file|java\.lang\.(Process|Runtime|ProcessBuilder|ClassLoader|System\.exit)|java\.net)\b"
        )
        match = java_forbidden.search(clean_code)
        if match:
            return False, f"System class '{match.group(0)}' is restricted in the Java interview sandbox."

    return True, None


def execute_sandbox_code(session_id: str, request_obj, problem_resolver_fn) -> tuple:
    """Execute candidate code submission in real isolated sandbox (Judge0 or containerized fallback)."""
    ensure_sandbox_configured()
    try:
        raw_json = request_obj.get_json(silent=True)
        data = raw_json if isinstance(raw_json, dict) else {}

        raw_code = data.get("code")
        code = raw_code.strip() if isinstance(raw_code, str) else ("" if raw_code is None else str(raw_code).strip())

        raw_lang = data.get("language")
        language = (raw_lang if isinstance(raw_lang, str) else str(raw_lang or "python")).strip().lower() or "python"

        raw_stdin = data.get("custom_input")
        if raw_stdin is None:
            raw_stdin = data.get("stdin")
        if raw_stdin is None:
            custom_input = ""
        elif isinstance(raw_stdin, str):
            custom_input = raw_stdin
        elif isinstance(raw_stdin, (dict, list)):
            custom_input = json.dumps(raw_stdin)
        else:
            custom_input = str(raw_stdin)

        raw_mode = data.get("mode")
        if isinstance(raw_mode, str) and raw_mode.strip():
            run_mode = raw_mode.strip().lower()
        else:
            run_mode = "custom" if custom_input else "default"

        if not code:
            return jsonify({
                "success": False,
                "stdout": "Please enter some code to execute.",
                "stderr": "",
                "executionTimeMs": 0,
                "passedCount": 0,
                "totalCount": 0,
                "status": "Empty Code"
            }), 200

        if len(code) > MAX_CODE_CHARS:
            return jsonify({
                "success": False,
                "stdout": "",
                "stderr": f"Code exceeds maximum allowed length ({MAX_CODE_CHARS} characters).",
                "executionTimeMs": 0,
                "passedCount": 0,
                "totalCount": 0,
                "status": "Input Limit Exceeded",
            }), 200

        if len(custom_input) > MAX_STDIN_CHARS:
            return jsonify({
                "success": False,
                "stdout": "",
                "stderr": f"Custom input exceeds maximum allowed length ({MAX_STDIN_CHARS} characters).",
                "executionTimeMs": 0,
                "passedCount": 0,
                "totalCount": 0,
                "status": "Input Limit Exceeded",
            }), 200

        db = get_mongo_db()
        session_meta = None
        if db is not None:
            session_meta = db.interview_sessions.find_one({"$or": [{"id": session_id}, {"_id": session_id}, {"session_id": session_id}]})

        if not session_meta:
            return jsonify({"success": False, "error": "Active interview session required to execute code"}), 404

        # Enforce authentication & fresh-DB session ownership / org-scoped verification
        claims, _ = _authenticate_request()
        if not claims or not claims.get("sub"):
            return jsonify({"success": False, "error": "Authentication required to execute code"}), 401

        caller_id = str(claims.get("sub"))
        fresh_user = resolve_user(caller_id) or {}
        caller_role = str(fresh_user.get("role") or "").lower()
        if caller_role != "super_admin":
            cand_id = str(session_meta.get("candidate_id") or session_meta.get("userId") or "")
            rec_id = str(session_meta.get("recruiter_id") or "")
            cand_em = str(session_meta.get("candidate_email") or "").lower()
            caller_em = str(fresh_user.get("email") or claims.get("email") or "").lower()
            caller_org = str(fresh_user.get("org_id") or fresh_user.get("orgId") or "").strip()
            sess_org = str(session_meta.get("org_id") or session_meta.get("orgId") or "").strip()
            is_org_staff = (
                caller_role in ("admin", "org_admin", "recruiter", "hr")
                and caller_org
                and sess_org
                and caller_org == sess_org
            )
            if not is_org_staff and caller_id != rec_id:
                if cand_id and cand_id != caller_id and cand_em != caller_em:
                    return jsonify({"success": False, "error": "Unauthorized: Session does not belong to your account"}), 403

        # Validate code security
        is_safe, sec_error = validate_code_security(code, language)
        if not is_safe:
            return jsonify({
                "success": False,
                "stdout": "",
                "stderr": f"Security restriction: {sec_error}",
                "executionTimeMs": 0,
                "passedCount": 0,
                "totalCount": 1,
                "status": "Security Restriction"
            }), 200

        problem = problem_resolver_fn(session_id, session_meta, request_obj)
        start_time = time.perf_counter()

        # --- Judge0 CE isolated sandbox (production path) ------------------
        try:
            from sandbox import judge0_client as j0
        except Exception:
            j0 = None

        judge0_active = bool(j0 is not None and j0.configured())
        if judge0_active:
            lang_id = j0.language_id_for(language)
            if lang_id:
                if run_mode == "custom":
                    exec_code = code
                    marker = "CUSTOM_RUN"
                else:
                    exec_code, marker = _build_marked_exec_code(code, problem, language)
                try:
                    result = j0.execute(
                        source_code=exec_code,
                        language_id=lang_id,
                        stdin=custom_input,
                        cpu_time_limit_s=5,
                        memory_limit_kb=262144,
                        wall_time_limit_s=10,
                    )
                except Exception as j0_err:
                    print(f"[CodeRun] Judge0 execution failed: {j0_err}")
                    return jsonify({
                        "success": False,
                        "stdout": "",
                        "stderr": "Sandbox execution unavailable — please retry.",
                        "executionTimeMs": int((time.perf_counter() - start_time) * 1000),
                        "passedCount": 0,
                        "totalCount": 1,
                        "status": "Sandbox Unavailable",
                        "sandbox": "judge0",
                        "sandboxMode": "judge0",
                    }), 200

                elapsed_ms = int((time.perf_counter() - start_time) * 1000)
                stdout = (result.stdout or "")[:25000]
                stderr = (result.stderr or "")[:25000]
                if not stderr and result.status_id == j0.STATUS_COMPILATION_ERROR:
                    raw_res = getattr(result, "raw", None)
                    if isinstance(raw_res, dict):
                        raw_compile = raw_res.get("compile_output") or raw_res.get("message") or ""
                        if raw_compile and hasattr(j0, "_b64decode_text"):
                            stderr = j0._b64decode_text(raw_compile)[:25000]
                        elif raw_compile:
                            stderr = str(raw_compile)[:25000]
                    if not stderr:
                        stderr = "Compilation Error"
                pass_marker = f"{marker}_PASS"
                fail_marker = f"{marker}_FAIL"
                passed_count = stdout.count(pass_marker)
                failed_count = stdout.count(fail_marker)
                harness_ran = bool(passed_count or failed_count)

                if result.status_id == j0.STATUS_COMPILATION_ERROR:
                    status = "Compilation Error"
                    ok, total_count, pass_count = False, 1, 0
                elif result.status_id == j0.STATUS_TIME_LIMIT:
                    status = "Time Limit Exceeded"
                    ok, total_count, pass_count = False, 1, 0
                elif run_mode == "custom":
                    ok = (result.status_id == j0.STATUS_ACCEPTED)
                    status = "Custom Run Passed" if ok else "Runtime Error"
                    total_count, pass_count = 1, (1 if ok else 0)
                elif harness_ran:
                    total_count = passed_count + failed_count
                    if failed_count == 0 and result.status_id == j0.STATUS_ACCEPTED:
                        status, ok, pass_count = "Accepted", True, passed_count
                    else:
                        status, ok, pass_count = "Wrong Answer", False, passed_count
                elif result.status_id == j0.STATUS_ACCEPTED:
                    # Exit 0 without a single harness marker means the tests
                    # never ran (early exit, pasted harness, broken harness).
                    status, ok, total_count, pass_count = "NO_TESTS_RAN", False, 0, 0
                else:
                    status, ok, total_count, pass_count = "Runtime Error", False, 1, 0
                return jsonify({
                    "success": ok,
                    "stdout": stdout,
                    "stderr": stderr,
                    "executionTimeMs": elapsed_ms,
                    "time": f"{elapsed_ms / 1000.0:.2f}s",
                    "passedCount": pass_count,
                    "totalCount": total_count,
                    "status": status,
                    "sandbox": "judge0",
                    "sandboxMode": "judge0",
                    "mode": run_mode,
                    "customInput": custom_input if run_mode == "custom" else None,
                }), 200

        # Subprocess execution is a development-only convenience: it is not a
        # sandbox (no namespaces, no network isolation, no seccomp). Every other
        # environment must use Judge0 or fail closed.
        if not _is_development_env():
            return jsonify({
                "success": False,
                "stdout": "",
                "stderr": "Isolated Judge0 code sandbox is required outside development (host subprocess fallback disabled).",
                "executionTimeMs": 0,
                "passedCount": 0,
                "totalCount": 1,
                "status": "Sandbox Unavailable",
                "sandboxMode": "blocked",
            }), 503
        if language in ("python", "py", "python3"):
            if run_mode == "custom":
                exec_code = code
                marker = "CUSTOM_RUN"
            else:
                exec_code, marker = _build_marked_exec_code(code, problem, language)

            python_bin = sys.executable or shutil.which("python3") or shutil.which("python") or "python"
            with tempfile.TemporaryDirectory() as tmpdir:
                script_path = os.path.join(tmpdir, "solution.py")
                with open(script_path, "w", encoding="utf-8") as f:
                    f.write(exec_code)

                safe_env = _get_sandboxed_env(tmpdir)
                try:
                    proc = subprocess.run(
                        [python_bin, script_path],
                        input=custom_input,
                        capture_output=True,
                        preexec_fn=_POSIX_PREEXEC,
                        text=True,
                        timeout=5,
                        cwd=tmpdir,
                        env=safe_env,
                    )
                    elapsed_ms = round((time.perf_counter() - start_time) * 1000)
                    stdout = (proc.stdout or "")[:25000]
                    stderr = (proc.stderr or "")[:25000]

                    if run_mode == "custom":
                        success = (proc.returncode == 0)
                        status = "Custom Run Passed" if success else "Runtime Error"
                        passed_count = 1 if success else 0
                        total_count = 1
                    else:
                        pass_marker = f"{marker}_PASS"
                        fail_marker = f"{marker}_FAIL"
                        passed_count = stdout.count(pass_marker)
                        failed_count = stdout.count(fail_marker)

                        if passed_count > 0 or failed_count > 0:
                            total_count = passed_count + failed_count
                            success = (failed_count == 0 and proc.returncode == 0)
                            status = "Accepted" if success else "Wrong Answer"
                        else:
                            # No harness markers: never report a test pass.
                            success = False
                            passed_count = 0
                            total_count = 0
                            status = "NO_TESTS_RAN"

                    return jsonify({
                        "success": success,
                        "stdout": stdout,
                        "stderr": stderr,
                        "executionTimeMs": elapsed_ms,
                        "time": f"{elapsed_ms / 1000.0:.2f}s",
                        "passedCount": passed_count,
                        "totalCount": total_count,
                        "status": status,
                        "sandboxMode": "host_subprocess",
                        "mode": run_mode,
                        "customInput": custom_input if run_mode == "custom" else None,
                    }), 200
                except subprocess.TimeoutExpired:
                    return jsonify({
                        "success": False,
                        "stdout": "",
                        "stderr": "Execution Timeout: Program ran longer than 5.0 seconds.",
                        "executionTimeMs": 5000,
                        "time": "5.00s",
                        "passedCount": 0,
                        "totalCount": 1,
                        "status": "Time Limit Exceeded",
                        "sandboxMode": "host_subprocess",
                    }), 200

        elif language in ("javascript", "typescript", "js", "ts"):
            node_bin = shutil.which("node")
            if not node_bin:
                return jsonify({
                    "success": False,
                    "stdout": "",
                    "stderr": "Node.js runtime is not configured in this host environment. Please test your algorithm in Python.",
                    "executionTimeMs": 0,
                    "passedCount": 0,
                    "totalCount": 0,
                    "status": "Runtime Unavailable",
                    "sandboxMode": "host_subprocess",
                }), 200

            if run_mode == "custom":
                exec_code = code
                marker = "CUSTOM_RUN"
            else:
                exec_code, marker = _build_marked_exec_code(code, problem, language)
            with tempfile.TemporaryDirectory() as tmpdir:
                script_path = os.path.join(tmpdir, "solution.js")
                with open(script_path, "w", encoding="utf-8") as f:
                    f.write(exec_code)

                safe_env = _get_sandboxed_env(tmpdir)
                try:
                    proc = subprocess.run(
                        [node_bin, script_path],
                        input=custom_input,
                        capture_output=True,
                        preexec_fn=_POSIX_PREEXEC,
                        text=True,
                        timeout=5,
                        cwd=tmpdir,
                        env=safe_env,
                    )
                    elapsed_ms = round((time.perf_counter() - start_time) * 1000)
                    stdout = (proc.stdout or "")[:25000]
                    stderr = (proc.stderr or "")[:25000]

                    if run_mode == "custom":
                        success = (proc.returncode == 0)
                        status = "Custom Run Passed" if success else "Runtime Error"
                        passed_count = 1 if success else 0
                        total_count = 1
                    else:
                        pass_marker = f"{marker}_PASS"
                        fail_marker = f"{marker}_FAIL"
                        passed_count = stdout.count(pass_marker)
                        failed_count = stdout.count(fail_marker)

                        if passed_count > 0 or failed_count > 0:
                            total_count = passed_count + failed_count
                            success = (failed_count == 0 and proc.returncode == 0)
                            status = "Accepted" if success else "Wrong Answer"
                        else:
                            # No harness markers: never report a test pass.
                            success = False
                            passed_count = 0
                            total_count = 0
                            status = "NO_TESTS_RAN"

                    return jsonify({
                        "success": success,
                        "stdout": stdout,
                        "stderr": stderr,
                        "executionTimeMs": elapsed_ms,
                        "time": f"{elapsed_ms / 1000.0:.2f}s",
                        "passedCount": passed_count,
                        "totalCount": total_count,
                        "status": status,
                        "sandboxMode": "host_subprocess",
                        "mode": run_mode,
                        "customInput": custom_input if run_mode == "custom" else None,
                    }), 200
                except subprocess.TimeoutExpired:
                    return jsonify({
                        "success": False,
                        "stdout": "",
                        "stderr": "Execution Timeout: JavaScript program ran longer than 5.0 seconds.",
                        "executionTimeMs": 5000,
                        "time": "5.00s",
                        "passedCount": 0,
                        "totalCount": 1,
                        "status": "Time Limit Exceeded",
                        "sandboxMode": "host_subprocess",
                    }), 200

        elif language in ("cpp", "c++", "c"):
            gpp_bin = shutil.which("g++") or shutil.which("clang++")
            if not gpp_bin:
                return jsonify({
                    "success": False,
                    "stdout": "",
                    "stderr": "C++ compiler (g++/clang++) is not configured in this host environment. Please test your algorithm in Python or TypeScript/JavaScript.",
                    "executionTimeMs": 0,
                    "passedCount": 0,
                    "totalCount": 0,
                    "status": "Compiler Unavailable",
                    "sandboxMode": "host_subprocess",
                }), 200

            with tempfile.TemporaryDirectory() as tmpdir:
                src_path = os.path.join(tmpdir, "solution.cpp")
                out_path = os.path.join(tmpdir, "solution.exe" if os.name == "nt" else "solution")
                with open(src_path, "w", encoding="utf-8") as f:
                    f.write(code)

                safe_env = _get_sandboxed_env(tmpdir)
                try:
                    compile_proc = subprocess.run(
                        [gpp_bin, "-O2", "-std=c++17", src_path, "-o", out_path],
                        capture_output=True,
                        preexec_fn=_POSIX_PREEXEC,
                        text=True,
                        timeout=8,
                        cwd=tmpdir,
                        env=safe_env,
                    )
                    if compile_proc.returncode != 0:
                        return jsonify({
                            "success": False,
                            "stdout": "",
                            "stderr": (compile_proc.stderr or "")[:10000] or (compile_proc.stdout or "")[:10000] or "Compilation failed",
                            "executionTimeMs": 0,
                            "passedCount": 0,
                            "totalCount": 1,
                            "status": "Compilation Error",
                            "sandboxMode": "host_subprocess",
                        }), 200

                    run_proc = subprocess.run(
                        [out_path],
                        input=custom_input,
                        capture_output=True,
                        preexec_fn=_POSIX_PREEXEC,
                        text=True,
                        timeout=5,
                        cwd=tmpdir,
                        env=safe_env,
                    )
                    elapsed_ms = round((time.perf_counter() - start_time) * 1000)
                    stdout = (run_proc.stdout or "")[:25000]
                    stderr = (run_proc.stderr or "")[:25000]
                    success = (run_proc.returncode == 0)
                    cpp_status = ("Custom Run Passed" if run_mode == "custom" else "Compiled & Runs") if success else "Runtime Error"
                    return jsonify({
                        "success": success,
                        "stdout": stdout,
                        "stderr": stderr,
                        "executionTimeMs": elapsed_ms,
                        "time": f"{elapsed_ms / 1000.0:.2f}s",
                        "passedCount": 1 if success else 0,
                        "totalCount": 1,
                        "status": cpp_status,
                        "sandboxMode": "host_subprocess",
                        "mode": run_mode,
                        "customInput": custom_input if run_mode == "custom" else None,
                    }), 200
                except subprocess.TimeoutExpired:
                    return jsonify({
                        "success": False,
                        "stdout": "",
                        "stderr": "Execution Timeout: C++ program ran longer than 5.0 seconds.",
                        "executionTimeMs": 5000,
                        "time": "5.00s",
                        "passedCount": 0,
                        "totalCount": 1,
                        "status": "Time Limit Exceeded",
                        "sandboxMode": "host_subprocess",
                    }), 200

        elif language in ("java",):
            javac_bin = shutil.which("javac")
            java_bin = shutil.which("java")
            if not javac_bin or not java_bin:
                return jsonify({
                    "success": False,
                    "stdout": "",
                    "stderr": "Java Development Kit (javac/java) is not configured in this host environment. Please test your algorithm in Python or TypeScript/JavaScript.",
                    "executionTimeMs": 0,
                    "passedCount": 0,
                    "totalCount": 0,
                    "status": "Compiler Unavailable",
                    "sandboxMode": "host_subprocess",
                }), 200

            with tempfile.TemporaryDirectory() as tmpdir:
                src_path = os.path.join(tmpdir, "Solution.java")
                with open(src_path, "w", encoding="utf-8") as f:
                    f.write(code)

                safe_env = _get_sandboxed_env(tmpdir)
                try:
                    compile_proc = subprocess.run(
                        [javac_bin, src_path],
                        capture_output=True,
                        preexec_fn=_POSIX_PREEXEC,
                        text=True,
                        timeout=8,
                        cwd=tmpdir,
                        env=safe_env,
                    )
                    if compile_proc.returncode != 0:
                        return jsonify({
                            "success": False,
                            "stdout": "",
                            "stderr": (compile_proc.stderr or "")[:10000] or (compile_proc.stdout or "")[:10000] or "Compilation failed",
                            "executionTimeMs": 0,
                            "passedCount": 0,
                            "totalCount": 1,
                            "status": "Compilation Error",
                            "sandboxMode": "host_subprocess",
                        }), 200

                    run_proc = subprocess.run(
                        [java_bin, "-cp", tmpdir, "Solution"],
                        input=custom_input,
                        capture_output=True,
                        preexec_fn=_POSIX_PREEXEC,
                        text=True,
                        timeout=5,
                        cwd=tmpdir,
                        env=safe_env,
                    )
                    elapsed_ms = round((time.perf_counter() - start_time) * 1000)
                    stdout = (run_proc.stdout or "")[:25000]
                    stderr = (run_proc.stderr or "")[:25000]
                    success = (run_proc.returncode == 0)
                    java_status = ("Custom Run Passed" if run_mode == "custom" else "Compiled & Runs") if success else "Runtime Error"
                    return jsonify({
                        "success": success,
                        "stdout": stdout,
                        "stderr": stderr,
                        "executionTimeMs": elapsed_ms,
                        "time": f"{elapsed_ms / 1000.0:.2f}s",
                        "passedCount": 1 if success else 0,
                        "totalCount": 1,
                        "status": java_status,
                        "sandboxMode": "host_subprocess",
                        "mode": run_mode,
                        "customInput": custom_input if run_mode == "custom" else None,
                    }), 200
                except subprocess.TimeoutExpired:
                    return jsonify({
                        "success": False,
                        "stdout": "",
                        "stderr": "Execution Timeout: Java program ran longer than 5.0 seconds.",
                        "executionTimeMs": 5000,
                        "time": "5.00s",
                        "passedCount": 0,
                        "totalCount": 1,
                        "status": "Time Limit Exceeded",
                        "sandboxMode": "host_subprocess",
                    }), 200

        else:
            return jsonify({
                "success": False,
                "stdout": "",
                "stderr": f"Direct execution for '{language}' is not enabled in this sandbox container. Please test your algorithm in Python or TypeScript/JavaScript.",
                "executionTimeMs": 0,
                "passedCount": 0,
                "totalCount": 0,
                "status": "Unsupported Language",
                "sandboxMode": "host_subprocess",
            }), 200

    except Exception as e:
        traceback.print_exc()
        return jsonify({
            "success": False,
            "error": generic_500(e),
            "stdout": "",
            "stderr": "Execution service error. Please retry.",
        }), 500
