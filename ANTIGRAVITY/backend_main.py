"""
ANTIGRAVITY AI CODE ENVIRONMENT - BACKEND SERVER
With robust creation block parser and file creation
"""

import os
import sys
import json
import re
import subprocess
from flask import Flask, render_template, request, jsonify, Response, stream_with_context
from flask_cors import CORS
from indexer import CodeIndexer
from patch_engine import PatchEngine
from llm_provider import DeepSeekSeleniumProvider

app = Flask(__name__, template_folder='templates', static_folder='static')
CORS(app)

WORKSPACE_PATH = os.path.abspath(os.path.dirname(__file__))
indexer = CodeIndexer(WORKSPACE_PATH)
patch_engine = PatchEngine(WORKSPACE_PATH)

CONFIG_PATH = os.path.join(WORKSPACE_PATH, ".antigravity", "config.json")
os.makedirs(os.path.dirname(CONFIG_PATH), exist_ok=True)

deepseek_provider = None

CREATION_START_RE = re.compile(r"^\s*([A-Za-z0-9_.+-]+)(?:\s+(?:file|filename|path)\s*=\s*([^\s`{]+))?\s*\{\{\s*$", re.IGNORECASE)
CREATION_END_RE = re.compile(r"^\s*\}\}([A-Za-z0-9_.+-]+)\.end\s*$", re.IGNORECASE)
PATCH_START_RE = re.compile(r"^\s*SEARCH>>:\s*$", re.IGNORECASE)
PATCH_END_RE = re.compile(r"^\s*REPLACE>>:\s*$", re.IGNORECASE)

LANGUAGE_EXTENSIONS = {
    "abap": ".abap",
    "bash": ".sh",
    "bat": ".bat",
    "batch": ".bat",
    "c": ".c",
    "c#": ".cs",
    "c++": ".cpp",
    "clojure": ".clj",
    "cmd": ".cmd",
    "coffee": ".coffee",
    "coffeescript": ".coffee",
    "cpp": ".cpp",
    "cs": ".cs",
    "csharp": ".cs",
    "css": ".css",
    "dart": ".dart",
    "dockerfile": ".dockerfile",
    "elixir": ".ex",
    "erl": ".erl",
    "erlang": ".erl",
    "go": ".go",
    "graphql": ".graphql",
    "groovy": ".groovy",
    "hcl": ".tf",
    "html": ".html",
    "ini": ".ini",
    "java": ".java",
    "javascript": ".js",
    "js": ".js",
    "json": ".json",
    "jsx": ".jsx",
    "kotlin": ".kt",
    "kt": ".kt",
    "less": ".less",
    "lua": ".lua",
    "markdown": ".md",
    "md": ".md",
    "objective-c": ".m",
    "perl": ".pl",
    "php": ".php",
    "powershell": ".ps1",
    "ps1": ".ps1",
    "py": ".py",
    "python": ".py",
    "r": ".r",
    "rb": ".rb",
    "ruby": ".rb",
    "rust": ".rs",
    "sass": ".sass",
    "scala": ".scala",
    "scss": ".scss",
    "sh": ".sh",
    "shell": ".sh",
    "sql": ".sql",
    "swift": ".swift",
    "terraform": ".tf",
    "toml": ".toml",
    "ts": ".ts",
    "tsx": ".tsx",
    "typescript": ".ts",
    "vue": ".vue",
    "xml": ".xml",
    "yaml": ".yaml",
    "yml": ".yml",
}


def language_to_extension(language: str) -> str:
    return LANGUAGE_EXTENSIONS.get((language or "").strip().lower(), ".txt")


def unique_workspace_path(base_dir: str, filename: str) -> str:
    candidate = os.path.join(base_dir, filename)
    if not os.path.exists(candidate):
        return candidate

    stem, ext = os.path.splitext(filename)
    counter = 2
    while True:
        next_candidate = os.path.join(base_dir, f"{stem}_{counter}{ext}")
        if not os.path.exists(next_candidate):
            return next_candidate
        counter += 1


def normalize_workspace_rel_path(rel_path: str) -> str:
    cleaned = (rel_path or "").replace("\\", "/").strip()
    cleaned = re.sub(r"/+", "/", cleaned)
    return cleaned.lstrip("/")


def resolve_unique_workspace_rel_path(workspace_path: str, rel_path: str) -> tuple[str, str]:
    rel_path = normalize_workspace_rel_path(rel_path)
    abs_path = os.path.join(workspace_path, *rel_path.split("/")) if rel_path else workspace_path
    if not rel_path or not os.path.exists(abs_path):
        return rel_path, abs_path

    directory = os.path.dirname(rel_path)
    filename = os.path.basename(rel_path)
    stem, ext = os.path.splitext(filename)
    counter = 1
    while True:
        candidate_name = f"{stem}_{counter}{ext}"
        candidate_rel_path = f"{directory}/{candidate_name}" if directory else candidate_name
        candidate_abs_path = os.path.join(workspace_path, *candidate_rel_path.split("/"))
        if not os.path.exists(candidate_abs_path):
            return candidate_rel_path, candidate_abs_path
        counter += 1


