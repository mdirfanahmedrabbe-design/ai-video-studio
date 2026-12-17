"""Content generators for the 10-step pipeline: research, fact check,
script, scene planning and single-scene replacement.

Each generator tries the LLM service (Gemini keys -> free pool) when the
runtime is not in local/offline mode, and falls back to a deterministic local
generator that produces original narration from Wikipedia source extracts and
topical sentence templates. Pauses (quota/network) are raised as pipeline
exceptions by the caller.
"""
from __future__ import annotations

import json
import math
import re
from datetime import datetime, timezone
from typing import Any

from . import overlays as ov
from .config import settings
from .llm import LLMService, OfflineMode, extract_json
from .scenes import bengali_digits  # noqa: F401  (re-exported convenience)
from .tts import estimate_duration_ms, split_sentences, word_count

SCENE_SECONDS = 20.0
MAX_SCENES = 600


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def wpm_for(language: str) -> float:
    # blueprint: about 130-150 Bangla words per minute
    return 140.0 if language == "bn" else 145.0


def expected_scene_count(length_minutes: int) -> int:
    return max(1, min(MAX_SCENES, int(round(length_minutes * 60 / SCENE_SECONDS))))


def target_word_count(length_minutes: int, language: str) -> int:
    return int(round(length_minutes * wpm_for(language)))


# ------------------------------------------------------------------- Wikipedia
def wiki_sources(topic: str, language: str, limit: int = 4) -> list[dict[str, Any]]:
    """Fetch real source extracts from Wikipedia (free API, no key)."""
    import httpx

    lang = "bn" if language == "bn" else "en"
    headers = {"User-Agent": settings.wiki_user_agent}
    api = f"https://{lang}.wikipedia.org/w/api.php"
    try:
        with httpx.Client(timeout=20, headers=headers) as client:
            search = client.get(api, params={
                "action": "query", "list": "search", "srsearch": topic, "srlimit": str(limit),
                "format": "json", "utf8": 1,
            })
            if search.status_code != 200:
                raise httpx.HTTPError(f"HTTP {search.status_code}")
            hits = (search.json().get("query") or {}).get("search") or []
            titles = [h["title"] for h in hits][:limit]
            if not titles:
                return []
            # also try a simpler query built from the longest words
            words = sorted(re.findall(r"[\u0980-\u09FFA-Za-z]+", topic), key=len, reverse=True)[:2]
            if not hits and words:
                search = client.get(api, params={
                    "action": "query", "list": "search", "srsearch": " ".join(words), "srlimit": str(limit),
                    "format": "json", "utf8": 1,
                })
                titles = [h["title"] for h in ((search.json().get("query") or {}).get("search") or [])][:limit]
            if not titles:
                return []
            ext = client.get(api, params={
                "action": "query", "prop": "extracts", "explaintext": 1, "exsectionformat": "plain",
                "titles": "|".join(titles), "format": "json", "utf8": 1, "redirects": 1,
            })
            if ext.status_code != 200:
                raise httpx.HTTPError(f"HTTP {ext.status_code}")
            pages = ((ext.json().get("query") or {}).get("pages") or {}).values()
            out = []
            for p in pages:
                text = re.sub(r"\s+", " ", str(p.get("extract") or "")).strip()
                if len(text) < 80:
                    continue
                out.append({
                    "title": p.get("title", ""),
                    "url": f"https://{lang}.wikipedia.org/wiki/{str(p.get('title', '')).replace(' ', '_')}",
                    "extract": text[:9000],
                    "language": lang,
                })
            out.sort(key=lambda s: -len(s["extract"]))
            return out[:limit]
    except httpx.HTTPError as exc:
        raise ConnectionError(f"Wikipedia fetch failed: {exc}") from exc


