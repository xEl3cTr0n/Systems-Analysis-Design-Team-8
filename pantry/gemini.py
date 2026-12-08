"""Google Gemini calls (google-genai SDK) with Deliverable 3's failure handling.

One synchronous request, PANTRYPAL_AI_TIMEOUT_SECONDS timeout, no automatic
retries. 4xx, 5xx (429 included), timeouts, blocked or cut-off answers and
unparseable output all raise ai.AIUnavailable; the caller shows the D3
message. With search=True the model may use Google Search ("curate recipes
online") and the web sources it used are returned.
"""
import json
import logging
import os
import re

from django.conf import settings

log = logging.getLogger('pantry.ai')

BLOCKED_FINISH_REASONS = {
    'SAFETY', 'RECITATION', 'BLOCKLIST', 'PROHIBITED_CONTENT', 'SPII', 'IMAGE_SAFETY', 'LANGUAGE', 'OTHER',
}


def configured():
    return bool(os.environ.get('GEMINI_API_KEY') or os.environ.get('GOOGLE_API_KEY'))


def _timeout_errors():
    errors = []
    for module in ('httpx', 'httpx2'):
        try:
            errors.append(__import__(module).TimeoutException)
        except (ImportError, AttributeError):
            pass
    return tuple(errors)


def _transport_errors():
    errors = []
    for module in ('httpx', 'httpx2'):
        try:
            errors.append(__import__(module).HTTPError)
        except (ImportError, AttributeError):
            pass
    return tuple(errors)


def parse_json_text(text):
    """Parse a JSON object from model text, tolerating ```json fences or prose around it."""
    text = (text or '').strip()
    fenced = re.search(r'```(?:json)?\s*(\{.*\})\s*```', text, re.S)
    if fenced:
        text = fenced.group(1)
    try:
        return json.loads(text)
    except ValueError:
        start, end = text.find('{'), text.rfind('}')
        if start != -1 and end > start:
            return json.loads(text[start:end + 1])
        raise


def generate(purpose, contents, *, system=None, schema=None, search=False):
    """Call Gemini once. Returns (parsed JSON object, [{'title', 'url'}] web sources)."""
    from .ai import AIUnavailable  # local import: ai imports this module

    try:
        from google import genai
        from google.genai import errors, types
    except ImportError as exc:  # pragma: no cover - depends on the install
        log.error('%s: google-genai is not installed', purpose)
        raise AIUnavailable('google-genai not installed') from exc

    timeout_ms = int(settings.PANTRYPAL_AI_TIMEOUT_SECONDS * 1000)
    try:
        client = genai.Client(http_options=types.HttpOptions(
            timeout=timeout_ms,
            retry_options=types.HttpRetryOptions(attempts=1),  # D3: no automatic retries
        ))
    except ValueError as exc:
        log.error('%s: Gemini is not configured (set GEMINI_API_KEY)', purpose)
        raise AIUnavailable('not configured') from exc

    config = {'system_instruction': system, 'temperature': 0.7}
    if search:
        # Structured output is not combined with the search tool; JSON is asked for in the prompt.
        config['tools'] = [types.Tool(google_search=types.GoogleSearch())]
    elif schema is not None:
        config['response_mime_type'] = 'application/json'
        config['response_json_schema'] = schema

    try:
        response = client.models.generate_content(
            model=settings.GEMINI_MODEL, contents=contents, config=types.GenerateContentConfig(**config),
        )
    except errors.ClientError as exc:
        if exc.code == 429:
            log.warning('%s: Gemini rate limit (429), handled as 5xx', purpose)
        else:
            log.error('%s: Gemini returned %s: %s', purpose, exc.code, exc.status)
        raise AIUnavailable(str(exc.code)) from exc
    except errors.APIError as exc:
        log.warning('%s: Gemini returned %s', purpose, exc.code)
        raise AIUnavailable(str(exc.code)) from exc
    except _timeout_errors() as exc:
        log.warning('%s: Gemini timeout after %ss', purpose, settings.PANTRYPAL_AI_TIMEOUT_SECONDS)
        raise AIUnavailable('timeout') from exc
    except _transport_errors() as exc:
        log.warning('%s: Gemini connection failed: %s', purpose, type(exc).__name__)
        raise AIUnavailable('connection') from exc
    finally:
        client.close()

    feedback = getattr(response, 'prompt_feedback', None)
    if feedback is not None and getattr(feedback, 'block_reason', None):
        log.warning('%s: Gemini blocked the prompt (%s)', purpose, feedback.block_reason)
        raise AIUnavailable('blocked')
    candidates = response.candidates or []
    if not candidates:
        log.warning('%s: Gemini returned no candidates', purpose)
        raise AIUnavailable('empty')
    candidate = candidates[0]
    reason = getattr(candidate.finish_reason, 'name', str(candidate.finish_reason or ''))
    if reason == 'MAX_TOKENS':
        log.warning('%s: Gemini output was cut off', purpose)
        raise AIUnavailable('truncated')
    if reason in BLOCKED_FINISH_REASONS:
        log.warning('%s: Gemini stopped with %s', purpose, reason)
        raise AIUnavailable('blocked')
    try:
        data = parse_json_text(response.text)
    except (ValueError, TypeError) as exc:
        log.warning('%s: Gemini output was not valid JSON', purpose)
        raise AIUnavailable('unparseable') from exc
    if not isinstance(data, dict):
        log.warning('%s: Gemini output was not a JSON object', purpose)
        raise AIUnavailable('unparseable')
    return data, _sources(candidate)


def _sources(candidate):
    metadata = getattr(candidate, 'grounding_metadata', None)
    sources, seen = [], set()
    for chunk in (getattr(metadata, 'grounding_chunks', None) or []):
        web = getattr(chunk, 'web', None)
        url = getattr(web, 'uri', None) or ''
        if web is None or not url.startswith(('https://', 'http://')) or url in seen:
            continue
        seen.add(url)
        sources.append({'title': (web.title or web.domain or url)[:150], 'url': url})
    return sources[:8]