def resolve_patch_target_path(file_hint: str, active_file: str = "") -> str:
    return normalize_workspace_rel_path(file_hint or active_file)


def normalize_ai_code(code: str) -> str:
    return (code or "").replace("\r\n", "\n").replace("\r", "\n").strip("\n")


def strip_inline_creation_end(line: str, expected_language: str = "") -> tuple[str, bool]:
    language_part = re.escape(expected_language) if expected_language else r"[A-Za-z0-9_.+-]+"
    match = re.search(r"\}\}\s*" + language_part + r"\.end\b", line, re.IGNORECASE)
    if not match:
        return line, False
    return line[:match.start()], True


def summarize_open_file(rel_path: str) -> str:
    abs_path = os.path.join(WORKSPACE_PATH, rel_path)
    if not os.path.exists(abs_path) or os.path.isdir(abs_path):
        return f"Current open file: {rel_path} (missing)"

    try:
        with open(abs_path, "r", encoding="utf-8", errors="ignore") as f:
            content = f.read()
    except Exception:
        return f"Current open file: {rel_path} (unreadable)"

    lines = content.splitlines()
    size = os.path.getsize(abs_path)
    ext = os.path.splitext(rel_path)[1].lstrip(".").lower() or "text"
    symbols = []

    for pattern in [
        r"^\s*class\s+([A-Za-z_][A-Za-z0-9_]*)",
        r"^\s*def\s+([A-Za-z_][A-Za-z0-9_]*)",
        r"^\s*(?:function|const|let|var)\s+([A-Za-z_][A-Za-z0-9_]*)",
        r"^\s*import\s+([A-Za-z0-9_,\s{}*]+)",
        r"^\s*from\s+([A-Za-z0-9_.]+)\s+import\s+(.+)",
    ]:
        for match in re.findall(pattern, content, re.MULTILINE):
            if isinstance(match, tuple):
                item = " ".join(part.strip() for part in match if part.strip())
            else:
                item = str(match).strip()
            if item and item not in symbols:
                symbols.append(item)
            if len(symbols) >= 6:
                break
        if len(symbols) >= 6:
            break

    summary_lines = [
        f"Current open file: {rel_path}",
        f"Type: {ext}",
        f"Size: {size} bytes",
        f"Lines: {len(lines)}",
    ]
    if symbols:
        summary_lines.append("Symbols: " + ", ".join(symbols[:6]))
    return "\n".join(summary_lines)


def read_workspace_text(rel_path: str, max_chars: int = 12000, max_lines: int = 260) -> str:
    rel_path = normalize_workspace_rel_path(rel_path)
    abs_path = os.path.join(WORKSPACE_PATH, rel_path)
    if not rel_path or not os.path.exists(abs_path) or os.path.isdir(abs_path):
        return ""
    try:
        with open(abs_path, "r", encoding="utf-8", errors="ignore") as f:
            content = f.read().replace("\r\n", "\n").replace("\r", "\n")
    except Exception:
        return ""

    lines = content.split("\n")
    if len(lines) <= max_lines and len(content) <= max_chars:
        return content

    head_lines = max_lines // 2
    tail_lines = max_lines - head_lines
    excerpt_lines = lines[:head_lines] + ["", f"... TRUNCATED {max(0, len(lines) - max_lines)} LINES ...", ""] + lines[-tail_lines:]
    excerpt = "\n".join(excerpt_lines)
    if len(excerpt) > max_chars:
        excerpt = excerpt[:max_chars].rstrip() + "\n... TRUNCATED ..."
    return excerpt


def extract_query_terms(user_msg: str) -> list[str]:
    stopwords = {
        "the", "and", "for", "with", "that", "this", "from", "into", "your", "have", "make", "makefile",
        "want", "able", "exactly", "like", "could", "should", "would", "there", "their", "more", "need",
        "files", "file", "edit", "create", "multiple", "coding", "code", "ai", "see"
    }
    raw_terms = re.findall(r"[A-Za-z_][A-Za-z0-9_./-]{1,}", (user_msg or "").lower())
    terms = []
    for term in raw_terms:
        cleaned = term.strip("./-")
        if len(cleaned) < 3 or cleaned in stopwords:
            continue
        if cleaned not in terms:
            terms.append(cleaned)
    return terms[:12]


def summarize_workspace_files(max_files: int = 120) -> str:
    file_paths = sorted(indexer.index_data.get("files", {}).keys())
    if not file_paths:
        return "Workspace files: none indexed"
    visible = file_paths[:max_files]
    lines = "\n".join(f"- {path}" for path in visible)
    if len(file_paths) > max_files:
        lines += f"\n- ... and {len(file_paths) - max_files} more files"
    return "Workspace files:\n" + lines


