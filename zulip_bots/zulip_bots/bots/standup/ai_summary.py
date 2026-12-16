import os
import logging
import json
import re
from typing import Any, Dict, List, Optional, Tuple
import requests


_EMPTY_BLOCKERS = {'', 'none', 'no', 'n/a', 'na', 'nil', 'nothing', 'no blockers', 'no blocker', '-'}

BLOCKERS_LABEL = "Blockers"

# OpenAI-compatible providers: (base URL, default model, API key env var)
PROVIDERS = {
    'novita': ("https://api.novita.ai/openai/v1", "deepseek/deepseek-v4.1-flash", "NOVITA_API_KEY"),
    'groq': ("https://api.groq.com/openai/v1", "openai/gpt-oss-120b", "GROQ_API_KEY"),
}


def is_empty_blocker(text: Optional[str]) -> bool:
    """True if a blocker answer means 'no blockers'."""
    return (text or '').strip().strip('.!').lower() in _EMPTY_BLOCKERS


def question_label(question: str, last_day_description: str = "yesterday") -> str:
    """
    Short section label for a standup question. The default questions map to
    '<Last day>', 'Today' and 'Blockers'; custom questions keep their own text.
    """
    q = question.lower()
    if '{last_day}' in question:
        return last_day_description[:1].upper() + last_day_description[1:]
    if 'blocker' in q or 'blocked' in q:
        return BLOCKERS_LABEL
    if 'today' in q:
        return "Today"
    return question.replace('{last_day}', last_day_description).strip().rstrip('?') or "Answer"


def to_bullets(text: Optional[str], label: str = "") -> List[str]:
    """
    Turn free text into clean bullet lines: strips a repeated leading label
    (e.g. 'Yesterday: Yesterday:'), stray '*'/'-'/'•' markers, and splits on newlines.
    """
    text = (text or '').strip()
    if not text:
        return []
    lines = []
    for raw in text.splitlines():
        line = re.sub(r'^\s*(?:[*\-•]+\s*)+', '', raw).strip()
        if label:
            line = re.sub(rf'^(?:{re.escape(label)}\s*:\s*)+', '', line, flags=re.I).strip()
            if line.lower() == label.lower():  # bare label line, no content
                continue
        if line:
            lines.append(line[0].upper() + line[1:])
    return lines


def _section(title: str, bullets: List[str]) -> str:
    body = "\n".join(f"* {b}" for b in bullets) if bullets else "* _No update_"
    return f"**{title}**\n{body}\n\n"


def _real_blockers(responses: List[Dict[str, Any]]) -> List[Tuple[str, List[str]]]:
    out = []
    for r in responses:
        for label, text in r.get('sections', []):
            if label == BLOCKERS_LABEL and not is_empty_blocker(text):
                out.append((r.get('name', 'Unknown'), to_bullets(text, label)))
    return out


