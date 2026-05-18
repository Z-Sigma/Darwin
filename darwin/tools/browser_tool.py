import json
import os
from typing import Any, Dict, Optional

from .base import Tool, ToolContext, ToolResult


def _profile_dir(ctx: ToolContext) -> str:
    return ctx.browser_profile_dir or os.path.join(
        ctx.workspace, ".darwin_worker", "browser_profile"
    )


def _state_path(ctx: ToolContext) -> str:
    return os.path.join(_profile_dir(ctx), "storage_state.json")


def _playwright_ready() -> bool:
    try:
        from playwright.sync_api import sync_playwright  # noqa: F401
        return True
    except ImportError:
        return False


def save_browser_session(url: str, profile_dir: str, headed: bool = True, wait_seconds: int = 120) -> str:
    """Interactive login — user completes auth in a visible browser window."""
    if not _playwright_ready():
        raise RuntimeError(
            "Playwright not installed. Run: pip install playwright && playwright install chromium"
        )
    from playwright.sync_api import sync_playwright

    os.makedirs(profile_dir, exist_ok=True)
    state_path = os.path.join(profile_dir, "storage_state.json")
    with sync_playwright() as p:
        browser = p.chromium.launch(headed=headed)
        context = browser.new_context()
        page = context.new_page()
        page.goto(url, wait_until="domcontentloaded", timeout=60000)
        print(f"\n[BROWSER] Log in at: {url}")
        print(f"[BROWSER] You have {wait_seconds}s — complete login in the browser window...")
        page.wait_for_timeout(wait_seconds * 1000)
        context.storage_state(path=state_path)
        browser.close()
    return state_path


class BrowserFetchTool(Tool):
    name = "browser_fetch"
    description = (
        "Fetch a URL using a saved browser session (logged-in sites). "
        "Requires prior browser_login. Args: url, wait_until (load|networkidle, default load)."
    )

    def run(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        url = args.get("url", "")
        if not url.startswith(("http://", "https://")):
            return ToolResult(False, "Invalid url")
        state = _state_path(ctx)
        if not os.path.isfile(state):
            return ToolResult(
                False,
                "No browser session. Run: python -m darwin.cli --browser-login <url> --workspace <path>",
            )
        if not _playwright_ready():
            return ToolResult(False, "Install playwright: pip install playwright && playwright install chromium")

        from playwright.sync_api import sync_playwright

        wait = args.get("wait_until", "load")
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(headed=False)
                context = browser.new_context(storage_state=state)
                page = context.new_page()
                page.goto(url, wait_until=wait, timeout=60000)
                text = page.inner_text("body")[:12000]
                title = page.title()
                browser.close()
            return ToolResult(True, f"Title: {title}\n\n{text}", {"url": url, "title": title})
        except Exception as e:
            return ToolResult(False, str(e))


class BrowserActionTool(Tool):
    name = "browser_act"
    description = (
        "Perform actions on a page with saved session. "
        "Args: url, actions (list of {type: click|fill|press, selector, value?})."
    )

    def run(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        url = args.get("url", "")
        actions = args.get("actions") or []
        state = _state_path(ctx)
        if not os.path.isfile(state):
            return ToolResult(False, "No browser session saved.")
        if not _playwright_ready():
            return ToolResult(False, "Playwright not installed.")

        from playwright.sync_api import sync_playwright

        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(headed=False)
                context = browser.new_context(storage_state=state)
                page = context.new_page()
                if url:
                    page.goto(url, wait_until="domcontentloaded", timeout=60000)
                for act in actions:
                    kind = act.get("type", "")
                    sel = act.get("selector", "")
                    if kind == "click":
                        page.click(sel, timeout=15000)
                    elif kind == "fill":
                        page.fill(sel, act.get("value", ""), timeout=15000)
                    elif kind == "press":
                        page.press(sel, act.get("value", "Enter"))
                text = page.inner_text("body")[:8000]
                context.storage_state(path=state)
                browser.close()
            return ToolResult(True, text)
        except Exception as e:
            return ToolResult(False, str(e))


class BrowserSessionInfoTool(Tool):
    name = "browser_session"
    description = "Check if a saved browser login session exists. No args."

    def run(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        state = _state_path(ctx)
        ok = os.path.isfile(state)
        return ToolResult(
            ok,
            f"Session {'found' if ok else 'missing'} at {state}",
            {"path": state, "exists": ok},
        )