def choose_related_files(active_file: str, user_msg: str, max_files: int = 6) -> list[str]:
    related = []
    active_file = normalize_workspace_rel_path(active_file)
    all_files = list(indexer.index_data.get("files", {}).keys())
    dependencies = indexer.index_data.get("dependencies", {})

    def add(path: str):
        path = normalize_workspace_rel_path(path)
        if path and path in all_files and path not in related:
            related.append(path)

    if active_file:
        add(active_file)
        for dep in dependencies.get(active_file, [])[:3]:
            add(dep)
        for rel_path, deps in dependencies.items():
            if active_file in deps:
                add(rel_path)
                if len(related) >= max_files:
                    return related[:max_files]

    terms = extract_query_terms(user_msg)
    for term in terms:
        for path in all_files:
            if term in path.lower():
                add(path)
                if len(related) >= max_files:
                    return related[:max_files]
        for match in indexer.search_symbols(term)[:4]:
            add(match.get("file", ""))
            if len(related) >= max_files:
                return related[:max_files]

    return related[:max_files]


def build_workspace_context(active_file: str, user_msg: str) -> str:
    try:
        indexer.index_workspace()
    except Exception:
        pass

    sections = [summarize_workspace_files()]
    active_file = normalize_workspace_rel_path(active_file)

    if active_file:
        sections.append(summarize_open_file(active_file))
        active_content = read_workspace_text(active_file, max_chars=16000, max_lines=320)
        if active_content:
            sections.append(f"Active file content ({active_file}):\n```text\n{active_content}\n```")

    related_files = [path for path in choose_related_files(active_file, user_msg) if path != active_file]
    if related_files:
        related_sections = []
        for rel_path in related_files[:5]:
            snippet = read_workspace_text(rel_path, max_chars=3500, max_lines=120)
            if not snippet:
                continue
            related_sections.append(f"Related file: {rel_path}\n```text\n{snippet}\n```")
        if related_sections:
            sections.append("Related workspace context:\n" + "\n\n".join(related_sections))

    return "\n\n".join(section for section in sections if section).strip() or "Current open file: none"


class StreamingCreationWriter:
    def __init__(self, workspace_path, patch_engine):
        self.workspace_path = workspace_path
        self.patch_engine = patch_engine
        self.buffer = ""
        self.in_code = False
        self.current_lang = ""
        self.current_file = ""
        self.current_abs_path = ""
        self.handle = None
        self.created_files = []
        self.file_counter = 0
        self.current_is_patch = False

    def _parse_marker(self, line: str) -> tuple[str, str]:
        match = CREATION_START_RE.match(line.strip())
        if not match:
            return "", ""
        language = (match.group(1) or "").strip().lower()
        hint_path = (match.group(2) or "").strip()
        return language, hint_path

    def _is_end_marker(self, line: str, expected_lang: str) -> bool:
        _, found = strip_inline_creation_end(line.strip(), expected_lang)
        return found

    def _resolve_path(self, language: str, hint_path: str) -> tuple[str, str]:
        if hint_path:
            rel_path, abs_path = resolve_unique_workspace_rel_path(self.workspace_path, hint_path)
            os.makedirs(os.path.dirname(abs_path), exist_ok=True)
            return rel_path, abs_path

        self.file_counter += 1
        ext = language_to_extension(language)
        rel_path = f"generated_{self.file_counter}{ext}"
        abs_path = unique_workspace_path(self.workspace_path, rel_path)
        rel_path = os.path.relpath(abs_path, self.workspace_path).replace("\\", "/")
        return rel_path, abs_path

    def _open_file(self, language: str, hint_path: str):
        if self.handle:
            self.handle.close()
            self.handle = None

        self.current_lang = language
        self.current_file, self.current_abs_path = self._resolve_path(language, hint_path)
        if os.path.exists(self.current_abs_path):
            self.patch_engine.create_checkpoint(
                self.current_abs_path,
                description=f"AI created {os.path.basename(self.current_file)}",
            )
        os.makedirs(os.path.dirname(self.current_abs_path), exist_ok=True)
        self.handle = open(self.current_abs_path, "w", encoding="utf-8", newline="\n")
        self.created_files.append({
            "file_path": self.current_file,
            "language": self.current_lang or "text",
        })
        return {
            "event": "file_started",
            "file_path": self.current_file,
            "language": self.current_lang or "text",
        }

    def _close_file(self):
        if self.handle:
            self.handle.flush()
            self.handle.close()
            self.handle = None
            try:
                with open(self.current_abs_path, "r", encoding="utf-8", errors="ignore") as fin:
                    current_content = fin.read()
                cleaned_content = normalize_creation_code(self.current_file, current_content, self.current_lang)
                if cleaned_content != current_content:
                    with open(self.current_abs_path, "w", encoding="utf-8", newline="\n") as fout:
                        fout.write(cleaned_content)
            except Exception:
                pass
            return {
                "event": "file_saved",
                "file_path": self.current_file,
                "language": self.current_lang or "text",
                "open_preview": (self.current_lang or "").lower() == "html" or self.current_file.lower().endswith(".html"),
            }
        return None

    def _reset_state(self):
        self.in_code = False
        self.current_lang = ""
        self.current_file = ""
        self.current_abs_path = ""
        self.current_is_patch = False

    def feed(self, chunk: str) -> list[dict]:
        events: list[dict] = []
        if not chunk:
            return events

        self.buffer += chunk
        while "\n" in self.buffer:
            line, self.buffer = self.buffer.split("\n", 1)
            stripped = line.strip()

            if not self.in_code:
                if PATCH_START_RE.match(stripped):
                    self.current_is_patch = True
                    continue
                language, hint_path = self._parse_marker(line)
                if language:
                    if language == "diff":
                        self.current_is_patch = True
                        continue
                    self.in_code = True
                    events.append(self._open_file(language, hint_path))
                continue

            if self._is_end_marker(line, self.current_lang):
                prefix, _ = strip_inline_creation_end(line, self.current_lang)
                if prefix.rstrip() and self.handle:
                    self.handle.write(prefix.rstrip() + "\n")
                saved_event = self._close_file()
                if saved_event:
                    events.append(saved_event)
                self._reset_state()
                continue

            if self.handle:
                self.handle.write(line + "\n")

        return events

    def finish(self) -> list[dict]:
        events: list[dict] = []
        tail = self.buffer
        self.buffer = ""

        if self.in_code and tail:
            if self._is_end_marker(tail, self.current_lang):
                prefix, _ = strip_inline_creation_end(tail, self.current_lang)
                if prefix.rstrip() and self.handle:
                    self.handle.write(prefix.rstrip())
                    if not prefix.rstrip().endswith("\n"):
                        self.handle.write("\n")
                saved_event = self._close_file()
                if saved_event:
                    events.append(saved_event)
                self._reset_state()
                return events
            if self.handle:
                cleaned_tail = strip_creation_artifacts(self.current_file, tail, self.current_lang)
                self.handle.write(cleaned_tail)
                if cleaned_tail and not cleaned_tail.endswith("\n"):
                    self.handle.write("\n")
        elif not self.in_code and tail:
            language, hint_path = self._parse_marker(tail)
            if language and language != "diff":
                events.append(self._open_file(language, hint_path))

        saved_event = self._close_file()
        if saved_event:
            events.append(saved_event)
        self._reset_state()
        return events