# ------------------------------------------------------------- local helpers
BN_ASPECTS = ["গঠন", "ইতিহাস", "বৈজ্ঞানিক দিক", "উদাহরণ", "তুলনা", "প্রভাব", "রহস্য", "ভবিষ্যৎ"]
BN_TEMPLATES = [
    "{t} সম্পর্কে মানুষের কৌতূহল দিন দিন বাড়ছে।",
    "বিশেষজ্ঞদের মতে, {t} বোঝার জন্য {k} সম্পর্কে জানা খুব দরকার।",
    "{k} হলো {t} বিষয়ের একটি গুরুত্বপূর্ণ অংশ।",
    "সহজ ভাষায় বললে, {t} আমাদের চারপাশের জগৎ বুঝতে সাহায্য করে।",
    "{t} নিয়ে অনেক ভুল ধারণা প্রচলিত আছে, সেগুলো দূর করা দরকার।",
    "গবেষকরা বলছেন, {k} নিয়ে আরও অনেক কিছু এখনো অজানা রয়ে গেছে।",
    "প্রতিদিনের জীবনে {t} কীভাবে প্রভাব ফেলে, সেটিও লক্ষ্য করার বিষয়।",
    "{t} নিয়ে অধ্যয়ন করলে ধাপে ধাপে অনেক নতুন তথ্য পাওয়া যায়।",
    "প্রথমেই বুঝতে হবে, {k} আসলে কী এবং কেন এটি গুরুত্বপূর্ণ।",
    "ইতিহাস ঘাঁটলে দেখা যায়, {t} নিয়ে মানুষের আগ্রহ নতুন কিছু নয়।",
    "বিজ্ঞানের ভাষায় {k} একটি মজার বিষয়, যা সহজ করে ব্যাখ্যা করা যায়।",
    "তাই {t} নিয়ে আরও জানার আগে কিছু মৌলিক কথা মনে রাখা ভালো।",
    "উদাহরণ দিয়ে দেখলে {k} বিষয়টি আরও পরিষ্কার হয়ে যায়।",
    "অনেক সময় ছোট ছোট তথ্যই {t} সম্পর্কে বড় ধারণা দেয়।",
    "এখন প্রশ্ন হলো, {k} আমাদের জন্য কী অর্থ বহন করে।",
    "এ বিষয়ে বিশেষজ্ঞদের মতামত ভিন্ন হলেও মূল কথা একই থাকে।",
    "আমরা যদি মন দিয়ে দেখি, {t} প্রতিদিনের অভিজ্ঞতার সাথেই জড়িয়ে আছে।",
    "শেষ পর্যন্ত সবকিছুর মর্ম হলো, জানার আগ্রহই সবচেয়ে বড় শক্তি।",
]
EN_TEMPLATES = [
    "Curiosity about {t} keeps growing every day.",
    "Experts say that understanding {k} is essential to understand {t}.",
    "{k} is an important part of the story of {t}.",
    "In simple words, {t} helps us make sense of the world around us.",
    "Many myths surround {t}, and it is worth clearing them up.",
    "Researchers believe there is still much we do not know about {k}.",
    "It is worth noticing how {t} affects our daily life.",
    "Studying {t} step by step reveals many new facts.",
    "First we need to understand what {k} really is and why it matters.",
    "History shows that human interest in {t} is nothing new.",
    "In scientific terms, {k} is a fascinating idea that can be explained simply.",
    "So before going deeper into {t}, a few basic points are worth remembering.",
    "An example makes the idea of {k} much clearer.",
    "Often small facts give us a big picture of {t}.",
    "The real question is what {k} means for us.",
    "Experts may disagree, but the central idea stays the same.",
    "If we look closely, {t} is connected to our everyday experience.",
    "In the end, the love of learning is the greatest strength of all.",
]


def _keywords(topic: str, research: dict[str, Any], language: str) -> list[str]:
    from .skills_builtin import _en_keywords

    kws: list[str] = []
    for tok in re.findall(r"[\u0980-\u09FF]+|[A-Za-z][A-Za-z0-9\-]+", topic):
        if len(tok) > 2 and tok.lower() not in {k.lower() for k in kws}:
            kws.append(tok)
    for note in (research.get("outline") or [])[:6]:
        for tok in re.findall(r"[\u0980-\u09FF]+|[A-Za-z][A-Za-z0-9\-]+", str(note)):
            if len(tok) > 3 and tok.lower() not in {k.lower() for k in kws}:
                kws.append(tok)
    if language != "bn":
        kws = _en_keywords(topic, 8) or kws
    return (kws or [topic])[:10]


