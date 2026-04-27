import re
from typing import NamedTuple, Set

class ArticleMetrics(NamedTuple):
    structure: int
    clarity: int
    conciseness: int

class LogicEngine:
    # NLP Heuristics
    TRANSITIONS = {"however", "therefore", "consequently", "furthermore", "moreover", "meanwhile", "nevertheless"}
    FILLER_WORDS = {"actually", "basically", "really", "very", "just", "literally", "quite", "simply"}
    NOMINALIZATIONS = r"\b\w+(tion|ment|ance|ence|ity)\b" # Words like 'implementation'
    PASSIVE_VOICE = r"\b(am|is|are|was|were|be|been|being)\b\s+\w+ed\b"

    @staticmethod
    def get_syllable_count(word: str) -> int:
        word = word.lower()
        count = 0
        vowels = "aeiouy"
        if word[0] in vowels: count += 1
        for index in range(1, len(word)):
            if word[index] in vowels and word[index - 1] not in vowels:
                count += 1
        if word.endswith("e"): count -= 1
        return max(1, count)

def calculate_article_metrics(content: str) -> ArticleMetrics:
    if not content or len(content.strip().split()) < 10:
        return ArticleMetrics(0, 0, 0)

    text = content.strip()
    text_lower = text.lower()
    
    # 1. Extraction & Base Stats
    words = re.findall(r'\b\w+\b', text_lower)
    sentences = [s.strip() for s in re.split(r'[.!?]+', text) if s.strip()]
    paragraphs = [p.strip() for p in re.split(r'\n\s*\n', text) if p.strip()]
    
    word_count = len(words)
    sent_count = max(1, len(sentences))
    para_count = max(1, len(paragraphs))
    avg_sent_len = word_count / sent_count

    # --- METRIC A: STRUCTURE (Logic: Flow & Organization) ---
    # Points for: Headers, Transition words, and balanced paragraph density
    struct_score = 40 
    header_count = len(re.findall(r'^#{1,6}\s', text, re.MULTILINE))
    transition_count = sum(1 for w in words if w in LogicEngine.TRANSITIONS)
    
    struct_score += min(20, header_count * 10) # Organization
    struct_score += min(20, (transition_count / sent_count) * 100) # Flow
    
    # Ideal: 3-5 sentences per paragraph
    avg_sents_per_para = sent_count / para_count
    if 2.5 <= avg_sents_per_para <= 5.5:
        struct_score += 20
    
    # --- METRIC B: CLARITY (Logic: Readability & Voice) ---
    # Points for: Flesch Ease, Sentence Variety, and Active Voice
    # Modified Flesch: 206.835 - 1.015(words/sent) - 84.6(syllables/word)
    syllables = sum(LogicEngine.get_syllable_count(w) for w in words)
    readability = 206.835 - 1.015 * (avg_sent_len) - 84.6 * (syllables / word_count)
    
    # Check for Sentence Length Variance (Good writers mix short/long)
    lengths = [len(s.split()) for s in sentences]
    variance = (max(lengths) - min(lengths)) if len(lengths) > 1 else 0
    variety_bonus = min(15, variance)

    # Passive voice penalty
    passive_matches = len(re.findall(LogicEngine.PASSIVE_VOICE, text_lower))
    passive_penalty = (passive_matches / sent_count) * 50

    clarity_score = (readability * 0.7) + variety_bonus - passive_penalty
    
    # --- METRIC C: CONCISENESS (Logic: Density & Directness) ---
    # Deducts for: Nominalizations, Filler words, and Over-long sentences
    conc_score = 100
    
    # Penalize "Smothered Verbs" (Nominalizations)
    nom_count = len(re.findall(LogicEngine.NOMINALIZATIONS, text_lower))
    conc_score -= (nom_count / word_count) * 150
    
    # Penalize fillers
    filler_count = sum(1 for w in words if w in LogicEngine.FILLER_WORDS)
    conc_score -= (filler_count / word_count) * 200
    
    # Penalize sentences over 25 words
    long_sents = sum(1 for l in lengths if l > 25)
    conc_score -= (long_sents / sent_count) * 30

    return ArticleMetrics(
        structure=int(max(10, min(100, struct_score))),
        clarity=int(max(10, min(100, clarity_score + 20))), # Normalized offset
        conciseness=int(max(10, min(100, conc_score)))
    )