def load_config():
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, 'r', encoding='utf-8') as f:
                return json.load(f)
        except:
            pass
    return {
        "email": "",
        "password": "",
        "deepthink": False,
        "search": False,
        "expert": True,
        "vision": False,
        "headless": False
    }


def save_config(cfg):
    with open(CONFIG_PATH, 'w', encoding='utf-8') as f:
        json.dump(cfg, f, indent=4)


# ==================== ROUTES ====================

@app.route('/')
def index():
    return render_template('index.html')


# ==================== FILE OPERATIONS ====================

@app.route('/api/files/tree', methods=['GET'])
def get_file_tree():
    indexer.index_workspace()
    ignore_dirs = {'.git', '__pycache__', 'node_modules', '.antigravity', 'venv', '.gemini', 'MODEL', '.chrome_profile'}

    def build_tree(path):
        name = os.path.basename(path)
        if os.path.isdir(path):
            children = []
            try:
                for entry in os.scandir(path):
                    if entry.name not in ignore_dirs:
                        children.append(build_tree(entry.path))
            except OSError:
                pass
            children.sort(key=lambda x: (x['type'] != 'dir', x['name'].lower()))
            return {
                "name": name,
                "type": "dir",
                "path": os.path.relpath(path, WORKSPACE_PATH),
                "children": children
            }
        else:
            return {
                "name": name,
                "type": "file",
                "path": os.path.relpath(path, WORKSPACE_PATH)
            }

    tree = []
    try:
        for entry in os.scandir(WORKSPACE_PATH):
            if entry.name not in ignore_dirs:
                tree.append(build_tree(entry.path))
    except OSError:
        pass
    tree.sort(key=lambda x: (x['type'] != 'dir', x['name'].lower()))
    return jsonify(tree)


@app.route('/api/files/read', methods=['POST'])
def read_file_content():
    data = request.json or {}
    rel_path = data.get('path', '')
    abs_path = os.path.join(WORKSPACE_PATH, rel_path)
    if not os.path.exists(abs_path) or os.path.isdir(abs_path):
        return jsonify({"error": "File not found"}), 404
    try:
        with open(abs_path, 'r', encoding='utf-8', errors='ignore') as f:
            content = f.read()
        return jsonify({"path": rel_path, "content": content})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route('/api/files/preview/<path:rel_path>', methods=['GET'])
def preview_html_file(rel_path):
    abs_path = os.path.join(WORKSPACE_PATH, rel_path)
    if not os.path.exists(abs_path) or os.path.isdir(abs_path):
        return jsonify({"error": "File not found"}), 404
    if not rel_path.lower().endswith(".html"):
        return jsonify({"error": "Preview is only available for HTML files"}), 400
    try:
        with open(abs_path, 'r', encoding='utf-8', errors='ignore') as f:
            content = f.read()
        return Response(content, mimetype='text/html; charset=utf-8')
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route('/api/files/save', methods=['POST'])
def save_file_content():
    data = request.json or {}
    rel_path = data.get('path', '')
    content = data.get('content', '')
    abs_path = os.path.join(WORKSPACE_PATH, rel_path)
    try:
        patch_engine.create_checkpoint(abs_path, description=f"Manual edit to {os.path.basename(rel_path)}")
        os.makedirs(os.path.dirname(abs_path), exist_ok=True)
        with open(abs_path, 'w', encoding='utf-8') as f:
            f.write(content)
        indexer.index_workspace()
        return jsonify({"success": True})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route('/api/files/create', methods=['POST'])
