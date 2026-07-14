"""
Extract code blocks from DeepSeek chat and save them as workspace files.

This script targets DeepSeek's current code-block wrapper:

    div._121d384
      span.d813de27        language label
      div.efa13877         rendered code content plus controls

Selenium controls the browser. Files are written directly to the workspace so
VS Code/Antigravity Explorer can show them immediately after refresh.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from selenium import webdriver
from selenium.common.exceptions import StaleElementReferenceException, TimeoutException
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait


WORKSPACE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = WORKSPACE_DIR / ".antigravity" / "browser_config.json"

DEFAULT_BROWSER_CONFIG = {
    "profile_dir": str(WORKSPACE_DIR / ".chrome_profile"),
    "profile_name": "Default",
    "headless": False,
    "window_size": "1920,1080",
    "chromedriver_path": r"C:\Users\Lenovo\.wdm\drivers\chromedriver\win64\149.0.7827.155\chromedriver-win32\chromedriver.exe",
    "extra_args": [],
    "page_load_timeout": 30,
}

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


@dataclass
class CodeBlock:
    index: int
    language: str
    code: str


def load_browser_config() -> dict:
    config = DEFAULT_BROWSER_CONFIG.copy()
    if CONFIG_PATH.exists():
        try:
            config.update(json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError) as exc:
            print(f"[warn] Could not read {CONFIG_PATH}: {exc}", file=sys.stderr)
    return config


def build_driver(config: dict, debugger_address: str | None = None) -> webdriver.Chrome:
    options = Options()

    if debugger_address:
        options.add_experimental_option("debuggerAddress", debugger_address)
    else:
        profile_path = Path(config["profile_dir"]) / config["profile_name"]
        profile_path.mkdir(parents=True, exist_ok=True)
        options.add_argument(f"--user-data-dir={profile_path.parent}")
        options.add_argument(f"--profile-directory={profile_path.name}")
        options.add_argument(f"--window-size={config.get('window_size', '1920,1080')}")
        options.add_argument("--disable-blink-features=AutomationControlled")
        options.add_experimental_option("excludeSwitches", ["enable-automation", "enable-logging"])
        options.add_experimental_option("useAutomationExtension", False)
        if config.get("headless"):
            options.add_argument("--headless=new")
        for arg in config.get("extra_args", []):
            options.add_argument(arg)

    driver_path = config.get("chromedriver_path")
    if driver_path and Path(driver_path).exists():
        service = Service(executable_path=driver_path)
    else:
        service = Service()

    driver = webdriver.Chrome(service=service, options=options)
    driver.set_page_load_timeout(int(config.get("page_load_timeout", 30)))
    return driver


def language_to_extension(language: str) -> str:
    key = normalize_language(language)
    return LANGUAGE_EXTENSIONS.get(key, ".txt")


def normalize_language(language: str) -> str:
    return re.sub(r"\s+", " ", (language or "").strip().lower())


def unique_path(output_dir: Path, filename: str, overwrite: bool) -> Path:
    candidate = output_dir / filename
    if overwrite or not candidate.exists():
        return candidate

    stem = candidate.stem
    suffix = candidate.suffix
    counter = 2
    while True:
        next_candidate = output_dir / f"{stem}_{counter}{suffix}"
        if not next_candidate.exists():
            return next_candidate
        counter += 1


def wait_for_code_blocks(
    driver: webdriver.Chrome,
    timeout: int,
    stable_seconds: float,
) -> list[CodeBlock]:
    wait = WebDriverWait(driver, timeout)
    wait.until(EC.presence_of_element_located((By.CSS_SELECTOR, "div._121d384")))

    deadline = time.time() + timeout
    last_signature: tuple[tuple[str, int], ...] | None = None
    stable_since: float | None = None
    latest: list[CodeBlock] = []

    while time.time() < deadline:
        try:
            latest = extract_code_blocks(driver)
            signature = tuple((block.language, len(block.code)) for block in latest)
        except StaleElementReferenceException:
            stable_since = None
            time.sleep(0.25)
            continue

        if signature == last_signature and latest:
            stable_since = stable_since or time.time()
            if time.time() - stable_since >= stable_seconds:
                return latest
        else:
            last_signature = signature
            stable_since = time.time()

        time.sleep(0.35)

    return latest


def extract_code_blocks(driver: webdriver.Chrome) -> list[CodeBlock]:
    containers = driver.find_elements(By.CSS_SELECTOR, "div._121d384")
    blocks: list[CodeBlock] = []

    for index, container in enumerate(containers, start=1):
        language = safe_child_text(container, "span.d813de27") or "text"
        code = extract_code_text(driver, container)
        blocks.append(CodeBlock(index=index, language=language, code=code))

    return blocks


def safe_child_text(element, selector: str) -> str:
    try:
        return element.find_element(By.CSS_SELECTOR, selector).text.strip()
    except Exception:
        return ""


def extract_code_text(driver: webdriver.Chrome, container) -> str:
    """
    Clone the DeepSeek code-content element, remove controls from the clone, and
    read rendered text so nested syntax-highlight spans are preserved.
    """
    script = """
        const container = arguments[0];
        const codeRoot = container.querySelector('div.efa13877');
        if (!codeRoot) return '';

        const clone = codeRoot.cloneNode(true);
        const controlSelectors = [
            'button',
            '[role="button"]',
            '[aria-label*="copy" i]',
            '[aria-label*="download" i]',
            '[title*="copy" i]',
            '[title*="download" i]',
            'svg'
        ];

        clone.querySelectorAll(controlSelectors.join(',')).forEach((node) => node.remove());
        clone.querySelectorAll('*').forEach((node) => {
            const text = (node.innerText || node.textContent || '').trim().toLowerCase();
            const looksInteractive =
                node.hasAttribute('tabindex') ||
                typeof node.onclick === 'function' ||
                /copy|download/i.test(node.getAttribute('class') || '');
            if (looksInteractive && (text === 'copy' || text === 'download')) {
                node.remove();
            }
        });

        return (clone.innerText || clone.textContent || '')
            .replace(/\\r\\n/g, '\\n')
            .replace(/\\u00a0/g, ' ')
            .replace(/[ \\t]+\\n/g, '\\n')
            .replace(/^\\n+|\\n+$/g, '');
    """
    return driver.execute_script(script, container) or ""


def save_blocks(
    blocks: Iterable[CodeBlock],
    output_dir: Path,
    overwrite: bool = False,
    include_empty: bool = True,
) -> list[tuple[CodeBlock, Path]]:
    output_dir.mkdir(parents=True, exist_ok=True)
    saved: list[tuple[CodeBlock, Path]] = []

    for sequential_index, block in enumerate(blocks, start=1):
        if not include_empty and not block.code.strip():
            continue
        extension = language_to_extension(block.language)
        filename = f"code_{sequential_index}{extension}"
        path = unique_path(output_dir, filename, overwrite=overwrite)
        path.write_text(block.code, encoding="utf-8", newline="\n")
        saved.append((block, path))

    return saved


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Extract DeepSeek chat code blocks and save them as files."
    )
    parser.add_argument(
        "--url",
        default="https://chat.deepseek.com/",
        help="DeepSeek chat URL to open before extracting.",
    )
    parser.add_argument(
        "--output-dir",
        default=str(WORKSPACE_DIR / "deepseek_extracted"),
        help="Directory where extracted code files will be saved.",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=120,
        help="Maximum seconds to wait for code blocks.",
    )
    parser.add_argument(
        "--stable-seconds",
        type=float,
        default=1.5,
        help="Seconds the code-block snapshot must stop changing before saving.",
    )
    parser.add_argument(
        "--debugger-address",
        help="Attach to an existing Chrome session, for example 127.0.0.1:9222.",
    )
    parser.add_argument(
        "--no-navigate",
        action="store_true",
        help="Do not navigate; extract from the current browser tab.",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Overwrite code_1.ext/code_2.ext instead of making unique names.",
    )
    parser.add_argument(
        "--skip-empty",
        action="store_true",
        help="Do not save empty code blocks.",
    )
    parser.add_argument(
        "--keep-browser-open",
        action="store_true",
        help="Leave the Selenium browser running after extraction.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    config = load_browser_config()
    driver = build_driver(config, debugger_address=args.debugger_address)

    try:
        if not args.no_navigate:
            driver.get(args.url)

        print("[info] Waiting for DeepSeek code blocks...")
        blocks = wait_for_code_blocks(
            driver=driver,
            timeout=args.timeout,
            stable_seconds=args.stable_seconds,
        )

        if not blocks:
            print("[warn] No DeepSeek code blocks found.")
            return 1

        saved = save_blocks(
            blocks=blocks,
            output_dir=Path(args.output_dir).resolve(),
            overwrite=args.overwrite,
            include_empty=not args.skip_empty,
        )

        for block, path in saved:
            print(f"[saved] block {block.index}: {block.language or 'text'} -> {path}")
        print(f"[done] Saved {len(saved)} file(s).")
        return 0
    except TimeoutException:
        print("[error] Timed out waiting for DeepSeek code blocks.", file=sys.stderr)
        return 2
    finally:
        if not args.keep_browser_open:
            driver.quit()


if __name__ == "__main__":
    raise SystemExit(main())
