import os
import re
import json

class CodeIndexer:
    def __init__(self, workspace_path):
        self.workspace_path = os.path.abspath(workspace_path)
        self.index_file = os.path.join(self.workspace_path, ".antigravity", "index.json")
        self.index_data = {"files": {}, "symbols": {}, "dependencies": {}}
        self.load_index()

    def load_index(self):
        if os.path.exists(self.index_file):
            try:
                with open(self.index_file, 'r', encoding='utf-8') as f:
                    self.index_data = json.load(f)
            except:
                pass

    def save_index(self):
        os.makedirs(os.path.dirname(self.index_file), exist_ok=True)
        with open(self.index_file, 'w', encoding='utf-8') as f:
            json.dump(self.index_data, f, indent=4)

    def scan_file_symbols(self, rel_path):
        fpath = os.path.join(self.workspace_path, rel_path)
        if not os.path.exists(fpath):
            return [], []

        symbols = []
        imports = []
        ext = os.path.splitext(fpath)[1].lower()

        try:
            with open(fpath, 'r', encoding='utf-8', errors='ignore') as f:
                lines = f.readlines()

            for idx, line in enumerate(lines):
                line_num = idx + 1
                if ext == '.py':
                    func_match = re.match(r'^\s*def\s+([a-zA-Z_][a-zA-Z0-9_]*)\s*\(', line)
                    if func_match:
                        symbols.append({
                            "name": func_match.group(1),
                            "type": "function",
                            "line": line_num
                        })
                    class_match = re.match(r'^\s*class\s+([a-zA-Z_][a-zA-Z0-9_]*)\s*[:\(]', line)
                    if class_match:
                        symbols.append({
                            "name": class_match.group(1),
                            "type": "class",
                            "line": line_num
                        })
                    import_match1 = re.match(r'^\s*import\s+([a-zA-Z_][a-zA-Z0-9_]*\S*)', line)
                    if import_match1:
                        imports.append(import_match1.group(1))
                    import_match2 = re.match(r'^\s*from\s+([a-zA-Z_][a-zA-Z0-9_]*\S*)\s+import', line)
                    if import_match2:
                        imports.append(import_match2.group(1))

                elif ext in ['.js', '.ts']:
                    func_match1 = re.search(r'function\s+([a-zA-Z_][a-zA-Z0-9_]*)\s*\(', line)
                    if func_match1:
                        symbols.append({
                            "name": func_match1.group(1),
                            "type": "function",
                            "line": line_num
                        })
                    func_match2 = re.search(r'(?:const|let|var)\s+([a-zA-Z_][a-zA-Z0-9_]*)\s*=\s*\(?\s*.*?\s*\)?\s*=>', line)
                    if func_match2:
                        symbols.append({
                            "name": func_match2.group(1),
                            "type": "function",
                            "line": line_num
                        })
                    class_match = re.search(r'class\s+([a-zA-Z_][a-zA-Z0-9_]*)', line)
                    if class_match:
                        symbols.append({
                            "name": class_match.group(1),
                            "type": "class",
                            "line": line_num
                        })
                    import_match = re.search(r'import\s+.*?\s+from\s+[\'"]([^\'"]+)[\'"]', line)
                    if import_match:
                        imports.append(import_match.group(1))
                    require_match = re.search(r'require\([\'"]([^\'"]+)[\'"]\)', line)
                    if require_match:
                        imports.append(require_match.group(1))

        except Exception as e:
            print(f"Error scanning {rel_path}: {e}")

        return symbols, imports

    def index_workspace(self):
        """Scans the entire workspace and builds the symbols/dependency index."""
        ignore_dirs = {'.git', '__pycache__', 'node_modules', '.antigravity', 'venv', '.gemini', 'MODEL', '.chrome_profile'}
        ignore_exts = {'.pyc', '.png', '.jpg', '.jpeg', '.gif', '.ico', '.zip', '.tar', '.gz', '.pkl', '.exe', '.dll'}

        new_files = {}
        for root, dirs, files in os.walk(self.workspace_path):
            dirs[:] = [d for d in dirs if d not in ignore_dirs]
            
            for file in files:
                ext = os.path.splitext(file)[1].lower()
                if ext in ignore_exts:
                    continue

                abs_path = os.path.join(root, file)
                rel_path = os.path.relpath(abs_path, self.workspace_path)
                
                try:
                    mtime = os.path.getmtime(abs_path)
                except (OSError, PermissionError):
                    continue

                cached = self.index_data["files"].get(rel_path)
                if cached and cached.get("mtime") == mtime:
                    new_files[rel_path] = cached
                    continue

                symbols, imports = self.scan_file_symbols(rel_path)
                new_files[rel_path] = {
                    "mtime": mtime,
                    "symbols": symbols,
                    "imports": imports
                }

        self.index_data["files"] = new_files
        self.build_dependency_graph()
        self.save_index()

    def build_dependency_graph(self):
        graph = {}
        local_modules = {}
        for rel_path in self.index_data["files"]:
            base = os.path.splitext(os.path.basename(rel_path))[0]
            local_modules[base] = rel_path
            
        for rel_path, info in self.index_data["files"].items():
            deps = []
            for imp in info.get("imports", []):
                imp_base = imp.split('.')[-1]
                if imp_base in local_modules:
                    deps.append(local_modules[imp_base])
                elif imp in local_modules:
                    deps.append(local_modules[imp])
            graph[rel_path] = deps
        self.index_data["dependencies"] = graph

    def search_symbols(self, query):
        results = []
        query_lower = query.lower()
        for rel_path, info in self.index_data["files"].items():
            for sym in info.get("symbols", []):
                if query_lower in sym["name"].lower():
                    results.append({
                        "name": sym["name"],
                        "type": sym["type"],
                        "line": sym["line"],
                        "file": rel_path
                    })
        return results

    def find_references(self, symbol_name):
        results = []
        for rel_path, info in self.index_data["files"].items():
            fpath = os.path.join(self.workspace_path, rel_path)
            if not os.path.exists(fpath):
                continue
            try:
                with open(fpath, 'r', encoding='utf-8', errors='ignore') as f:
                    for idx, line in enumerate(f):
                        if symbol_name in line:
                            results.append({
                                "file": rel_path,
                                "line": idx + 1,
                                "content": line.strip()
                            })
            except:
                pass
        return results