def create_file_or_dir():
    data = request.json or {}
    rel_path = data.get('path', '')
    is_dir = data.get('is_dir', False)
    abs_path = os.path.join(WORKSPACE_PATH, rel_path)
    try:
        if is_dir:
            os.makedirs(abs_path, exist_ok=True)
        else:
            os.makedirs(os.path.dirname(abs_path), exist_ok=True)
            with open(abs_path, 'w', encoding='utf-8') as f:
                f.write('')
        indexer.index_workspace()
        return jsonify({"success": True})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route('/api/files/delete', methods=['POST'])
def delete_file_or_dir():
    data = request.json or {}
    rel_path = data.get('path', '')
    abs_path = os.path.join(WORKSPACE_PATH, rel_path)
    try:
        if os.path.isdir(abs_path):
            import shutil
            shutil.rmtree(abs_path)
        elif os.path.exists(abs_path):
            os.remove(abs_path)
        indexer.index_workspace()
        return jsonify({"success": True})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# ==================== GIT ====================

@app.route('/api/git/status', methods=['GET'])
def get_git_status():
    try:
        res = subprocess.run(['git', 'status', '--porcelain'], capture_output=True, text=True, cwd=WORKSPACE_PATH)
        lines = res.stdout.strip().split('\n')
        status_map = []
        for line in lines:
            if not line.strip():
                continue
            state = line[:2]
            fpath = line[3:]
            status_map.append({"path": fpath, "status": state})
        return jsonify(status_map)
    except:
        return jsonify([])


# ==================== SEARCH ====================

@app.route('/api/search/grep', methods=['POST'])
def grep_search():
    data = request.json or {}
    query = data.get('query', '')
    if not query:
        return jsonify([])
    results = []
    ignore_dirs = {'.git', '__pycache__', 'node_modules', '.antigravity', 'venv', '.gemini', '.chrome_profile'}
    for root, dirs, files in os.walk(WORKSPACE_PATH):
        dirs[:] = [d for d in dirs if d not in ignore_dirs]
        for file in files:
            abs_path = os.path.join(root, file)
            rel_path = os.path.relpath(abs_path, WORKSPACE_PATH)
            try:
                with open(abs_path, 'r', encoding='utf-8', errors='ignore') as f:
                    for idx, line in enumerate(f):
                        if query.lower() in line.lower():
                            results.append({
                                "file": rel_path,
                                "line": idx + 1,
                                "content": line.strip()
                            })
            except:
                pass
    return jsonify(results)


@app.route('/api/search/symbols', methods=['POST'])
def symbol_search():
    data = request.json or {}
    query = data.get('query', '')
    return jsonify(indexer.search_symbols(query))


@app.route('/api/search/references', methods=['POST'])
def find_references():
    data = request.json or {}
    symbol = data.get('symbol', '')
    return jsonify(indexer.find_references(symbol))


# ==================== TERMINAL ====================

@app.route('/api/terminal/run', methods=['POST'])
def run_command():
    data = request.json or {}
    cmd = data.get('command', '')
    if not cmd:
        return jsonify({"error": "Empty command"}), 400

    def generate_cmd():
        try:
            p = subprocess.Popen(
                cmd,
                shell=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                cwd=WORKSPACE_PATH,
                bufsize=1
            )
            yield f"data: {json.dumps({'event': 'start', 'cmd': cmd})}\n\n"
            for line in p.stdout:
                yield f"data: {json.dumps({'event': 'output', 'text': line})}\n\n"
            p.wait()
            yield f"data: {json.dumps({'event': 'end', 'code': p.returncode})}\n\n"
        except Exception as e:
            yield f"data: {json.dumps({'event': 'error', 'text': str(e)})}\n\n"

    return Response(stream_with_context(generate_cmd()), mimetype='text/event-stream')


# ==================== CHECKPOINTS ====================

@app.route('/api/checkpoints/list', methods=['GET'])
def list_checkpoints():
    patch_engine.load_manifest()
    return jsonify(patch_engine.manifest)


@app.route('/api/checkpoints/undo', methods=['POST'])
def undo_checkpoint():
    success, msg = patch_engine.undo()
    indexer.index_workspace()
    return jsonify({"success": success, "message": msg})


# ==================== AI CONFIG ====================

@app.route('/api/ai/config', methods=['GET', 'POST'])
def manage_ai_config():
    global deepseek_provider

    if request.method == 'POST':
        cfg = request.json or {}
        save_config(cfg)

        if deepseek_provider:
            deepseek_provider.close()
            deepseek_provider = None

        return jsonify({"success": True})

    return jsonify(load_config())


@app.route('/api/ai/modes', methods=['POST'])
def set_ai_modes():
    global deepseek_provider
    data = request.json or {}

    deepthink = data.get('deepthink', False)
    search = data.get('search', False)
    expert = data.get('expert', True)
    vision = data.get('vision', False)

    cfg = load_config()
    cfg['deepthink'] = deepthink
    cfg['search'] = search
    cfg['expert'] = expert
    cfg['vision'] = vision
    save_config(cfg)

    if deepseek_provider and deepseek_provider.bot and deepseek_provider.bot.logged_in:
        deepseek_provider.set_modes(deepthink=deepthink, search=search, expert=expert, vision=vision)

    return jsonify({
        "success": True,
        "modes": {
            "deepthink": deepthink,
            "search": search,
            "expert": expert,
            "vision": vision
        }
    })


