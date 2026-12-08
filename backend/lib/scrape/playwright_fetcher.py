"""
Playwright-based HTML fetcher for stats.ncaa.org.

Uses Firefox to bypass Akamai bot detection that blocks Chromium.
Uses async API to avoid conflicts with pytest-asyncio in CI.
"""

import asyncio
import logging
import math
import os
import random
import time
from typing import Optional
from urllib.parse import urlsplit

from bs4 import BeautifulSoup
from playwright.async_api import Browser, Page, async_playwright

logger = logging.getLogger(__name__)


class NcaaRateLimitCircuitOpen(RuntimeError):
    """Raised after repeated NCAA block pages to stop an abusive scrape."""


class PlaywrightFetcher:
    """
    Fetches HTML using Playwright with Firefox.
    
    Firefox is used instead of Chromium because Akamai bot detection
    blocks Chromium but allows Firefox through.
    """

    BLOCK_INDICATORS = (
        'access denied',
        'queue full',
        'under heavy load',
        'too many people are accessing this website',
    )
    AKAMAI_CHALLENGE_INDICATORS = (
        'bm-verify',
        '/_sec/verify',
    )
    BLOCK_STATUSES = (403, 429)
    CLOSED_TARGET_INDICATORS = (
        'target page, context or browser has been closed',
        'browser has been closed',
        'context has been closed',
        'page has been closed',
    )
    
    def __init__(self,
                 headless: bool = True,
                 max_attempts: int = 4,
                 min_delay_seconds: float | None = None,
                 max_consecutive_blocked_fetches: int | None = None):
        self.headless = headless
        self.max_attempts = max_attempts
        if min_delay_seconds is None:
            min_delay_seconds = float(
                os.environ.get('NCAA_FETCH_DELAY_SECONDS', '4.0'))
        if not math.isfinite(min_delay_seconds):
            raise ValueError('NCAA_FETCH_DELAY_SECONDS must be finite')
        if min_delay_seconds < 0:
            raise ValueError('NCAA_FETCH_DELAY_SECONDS must be non-negative')
        self.min_delay_seconds = min_delay_seconds
        if max_consecutive_blocked_fetches is None:
            max_consecutive_blocked_fetches = int(
                os.environ.get('NCAA_MAX_CONSECUTIVE_BLOCKS', '2'))
        if max_consecutive_blocked_fetches < 1:
            raise ValueError('NCAA_MAX_CONSECUTIVE_BLOCKS must be positive')
        self.max_consecutive_blocked_fetches = max_consecutive_blocked_fetches
        self.playwright = None
        self.browser: Optional[Browser] = None
        self.page: Optional[Page] = None
        self._last_fetch_at: float | None = None
        self._blocked_until: float | None = None
        self._consecutive_blocked_fetches = 0
    
    def __enter__(self):
        """Context manager entry - launch browser"""
        logger.info("Launching Firefox browser (headless=%s)", self.headless)
        
        # Get or create event loop
        try:
            asyncio.get_running_loop()
            raise RuntimeError("Cannot use PlaywrightFetcher in async context")
        except RuntimeError as e:
            if "no running event loop" not in str(e).lower() and "cannot" not in str(e).lower():
                raise
        
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        
        async def start():
            self.playwright = await async_playwright().start()
            await self._launch_browser()
            self.page = await self._new_page()
        
        loop.run_until_complete(start())
        self._loop = loop
        
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        """Context manager exit - close browser"""
        async def stop():
            await self._close_page()
            await self._close_browser()
            if self.playwright:
                await self.playwright.stop()
                self.playwright = None
        
        if hasattr(self, '_loop'):
            self._loop.run_until_complete(stop())
            self._loop.close()

    async def _launch_browser(self):
        if not self.playwright:
            raise RuntimeError("Playwright not initialized")
        self.browser = await self.playwright.firefox.launch(headless=self.headless)

    async def _close_page(self):
        if self.page:
            try:
                await self.page.close()
            except Exception:
                pass
            self.page = None

    async def _close_browser(self):
        if self.browser:
            try:
                await self.browser.close()
            except Exception:
                pass
            self.browser = None

    async def _relaunch_browser(self):
        await self._close_page()
        await self._close_browser()
        await self._launch_browser()
        self.page = await self._new_page()

    async def _new_page(self) -> Page:
        if not self.browser:
            raise RuntimeError("Browser not initialized")
        page = await self.browser.new_page(
            user_agent='Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:120.0) Gecko/20100101 Firefox/120.0',
            viewport={'width': 1920, 'height': 1080}
        )
        await page.set_extra_http_headers({
            'Accept-Language': 'en-US,en;q=0.9',
            'Upgrade-Insecure-Requests': '1',
        })
        return page

    def _is_blocked_or_busy_html(self, html: str) -> bool:
        lowered = html.lower()
        return (any(indicator in lowered for indicator in self.BLOCK_INDICATORS)
                or (any(indicator in lowered for indicator in self.AKAMAI_CHALLENGE_INDICATORS)
                    and BeautifulSoup(html, 'html.parser').table is None))

    def _is_closed_target_error(self, error: Exception) -> bool:
        text = str(error).lower()
        return any(indicator in text for indicator in self.CLOSED_TARGET_INDICATORS)

    def _wait_before_fetch(self):
        now = time.monotonic()
        earliest_fetch_at = self._blocked_until
        if self._last_fetch_at is not None and self.min_delay_seconds > 0:
            earliest_fetch_at = max(
                earliest_fetch_at or 0,
                self._last_fetch_at + self.min_delay_seconds)
        if earliest_fetch_at is None:
            return

        delay = earliest_fetch_at - now
        if delay > 0:
            jitter = random.uniform(0, min(1.0, self.min_delay_seconds / 2))
            sleep_for = delay + jitter
            logger.debug("Sleeping %.2fs before next NCAA fetch", sleep_for)
            time.sleep(sleep_for)

    def _mark_fetch_finished(self):
        self._last_fetch_at = time.monotonic()

    def _record_blocked_fetch_failure(self):
        self._consecutive_blocked_fetches += 1
        cooldown = 20 * self._consecutive_blocked_fetches
        self._blocked_until = time.monotonic() + cooldown
        if self._consecutive_blocked_fetches >= self.max_consecutive_blocked_fetches:
            raise NcaaRateLimitCircuitOpen(
                'NCAA rate-limit circuit opened after '
                f'{self._consecutive_blocked_fetches} consecutive blocked responses')

    def _record_non_blocked_fetch_failure(self):
        self._consecutive_blocked_fetches = 0
        self._blocked_until = None

    def _record_successful_fetch(self):
        self._record_non_blocked_fetch_failure()

    def fetch(self, url: str, wait_until: str = 'networkidle', timeout: int = 30000) -> str:
        """
        Fetch HTML from URL using Playwright.
        """
        if not self.page:
            raise RuntimeError("Fetcher not initialized. Use 'with' context manager.")
        
        logger.debug(f"Fetching: {url}")
        is_team_list = urlsplit(url).path == '/team/inst_team_list'
        start = time.time()
        self._wait_before_fetch()
        
        async def fetch_async():
            last_error = None

            for attempt in range(1, self.max_attempts + 1):
                current_page = self.page
                is_blocked_response = False
                try:
                    if not current_page:
                        await self._relaunch_browser()
                        current_page = self.page

                    response = await current_page.goto(url, wait_until=wait_until, timeout=timeout)
                    status = response.status if response else None

                    if status != 200:
                        logger.warning(f"Non-200 status: {status} for {url} (attempt {attempt}/{self.max_attempts})")

                    blocked_by_status = status in self.BLOCK_STATUSES
                    html = '' if blocked_by_status else await current_page.content()
                    is_blocked_response = blocked_by_status or self._is_blocked_or_busy_html(html)
                    if is_team_list:
                        final_url = urlsplit(current_page.url)
                        destination = 'off_site'
                        if (final_url.scheme in ('http', 'https')
                                and final_url.hostname == 'stats.ncaa.org'):
                            destination = ('team_list' if final_url.path == '/team/inst_team_list'
                                           else 'other_ncaa_page')
                        logger.info('NCAA team list response: status=%s destination=%s '
                                    'blocked_or_busy=%s html_chars=%s',
                                    status, destination, is_blocked_response,
                                    None if blocked_by_status else len(html))
                    if status == 200 and not is_blocked_response:
                        self._record_successful_fetch()
                        return html, status

                    if is_blocked_response:
                        reason = (f'blocked or queue-full response (HTTP {status})'
                                  if blocked_by_status else 'blocked or queue-full html')
                        self._record_blocked_fetch_failure()
                    else:
                        reason = f'unexpected status {status}'
                    raise RuntimeError(f"NCAA fetch failed for {url}: {reason}")
                except NcaaRateLimitCircuitOpen:
                    raise
                except Exception as e:
                    if not is_blocked_response:
                        self._record_non_blocked_fetch_failure()
                    last_error = e
                    logger.warning(
                        "Fetch attempt %s/%s failed for %s: %s",
                        attempt,
                        self.max_attempts,
                        url,
                        e,
                    )
                    if attempt == self.max_attempts:
                        break

                    # Retrying the same blocked page makes rate limiting worse.
                    # The next request observes the shared cooldown instead.
                    if is_blocked_response:
                        break

                    if self._is_closed_target_error(e):
                        await self._relaunch_browser()
                    else:
                        await self._close_page()
                        self.page = await self._new_page()

                    retry_delay = 5 * attempt + random.uniform(0, 2)
                    logger.info(
                        "Cooling down %.2fs before retrying NCAA fetch", retry_delay
                    )
                    await self.page.wait_for_timeout(int(retry_delay * 1000))

            raise last_error or Exception(f"Failed to fetch {url}")
        
        try:
            html, status = self._loop.run_until_complete(fetch_async())
            
            elapsed = time.time() - start
            logger.debug(f"Fetched {url} in {elapsed:.2f}s (status={status})")
            
            return html
        
        except Exception as e:
            logger.error(f"Failed to fetch {url}: {e}")
            raise
        finally:
            self._mark_fetch_finished()
    
    def fetch_multiple(self, urls: list[str], delay: float = 1.0) -> list[str]:
        results = []
        
        for i, url in enumerate(urls):
            try:
                html = self.fetch(url)
                results.append(html)
                
                if i < len(urls) - 1 and delay > 0:
                    time.sleep(delay)
            
            except NcaaRateLimitCircuitOpen:
                raise
            except Exception as e:
                logger.warning(f"Skipping {url} due to error: {e}")
                results.append(None)
        
        return results
