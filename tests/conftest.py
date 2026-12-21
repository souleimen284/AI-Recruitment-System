"""Test settings, applied before any project module is imported.

Tests must never touch the real database, uploads or API keys in .env.
"""

import os
import tempfile

_tmp = tempfile.mkdtemp(prefix="recruitment-tests-")
os.environ["API_DATABASE_URL"] = f"sqlite:///{_tmp}/test.db"
os.environ["UPLOAD_DIR"] = f"{_tmp}/uploads"
os.environ["PUBLIC_BASE_URL"] = "http://localhost:8080"
os.environ["RECORDINGS_DIR"] = f"{_tmp}/recordings"
os.environ["BENCHMARK_DIR"] = f"{_tmp}/benchmarks"
os.environ["TTS_CACHE_DIR"] = f"{_tmp}/tts_cache"
os.environ["VOICES_DIR"] = f"{_tmp}/voices"
os.environ["TTS_ENGINE"] = "browser"  # tests never download voices; TTS tests patch the engine
# Real keys in .env must not be used by tests (python-dotenv does not override set variables).
os.environ["GROQ_API_KEY"] = ""
os.environ["OPENROUTER_API_KEY"] = ""
