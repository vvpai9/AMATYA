"""core/browser_use_agent.py — Browser Use (browser-use/browser-use) autonomous web agent adapter.

Provides high-level natural-language browser automation using `browser_use` +
AMATYA's configured Gemini API key, with lazy imports so boot latency is zero.
"""
from __future__ import annotations

import asyncio
import importlib.util
import os
from typing import Any


def is_browser_use_available() -> bool:
    return importlib.util.find_spec("browser_use") is not None


async def _run_browser_use_async(
    task: str,
    headless: bool = False,
    max_steps: int = 15,
    model_name: str = "gemini-2.5-flash",
) -> dict[str, Any]:
    from browser_use import Agent, Browser
    from memory.config_manager import get_gemini_key

    api_key = os.environ.get("GOOGLE_API_KEY") or os.environ.get("GEMINI_API_KEY") or get_gemini_key()
    if not api_key:
        return {
            "ok": False,
            "error": "No Gemini API key configured for Browser Use agent. Configure gemini_api_key first.",
        }

    # Resolve ChatGoogle from browser_use (v0.2+) or langchain_google_genai
    llm = None
    try:
        from browser_use import ChatGoogle
        llm = ChatGoogle(model=model_name, api_key=api_key)
    except Exception:
        try:
            from langchain_google_genai import ChatGoogleGenerativeAI
            llm = ChatGoogleGenerativeAI(model=model_name, google_api_key=api_key)
        except Exception as exc:
            return {"ok": False, "error": f"Failed to initialize Browser Use LLM adapter: {exc}"}

    browser = Browser(headless=headless)
    try:
        agent = Agent(task=task, llm=llm, browser=browser)
        history = await agent.run(max_steps=max_steps)
        final_res = history.final_result() if hasattr(history, "final_result") else str(history)
        return {
            "ok": True,
            "result": str(final_res or "Browser task completed."),
            "steps": len(history.history) if hasattr(history, "history") else 0,
        }
    finally:
        try:
            await browser.close()
        except Exception:
            pass


def run_browser_use_task(
    task: str,
    headless: bool = False,
    max_steps: int = 15,
    model_name: str = "gemini-2.5-flash",
) -> dict[str, Any]:
    """Execute a natural-language browser task via browser-use synchronously."""
    if not task or not task.strip():
        return {"ok": False, "error": "A non-empty browser task description is required."}
    if not is_browser_use_available():
        return {
            "ok": False,
            "error": "browser-use is not installed. Run: pip install browser-use",
        }
    try:
        return asyncio.run(
            _run_browser_use_async(
                task=task.strip(),
                headless=headless,
                max_steps=max_steps,
                model_name=model_name,
            )
        )
    except Exception as exc:
        return {"ok": False, "error": f"Browser Use execution failed: {exc}"}

