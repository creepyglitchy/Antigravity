"""
LLM PROVIDER SYSTEM - Selenium Only
"""

import os
import json
import time
import logging
from deepseek_bot import DeepSeekBot

logger = logging.getLogger("LLMProvider")

class LLMProvider:
    def stream_response(self, system_prompt: str, user_prompt: str, user_msg: str = ""):
        raise NotImplementedError()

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
            if email: 
                self.email = email
            if password: 
                self.password = password
            self.headless = headless

    def ensure_bot(self):
        if not self.bot or not self.bot.logged_in:
            if self.bot:
                try: 
                    self.bot.close()
                except: 
                    pass
                self.bot = None

            logger.info(f"Starting DeepSeek (headless={self.headless})...")
            self.bot = DeepSeekBot(config={"headless": self.headless})
            self.bot.start_browser()

            if self.email and self.password:
                success = self.bot.login(self.email, self.password)
                if not success:
                    self.bot.close()
                    self.bot = None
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