class SummaryGenerator:
    """
    AI summary generator for any OpenAI-compatible chat completions API.

    Provider selection: LLM_PROVIDER ('novita' or 'groq') if set, otherwise the
    first provider whose API key is present (Novita first). LLM_MODEL overrides
    the provider's default model.

    Each response passed to generate_summary is:
        {'name': str, 'sections': [(label, answer), ...], 'complete': bool,
         'answered': int, 'total': int}
    """

    def __init__(self):
        provider = (os.getenv('LLM_PROVIDER') or '').strip().lower()
        if provider not in PROVIDERS:
            if provider:
                logging.warning(f"Unknown LLM_PROVIDER '{provider}', auto-detecting from API keys")
            provider = next((p for p, (_, _, key) in PROVIDERS.items() if os.getenv(key)), 'novita')

        base_url, default_model, key_env = PROVIDERS[provider]
        self.provider = provider
        self.api_key = os.getenv(key_env)
        self.api_base = os.getenv('LLM_BASE_URL', base_url).rstrip('/')
        legacy_model = os.getenv('GROQ_MODEL') if provider == 'groq' else None
        self.model = os.getenv('LLM_MODEL') or legacy_model or default_model
        self.timeout = int(os.getenv('LLM_TIMEOUT', '90'))

        if self.api_key:
            logging.info(f"AI summaries: provider={self.provider} model={self.model}")
        else:
            logging.warning(f"{key_env} not set. AI summary generation will not be available.")

    def is_available(self) -> bool:
        """Check if AI summary generation is available."""
        return bool(self.api_key)

    def generate_summary(self, responses: List[Dict[str, Any]], last_day_description: str = "yesterday") -> str:
        """Generate an AI summary of standup responses, falling back to the manual layout."""
        if not responses:
            return "No standup responses were received today."

        if not self.api_key:
            return self._generate_manual_summary(responses, last_day_description)

        try:
            payload_data = [
                {
                    'name': r['name'],
                    'answered_all_questions': r.get('complete', True),
                    'answers': [{'section': label, 'text': text} for label, text in r.get('sections', [])],
                }
                for r in responses
            ]
            prompt = self._build_prompt(json.dumps(payload_data, indent=2, ensure_ascii=False))
            content = self._call_api(prompt)

            if not content:
                logging.warning("AI summary empty or failed, falling back to manual summary")
                return self._generate_manual_summary(responses, last_day_description)

            # Guard against the model silently dropping people.
            missing = [r['name'] for r in responses if r['name'] not in content]
            if missing:
                logging.warning(f"AI summary omitted {missing}, falling back to manual summary")
                return self._generate_manual_summary(responses, last_day_description)

            return content

        except Exception as e:
            logging.error(f"Error generating AI summary: {e}", exc_info=True)
            return self._generate_manual_summary(responses, last_day_description)

    @staticmethod
    def _build_prompt(formatted_responses: str) -> str:
        return f"""You format team standup updates for a Zulip channel.

Produce a clean, per-person summary with light cleanup ONLY:
- Keep each person's own meaning, wording and specifics (numbers, names, times, tools). Do not invent, merge or drop facts.
- Fix typos, grammar and capitalization. Remove repeated labels (e.g. "Yesterday: Yesterday:"), greetings ("Good morning") and stray "*" or "-" characters.
- Split run-on text into short bullets (one idea per bullet). Never mix different people's updates.
- Use each answer's "section" value as its heading, in the order given.
- If a "Blockers" answer is empty, "none", "no", "n/a" or similar, OMIT that person's Blockers heading.
- If an answer is empty, write "_No update_" under its heading.
- If "answered_all_questions" is false, add "_(partial update)_" on the line after the person's name.
- Include EVERY person, using their name exactly as given.

Output EXACTLY this Markdown structure and nothing else (no preamble, no code fences):

### Highlights
* 2-3 short bullets: cross-cutting themes mentioned by several people, notable wins, and anyone who needs help. Omit this section if there is nothing notable.

### ⚠️ Blockers
* **Name**: blocker (include this section ONLY if at least one real blocker exists)

---

#### Name
**Section**
* bullet
* bullet

(repeat the "#### Name" block for every person, in the order given)

Standup responses (JSON):
{formatted_responses}"""

    def _call_api(self, prompt: str) -> Optional[str]:
        """Call the chat completions endpoint; return the summary text or None."""
        try:
            payload: Dict[str, Any] = {
                "model": self.model,
                "messages": [
                    {"role": "system", "content": "You create concise, faithful team standup summaries in Markdown."},
                    {"role": "user", "content": prompt},
                ],
                "max_tokens": int(os.getenv('LLM_MAX_TOKENS', '4000')),
                "temperature": 0.3,
                "stream": False,
            }

            # gpt-oss on Groq is a reasoning model: keep reasoning short and hidden.
            if self.provider == 'groq' and 'gpt-oss' in self.model:
                payload["reasoning_effort"] = os.getenv('GROQ_REASONING_EFFORT', 'low')
                payload["include_reasoning"] = False

            response = requests.post(
                f"{self.api_base}/chat/completions",
                headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
                json=payload,
                timeout=self.timeout,
            )
            if not response.ok:
                logging.error(f"{self.provider} API error {response.status_code} for model {self.model}: {response.text[:500]}")
                return None

            result = response.json()
            choices = result.get('choices') or []
            if not choices:
                logging.error(f"Unexpected {self.provider} API response: {str(result)[:500]}")
                return None

            choice = choices[0]
            content = (choice.get('message') or {}).get('content') or ''
            # Some models inline their reasoning; never post it.
            content = re.sub(r'<think>.*?</think>', '', content, flags=re.S).strip()
            content = re.sub(r'^```(?:markdown|md)?\s*\n(.*)\n```$', r'\1', content, flags=re.S).strip()

            if choice.get('finish_reason') == 'length':
                logging.error(f"{self.provider} summary truncated at max_tokens (usage={result.get('usage')})")
                return None
            return content or None

        except requests.exceptions.RequestException as e:
            logging.error(f"Network error calling {self.provider} API: {e}")
            return None
        except Exception as e:
            logging.error(f"Error parsing {self.provider} API response: {e}", exc_info=True)
            return None

    def _generate_manual_summary(self, responses: List[Dict[str, Any]], last_day_description: str = "yesterday") -> str:
        """Deterministic summary in the same layout as the AI one."""
        if not responses:
            return "No standup responses were received today."

        summary = ""
        blockers = _real_blockers(responses)
        if blockers:
            summary += "### ⚠️ Blockers\n"
            for name, bullets in blockers:
                summary += f"* **{name}**: {' '.join(bullets)}\n"
            summary += "\n"

        summary += "---\n\n"

        for r in responses:
            summary += f"#### {r.get('name', 'Unknown')}\n"
            if not r.get('complete', True):
                summary += f"_(partial update: {r.get('answered', '?')} of {r.get('total', '?')} questions answered)_\n\n"
            for label, text in r.get('sections', []):
                if label == BLOCKERS_LABEL and is_empty_blocker(text):
                    continue
                summary += _section(label, to_bullets(text, label))

        return summary.rstrip() + "\n"


# Backwards-compatible name
GroqSummaryGenerator = SummaryGenerator

# Create a singleton instance
summary_generator = SummaryGenerator()
