"""
DEEPSEEK BOT – CLEAN VERSION
- Only extracts the LAST assistant message
- No sidebar chat history leakage
- Crash-resistant
- Persistent profile
"""

import time
import sys
import io
import os
import json
import logging
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.common.exceptions import StaleElementReferenceException, TimeoutException

logger = logging.getLogger("DeepSeekBot")
logger.setLevel(logging.INFO)
if not logger.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter('[DeepSeekBot] %(message)s'))
    logger.addHandler(handler)

DEFAULT_CONFIG = {
    "profile_dir": os.path.join(os.path.dirname(os.path.abspath(__file__)), ".chrome_profile"),
    "profile_name": "Default",
    "headless": False,
    "incognito": False,
    "window_size": "1920,1080",
    "chromedriver_path": r"C:\Users\Lenovo\.wdm\drivers\chromedriver\win64\149.0.7827.155\chromedriver-win32\chromedriver.exe",
    "extra_args": [],
    "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/149.0.0.0 Safari/537.36",
    "lock_handling": "error",
    "implicit_wait": 3,
    "page_load_timeout": 30,
}

CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".antigravity", "browser_config.json")


def load_browser_config():
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, 'r', encoding='utf-8') as f:
                return {**DEFAULT_CONFIG, **json.load(f)}
        except:
            pass
    return DEFAULT_CONFIG.copy()


