import os
import logging
import json
import datetime
import re
from typing import Any, Dict, List, Optional
import requests


_EMPTY_BLOCKERS = {'', 'none', 'no', 'n/a', 'na', 'nil', 'nothing', 'no blockers', 'no blocker', '-'}


def is_empty_blocker(text: Optional[str]) -> bool:
    """True if a blocker answer means 'no blockers'."""
    return (text or '').strip().strip('.!').lower() in _EMPTY_BLOCKERS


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
        line = re.sub(r'^\s*(?:[*\-\u2022]+\s*)+', '', raw).strip()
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


class GroqSummaryGenerator:
    """
    AI Summary generator using Groq API for fast, cheap LLM inference.
    """

    def __init__(self):
        self.api_key = os.getenv('GROQ_API_KEY')
        self.api_base = "https://api.groq.com/openai/v1"
        self.model = os.getenv('GROQ_MODEL', 'openai/gpt-oss-120b')  # Fast, cheap model

        if not self.api_key:
            logging.warning("GROQ_API_KEY not set. AI summary generation will not be available.")

    def is_available(self) -> bool:
        """Check if AI summary generation is available."""
        return bool(self.api_key)

    def generate_summary(self, responses: List[Dict[str, str]], last_day_description: str = "yesterday") -> str:
        """
        Generate an AI summary of standup responses using Groq.
        """
        if not responses:
            return "No standup responses were received today."

        if not self.api_key:
            logging.warning("Groq API key not available, falling back to manual summary")
            return self._generate_manual_summary(responses, last_day_description)

        try:
            # Format the responses for the prompt
            formatted_responses = json.dumps(responses, indent=2)

            # Create the prompt optimized for Llama
            last_day_label = last_day_description.capitalize()
            prompt = f"""You are an assistant that formats team standup updates for a Zulip channel.

Produce a clean, per-person summary with light cleanup ONLY:
- Keep each person's own meaning, wording and specifics (numbers, names, times, tools). Do not invent or drop facts.
- Fix typos, grammar and capitalization. Remove repeated labels (e.g. "Yesterday: Yesterday:"), greetings ("Good morning") and stray "*" or "-" characters.
- Split run-on text into short bullets (one idea per bullet). Do not merge different people's updates.
- If a blocker is empty, "none", "no", "n/a" or similar, OMIT the Blockers line for that person.
- If nothing was reported for a field, write "_No update_".

Output EXACTLY this Markdown structure and nothing else:

### Highlights
* 2-3 short bullets: cross-cutting issues mentioned by several people, wins (e.g. demos booked), and anyone who needs help. Omit this whole section if there is nothing notable.

### ⚠️ Blockers
* **Name**: blocker (include this section ONLY if at least one real blocker exists)

---

#### Name
**{last_day_label}**
* bullet
* bullet

**Today**
* bullet
* bullet

**Blockers**
* blocker (only if a real blocker exists)

(repeat the "#### Name" block for every person, in the order given)

Standup Responses:
{formatted_responses}

Summary:"""

            # Call the Groq API
            response = self._call_groq_api(prompt)

            if response:
                return response
            else:
                logging.warning("Groq API call failed, falling back to manual summary")
                return self._generate_manual_summary(responses, last_day_description)

        except Exception as e:
            logging.error(f"Error generating AI summary with Groq: {e}")
            return self._generate_manual_summary(responses, last_day_description)

    def _call_groq_api(self, prompt: str) -> Optional[str]:
        """
        Make a request to the Groq API.
        """
        try:
            headers = {
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json"
            }

            payload = {
                "model": self.model,
                "messages": [
                    {
                        "role": "system",
                        "content": "You are a helpful assistant that creates concise, professional team standup summaries."
                    },
                    {
                        "role": "user",
                        "content": prompt
                    }
                ],
                "max_tokens": 1500,  # Room for per-person detail
                "temperature": 0.3,  # Lower temperature for consistent summaries
                "top_p": 1,
                "stream": False
            }

            # gpt-oss models are reasoning models: keep reasoning short so the
            # token budget goes to the summary, and hide it from the output.
            if 'gpt-oss' in self.model:
                payload["reasoning_effort"] = os.getenv('GROQ_REASONING_EFFORT', 'low')
                payload["include_reasoning"] = False

            response = requests.post(
                f"{self.api_base}/chat/completions",
                headers=headers,
                json=payload,
                timeout=30
            )

            if not response.ok:
                logging.error(f"Groq API error {response.status_code} for model {self.model}: {response.text[:500]}")
            response.raise_for_status()

            result = response.json()

            if 'choices' in result and len(result['choices']) > 0:
                return result['choices'][0]['message']['content'].strip()
            else:
                logging.error(f"Unexpected Groq API response format: {result}")
                return None

        except requests.exceptions.RequestException as e:
            logging.error(f"Network error calling Groq API: {e}")
            return None
        except Exception as e:
            logging.error(f"Error parsing Groq API response: {e}")
            return None

    def _generate_manual_summary(self, responses: List[Dict[str, str]], last_day_description: str = "yesterday") -> str:
        """
        Generate a manual summary when AI is not available.
        """
        if not responses:
            return "No standup responses were received today."

        today = datetime.datetime.now().strftime('%Y-%m-%d')
        day_label = last_day_description.capitalize()

        real_blockers = [
            (r.get('name', 'Unknown'), to_bullets(r.get('blockers'), 'Blockers'))
            for r in responses if not is_empty_blocker(r.get('blockers'))
        ]

        summary = f"### Daily Standup Summary - {today}\n"
        summary += f"{len(responses)} participant(s)\n\n"

        if real_blockers:
            summary += "### ⚠️ Blockers\n"
            for name, bullets in real_blockers:
                summary += f"* **{name}**: {' '.join(bullets)}\n"
            summary += "\n"

        summary += "---\n\n"

        for r in responses:
            summary += f"#### {r.get('name', 'Unknown')}\n"
            summary += _section(day_label, to_bullets(r.get('yesterday'), day_label))
            summary += _section("Today", to_bullets(r.get('today'), 'Today'))
            if not is_empty_blocker(r.get('blockers')):
                summary += _section("Blockers", to_bullets(r.get('blockers'), 'Blockers'))

        return summary.rstrip() + "\n"

# Create a singleton instance
summary_generator = GroqSummaryGenerator()
