"""
LLM PROVIDER SYSTEM
"""

import os, json, time, logging
from deepseek_bot import DeepSeekBot

logger = logging.getLogger("LLMProvider")

class LLMProvider:
    def stream_response(self, system_prompt: str, user_prompt: str, user_msg: str = ""):
        raise NotImplementedError()

class MockProvider(LLMProvider):
    def stream_response(self, system_prompt: str, user_prompt: str, user_msg: str = ""):
        user_lower = user_msg.lower()
        if "hello.py" in user_lower or "greet" in user_lower:
            text = "I'll update the greeting function.\n\n# file: hello.py\n<<<< SEARCH\ndef greet(name):\n    print(f\"Hello, {name}!\")\n====\ndef greet(name):\n    print(f\"Welcome to Antigravity, {name}!\")\n    return f\"Welcome, {name}\"\n>>>> REPLACE\n\n---\nSUMMARY: Updated greet()\nNEXT: Would you like tests?"
        elif "test" in user_lower:
            text = "I'll create a test file.\n\n# file: test_hello.py\n<<<< SEARCH\n\n====\nimport unittest\nfrom hello import greet\n\nclass TestGreet(unittest.TestCase):\n    def test_greet(self):\n        result = greet(\"World\")\n        self.assertIn(\"Welcome\", result)\n\nif __name__ == '__main__':\n    unittest.main()\n>>>> REPLACE\n\n---\nSUMMARY: Created test file\nNEXT: Run tests with pytest"
        elif "create" in user_lower or "new" in user_lower:
            text = "I'll create hello.py.\n\n# file: hello.py\n<<<< SEARCH\n\n====\ndef greet(name):\n    print(f\"Hello, {name}!\")\n    return f\"Hello, {name}\"\n\nif __name__ == '__main__':\n    greet(\"World\")\n>>>> REPLACE\n\n---\nSUMMARY: Created hello.py\nNEXT: File is ready"
        elif "explain" in user_lower or "how" in user_lower:
            text = "## Antigravity Features\n\n- **Read & Edit Files**: Modify any file\n- **Create New Files**: Just ask\n- **Run Commands**: Use the terminal\n- **Track Changes**: Checkpoints for undo\n\n### Patch Format\n\nWhen I suggest changes, you'll see a diff preview.\n\n---\nSUMMARY: Explained capabilities\nNEXT: Try asking me to create a file"
        else:
            text = "## What I Can Do\n\n- **Create files**: \"create hello.py\"\n- **Modify code**: \"update greeting\"\n- **Add features**: \"add error handling\"\n- **Explain code**: \"how does this work?\"\n\nWhat would you like?"
        for i in range(0, len(text), 5):
            yield text[i:i+5]; time.sleep(0.02)

class DeepSeekSeleniumProvider(LLMProvider):
    _instance = None

    def __new__(cls, *args, **kwargs):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance.bot = None
            cls._instance._initialized = False
        return cls._instance

    def __init__(self, email="", password="", headless=False):
        if not self._initialized:
            self.email = email
            self.password = password
            self.headless = headless
            self._initialized = True
        else:
            if email: self.email = email
            if password: self.password = password
            self.headless = headless

    def ensure_bot(self):
        if not self.bot or not self.bot.logged_in:
            if self.bot:
                try: self.bot.close()
                except: pass
                self.bot = None

            logger.info(f"Starting DeepSeek (headless={self.headless})...")
            self.bot = DeepSeekBot(config={"headless": self.headless})
            self.bot.start_browser()

            if self.email and self.password:
                success = self.bot.login(self.email, self.password)
                if not success:
                    self.bot.close(); self.bot = None
                    raise Exception("Failed to log in to DeepSeek.")
            else:
                raise Exception("Credentials not configured.")

            self.bot.set_modes(deepthink=False, search=False, expert=True, vision=False)
            logger.info("DeepSeek ready!")

    def set_modes(self, deepthink=False, search=False, expert=True, vision=False):
        if self.bot and self.bot.logged_in:
            self.bot.set_modes(deepthink, search, expert, vision)

    def new_chat(self):
        if self.bot and self.bot.logged_in:
            self.bot.new_chat()
            self.bot.set_modes(
                deepthink=self.bot.deepthink_enabled,
                search=self.bot.search_enabled,
                expert=self.bot.expert_enabled,
                vision=self.bot.vision_enabled
            )

    def stream_response(self, system_prompt: str, user_prompt: str, user_msg: str = ""):
        self.ensure_bot()
        combined = f"{system_prompt}\n\nUser Request:\n{user_prompt}"
        logger.info(f"Sending ({len(combined)} chars)...")
        try:
            chunk_count = 0
            for chunk in self.bot.stream_response(combined, user_msg=user_msg):
                if chunk == "[DONE]":
                    logger.info(f"Complete ({chunk_count} chunks)")
                    break
                if chunk:
                    chunk_count += 1
                    yield chunk
            if chunk_count == 0:
                yield "No response received."
        except Exception as e:
            logger.error(f"Stream error: {e}")
            yield f"Error: {str(e)}"

    def close(self):
        if self.bot:
            self.bot.close()
            self.bot = None
            DeepSeekSeleniumProvider._instance = None

class DirectAPIProvider(LLMProvider):
    def __init__(self, api_key="", model="gpt-4o", endpoint="https://api.openai.com/v1/chat/completions"):
        self.api_key = api_key; self.model = model; self.endpoint = endpoint

    def stream_response(self, system_prompt, user_prompt, user_msg=""):
        import requests
        try:
            res = requests.post(self.endpoint, json={
                "model": self.model,
                "messages": [{"role":"system","content":system_prompt},{"role":"user","content":user_prompt}],
                "stream": True
            }, headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json"
            }, stream=True, timeout=60)
            if res.status_code != 200:
                yield f"Error: {res.status_code}"; return
            for line in res.iter_lines():
                if line:
                    d = line.decode('utf-8')
                    if d.startswith("data: "):
                        ds = d[6:]
                        if ds.strip() == "[DONE]": break
                        try:
                            c = json.loads(ds).get("choices",[{}])[0].get("delta",{}).get("content","")
                            if c: yield c
                        except: pass
        except Exception as e:
            yield f"Error: {str(e)}"