class DeepSeekBot:
    def __init__(self, config=None):
        self.config = load_browser_config()
        if config:
            self.config.update(config)
        self.driver = None
        self.wait = None
        self.logged_in = False
        self.deepthink_enabled = False
        self.search_enabled = False
        self.expert_enabled = False
        self.vision_enabled = False
        self._profile_created = False
        self._first_message = True

    def _get_profile_path(self):
        return os.path.join(self.config["profile_dir"], self.config["profile_name"])

    def _clean_stale_files(self, profile_path):
        for f in ["SingletonLock", "SingletonSocket", "SingletonCookie", "lockfile"]:
            fp = os.path.join(profile_path, f)
            if os.path.exists(fp):
                try:
                    os.remove(fp)
                except:
                    pass

    def _ensure_profile_directory(self):
        pp = self._get_profile_path()
        if not os.path.exists(pp):
            os.makedirs(pp, exist_ok=True)
            self._profile_created = True
            logger.info(f"Profile created: {pp}")
        else:
            self._profile_created = False
            logger.info(f"Profile reused: {pp}")
        return pp

    def _is_profile_locked(self, profile_path):
        lock = os.path.join(profile_path, "SingletonLock")
        if os.path.exists(lock):
            try:
                with open(lock, 'rb'):
                    pass
                return True
            except:
                try:
                    os.remove(lock)
                except:
                    pass
        return False

    def _handle_locked_profile(self, profile_path):
        if self.config.get("lock_handling") == "temp_profile":
            import tempfile
            td = os.path.join(tempfile.gettempdir(), "antigravity_chrome_temp")
            os.makedirs(td, exist_ok=True)
            return td
        raise RuntimeError(f"Profile locked: {profile_path}")

    def _get_chrome_options(self, profile_path):
        opts = Options()
        parent = os.path.dirname(profile_path)
        name = os.path.basename(profile_path)
        opts.add_argument(f"--user-data-dir={parent}")
        opts.add_argument(f"--profile-directory={name}")
        if self.config.get("headless"):
            opts.add_argument("--headless=new")
        opts.add_argument(f"--window-size={self.config.get('window_size', '1920,1080')}")
        if self.config.get("incognito"):
            opts.add_argument("--incognito")
        opts.add_argument("--disable-blink-features=AutomationControlled")
        opts.add_experimental_option("excludeSwitches", ["enable-automation"])
        opts.add_experimental_option("useAutomationExtension", False)
        opts.add_argument("--no-sandbox")
        opts.add_argument("--disable-dev-shm-usage")
        opts.add_argument("--disable-gpu")
        opts.add_argument("--disable-extensions")
        opts.add_argument("--disable-logging")
        opts.add_argument("--log-level=3")
        opts.add_argument("--silent")
        opts.add_experimental_option('excludeSwitches', ['enable-logging'])
        for a in self.config.get("extra_args", []):
            opts.add_argument(a)
        return opts

    def start_browser(self):
        try:
            pp = self._ensure_profile_directory()
            self._clean_stale_files(pp)
            if self._is_profile_locked(pp):
                pp = self._handle_locked_profile(pp)
            logger.info(f"Launching Chrome (headless={self.config.get('headless')})")
            logger.info(f"Profile: {pp}")
            opts = self._get_chrome_options(pp)
            driver_path = self.config.get("chromedriver_path")
            if not driver_path or not os.path.exists(driver_path):
                import shutil
                driver_path = shutil.which("chromedriver")
                if not driver_path:
                    raise FileNotFoundError("ChromeDriver not found")
            service = Service(executable_path=driver_path, service_args=['--verbose', '--log-path=NUL'])
            sys.stderr = io.StringIO()
            self.driver = webdriver.Chrome(service=service, options=opts)
            sys.stderr = sys.__stderr__
            self.driver.implicitly_wait(3)
            self.driver.set_page_load_timeout(30)
            self.driver.execute_script(
                "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"
            )
            self.wait = WebDriverWait(self.driver, 10)
            self._check_existing_session()
            if self.logged_in:
                time.sleep(2)
            logger.info(f"Browser ready (logged_in: {self.logged_in})")
            return self.driver
        except Exception as e:
            logger.error(f"Launch failed: {e}")
            raise

    def _check_existing_session(self):
        try:
            if "chat.deepseek.com" in (self.driver.current_url or ""):
                try:
                    WebDriverWait(self.driver, 3).until(
                        EC.presence_of_element_located((By.CSS_SELECTOR, "textarea"))
                    )
                    self.logged_in = True
                    logger.info("Existing session found")
                except TimeoutException:
                    pass
        except:
            pass

    def close(self):
        if self.driver:
            try:
                logger.info("Shutting down...")
                try:
                    self.driver.get("about:blank")
                except:
                    pass
                try:
                    handles = self.driver.window_handles
                    for h in handles[1:]:
                        self.driver.switch_to.window(h)
                        self.driver.close()
                    if handles:
                        self.driver.switch_to.window(handles[0])
                except:
                    pass
                self.driver.quit()
                logger.info("Closed, profile flushed")
            except Exception as e:
                logger.warning(f"Shutdown error: {e}")
                try:
                    self.driver.quit()
                except:
                    pass
            finally:
                self.driver = None
                self.logged_in = False
                self._first_message = True

    def is_alive(self):
        try:
            return self.driver and self.driver.current_url
        except:
            return False

    def _sanitize_text(self, text):
        return ''.join(c for c in text if ord(c) <= 0xFFFF)

    def login(self, email, password):
        try:
            if self.logged_in:
                return True
            if "chat.deepseek.com" not in (self.driver.current_url or ""):
                self.driver.get("https://chat.deepseek.com/")
            try:
                WebDriverWait(self.driver, 5).until(
                    EC.presence_of_element_located((By.CSS_SELECTOR, "textarea"))
                )
                self.logged_in = True
                return True
            except TimeoutException:
                pass
            self.driver.get("https://chat.deepseek.com/login")
            email_input = self.wait.until(
                EC.presence_of_element_located(
                    (By.CSS_SELECTOR, "input[type='email'], input.ds-input__input")
                )
            )
            email_input.click()
            email_input.clear()
            email_input.send_keys(email)
            try:
                WebDriverWait(self.driver, 3).until(
                    EC.element_to_be_clickable((By.XPATH, "//*[contains(text(),'Next')]"))
                ).click()
            except TimeoutException:
                pass
            pwd_input = self.wait.until(
                EC.presence_of_element_located((By.CSS_SELECTOR, "input[type='password']"))
            )
            pwd_input.click()
            pwd_input.clear()
            pwd_input.send_keys(password)
            pwd_input.send_keys(Keys.RETURN)
            try:
                WebDriverWait(self.driver, 10).until(
                    EC.presence_of_element_located((By.CSS_SELECTOR, "textarea"))
                )
                self.logged_in = True
                return True
            except TimeoutException:
                pass
            if "login" not in self.driver.current_url.lower():
                self.logged_in = True
                return True
            return False
        except Exception as e:
            logger.error(f"Login error: {e}")
            return False

    def _wait_for_modes_ready(self):
        time.sleep(1.5)
        try:
            WebDriverWait(self.driver, 5).until(
                EC.presence_of_element_located(
                    (By.CSS_SELECTOR, "div.ds-toggle-button, div.dfb78875")
                )
            )
            return True
        except TimeoutException:
            return False

    def toggle_deepthink(self, enable=True):
        try:
            self._wait_for_modes_ready()
            for btn in self.driver.find_elements(By.CSS_SELECTOR, "div.ds-toggle-button, div.f79352dc"):
                try:
                    if 'M7.06431' in (btn.get_attribute('innerHTML') or '') or 'DeepThink' in (btn.text or ''):
                        is_pressed = btn.get_attribute('aria-pressed') == 'true'
                        if enable != is_pressed:
                            btn.click()
                            time.sleep(0.5)
                        self.deepthink_enabled = enable
                        return True
                except:
                    continue
            return False
        except Exception as e:
            logger.error(f"DeepThink toggle error: {e}")
            return False

    def toggle_search(self, enable=True):
        try:
            self._wait_for_modes_ready()
            for btn in self.driver.find_elements(By.CSS_SELECTOR, "div.ds-toggle-button, div.f79352dc"):
                try:
                    if 'M7 0.150391' in (btn.get_attribute('innerHTML') or '') or 'Search' in (btn.text or ''):
                        is_pressed = btn.get_attribute('aria-pressed') == 'true'
                        if enable != is_pressed:
                            btn.click()
                            time.sleep(0.5)
                        self.search_enabled = enable
                        return True
                except:
                    continue
            return False
        except Exception as e:
            logger.error(f"Search toggle error: {e}")
            return False

    def toggle_expert(self, enable=True):
        try:
            self._wait_for_modes_ready()
            for btn in self.driver.find_elements(By.CSS_SELECTOR, "div.dfb78875"):
                try:
                    if 'Expert' in btn.text:
                        parent = btn.find_element(By.XPATH, "..")
                        is_active = 'active' in parent.get_attribute('class').lower()
                        if enable != is_active:
                            btn.click()
                            time.sleep(0.5)
                        self.expert_enabled = enable
                        return True
                except:
                    continue
            self.expert_enabled = True
            return False
        except Exception as e:
            logger.error(f"Expert toggle error: {e}")
            return False

    def toggle_vision(self, enable=True):
        try:
            self._wait_for_modes_ready()
            for btn in self.driver.find_elements(By.CSS_SELECTOR, "div.dfb78875"):
                try:
                    if 'Vision' in btn.text:
                        parent = btn.find_element(By.XPATH, "..")
                        is_active = 'active' in parent.get_attribute('class').lower()
                        if enable != is_active:
                            btn.click()
                            time.sleep(0.5)
                        self.vision_enabled = enable
                        return True
                except:
                    continue
            return False
        except Exception as e:
            logger.error(f"Vision toggle error: {e}")
            return False

    def set_modes(self, deepthink=False, search=False, expert=True, vision=False):
        self._wait_for_modes_ready()
        self.toggle_deepthink(deepthink)
        if not deepthink:
            self.toggle_search(search)
        else:
            self.search_enabled = False
        self.toggle_expert(expert)
        self.toggle_vision(vision)

    def new_chat(self):
        try:
            for sel in [
                "//button[contains(text(), 'New Chat')]",
                "//div[contains(text(), 'New Chat')]",
            ]:
                try:
                    btn = self.driver.find_element(By.XPATH, sel)
                    if btn.is_displayed():
                        btn.click()
                        time.sleep(2)
                        self._first_message = True
                        self._wait_for_modes_ready()
                        return True
                except:
                    continue
            self.driver.get("https://chat.deepseek.com/")
            time.sleep(3)
            self._first_message = True
            self._wait_for_modes_ready()
            return True
        except Exception as e:
            logger.error(f"New chat error: {e}")
            return False

    def _type_multiline(self, element, text):
        text = self._sanitize_text(text)
        for i, line in enumerate(text.split('\n')):
            if i > 0:
                element.send_keys(Keys.SHIFT, Keys.ENTER)
                time.sleep(0.02)
            element.send_keys(line)
            time.sleep(0.02)

    def is_still_generating(self):
        if not self.driver:
            return False
        try:
            return self.driver.find_element(By.CSS_SELECTOR, "button[class*='stop']").is_displayed()
        except:
            pass
        try:
            return self.driver.find_element(By.CSS_SELECTOR, "[class*='generating']").is_displayed()
        except:
            pass
        return False

    # ================================================================
    #  STREAM RESPONSE - ONLY EXTRACTS LAST ASSISTANT MESSAGE
    # ================================================================

    def _set_clipboard_text(self, text):
        try:
            import subprocess
            # Use clip.exe to set clipboard content in Windows (preserves unicode via utf-16)
            p = subprocess.Popen(['clip'], stdin=subprocess.PIPE)
            p.communicate(input=text.encode('utf-16'))
            return True
        except Exception as e:
            logger.error(f"Clipboard copy failed: {e}")
            return False

    def stream_response(self, message, user_msg=None, wait_time=120):
        try:
            if not self.logged_in:
                yield "Error: Not logged in"
                yield "[DONE]"
                return
            if not self.is_alive():
                yield "Error: Browser session died"
                yield "[DONE]"
                return

            self._first_message = False

            message = self._sanitize_text(message)
            if user_msg:
                user_msg = self._sanitize_text(user_msg)

            try:
                current_url = self.driver.current_url
                if "deepseek.com" not in current_url or "login" in current_url:
                    self.driver.get("https://chat.deepseek.com/")
                    time.sleep(2)
            except:
                yield "Error: Browser connection lost."
                yield "[DONE]"
                return

            try:
                textarea = self.wait.until(
                    EC.presence_of_element_located((By.CSS_SELECTOR, "textarea"))
                )
            except TimeoutException:
                yield "Error: Chat input not found."
                yield "[DONE]"
                return
            except:
                yield "Error: Browser error."
                yield "[DONE]"
                return

            try:
                textarea.click()
                time.sleep(0.2)
                textarea.send_keys(Keys.CONTROL, 'a')
                textarea.send_keys(Keys.BACKSPACE)
                time.sleep(0.1)
                
                if self._set_clipboard_text(message):
                    textarea.send_keys(Keys.CONTROL, 'v')
                    logger.info(f"Message pasted via clipboard ({len(message)} chars)")
                else:
                    self._type_multiline(textarea, message)
                    logger.info(f"Message typed manually ({len(message)} chars)")

                time.sleep(0.2)
                textarea.send_keys(Keys.RETURN)
            except Exception as e:
                logger.error(f"Failed to send message: {e}")
                yield "Error: Failed to send message."
                yield "[DONE]"
                return

            time.sleep(3)
            last_text = ""
            stable_count = 0
            start = time.time()
            crash_count = 0

            while time.time() - start < wait_time:
                try:
                    # ---- GET ONLY THE LAST ASSISTANT MESSAGE ----
                    # Look for message elements in the main chat area only
                    all_messages = self.driver.find_elements(
                        By.CSS_SELECTOR,
                        "div[class*='message'], div[class*='bubble'], div.ds-markdown, div[class*='response'], div[class*='assistant']"
                    )

                    if all_messages:
                        # Get the LAST one (most recent response)
                        last_msg = all_messages[-1]

                        # Get text from ONLY this element
                        resp = last_msg.text.strip() if last_msg.text else ""

                        # Clean artifacts
                        resp = resp.replace("DeepThink", "") \
                                   .replace("Search", "") \
                                   .replace("AI-generated, for reference only", "") \
                                   .replace("Copy", "") \
                                   .replace("Download", "")

                        if resp and len(resp) > len(last_text):
                            chunk = resp[len(last_text):]
                            yield chunk
                            last_text = resp
                            stable_count = 0
                            crash_count = 0
                        elif resp and resp == last_text and len(last_text) > 10:
                            if not self.is_still_generating():
                                stable_count += 1
                                if stable_count >= 2:
                                    logger.info(f"Complete ({len(last_text)} chars)")
                                    yield "[DONE]"
                                    return
                            else:
                                stable_count = 0
                    else:
                        # Fallback: try to find newest response in chat area
                        try:
                            chat_area = self.driver.find_element(
                                By.CSS_SELECTOR,
                                "div[class*='chat'], div[class*='conversation'], div[class*='thread'], div[class*='messages']"
                            )
                            children = chat_area.find_elements(By.XPATH, "./*")
                            if children:
                                resp = children[-1].text.strip()
                                if resp and len(resp) > len(last_text):
                                    chunk = resp[len(last_text):]
                                    yield chunk
                                    last_text = resp
                                    stable_count = 0
                                    crash_count = 0
                        except:
                            pass

                except StaleElementReferenceException:
                    time.sleep(0.3)
                    continue
                except:
                    crash_count += 1
                    if crash_count >= 3:
                        logger.error("Browser crashed")
                        if last_text:
                            yield "\n\n[Browser crashed - partial response shown]"
                        else:
                            yield "Error: Browser crashed."
                        yield "[DONE]"
                        return
                    time.sleep(1)
                    continue
                time.sleep(0.6)

            if last_text:
                try:
                    copied_text = self.copy_entire_response_text()
                    if copied_text:
                        yield f"\n[FINAL_COPY]\n{copied_text}"
                except:
                    pass
                yield "[DONE]"
            else:
                yield "No response received"
                yield "[DONE]"
        except Exception as e:
            logger.error(f"Stream error: {e}")
            yield f"Error: {str(e)}"
            yield "[DONE]"

    def copy_entire_response_text(self):
        try:
            # SCROLLING: Scroll to bottom first to ensure latest message is loaded
            self.driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
            time.sleep(0.5)

            # 1. Find all assistant message containers
            all_messages = self.driver.find_elements(
                By.CSS_SELECTOR,
                "div[class*='message'], div[class*='bubble'], div.ds-markdown, div[class*='response'], div[class*='assistant']"
            )
            if not all_messages:
                logger.warning("No assistant messages found for copying.")
                return ""

            # 2. For the latest message:
            last_msg = all_messages[-1]
            
            # a. Find copy button inside it using selector
            copy_btn = None
            try:
                xpath_selector = ".//*[local-name()='svg']//*[local-name()='path' and contains(@d, 'M6.14929 4.02032')]/ancestor::div[@role='button']"
                copy_btn = last_msg.find_element(By.XPATH, xpath_selector)
            except Exception:
                try:
                    copy_btn = last_msg.find_element(By.XPATH, ".//svg[contains(@path, 'M6.14929 4.02032')]/ancestor::div[@role='button']")
                except Exception:
                    for btn in last_msg.find_elements(By.XPATH, ".//div[@role='button']"):
                        html = btn.get_attribute("innerHTML") or ""
                        if "M6.14929 4.02032" in html or "copy" in html.lower():
                            copy_btn = btn
                            break

            full_text = ""
            if copy_btn:
                # b. Click it
                self.driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", copy_btn)
                time.sleep(0.2)
                copy_btn.click()
                time.sleep(0.5)

                # c. Read clipboard: driver.execute_script("return navigator.clipboard.readText()")
                try:
                    full_text = self.driver.execute_script("return navigator.clipboard.readText()")
                except Exception:
                    pass

                # Fallback to python OS clipboard reading using PowerShell if JS fails
                if not full_text:
                    try:
                        import subprocess
                        full_text = subprocess.check_output(['powershell', '-NoProfile', '-Command', 'Get-Clipboard'], text=True).strip()
                    except Exception:
                        pass

            # FALLBACK: If clipboard fails, use element.text of the message container
            if not full_text:
                full_text = last_msg.text.strip()

            return full_text

        except Exception as e:
            logger.error(f"Failed to copy assistant response: {e}")
            return ""

    def extract_code_from_copied_text(self, text):
        if not text:
            return ""
        
        # d. Parse code blocks from full text using regex: ```(\w+)?\n(.*?)```
        import re
        matches_md = re.findall(r"```(\w+)?\n(.*?)```", text, re.DOTALL)
        
        matches_custom = []
        matches_custom_raw = re.findall(r"([A-Za-z0-9_.+-]+)(?:\s+(?:file|filename|path)\s*=\s*([^\s`{]+))?\s*\{\{\n?(.*?)\n?\}\}\1\.end", text, re.DOTALL | re.IGNORECASE)
        for item in matches_custom_raw:
            matches_custom.append(item[2].strip())
            
        # e. Take the LAST code block match (latest/final code)
        if matches_custom:
            return matches_custom[-1]
            
        if matches_md:
            return matches_md[-1][1].strip()
            
        return text