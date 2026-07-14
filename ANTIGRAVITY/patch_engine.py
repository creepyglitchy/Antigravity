import os
import re
import json
import shutil
from datetime import datetime

class PatchEngine:
    def __init__(self, workspace_path):
        self.workspace_path = os.path.abspath(workspace_path)
        self.checkpoints_dir = os.path.join(self.workspace_path, ".antigravity", "checkpoints")
        os.makedirs(self.checkpoints_dir, exist_ok=True)
        self.manifest_path = os.path.join(self.checkpoints_dir, "manifest.json")
        self.load_manifest()

    def load_manifest(self):
        if os.path.exists(self.manifest_path):
            try:
                with open(self.manifest_path, 'r', encoding='utf-8') as f:
                    self.manifest = json.load(f)
            except:
                self.manifest = {"checkpoints": [], "undo_stack": [], "redo_stack": []}
        else:
            self.manifest = {"checkpoints": [], "undo_stack": [], "redo_stack": []}
            self.save_manifest()

    def save_manifest(self):
        with open(self.manifest_path, 'w', encoding='utf-8') as f:
            json.dump(self.manifest, f, indent=4)

    def _extract_file_hint(self, line):
        match = re.match(r'^\s*(?:[-*]\s*)?(?:#\s*)?(?:file|path|filename)\s*[:=]\s*(.+?)\s*$', line, re.IGNORECASE)
        if not match:
            return ""
        hint = match.group(1).strip()
        return re.sub(r'[`\*\#\[\]\(\)]', '', hint).strip()

    def _strip_outer_code_fence(self, text):
        normalized = (text or "").replace('\r\n', '\n').replace('\r', '\n').strip('\n')
        if normalized.startswith('```') and normalized.endswith('```'):
            lines = normalized.split('\n')
            if len(lines) >= 2 and lines[-1].strip() == '```':
                return '\n'.join(lines[1:-1])
        return normalized

    def parse_patches(self, text):
        """
        Parse SEARCH/REPLACE blocks from AI response.
        Supports both:
        - SEARCH>>: / REPLACE>>:
        - <<<<<<< SEARCH / ======= / >>>>>>> REPLACE
        """
        patches = []
        lines = text.replace('\r\n', '\n').replace('\r', '\n').split('\n')
        i = 0
        file_hint = ""

        search_start_re = re.compile(r'^\s*(?:SEARCH>>:|<{4,7}\s*SEARCH)\s*$', re.IGNORECASE)
        replace_separator_re = re.compile(r'^\s*(?:REPLACE>>:|={4,})\s*$', re.IGNORECASE)
        replace_end_re = re.compile(r'^\s*>{4,7}\s*REPLACE\s*$', re.IGNORECASE)

        while i < len(lines):
            raw_line = lines[i]
            line = raw_line.strip()

            if line.startswith('```'):
                i += 1
                continue

            parsed_hint = self._extract_file_hint(raw_line)
            if parsed_hint:
                file_hint = parsed_hint
                i += 1
                continue

            if search_start_re.match(line):
                block_file_hint = file_hint
                search_lines = []
                replace_lines = []
                search_marker = line
                i += 1

                while i < len(lines):
                    current = lines[i]
                    stripped = current.strip()
                    if stripped.startswith('```'):
                        i += 1
                        continue
                    if replace_separator_re.match(stripped):
                        break
                    search_lines.append(lines[i])
                    i += 1

                if i < len(lines) and replace_separator_re.match(lines[i].strip()):
                    i += 1
                else:
                    break

                diff_style = '<' in search_marker
                while i < len(lines):
                    current = lines[i]
                    stripped = current.strip()

                    if stripped.startswith('```'):
                        i += 1
                        continue
                    if diff_style and replace_end_re.match(stripped):
                        i += 1
                        break
                    if search_start_re.match(stripped):
                        break
                    parsed_hint = self._extract_file_hint(current)
                    if not diff_style and parsed_hint and replace_lines:
                        file_hint = parsed_hint
                        i += 1
                        continue
                    replace_lines.append(current)
                    i += 1

                patches.append({
                    "file_path_hint": block_file_hint,
                    "search": self._strip_outer_code_fence('\n'.join(search_lines)),
                    "replace": self._strip_outer_code_fence('\n'.join(replace_lines))
                })
                file_hint = ""
                continue

            i += 1

        return patches

    def apply_patch(self, file_path, search_block, replace_block):
        """
        Apply a single SEARCH/REPLACE patch.
        If file doesn't exist: creates it with replace_block.
        If file exists: tries exact match, then fuzzy line-by-line, then first/last line.
        """
        search_block = self._strip_outer_code_fence(search_block)
        replace_block = self._strip_outer_code_fence(replace_block)

        # File doesn't exist - create it
        if not os.path.exists(file_path):
            dir_path = os.path.dirname(file_path)
            if dir_path:
                os.makedirs(dir_path, exist_ok=True)
            return True, replace_block, None

        # File exists - try to match
        try:
            with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
                content = f.read()
        except Exception as e:
            return False, None, f"Cannot read file: {str(e)}"

        content = content.replace('\r\n', '\n').replace('\r', '\n')

        # Exact match
        if search_block in content:
            new_content = content.replace(search_block, replace_block, 1)
            return True, new_content, None

        # Line-by-line match (ignoring per-line whitespace)
        search_lines = search_block.strip().split('\n')
        content_lines = content.split('\n')
        
        for i in range(len(content_lines) - len(search_lines) + 1):
            match_count = 0
            for j, search_line in enumerate(search_lines):
                if search_line.strip() == content_lines[i + j].strip():
                    match_count += 1
                else:
                    break
            if match_count == len(search_lines):
                replace_lines = replace_block.split('\n')
                new_lines = content_lines[:i] + replace_lines + content_lines[i + len(search_lines):]
                return True, '\n'.join(new_lines), None

        # Match first and last lines only
        if len(search_lines) >= 2:
            first = search_lines[0].strip()
            last = search_lines[-1].strip()
            for i in range(len(content_lines) - 1):
                if content_lines[i].strip() == first:
                    for k in range(i + 1, len(content_lines)):
                        if content_lines[k].strip() == last and k > i:
                            replace_lines = replace_block.split('\n')
                            new_lines = content_lines[:i] + replace_lines + content_lines[k + 1:]
                            return True, '\n'.join(new_lines), None

        return False, None, f"Could not match SEARCH block in {os.path.basename(file_path)}"

    def apply_patches_to_files(self, workspace_patches, auto_commit=True):
        results = []
        backups = {}
        
        try:
            for p in workspace_patches:
                fpath = os.path.join(self.workspace_path, p["file_path"])
                if os.path.exists(fpath):
                    try:
                        with open(fpath, 'r', encoding='utf-8', errors='ignore') as f:
                            backups[fpath] = f.read()
                    except:
                        backups[fpath] = None
                else:
                    backups[fpath] = None

            for p in workspace_patches:
                fpath = os.path.join(self.workspace_path, p["file_path"])
                
                success, new_content, err = self.apply_patch(fpath, p["search"], p["replace"])
                if not success:
                    raise Exception(f"Failed on '{p['file_path']}': {err}")

                if auto_commit:
                    dir_path = os.path.dirname(fpath)
                    if dir_path:
                        os.makedirs(dir_path, exist_ok=True)
                    
                    desc = "AI patch" if len(results) == 0 else "AI patch (multi-file)"
                    self.create_checkpoint(fpath, description=desc)
                    
                    with open(fpath, 'w', encoding='utf-8') as f:
                        f.write(new_content)
                    
                    results.append({"file_path": p["file_path"], "status": "applied"})
                else:
                    results.append({"file_path": p["file_path"], "status": "preview"})

            return {"success": True, "results": results}

        except Exception as ex:
            for fpath, original in backups.items():
                try:
                    if original is not None:
                        with open(fpath, 'w', encoding='utf-8') as f:
                            f.write(original)
                    elif os.path.exists(fpath):
                        os.remove(fpath)
                except:
                    pass
            return {"success": False, "error": str(ex)}

    def create_checkpoint(self, file_path, description="AI Edit"):
        rel_path = os.path.relpath(file_path, self.workspace_path)
        backup_name = None
        if os.path.exists(file_path):
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
            safe_name = rel_path.replace(os.sep, "_")
            backup_name = f"{timestamp}_{safe_name}"
            shutil.copy2(file_path, os.path.join(self.checkpoints_dir, backup_name))
        
        checkpoint = {
            "id": str(len(self.manifest["checkpoints"]) + 1),
            "timestamp": datetime.now().isoformat(),
            "rel_path": rel_path,
            "backup_name": backup_name,
            "description": description,
            "exists_before": os.path.exists(file_path)
        }
        self.manifest["checkpoints"].append(checkpoint)
        self.manifest["undo_stack"].append(checkpoint["id"])
        self.manifest["redo_stack"] = []
        self.save_manifest()
        return checkpoint["id"]

    def validate_syntax(self, file_path, content):
        ext = os.path.splitext(file_path)[1].lower()
        if ext == '.py':
            try:
                compile(content, file_path, 'exec')
                return True, None
            except SyntaxError as e:
                return False, f"SyntaxError: {e.msg} at line {e.lineno}"
        elif ext == '.json':
            try:
                json.loads(content)
                return True, None
            except json.JSONDecodeError as e:
                return False, f"JSONDecodeError: {e.msg} at line {e.lineno}"
        return True, None

    def undo(self):
        if not self.manifest["undo_stack"]:
            return False, "Nothing to undo"
        
        cp_id = self.manifest["undo_stack"].pop()
        self.manifest["redo_stack"].append(cp_id)
        
        cp = next((c for c in self.manifest["checkpoints"] if c["id"] == cp_id), None)
        if not cp:
            self.save_manifest()
            return False, "Checkpoint not found"

        fpath = os.path.join(self.workspace_path, cp["rel_path"])
        
        if cp["backup_name"]:
            backup_path = os.path.join(self.checkpoints_dir, cp["backup_name"])
            if os.path.exists(backup_path):
                os.makedirs(os.path.dirname(fpath), exist_ok=True)
                shutil.copy2(backup_path, fpath)
            else:
                return False, f"Backup not found: {cp['backup_name']}"
        else:
            if os.path.exists(fpath):
                os.remove(fpath)

        self.save_manifest()
        return True, f"Restored '{cp['rel_path']}'"
