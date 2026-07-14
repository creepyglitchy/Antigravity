"""
ANTIGRAVITY AI CODE ENVIRONMENT - BACKEND SERVER
With robust creation block parser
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
from llm_provider import MockProvider, DeepSeekSeleniumProvider, DirectAPIProvider

app = Flask(__name__, template_folder='templates', static_folder='static')
CORS(app)

WORKSPACE_PATH = os.path.abspath(os.path.dirname(__file__))
indexer = CodeIndexer(WORKSPACE_PATH)
patch_engine = PatchEngine(WORKSPACE_PATH)

CONFIG_PATH = os.path.join(WORKSPACE_PATH, ".antigravity", "config.json")
os.makedirs(os.path.dirname(CONFIG_PATH), exist_ok=True)

deepseek_provider = None


def load_config():
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, 'r', encoding='utf-8') as f:
                return json.load(f)
        except:
            pass
    return {
        "provider": "mock",
        "email": "",
        "password": "",
        "api_key": "",
        "api_model": "gpt-4o",
        "api_endpoint": "https://api.openai.com/v1/chat/completions",
        "deepthink": False,
        "search": False,
        "expert": True,
        "vision": False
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

        if cfg.get('provider') == 'selenium':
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
    workspace_context = ""
    if active_file:
        abs_path = os.path.join(WORKSPACE_PATH, active_file)
        if os.path.exists(abs_path):
            try:
                with open(abs_path, 'r', encoding='utf-8', errors='ignore') as f:
                    code = f.read()
                workspace_context = f"### Current file: {active_file}\n```\n{code}\n```\n"
            except:
                pass

   system_prompt = (
    "You are Antigravity, an AI coding assistant.\n\n"
    "## CRITICAL: FILE CREATION\n"
    "When creating files, use this exact format:\n\n"
    "```language\n"
    "[code content]\n"
    "```\n\n"
    "Example:\n"
    "```html\n"
    "<!DOCTYPE html>\n"
    "<html><body><h1>Hello</h1></body></html>\n"
    "```\n\n"
    "```css\n"
    "body { background: #0d1117; color: white; }\n"
    "```\n\n"
    "RULES:\n"
    "- Use triple backticks with language identifier (html, css, py, etc.)\n"
    "- Put real code - no placeholders\n"
    "- Separate multiple files with blank lines\n\n"
    "## MODIFYING CODE\n"
    "Use this patch format:\n"
    "```diff\n"
    "<<<<<<< SEARCH\n"
    "[exact code to replace]\n"
    "=======\n"
    "[new code]\n"
    ">>>>>>> REPLACE\n"
    "```\n\n"
    "## GUIDELINES\n"
    "- Be concise and direct\n"
    "- Use ## headers, - bullets, and `code` for file names\n"
    "- No emojis\n"
    "- Show only code changes, no lengthy explanations"
)

    user_prompt = f"{workspace_context}\nUser Request: {user_msg}"

    if any(word in user_msg.lower() for word in ["create", "new file", "make"]):
        user_prompt += "\n\nREMINDER: Use creation blocks:\nfile: filename.ext\n#++#++#\ncode\n+##+##+"

    cfg = load_config()
    prov_name = cfg.get("provider", "mock")

    try:
        if prov_name == "selenium":
            if deepseek_provider is None:
                email = cfg.get("email", "")
                password = cfg.get("password", "")
                if not email or not password:
                    return jsonify({"error": "DeepSeek credentials not configured"}), 400
                deepseek_provider = DeepSeekSeleniumProvider(
                    email=email, password=password, headless=False
                )
            provider = deepseek_provider
        elif prov_name == "direct_api":
            provider = DirectAPIProvider(
                api_key=cfg.get("api_key", ""),
                model=cfg.get("api_model", "gpt-4o"),
                endpoint=cfg.get("api_endpoint", "https://api.openai.com/v1/chat/completions")
            )
        else:
            provider = MockProvider()

        def generate_chat():
            try:
                for chunk in provider.stream_response(system_prompt, user_prompt, user_msg):
                    if chunk and chunk != "[DONE]":
                        yield f"data: {json.dumps({'text': chunk})}\n\n"
                yield f"data: {json.dumps({'text': '', 'done': True})}\n\n"
            except Exception as e:
                yield f"data: {json.dumps({'error': str(e)})}\n\n"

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
        hint = p["file_path_hint"]
        if not hint:
            return jsonify({
                "success": False,
                "error": "Missing file path."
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

    parsed = patch_engine.parse_patches(patches_text)
    if not parsed:
        return jsonify([])

    previews = []
    for p in parsed:
        hint = p["file_path_hint"]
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


def normalize_creation_code(file_path, code):
    code = code.replace('\r\n', '\n').replace('\r', '\n')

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
    pattern = re.compile(r'(?im)^\s*(?:#\s*)?file:\s*(.+?)\s*$', re.MULTILINE)
    matches = list(pattern.finditer(text))

    for idx, match in enumerate(matches):
        file_path = extract_creation_file_hint(match.group(0))
        if not file_path:
            continue

        start = match.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
        block = text[start:end]
        block = re.sub(r'^\s*#\+\+#\+\+#\s*\n?', '', block, flags=re.IGNORECASE)
        block = re.sub(r'\n?\s*\+##\+##\+\s*$', '', block, flags=re.IGNORECASE)
        block = re.sub(r'^\s*```\w*\s*', '', block)
        block = re.sub(r'\s*```\s*$', '', block)
        code = normalize_creation_code(file_path, block)

        if code and len(code) > 10:
            creations.append({
                "file_path": file_path,
                "code": code,
                "language": os.path.splitext(file_path)[1].lstrip('.') or 'text'
            })

    return creations


@app.route('/api/ai/parse_creation_blocks', methods=['POST'])
def parse_creation_blocks():
    data = request.json or {}
    text = data.get('text', '')
    if not text:
        return jsonify([])

    # Normalize line endings
    text = text.replace('\r\n', '\n').replace('\r', '\n')

    # Strip markdown code fences
    text = re.sub(r'```\w*\n?', '', text)
    text = re.sub(r'```', '', text)

    creations = []

    # State machine: scan character by character
    i = 0
    current_file = None
    in_block = False
    block_code = []

    while i < len(text):
        # Look for file hint
        if re.match(r'^\s*(?:#\s*)?file:', text[i:], re.IGNORECASE):
            end_of_line = text.find('\n', i)
            if end_of_line == -1:
                end_of_line = len(text)
            line = text[i:end_of_line]
            path = extract_creation_file_hint(line)
            if not path:
                path = re.sub(r'^\s*(?:#\s*)?file:\s*', '', line, flags=re.IGNORECASE).strip()
            if path:
                current_file = path
            i = end_of_line + 1 if end_of_line < len(text) else len(text)
            continue

        # Look for start marker
        if text[i:i+7] == '#++#++#':
            if in_block and current_file:
                code = normalize_creation_code(current_file, ''.join(block_code))
                if code and len(code) > 10:
                    creations.append({
                        "file_path": current_file,
                        "code": code,
                        "language": os.path.splitext(current_file)[1].lstrip('.') or 'text'
                    })
            in_block = True
            block_code = []
            i += 7
            continue

        # Look for end marker
        if text[i:i+7] == '+##+##+':
            if in_block and current_file:
                code = normalize_creation_code(current_file, ''.join(block_code))
                if code and len(code) > 10:
                    creations.append({
                        "file_path": current_file,
                        "code": code,
                        "language": os.path.splitext(current_file)[1].lstrip('.') or 'text'
                    })
                in_block = False
                block_code = []
                current_file = None
            i += 7
            continue

        # Inside a block, collect characters
        if in_block:
            if not block_code and text[i] in ('\n', '\r', ' ', '\t'):
                i += 1
                continue
            block_code.append(text[i])
        i += 1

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

            abs_path = os.path.join(WORKSPACE_PATH, file_path)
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
    provider = cfg.get("provider", "mock")
    status = {
        "provider": provider,
        "connected": False,
        "message": "",
        "modes": {
            "deepthink": cfg.get("deepthink", False),
            "search": cfg.get("search", False),
            "expert": cfg.get("expert", True),
            "vision": cfg.get("vision", False)
        }
    }
    if provider == "selenium" and deepseek_provider:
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