def local_sentence_bank(topic: str, research: dict[str, Any], language: str, needed_words: int) -> list[str]:
    """Original, non-repeating sentences: source extracts first, then templates."""
    bank: list[str] = []
    seen: set[str] = set()

    def add(s: str) -> None:
        s = re.sub(r"\s+", " ", str(s or "")).strip()
        if not s:
            return
        key = re.sub(r"\W+", "", s.lower())
        if not key or key in seen:
            return
        w = word_count(s)
        if w < 5 or w > 45:
            return
        seen.add(key)
        bank.append(s)

    # 1) real sentences from Wikipedia extracts
    for src in research.get("sources") or []:
        extract = str(src.get("extract") or "")
        for sent in split_sentences(extract, 300):
            if re.search(r"(==|\{\{|\||\[\[|https?://)", sent):
                continue
            add(sent)
            if sum(word_count(b) for b in bank) > needed_words * 1.3 + 200:
                break
    # 2) topical templates, combined with keywords and aspect words
    kws = _keywords(topic, research, language)
    templates = BN_TEMPLATES if language == "bn" else EN_TEMPLATES
    aspects = BN_ASPECTS if language == "bn" else ["structure", "history", "science", "examples", "comparison", "impact", "mystery", "future"]
    idx = 0
    total = sum(word_count(b) for b in bank)
    guard = 0
    while total < needed_words * 1.25 + 120 and guard < 4000:
        guard += 1
        tpl = templates[idx % len(templates)]
        k = kws[(idx // len(templates)) % len(kws)]
        a = aspects[(idx // (len(templates) * len(kws))) % len(aspects)]
        sentence = tpl.format(t=topic, k=k, a=a)
        if (idx // (len(templates) * len(kws))) >= len(aspects) and "{" + "a" + "}" not in tpl:
            # add the aspect word naturally to keep sentences unique
            sentence = sentence.rstrip("।.") + (f" ({a})।" if language == "bn" else f" ({a}).")
        before = len(bank)
        add(sentence)
        if len(bank) > before:
            total += word_count(sentence)
        idx += 1
    return bank


def _section_titles(topic: str, n: int, language: str) -> list[str]:
    if language == "bn":
        templates = ["সূচনা: {t}", "মূল ধারণা: {t}", "বিস্তারিত আলোচনা", "গুরুত্বপূর্ণ তথ্য ও সংখ্যা", "উদাহরণ ও তুলনা", "গভীর বিশ্লেষণ", "বাস্তব জীবনে প্রয়োগ", "সাধারণ ভুল ধারণা", "ইতিহাস ও গবেষণা", "ভবিষ্যৎ সম্ভাবনা", "বিশেষজ্ঞের মত", "সারসংক্ষেপ"]
    else:
        templates = ["Introduction: {t}", "Core idea: {t}", "In detail", "Key facts and numbers", "Examples and comparison", "Deep analysis", "Real-world use", "Common myths", "History and research", "Future possibilities", "Expert views", "Summary"]
    out = []
    for i in range(n):
        tpl = templates[min(i, len(templates) - 1)]
        suffix = "" if i < len(templates) else (f" — অংশ {i + 1}" if language == "bn" else f" — part {i + 1}")
        out.append(tpl.format(t=topic) + suffix)
    return out


def fit_sections_to_target(sections: list[dict[str, Any]], topic: str, research: dict[str, Any],
                           language: str, target_words: int) -> list[dict[str, Any]]:
    """Adjust section texts so the total word count is within ±6% of target."""
    wpm = wpm_for(language)
    total = sum(word_count(s["text"]) for s in sections)
    if total < target_words * 0.94:
        bank = local_sentence_bank(topic, research, language, target_words)
        existing = {re.sub(r"\W+", "", s["text"].lower()) for s in sections}
        extra = [b for b in bank if re.sub(r"\W+", "", b.lower()) not in existing]
        per_section = max(30, int(target_words / max(1, len(sections))))
        idx = 0
        for s in sections:
            while word_count(s["text"]) < per_section * 0.96 and idx < len(extra):
                if word_count(s["text"]) + word_count(extra[idx]) > per_section * 1.12:
                    idx += 1
                    continue
                s["text"] = (s["text"].rstrip() + " " + extra[idx]).strip()
                idx += 1
            if idx >= len(extra):
                break
        total = sum(word_count(s["text"]) for s in sections)
        if total < target_words * 0.92 and len(sections) > 0 and extra:
            # still short: top up the last section with unused sentences
            last = sections[-1]
            while total < target_words * 0.97 and idx < len(extra):
                last["text"] = (last["text"].rstrip() + " " + extra[idx]).strip()
                total += word_count(extra[idx])
                idx += 1
    elif total > target_words * 1.12:
        # trim from the longest sections, sentence by sentence
        guard = 0
        while total > target_words * 1.06 and guard < 2000:
            guard += 1
            longest = max(sections, key=lambda s: word_count(s["text"]))
            sents = split_sentences(longest["text"], 1200)
            if len(sents) <= 1:
                # cannot trim further safely: trim longest section that has >1 sentence
                candidates = [s for s in sections if len(split_sentences(s["text"], 1200)) > 1]
                if not candidates:
                    break
                longest = max(candidates, key=lambda s: word_count(s["text"]))
                sents = split_sentences(longest["text"], 1200)
            removed = sents.pop()
            longest["text"] = " ".join(sents)
            total -= word_count(removed)
    for i, s in enumerate(sections):
        s["scene_id"] = i + 1
        s["words"] = word_count(s["text"])
        s.setdefault("target_duration_ms", int(round(s["words"] / wpm * 60_000)))
    return sections


# ----------------------------------------------------------- local generators
def local_research(project: dict[str, Any], sources: list[dict[str, Any]]) -> dict[str, Any]:
    topic, language = project["topic"], project["language"]
    notes: list[str] = []
    for src in sources:
        sents = [s for s in split_sentences(src.get("extract", ""), 400) if 6 <= word_count(s) <= 38]
        notes.extend(sents[:6])
    from .skills_builtin import _en_keywords

    kws = _en_keywords(topic, 8) if language == "bn" else _keywords(topic, {}, language)
    outline = _section_titles(topic, 6, language)
    if not notes:
        notes = [
            f"{topic} — {'স্থানীয় আউটলাইন (কোনো সূত্র লোড হয়নি)' if language == 'bn' else 'local outline (no sources loaded)'}",
            (f"{topic} নিয়ে এই ভিডিওতে মূল ধারণা, উদাহরণ ও ব্যবহারিক দিক ধাপে ধাপে ব্যাখ্যা করা হবে।" if language == "bn" else f"This video explains {topic} step by step with core ideas, examples and practical use."),
        ]
    return {
        "topic": topic, "language": language, "notes": notes[:40], "sources": sources,
        "outline": outline, "keywords": kws or [topic],
        "provider": "local-outline (extractive from sources)" if sources else "local-outline (no sources)",
        "local_mode": True, "generated_at": now_iso(),
    }


def local_fact_check(research: dict[str, Any], language: str) -> dict[str, Any]:
    from .skills_builtin import _claim_verify, _claim_extract, _confidence_score, _citation_list, _disclaimer_text

    notes_text = " ".join(research.get("notes") or [])
    claims = _claim_extract({"text": notes_text, "limit": 12})["claims"]
    verified = _claim_verify({"claims": claims, "sources": research.get("sources") or [], "threshold": 0.45})
    conf = _confidence_score({"verified": verified["verified"], "total": len(claims)})
    return {
        "claims": verified["results"], "verified": verified["verified"], "unverified": verified["unverified"],
        "confidence": conf["score"], "confidence_label": conf["label"],
        "citations": _citation_list({"sources": research.get("sources") or []})["citations"],
        "disclaimer": _disclaimer_text({"unverified": verified["unverified"], "language": language})["text"],
        "provider": "local-heuristic", "generated_at": now_iso(),
    }


def local_script(project: dict[str, Any], research: dict[str, Any]) -> dict[str, Any]:
    topic, language, minutes = project["topic"], project["language"], int(project["length_minutes"])
    wpm = wpm_for(language)
    target_words = target_word_count(minutes, language)
    n = expected_scene_count(minutes)
    titles = _section_titles(topic, n, language)
    bank = local_sentence_bank(topic, research, language, target_words)
    # hook + CTA sentences
    if language == "bn":
        hook = f"আপনি কি জানেন, {topic} সম্পর্কে আমরা যতটা জানি, তার চেয়ে অনেক বেশি এখনো অজানা?"
        cta = "ভিডিওটি ভালো লাগলে লাইক করুন, শেয়ার করুন এবং স্টুডিওর সাথে যুক্ত থাকুন।"
    else:
        hook = f"Did you know that there is far more to {topic} than most of us realize?"
        cta = "If you enjoyed this video, like, share and subscribe to the studio."
    target_per = target_words / n
    sections: list[dict[str, Any]] = []
    idx = 0
    for i in range(n):
        parts: list[str] = []
        words = 0
        if i == 0:
            parts.append(hook)
            words += word_count(hook)
        # aim slightly under the per-scene budget while leaving room for the CTA
        budget = target_per * (0.97 if i == n - 1 else 1.0)
        if i == n - 1:
            budget -= word_count(cta)
        while idx < len(bank) and words < budget:
            w = word_count(bank[idx])
            if words + w > budget * 1.15 and words > 0:
                break
            parts.append(bank[idx])
            words += w
            idx += 1
        if words == 0 or (i == 0 and len(parts) == 1 and idx < len(bank)):
            if idx < len(bank):
                parts.append(bank[idx])
                idx += 1
        if i == n - 1:
            parts.append(cta)
        sections.append({"scene_id": i + 1, "title": titles[i], "text": " ".join(parts)})
    # top up if bank ran out
    if sum(word_count(s["text"]) for s in sections) < target_words * 0.94:
        more = local_sentence_bank(topic, {**research, "outline": research.get("outline") or []}, language, target_words + 200)
        have = {re.sub(r"\W+", "", s["text"].lower()) for s in sections}
        extra = [m for m in more if re.sub(r"\W+", "", m.lower()) not in have]
        j = 0
        while j < len(extra) and sum(word_count(s["text"]) for s in sections) < target_words * 0.97:
            sec = sections[j % (n - 1 if n > 1 else 1)]
            if j % (n - 1 if n > 1 else 1) == 0 or True:
                sec["text"] = (sec["text"].rstrip() + " " + extra[j]).strip()
            j += 1
    sections = fit_sections_to_target(sections, topic, research, language, target_words)
    total_words = sum(s["words"] for s in sections)
    return {
        "language": language, "wpm": wpm, "target_words": target_words, "actual_words": total_words,
        "tolerance": 0.1, "sections": sections, "provider": "local-outline",
        "version": 1, "generated_at": now_iso(),
    }


# ---------------------------------------------------------------- LLM calls
def _llm_json(llm: LLMService, user_id: str, agent: str, prompt: str, system: str | None = None,
              max_tokens: int | None = None) -> tuple[Any, str]:
    res = llm.complete(user_id, agent, prompt, system=system, json_mode=True, temperature=0.5, max_tokens=max_tokens)
    data = extract_json(res.text)
    return data, f"{res.provider}:{res.model}"


def generate_research(user_id: str, project: dict[str, Any], llm: LLMService | None) -> dict[str, Any]:
    """Step 1. Raises ConnectionError to pause the job (PAUSED_NETWORK)."""
    topic, language = project["topic"], project["language"]
    sources: list[dict[str, Any]] = []
    if not settings.offline:
        try:
            sources = wiki_sources(topic, language)
        except ConnectionError:
            raise
    base = local_research(project, sources)
    if llm is None or settings.offline or not sources:
        return base
    extracts = "\n\n".join(f"### {s['title']}\n{s['extract'][:3500]}" for s in sources[:3])
    prompt = (
        f"Topic: {topic}\nLanguage: {'Bangla (bn)' if language == 'bn' else 'English (en)'}\n"
        f"Source extracts:\n{extracts}\n\n"
        "Write research notes for a video using ONLY facts present in the source extracts. "
        "Return JSON: {\"notes\": [\"sentence\", ...] (12-20 short factual sentences), "
        "\"outline\": [\"section title\", ...] (6-10 titles in the requested language), "
        "\"keywords\": [\"search keyword\", ...] (5-8 English keywords for stock image search)}."
    )
    try:
        data, provider = _llm_json(llm, user_id, "research", prompt, system="You are a careful research assistant. Reply with valid JSON only.")
        notes = [str(n) for n in (data.get("notes") or []) if str(n).strip()]
        outline = [str(n) for n in (data.get("outline") or []) if str(n).strip()]
        keywords = [str(n) for n in (data.get("keywords") or []) if str(n).strip()]
        if len(notes) < 5:
            raise ValueError("too few notes")
        return {
            "topic": topic, "language": language, "notes": notes[:40], "sources": sources,
            "outline": outline[:12] or base["outline"], "keywords": keywords or base["keywords"],
            "provider": provider, "local_mode": False, "generated_at": now_iso(),
        }
    except (ValueError, TypeError, KeyError):
        base["provider"] += " + llm-format-fallback"
        return base


def generate_fact_check(user_id: str, project: dict[str, Any], research: dict[str, Any],
                        llm: LLMService | None) -> dict[str, Any]:
    language = project["language"]
    base = local_fact_check(research, language)
    if llm is None or settings.offline or not (research.get("sources") or []) or not (research.get("notes") or []):
        return base
    notes = "\n".join(f"- {n}" for n in research["notes"][:20])
    extracts = "\n\n".join(f"### {s['title']}\n{s['extract'][:2500]}" for s in research["sources"][:3])
    prompt = (
        "Check each research note against the source extracts. A claim is 'verified' only if the source extracts "
        "support it; otherwise 'unverified'.\n\n"
        f"NOTES:\n{notes}\n\nSOURCE EXTRACTS:\n{extracts}\n\n"
        "Return JSON: {\"claims\": [{\"text\": \"claim\", \"status\": \"verified\"|\"unverified\", \"note\": \"short reason\"}]}"
    )
    try:
        data, provider = _llm_json(llm, user_id, "quality", prompt, system="You are a strict fact checker. Reply with valid JSON only.")
        claims = []
        for c in data.get("claims") or []:
            text = str(c.get("text") or "").strip()
            if not text:
                continue
            claims.append({"claim": text, "status": "verified" if str(c.get("status", "")).lower() == "verified" else "unverified",
                           "overlap": None, "note": str(c.get("note") or "")[:200]})
        if not claims:
            raise ValueError("no claims")
        verified = sum(1 for c in claims if c["status"] == "verified")
        unverified = len(claims) - verified
        return {
            "claims": claims, "verified": verified, "unverified": unverified,
            "confidence": round(verified / len(claims), 3),
            "confidence_label": "high" if verified / len(claims) >= 0.8 else "medium" if verified / len(claims) >= 0.5 else "low",
            "citations": base["citations"], "disclaimer": base["disclaimer"],
            "provider": provider, "generated_at": now_iso(),
        }
    except (ValueError, TypeError, KeyError):
        base["provider"] += " + llm-format-fallback"
        return base


def generate_script(user_id: str, project: dict[str, Any], research: dict[str, Any],
                    llm: LLMService | None) -> dict[str, Any]:
    language = project["language"]
    topic, minutes = project["topic"], int(project["length_minutes"])
    wpm = wpm_for(language)
    target_words = target_word_count(minutes, language)
    n = expected_scene_count(minutes)
    base = local_script(project, research)
    if llm is None or settings.offline:
        return base
    titles = _section_titles(topic, n, language)
    per = max(12, target_words // n)
    notes = " ".join(research.get("notes") or [])[:5000]
    prompt = (
        f"Write a video narration script about '{topic}' in {'Bangla (bn)' if language == 'bn' else 'English (en)'}.\n"
        f"Total length: exactly {n} sections, about {target_words} words in total (about {per} words per section).\n"
        f"Words per minute target: {wpm}. Do NOT repeat sentences or pad. Every sentence must add new information.\n"
        f"Research notes: {notes}\n\n"
        f"Return JSON: {{\"sections\": [{{\"title\": \"short section title\", \"text\": \"narration for this scene\"}}]}} "
        f"with exactly {n} items. The first section starts with a hook question, the last ends with a call to action. "
        "Plain narration only: no markdown, no stage directions, no emojis."
    )
    try:
        data, provider = _llm_json(llm, user_id, "script", prompt, system="You are a professional documentary scriptwriter. Reply with valid JSON only.", max_tokens=max(1200, min(6000, per * n * 2)))
        raw_sections = data.get("sections") or []
        if not isinstance(raw_sections, list) or len(raw_sections) < max(1, int(n * 0.8)):
            raise ValueError("wrong section count")
        sections: list[dict[str, Any]] = []
        for i in range(n):
            src = raw_sections[i] if i < len(raw_sections) else {}
            text = re.sub(r"\s+", " ", str(src.get("text") or "")).strip()
            title = str(src.get("title") or "").strip() or titles[i]
            sections.append({"scene_id": i + 1, "title": title[:90], "text": text})
        # fold extra sections (if the LLM wrote more than planned) into the last one, then fit the word budget
        if len(raw_sections) > n:
            extra_text = " ".join(re.sub(r"\s+", " ", str(s.get("text") or "")).strip() for s in raw_sections[n:])
            sections[-1]["text"] = (sections[-1]["text"] + " " + extra_text).strip()
        empty = [s for s in sections if word_count(s["text"]) < 3]
        if empty:
            raise ValueError("empty section")
        sections = fit_sections_to_target(sections, topic, research, language, target_words)
        return {
            "language": language, "wpm": wpm, "target_words": target_words,
            "actual_words": sum(s["words"] for s in sections), "tolerance": 0.1,
            "sections": sections, "provider": provider, "version": 1, "generated_at": now_iso(),
        }
    except (ValueError, TypeError, KeyError):
        base["provider"] += " + llm-format-fallback"
        return base


def replace_scene_content(user_id: str, project: dict[str, Any], scene: dict[str, Any],
                          research: dict[str, Any], description: str, llm: LLMService | None) -> dict[str, Any]:
    """Regenerate narration and visual intent for one scene (chat: 'scene 3 replace')."""
    topic, language = project["topic"], project["language"]
    old_text = scene.get("narration", "")
    wc_target = max(8, word_count(old_text))
    new_narration = ""
    provider = "local-outline"
    if llm is not None and not settings.offline:
        prompt = (
            f"Rewrite this scene narration for the video '{topic}' ({'Bangla' if language == 'bn' else 'English'}).\n"
            f"Instruction from the owner: {description or 'replace this scene with fresh content'}.\n"
            f"Old narration: {old_text}\n"
            f"Write about {wc_target} words of fresh, factual narration that fits the topic. "
            f"Return JSON: {{\"title\": \"short scene title\", \"narration\": \"new narration\", \"visual_query\": \"2-4 English keywords for a stock image\"}}."
        )
        try:
            data, prov = _llm_json(llm, user_id, "script", prompt, system="You are a documentary script doctor. Reply with valid JSON only.")
            new_narration = re.sub(r"\s+", " ", str(data.get("narration") or "")).strip()
            if word_count(new_narration) >= 5:
                provider = prov
                vq = re.sub(r"[^a-zA-Z0-9 \-]", "", str(data.get("visual_query") or ""))[:60].strip()
                return {
                    "title": str(data.get("title") or scene.get("title") or topic)[:90],
                    "narration": new_narration,
                    "visual_query": vq or scene.get("visual_query") or "abstract background",
                    "provider": provider,
                }
        except (ValueError, TypeError, KeyError):
            pass
    # local replacement: build fresh sentences from the instruction + research
    bank = local_sentence_bank(topic, research, language, wc_target + 60)
    used = {re.sub(r"\W+", "", s["text"].lower()) for s in (project.get("data", {}).get("script", {}) or {}).get("sections", [])}
    fresh = [b for b in bank if re.sub(r"\W+", "", b.lower()) not in used] or bank
    parts, words = [], 0
    focus = (description or "").strip()
    if focus and focus.lower() not in ("replace", "new", "change", "বদলাও", "নতুন"):
        parts.append(focus if focus.endswith(("।", ".", "!", "?")) else focus + ("।" if language == "bn" else "."))
        words += word_count(parts[0])
    for sent in fresh:
        if words >= wc_target:
            break
        parts.append(sent)
        words += word_count(sent)
    new_narration = " ".join(parts) if parts else old_text
    from .skills_builtin import _visual_query

    vq = _visual_query({"visual_intent": f"{topic} {focus}", "topic": topic})["query"]
    return {
        "title": scene.get("title") or topic,
        "narration": new_narration,
        "visual_query": vq,
        "provider": "local-outline",
    }