# ==================== AI CHAT ====================

@app.route('/api/ai/chat', methods=['POST'])
def ai_chat():
    global deepseek_provider

    data = request.json or {}
    user_msg = data.get('message', '')

    if not user_msg:
        return jsonify({"error": "No message provided"}), 400

    active_file = data.get('active_file', '')
    workspace_context = summarize_open_file(active_file) if active_file else "Current open file: none"

    system_prompt = (
        "You are Antigravity, an advanced AI coding assistant and developer partner.\n\n"
        "## OPERATING GUIDELINES\n"
        "1. GENERAL CHAT & QUESTIONS:\n"
        "   - If the user's request is a question, explanation, general chat, or does not require file edits/creation, respond naturally and directly using standard Markdown. Do not output code block markers or search/replace structures.\n"
        "2. CODE CREATION & MODIFICATION:\n"
        "   - If the user asks you to create a new file or edit code, you must output the code/edits using the strict formats below. You may include short conversational text alongside the code blocks to explain your changes.\n"
        "   - Do NOT include any comments inside the generated code block itself. The code must be pure code ONLY.\n\n"
        "## FILE CREATION FORMAT\n"
        "When creating files, use this exact syntax:\n"
        "[language] file = [filename]{{\n"
        "[complete code here]\n"
        "}}[language].end\n\n"
        "Rules for File Creation:\n"
        "- Start the block with the language name, the file path hint (e.g. `file = [filename]`), and `{{`. (e.g. `html file = templates/index.html{{\n` or `python file = app.py{{\n`).\n"
        "- End the block with `}}` followed by the language name and `.end` (e.g. `}}html.end` or `}}python.end`).\n"
        "- Never use placeholders; write complete, production-ready code.\n"
        "- Do NOT write any code comments (like `# comments` or `// comments`) inside the block. Keep it pure code only.\n\n"
        "## MODIFYING CODE (PATCH FORMAT)\n"
        "When modifying existing files, use this exact patch syntax:\n"
        "# file: path/to/file.ext\n"
        "SEARCH>>:\n"
        "[exact code block to find in the file, matching indentation and newlines character-for-character]\n"
        "REPLACE>>:\n"
        "[the updated replacement code]\n\n"
        "Rules for Patches:\n"
        "- Always include a `# file: path/to/file.ext` line immediately before each patch block.\n"
        "- Keep the SEARCH block unique and precise to ensure it matches correctly.\n"
        "- Do not use placeholders or comments like 'keep other code as is'. Output the exact replacement code.\n"
        "- Do NOT write any code comments inside the REPLACE block. Keep it pure code only."
    )

    user_prompt = f"{workspace_context}\nUser Request: {user_msg}\n\nFOLLOW SYSTEM PROMPT GIVEN TO YOU AT ANY COST !"

    cfg = load_config()
    
    try:
        if deepseek_provider is None:
            email = cfg.get("email", "")
            password = cfg.get("password", "")
            headless = cfg.get("headless", False)
            
            if not email or not password:
                return jsonify({"error": "DeepSeek credentials not configured"}), 400
                
            deepseek_provider = DeepSeekSeleniumProvider(
                email=email, 
                password=password, 
                headless=headless
            )
        
        provider = deepseek_provider

        creation_writer = StreamingCreationWriter(WORKSPACE_PATH, patch_engine)

        def generate_chat():
            had_error = False
            try:
                for chunk in provider.stream_response(system_prompt, user_prompt, user_msg):
                    if chunk and chunk != "[DONE]":
                        if chunk.startswith("\n[FINAL_COPY]\n"):
                            copied_text = chunk.split("\n[FINAL_COPY]\n", 1)[1]
                            yield f"data: {json.dumps({'event': 'final_copy', 'text': copied_text})}\n\n"
                            continue
                        for event in creation_writer.feed(chunk):
                            yield f"data: {json.dumps(event)}\n\n"
                        yield f"data: {json.dumps({'text': chunk})}\n\n"
            except Exception as e:
                had_error = True
                yield f"data: {json.dumps({'error': str(e)})}\n\n"
            finally:
                for event in creation_writer.finish():
                    yield f"data: {json.dumps(event)}\n\n"
            if not had_error:
                yield f"data: {json.dumps({'text': '', 'done': True})}\n\n"

        return Response(
            stream_with_context(generate_chat()),
            mimetype='text/event-stream',
            headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'}
        )
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# ==================== AI PATCH OPERATIONS ====================

