from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
import re
from typing import Any, List

import requests

from config import (
    ENABLE_NETSEARCH,
    ENABLE_RESEARCH_FACTCHECK,
    GROQ_API_KEY,
    GROQ_MODEL,
    NETSEARCH_MAX_SNIPPETS,
    RESEARCH_CACHE_SECONDS,
    RESEARCH_MAX_CLAIMS,
    RESEARCH_MAX_PAPERS_PER_CLAIM,
)


class GroqServiceError(Exception):
    def __init__(self, message: str, user_message: str | None = None):
        super().__init__(message)
        self.user_message = user_message or "AI is temporarily unavailable."


class GroqSuggestionService:
    _quota_retry_until: datetime | None = None
    _max_retry_seconds = 300
    _research_cache: dict[str, dict[str, Any]] = {}

    @staticmethod
    def _extract_retry_seconds(response: requests.Response, payload: object, default_seconds: int = 30) -> int:
        retry_after = response.headers.get("Retry-After", "").strip()
        if retry_after.isdigit():
            return max(5, min(int(retry_after), GroqSuggestionService._max_retry_seconds))

        if isinstance(payload, dict):
            error_info = payload.get("error", {})
            if isinstance(error_info, dict):
                message = str(error_info.get("message", ""))
                match = re.search(r"retry in\s+([0-9]+(?:\.[0-9]+)?)s", message, flags=re.IGNORECASE)
                if match:
                    return max(5, min(int(float(match.group(1))), GroqSuggestionService._max_retry_seconds))

        return default_seconds

    @staticmethod
    def _parse_json_object(raw: str) -> dict[str, Any]:
        text = (raw or "").strip()
        if not text:
            return {}

        fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.DOTALL)
        if fenced:
            text = fenced.group(1).strip()

        try:
            parsed = json.loads(text)
            return parsed if isinstance(parsed, dict) else {}
        except Exception:
            start = text.find("{")
            end = text.rfind("}")
            if start >= 0 and end > start:
                try:
                    parsed = json.loads(text[start : end + 1])
                    return parsed if isinstance(parsed, dict) else {}
                except Exception:
                    return {}
            return {}

    @staticmethod
    def _content_signature(title: str, content: str) -> str:
        seed = f"{title.strip()}::{content[:4000].strip()}"
        return hashlib.sha256(seed.encode("utf-8")).hexdigest()

    @staticmethod
    def _search_web_context(title: str, content: str) -> list[str]:
        if not ENABLE_NETSEARCH:
            return []

        query_seed = (title or "").strip() or " ".join((content or "").split()[:18])
        if not query_seed:
            return []

        try:
            response = requests.get(
                "https://api.duckduckgo.com/",
                params={
                    "q": query_seed,
                    "format": "json",
                    "no_html": "1",
                    "skip_disambig": "1",
                },
                timeout=8,
            )
            if response.status_code >= 400:
                return []
            payload = response.json()
        except Exception:
            return []

        snippets: list[str] = []

        abstract = str(payload.get("AbstractText", "")).strip()
        if abstract:
            snippets.append(abstract)

        related_topics = payload.get("RelatedTopics", [])
        if isinstance(related_topics, list):
            for item in related_topics:
                if len(snippets) >= NETSEARCH_MAX_SNIPPETS:
                    break
                if isinstance(item, dict) and "Text" in item:
                    text = str(item.get("Text", "")).strip()
                    if text:
                        snippets.append(text)

        return snippets[:NETSEARCH_MAX_SNIPPETS]

    @staticmethod
    def _search_semantic_scholar(query: str, max_items: int) -> list[dict[str, str]]:
        if not query.strip():
            return []

        try:
            response = requests.get(
                "https://api.semanticscholar.org/graph/v1/paper/search",
                params={
                    "query": query,
                    "limit": max_items,
                    "fields": "title,year,abstract,url,venue,citationCount",
                },
                timeout=8,
            )
            if response.status_code >= 400:
                return []
            payload = response.json()
        except Exception:
            return []

        papers: list[dict[str, str]] = []
        for item in payload.get("data", []) if isinstance(payload, dict) else []:
            if not isinstance(item, dict):
                continue
            papers.append(
                {
                    "source": "SemanticScholar",
                    "title": str(item.get("title", "")).strip(),
                    "year": str(item.get("year", "")).strip(),
                    "summary": str(item.get("abstract", "")).strip()[:500],
                    "url": str(item.get("url", "")).strip(),
                    "venue": str(item.get("venue", "")).strip(),
                    "citations": str(item.get("citationCount", "")).strip(),
                }
            )
        return papers[:max_items]

    @staticmethod
    def _search_crossref(query: str, max_items: int) -> list[dict[str, str]]:
        if not query.strip():
            return []

        try:
            response = requests.get(
                "https://api.crossref.org/works",
                params={
                    "query.bibliographic": query,
                    "rows": max_items,
                    "select": "title,published-print,published-online,container-title,DOI,URL,abstract",
                },
                timeout=8,
            )
            if response.status_code >= 400:
                return []
            payload = response.json()
        except Exception:
            return []

        items = payload.get("message", {}).get("items", []) if isinstance(payload, dict) else []
        papers: list[dict[str, str]] = []
        for item in items:
            if not isinstance(item, dict):
                continue

            titles = item.get("title", [])
            journals = item.get("container-title", [])
            title = str(titles[0]).strip() if isinstance(titles, list) and titles else ""
            journal = str(journals[0]).strip() if isinstance(journals, list) and journals else ""

            year = ""
            published_online = item.get("published-online", {}).get("date-parts", [])
            published_print = item.get("published-print", {}).get("date-parts", [])
            date_parts = published_online or published_print
            if isinstance(date_parts, list) and date_parts and isinstance(date_parts[0], list) and date_parts[0]:
                year = str(date_parts[0][0])

            papers.append(
                {
                    "source": "Crossref",
                    "title": title,
                    "year": year,
                    "summary": re.sub(r"<[^>]+>", "", str(item.get("abstract", "")).strip())[:500],
                    "url": str(item.get("URL", "")).strip(),
                    "venue": journal,
                    "citations": "",
                }
            )
        return papers[:max_items]

    @staticmethod
    def _call_groq(messages: list[dict], max_tokens: int = 280, temperature: float = 0.35) -> str:
        if not GROQ_API_KEY:
            raise GroqServiceError(
                "GROQ_API not configured",
                "GROQ_API is not configured. Showing local guidance.",
            )

        now = datetime.now(timezone.utc)
        if GroqSuggestionService._quota_retry_until:
            max_until = now + timedelta(seconds=GroqSuggestionService._max_retry_seconds)
            if GroqSuggestionService._quota_retry_until > max_until:
                GroqSuggestionService._quota_retry_until = max_until

        if GroqSuggestionService._quota_retry_until and now < GroqSuggestionService._quota_retry_until:
            wait_seconds = int((GroqSuggestionService._quota_retry_until - now).total_seconds())
            wait_seconds = max(1, min(wait_seconds, GroqSuggestionService._max_retry_seconds))
            raise GroqServiceError(
                "AI cooldown active",
                f"AI rate limit reached. Retrying in about {wait_seconds}s.",
            )

        response = requests.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {GROQ_API_KEY}",
                "Content-Type": "application/json",
            },
            timeout=18,
            json={
                "model": GROQ_MODEL,
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
            },
        )

        if response.status_code >= 400:
            try:
                payload = response.json()
            except Exception:
                payload = {}

            retry_seconds = GroqSuggestionService._extract_retry_seconds(response, payload)
            if response.status_code == 429:
                GroqSuggestionService._quota_retry_until = now + timedelta(seconds=retry_seconds)
                raise GroqServiceError(
                    "AI quota exceeded",
                    f"AI rate limit exceeded. Showing local guidance for now (retry ~{retry_seconds}s).",
                )

            error_info = payload.get("error", {}) if isinstance(payload, dict) else {}
            message = str(error_info.get("message", ""))
            raise GroqServiceError(
                f"Groq request failed with status {response.status_code}: {message}",
                "AI provider is temporarily unavailable. Showing local guidance.",
            )

        payload = response.json()
        content = (
            payload.get("choices", [{}])[0]
            .get("message", {})
            .get("content", "")
            .strip()
        )
        if not content:
            raise GroqServiceError(
                "Groq response empty",
                "AI returned no content. Showing local guidance.",
            )
        return content

    @staticmethod
    def _extract_claims(title: str, content: str) -> list[str]:
        prompt = (
            "Extract up to 5 concrete, checkable factual claims from the draft. "
            "Return strict JSON only: {\"claims\": [\"...\"]}. "
            "Skip opinions and stylistic statements."
        )
        text = GroqSuggestionService._call_groq(
            messages=[
                {"role": "system", "content": prompt},
                {
                    "role": "user",
                    "content": f"Title: {title or '(none)'}\nDraft:\n{(content or '')[:9000]}",
                },
            ],
            max_tokens=220,
            temperature=0.1,
        )

        parsed = GroqSuggestionService._parse_json_object(text)
        raw_claims = parsed.get("claims", []) if isinstance(parsed, dict) else []
        if not isinstance(raw_claims, list):
            return []

        claims = [str(c).strip() for c in raw_claims if str(c).strip()]
        return claims[:RESEARCH_MAX_CLAIMS]

    @staticmethod
    def _research_claims(claims: list[str]) -> list[dict[str, Any]]:
        findings: list[dict[str, Any]] = []
        for claim in claims[:RESEARCH_MAX_CLAIMS]:
            semantic = GroqSuggestionService._search_semantic_scholar(claim, RESEARCH_MAX_PAPERS_PER_CLAIM)
            crossref = GroqSuggestionService._search_crossref(claim, RESEARCH_MAX_PAPERS_PER_CLAIM)

            evidence = (semantic + crossref)[: RESEARCH_MAX_PAPERS_PER_CLAIM * 2]
            findings.append({"claim": claim, "evidence": evidence})
        return findings

    @staticmethod
    def _assess_claims_with_llm(claim_findings: list[dict[str, Any]]) -> list[dict[str, str]]:
        if not claim_findings:
            return []

        prompt = (
            "You are a fact-check assessor. Use only provided evidence to classify claims. "
            "Return strict JSON: {\"results\":[{\"claim\":\"...\",\"verdict\":\"supported|uncertain|likely_false\","
            "\"reason\":\"...\",\"confidence\":\"low|medium|high\"}]}."
        )
        text = GroqSuggestionService._call_groq(
            messages=[
                {"role": "system", "content": prompt},
                {"role": "user", "content": json.dumps({"claims": claim_findings}, ensure_ascii=True)},
            ],
            max_tokens=360,
            temperature=0.1,
        )

        parsed = GroqSuggestionService._parse_json_object(text)
        raw_results = parsed.get("results", []) if isinstance(parsed, dict) else []
        if not isinstance(raw_results, list):
            return []

        normalized: list[dict[str, str]] = []
        for item in raw_results:
            if not isinstance(item, dict):
                continue
            claim = str(item.get("claim", "")).strip()
            verdict = str(item.get("verdict", "uncertain")).strip().lower()
            reason = str(item.get("reason", "")).strip()
            confidence = str(item.get("confidence", "low")).strip().lower()
            if claim:
                normalized.append(
                    {
                        "claim": claim,
                        "verdict": verdict if verdict in {"supported", "uncertain", "likely_false"} else "uncertain",
                        "reason": reason,
                        "confidence": confidence if confidence in {"low", "medium", "high"} else "low",
                    }
                )
        return normalized[:RESEARCH_MAX_CLAIMS]

    @staticmethod
    def local_fallback_suggestions(title: str, content: str) -> List[str]:
        text = (content or "").strip()
        lines: List[str] = []

        if not text:
            return [
                "[Suggestion] Start with a one-line hook that states the core problem.",
                "[Suggestion] Add 3 short sections with headings to structure the piece.",
                "[Validation] Keep paragraphs under 4 lines for easier scanning.",
            ]

        word_count = len(text.split())
        if word_count < 120:
            lines.append("[Suggestion] Expand with one concrete example to strengthen your argument.")

        has_heading = any(line.strip().startswith("#") for line in text.splitlines())
        if not has_heading:
            lines.append("[Validation] Add markdown headings to improve flow and readability.")

        long_sentence_found = any(len(sentence.split()) > 30 for sentence in re.split(r"[.!?]", text) if sentence.strip())
        if long_sentence_found:
            lines.append("[Suggestion] Split long sentences into shorter ones to improve clarity.")

        if title and title.lower() not in text.lower():
            lines.append("[Risk] The body drifts from the title. Reconnect key points to the title.")

        lines.append("[Validation] Add a closing section summarizing key takeaways and next step.")
        return lines[:6]

    @staticmethod
    def suggestions(title: str, content: str) -> List[str]:
        signature = GroqSuggestionService._content_signature(title, content)
        now = datetime.now(timezone.utc)
        cached = GroqSuggestionService._research_cache.get(signature)
        research_payload: dict[str, Any] = {}

        if cached and isinstance(cached, dict):
            expires_at = cached.get("expires_at")
            if isinstance(expires_at, datetime) and expires_at > now:
                research_payload = cached.get("payload", {}) if isinstance(cached.get("payload"), dict) else {}

        web_context = GroqSuggestionService._search_web_context(title, content)
        web_blob = "\n".join(f"- {entry}" for entry in web_context)

        if not research_payload and ENABLE_RESEARCH_FACTCHECK:
            word_count = len((content or "").split())
            if word_count >= 90:
                claims = GroqSuggestionService._extract_claims(title, content)
                claim_findings = GroqSuggestionService._research_claims(claims)
                claim_assessments = GroqSuggestionService._assess_claims_with_llm(claim_findings)
                research_payload = {
                    "claims": claims,
                    "findings": claim_findings,
                    "assessments": claim_assessments,
                }
                GroqSuggestionService._research_cache[signature] = {
                    "expires_at": now + timedelta(seconds=RESEARCH_CACHE_SECONDS),
                    "payload": research_payload,
                }

        analyst_prompt = (
            "You are Analyst LLM-A. Analyze the draft and produce compact diagnostics only. "
            "Include sections: Structure, Clarity, Risk, Improvement Plan, and Fact-Check Summary. "
            "Prioritize factual reliability when assessments mark uncertain/likely_false claims. "
            "Keep it under 220 words."
        )
        analyst_user = (
            f"Title: {title or '(none)'}\n"
            f"Draft:\n{(content or '')[:9000]}\n\n"
            f"Optional web context (can be noisy, use only if relevant):\n{web_blob or '- none'}\n\n"
            f"Research payload:\n{json.dumps(research_payload, ensure_ascii=True)[:7000]}"
        )
        analysis_notes = GroqSuggestionService._call_groq(
            messages=[
                {"role": "system", "content": analyst_prompt},
                {"role": "user", "content": analyst_user},
            ],
            max_tokens=220,
            temperature=0.2,
        )

        editor_prompt = (
            "You are Editor LLM-B. Use analyst notes to produce high-quality writing feedback. "
            "You may reason internally, but never reveal chain-of-thought or internal dialogue. "
            "Output only 4 to 6 bullet lines, each starting with one label from "
            "[Validation], [Suggestion], [Risk]. Keep each line under 170 chars. "
            "If factual support is weak, include specific citation/fact-check actions."
        )
        editor_user = (
            f"Title: {title or '(none)'}\n"
            f"Draft:\n{(content or '')[:9000]}\n\n"
            f"Analyst notes:\n{analysis_notes}\n\n"
            f"Web context used: {'yes' if web_context else 'no'}\n"
            f"Research fact-check enabled: {'yes' if ENABLE_RESEARCH_FACTCHECK else 'no'}"
        )

        text = GroqSuggestionService._call_groq(
            messages=[
                {"role": "system", "content": editor_prompt},
                {"role": "user", "content": editor_user},
            ],
            max_tokens=260,
            temperature=0.35,
        )

        lines: list[str] = []
        for raw in text.splitlines():
            cleaned = raw.strip().lstrip("-*0123456789. ").strip()
            if cleaned:
                lines.append(cleaned)

        if not lines:
            return GroqSuggestionService.local_fallback_suggestions(title, content)

        return lines[:6]