@app.route('/api/ai/apply_patch', methods=['POST'])
def apply_patch():
    data = request.json or {}
    patches_text = data.get('patches_text', '')
    active_file = data.get('active_file', '')

    if not patches_text:
        return jsonify({"success": False, "error": "No patches provided"}), 400

    parsed = patch_engine.parse_patches(patches_text)

    if not parsed:
        return jsonify({
            "success": False,
            "error": "No patch blocks found."
        }), 400

    workspace_patches = []
    for p in parsed:
        hint = resolve_patch_target_path(p["file_path_hint"], active_file)
        if not hint:
            return jsonify({
                "success": False,
                "error": "Missing file path. Include '# file: path/to/file.ext' before each patch block, or keep the target file open when requesting the edit."
            }), 400

        workspace_patches.append({
            "file_path": hint,
            "search": p["search"],
            "replace": p["replace"]
        })

    res = patch_engine.apply_patches_to_files(workspace_patches, auto_commit=True)

    if res["success"]:
        indexer.index_workspace()
        return jsonify(res)
    else:
        return jsonify({"success": False, "error": res["error"]}), 500


@app.route('/api/ai/preview_patch', methods=['POST'])
def preview_patch():
    data = request.json or {}
    patches_text = data.get('patches_text', '')
    active_file = data.get('active_file', '')

    parsed = patch_engine.parse_patches(patches_text)
    if not parsed:
        return jsonify([])

    previews = []
    for p in parsed:
        hint = resolve_patch_target_path(p["file_path_hint"], active_file)
        if not hint:
            continue

        fpath = os.path.join(WORKSPACE_PATH, hint)
        original_content = ""
        if os.path.exists(fpath):
            with open(fpath, 'r', encoding='utf-8', errors='ignore') as f:
                original_content = f.read()

        success, new_content, err = patch_engine.apply_patch(fpath, p["search"], p["replace"])
        previews.append({
            "file_path": hint,
            "search": p["search"],
            "replace": p["replace"],
            "original": original_content,
            "modified": new_content if success else f"/* Error: {err} */\n{original_content}",
            "success": success,
            "error": err if not success else None
        })
    return jsonify(previews)


# ==================== AI CODE CREATION BLOCKS (ROBUST PARSER) ====================

def extract_creation_file_hint(line):
    match = re.match(r'^\s*(?:#\s*)?file:\s*(.+?)\s*$', line, re.IGNORECASE)
    if not match:
        return ""
    path = match.group(1).strip()
    path = re.sub(r'[`\*\#\[\]\(\)]', '', path).strip()
    return path


def extract_creation_marker(line):
    match = CREATION_START_RE.match(line.strip())
    if not match:
        return "", ""
    language = (match.group(1) or "").strip().lower()
    file_path = (match.group(2) or "").strip()
    return language, file_path


def normalize_creation_code(file_path, code, expected_language=""):
    return strip_creation_artifacts(file_path, code, expected_language)


def strip_creation_artifacts(file_path, code, expected_language=""):
    code = (code or "").replace('\r\n', '\n').replace('\r', '\n')
    cleaned_lines = []

    for raw_line in code.split('\n'):
        stripped = raw_line.strip()

        if not stripped:
            cleaned_lines.append('')
            continue
        if stripped.startswith('```'):
            continue
        if CREATION_START_RE.match(stripped):
            continue
        if re.match(r'^\s*(SEARCH>>:|REPLACE>>:)\s*$', stripped, re.IGNORECASE):
            continue
        if stripped in {'#++#++#', '+##+##+'}:
            continue

        prefix, found_end = strip_inline_creation_end(raw_line, expected_language)
        if found_end:
            if prefix.rstrip():
                cleaned_lines.append(prefix.rstrip())
            break

        cleaned_lines.append(raw_line)

    code = '\n'.join(cleaned_lines)

    if file_path.lower().endswith('.py'):
        code = code.replace('Flask(name)', 'Flask(__name__)')
        code = re.sub(r'if\s+name\s*==\s*[\'"]main[\'"]\s*:', 'if __name__ == "__main__":', code)
        code = re.sub(r'if\s+name\s*==\s*__main__\s*:', 'if __name__ == "__main__":', code)
        code = re.sub(r'(?m)^return\s+', '    return ', code)
        code = re.sub(r'(?m)^app\.run\(', '    app.run(', code)
        code = re.sub(r'(?m)^(\s*)return\s+render_template_string\(HTML\)\s*$', '    return render_template_string(HTML)', code)
        code = re.sub(r'(?m)^(\s*)app\.run\(debug=True\)\s*$', '    app.run(debug=True)', code)

    return code.strip()


def fallback_parse_creation_blocks(text):
    creations = []
    auto_index = 1
    lines = text.replace('\r\n', '\n').replace('\r', '\n').split('\n')
    collecting = False
    current_language = ""
    current_file = ""
    code_lines = []

    def push_block():
        nonlocal auto_index, current_file, current_language, code_lines
        if not current_language or current_language == "diff":
            code_lines = []
            return
        file_path = current_file or f"generated_{auto_index}{language_to_extension(current_language)}"
        if not current_file:
            auto_index += 1
        code = normalize_creation_code(file_path, "\n".join(code_lines))
        if code:
            creations.append({
                "file_path": file_path,
                "code": code,
                "language": current_language or os.path.splitext(file_path)[1].lstrip('.') or 'text'
            })
        code_lines = []
        current_file = ""
        current_language = ""

    for raw_line in lines:
        language, file_path = extract_creation_marker(raw_line)
        if language:
            if collecting:
                push_block()
            current_language = language
            current_file = file_path
            collecting = True
            code_lines = []
            continue

        if collecting:
            prefix, found_end = strip_inline_creation_end(raw_line, current_language)
            if found_end:
                if prefix.rstrip():
                    code_lines.append(prefix.rstrip())
                push_block()
                collecting = False
                continue
            code_lines.append(raw_line)

    return creations


@app.route('/api/ai/parse_creation_blocks', methods=['POST'])
def parse_creation_blocks():
    data = request.json or {}
    text = data.get('text', '')
    if not text:
        return jsonify([])

    text = text.replace('\r\n', '\n').replace('\r', '\n')

    creations = []
    lines = text.split('\n')
    current_file = ""
    current_language = ""
    collecting = False
    code_lines = []
    auto_index = 1

    def flush_block():
        nonlocal code_lines, current_file, current_language, auto_index
        if not current_language or current_language == "diff":
            code_lines = []
            return
        file_path = current_file or f"generated_{auto_index}{language_to_extension(current_language)}"
        if not current_file:
            auto_index += 1
        code = normalize_creation_code(file_path, "\n".join(code_lines))
        if code:
            creations.append({
                "file_path": file_path,
                "code": code,
                "language": current_language or os.path.splitext(file_path)[1].lstrip('.') or 'text'
            })
        code_lines = []
        current_file = ""
        current_language = ""

    for raw_line in lines:
        language, file_path = extract_creation_marker(raw_line)
        if language:
            if collecting:
                flush_block()
            current_language = language
            current_file = file_path
            collecting = True
            code_lines = []
            continue

        if collecting:
            prefix, found_end = strip_inline_creation_end(raw_line, current_language)
            if found_end:
                if prefix.rstrip():
                    code_lines.append(prefix.rstrip())
                flush_block()
                collecting = False
                continue
            code_lines.append(raw_line)

    if collecting and code_lines:
        flush_block()

    if not creations:
        creations = fallback_parse_creation_blocks(text)

    print(f"[CreationBlocks] Found {len(creations)} creation blocks")
    return jsonify(creations)


@app.route('/api/ai/create_files', methods=['POST'])
def create_files_from_blocks():
    data = request.json or {}
    files = data.get('files', [])

    if not files:
        return jsonify({"success": False, "error": "No files provided"}), 400

    results = []
    try:
        for f in files:
            file_path = f.get('file_path', '')
            code = f.get('code', '')

            if not file_path:
                continue

            file_path, abs_path = resolve_unique_workspace_rel_path(WORKSPACE_PATH, file_path)
            code = normalize_creation_code(file_path, code)

            patch_engine.create_checkpoint(abs_path, description=f"AI created {os.path.basename(file_path)}")

            os.makedirs(os.path.dirname(abs_path), exist_ok=True)

            with open(abs_path, 'w', encoding='utf-8') as fout:
                fout.write(code)

            results.append({
                "file_path": file_path,
                "status": "created"
            })

        indexer.index_workspace()
        return jsonify({"success": True, "results": results})

    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


# ==================== SESSION ====================

@app.route('/api/ai/session/status', methods=['GET'])
def ai_session_status():
    global deepseek_provider
    cfg = load_config()
    status = {
        "connected": False,
        "message": "",
        "modes": {
            "deepthink": cfg.get("deepthink", False),
            "search": cfg.get("search", False),
            "expert": cfg.get("expert", True),
            "vision": cfg.get("vision", False)
        }
    }
    if deepseek_provider:
        status["connected"] = deepseek_provider.bot is not None and deepseek_provider.bot.logged_in
        status["message"] = "Connected" if status["connected"] else "Not logged in"
        if deepseek_provider.bot:
            status["modes"] = {
                "deepthink": deepseek_provider.bot.deepthink_enabled,
                "search": deepseek_provider.bot.search_enabled,
                "expert": deepseek_provider.bot.expert_enabled,
                "vision": deepseek_provider.bot.vision_enabled
            }
    return jsonify(status)


@app.route('/api/ai/session/reset', methods=['POST'])
def reset_ai_session():
    global deepseek_provider
    if deepseek_provider:
        deepseek_provider.new_chat()
    return jsonify({"success": True, "message": "New chat started"})


@app.route('/api/shutdown', methods=['POST'])
def shutdown():
    global deepseek_provider
    if deepseek_provider:
        deepseek_provider.close()
        deepseek_provider = None
    return jsonify({"success": True, "message": "Shutting down"})


import atexit


@atexit.register
def cleanup():
    global deepseek_provider
    if deepseek_provider:
        deepseek_provider.close()
        deepseek_provider = None


# ==================== MAIN ====================

if __name__ == '__main__':
    print("""
    ╔══════════════════════════════════════════╗
    ║     ANTIGRAVITY AI CODE ENVIRONMENT      ║
    ║     Server: http://localhost:5000         ║
    ║     DeepSeek Integration: Ready          ║
    ╚══════════════════════════════════════════╝
    """)
    app.run(debug=False, host='0.0.0.0', port=5000)
