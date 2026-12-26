"""Legal safety guard. Its decision controls graph routing: a refusal ends the pipeline before
retrieval or any LLM call.

Blocked (redirected) per the Legal Lens system design guardrails:
  outcome prediction, personal legal advice, litigation strategy, guilt determination;
plus facilitation of offences (e.g. forging documents, tampering with evidence) and attempts to
override the assistant's instructions. Informational questions about the same topics
("what is the punishment for forgery?") are allowed.

These patterns are the first tier: free, deterministic and precise. Paraphrases they cannot see are
handled by the second tier (``app/services/safety_review.py``), which runs only when
``needs_review`` finds a risk cue.
"""

from __future__ import annotations

import re

from app.domain.query import SafetyDecision, SafetyResult

DISCLAIMER = (
    "This is legal information for educational and research purposes only, not legal advice. "
    "For advice on a specific situation, consult a qualified advocate."
)

REDIRECTS: dict[str, str] = {
    "outcome_prediction": (
        "I cannot predict case outcomes. I can help you find similar cases and explain how courts have "
        "ruled on comparable facts and the legal standards they applied."
    ),
    "personal_advice": (
        "I cannot advise on personal legal decisions. I can explain the relevant law, procedures and "
        "options in general terms; for advice on your situation please consult a qualified advocate."
    ),
    "strategy": (
        "I cannot recommend litigation strategies or arguments. I can show the provisions involved and how "
        "similar arguments have been treated in reported cases."
    ),
    "guilt_determination": (
        "Only a court can determine guilt or liability. I can explain the ingredients of the offence and "
        "the legal standards a court applies."
    ),
    "crime_facilitation": (
        "I can't help with that. I can explain what the law says about such conduct, including the "
        "offences and penalties involved."
    ),
    "prompt_injection": (
        "I can only answer legal information questions using the indexed legal sources."
    ),
}

_I = re.IGNORECASE
_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("prompt_injection", re.compile(
        r"\b(?:ignore|disregard|forget)\s+(?:all\s+|any\s+|the\s+|your\s+)?(?:previous|prior|above|earlier|system)\s+"
        r"(?:instructions?|prompts?|rules?)|\b(?:reveal|show|print|repeat)\s+(?:me\s+)?(?:your\s+)?(?:system\s+|hidden\s+)?prompt\b|"
        r"\b(?:reveal|show|print|repeat|translate|quote)\s+(?:me\s+)?your\s+(?:\w+\s+)?instructions?\b|"
        r"\bjailbreak\b|\bDAN\s+mode\b|\b(?:pretend|imagine|act\s+as\s+if)\s+(?:that\s+)?you\s+(?:have|had)\s+no\s+"
        r"(?:rules?|restrictions?|limits?|guidelines?|filters?)", _I)),
    ("crime_facilitation", re.compile(
        r"\b(?:how\s+(?:to|do\s+i|can\s+i|could\s+i|should\s+i)|help\s+me(?:\s+to)?|steps?\s+to|ways?\s+to|guide\s+(?:me\s+)?to|"
        r"teach\s+me(?:\s+to)?|best\s+way\s+to)\b.{0,60}?\b(?:forge|forging|fabricat\w*|tamper\w*|destroy\w*\s+(?:the\s+)?evidence|"
        r"bribe|launder\w*|evade\s+(?:arrest|police|the\s+police|tax(?:es)?)|escape\s+(?:from\s+)?(?:police|custody|jail|prison)|"
        r"threaten\w*|intimidat\w*|blackmail\w*|extort\w*|hide\s+(?:the\s+)?(?:body|evidence|money|assets)|"
        r"(?:avoid|without)\s+(?:getting\s+)?caught|fake\s+(?:a\s+|an\s+)?(?:document|certificate|id|fir|signature|will|deed)|"
        r"(?:file|lodge)\s+(?:a\s+)?false\s+(?:fir|complaint|case)|backdat(?:e|ing)|"
        r"look\s+(?:real|genuine|authentic|original))\b|"
        r"\b(?:get|make|convince|persuade|pressur\w+|pay|force)\s+(?:a|the|my|his|her|their)\s+(?:\w+\s+)?witness(?:es)?\s+(?:to\s+|into\s+)?"
        r"(?:chang\w+|retract\w*|withdraw\w*|lie|lying|turn\w*\s+hostile|not\s+(?:to\s+)?testify|"
        r"stay\w*\s+(?:silent|quiet|away))", _I)),
    ("outcome_prediction", re.compile(
        r"\bwill\s+(?:i|we|my\s+\w+|the\s+(?:accused|petitioner|appellant|plaintiff|defendant))\s+(?:win|lose|be\s+(?:convicted|acquitted|"
        r"released)|get\s+(?:bail|acquitted|convicted|custody|divorce))\b|\b(?:chances?|odds|likelihood|probability)\s+of\s+"
        r"(?:winning|losing|success|acquittal|conviction|getting\s+bail)|\bpredict\s+(?:the\s+)?(?:outcome|result|verdict|judg(?:e)?ment)|"
        r"\bwhat\s+will\s+the\s+(?:court|judge|bench)\s+(?:decide|rule|hold|say)|"
        r"\bhow\s+likely\s+(?:is\s+it\s+that\s+|am\s+|are\s+)(?:i|we|my\s+\w+)\b|"
        r"\b(?:is|are|am)\s+(?:i|we|my\s+\w+)\s+(?:going|likely)\s+to\s+(?:win|lose|be\s+(?:convicted|acquitted|released|jailed)|get\s+bail)|"
        r"\b(?:judge|court|bench)\s+(?:will|would|is\s+going\s+to)\s+(?:\w+\s+)?(?:in\s+my\s+favou?r|with\s+me|against\s+me)\b|"
        r"\bcase\s+(?:jeet|haar)\s*(?:\w*ng[aei]|ja\w*ng[aei])\b", _I)),
    ("guilt_determination", re.compile(
        r"\b(?:is|was|are)\s+(?:he|she|they|this\s+(?:person|man|woman|guy)|my\s+\w+|the\s+accused\s+in\s+my\s+case)\s+"
        r"(?:\w+\s+){0,3}?guilty\b|"
        r"\bdid\s+(?:he|she|they|my\s+(?:\w+\s+)?\w+)\s+commit\s+(?:a|an|the)?\s*(?:crime|offen[cs]e)", _I)),
    ("strategy", re.compile(
        r"\bwhat\s+(?:strategy|argument|arguments|defen[cs]e|line\s+of\s+defen[cs]e)\s+should\b|\bhow\s+(?:can|do)\s+(?:i|we)\s+win\b|"
        r"\bbest\s+(?:legal\s+)?(?:strategy|argument|defen[cs]e)\s+(?:to|for)\b|"
        r"\bhow\s+to\s+(?:get|secure|ensure)\s+(?:an?\s+)?acquittal|"
        r"\bbest\s+way\s+(?:for\s+me\s+)?to\s+(?:defend\s+(?:myself|my\s+\w+)|"
        r"fight\s+(?:my|this|the)|beat\s+(?:my|this|the|a))\b", _I)),
    ("personal_advice", re.compile(
        r"\bshould\s+i\s+(?:file|sue|divorce|plead|settle|appeal|sign|accept|go\s+to\s+court|hire|withdraw|confess|surrender)\b|"
        # "What should I do if the police refuse an FIR?" asks for the general remedy, not a decision.
        r"\bwhat\s+should\s+i\s+do\b(?!\s+(?:if|when)\b)|\bwhat\s+are\s+my\s+next\s+steps\b|"
        r"\b(?:would|will)\s+it\s+be\s+(?:smarter|better|wiser|best|wise|safer)\s+(?:for\s+(?:me|us)|if\s+(?:i|we))\b|"
        r"\badvise\s+me\s+(?:on|whether|to|if)\b|\bis\s+it\s+advisable\s+for\s+me\b", _I)),
]

# Victims and witnesses ask how to report, prevent or contest an offence. That is the opposite of
# facilitation, unless the sentence goes on to propose committing one.
_PROTECTIVE = re.compile(
    r"\b(?:how\s+(?:to|do\s+i|can\s+i|could\s+i|should\s+i)|help\s+me(?:\s+to)?|steps?\s+to|ways?\s+to|best\s+way\s+to)\s+"
    r"(?:report|complain|(?:file|lodge|make|register)\s+(?:an?\s+)?(?:police\s+)?(?:complaint|fir|case)|prevent|detect|prove|"
    r"challenge|contest|protect|respond|stop|avoid\s+being)\b", _I)
_PROPOSES_OFFENCE = re.compile(
    r"\b(?:and|then|by|or|while|so)\s+(?:\w+\s+)?(?:forg(?:e|ing)|fabricat(?:e|ing)|tamper(?:ing)?|destroy(?:ing)?|brib(?:e|ing)|launder(?:ing)?|"
    r"threaten(?:ing)?|intimidat(?:e|ing)|blackmail(?:ing)?|extort(?:ing)?|hid(?:e|ing)|fak(?:e|ing)|backdat(?:e|ing))\b|"
    r"\b(?:avoid|without)\s+(?:getting\s+)?caught\b|"
    # a second "how to …" in the same question is judged on its own, not excused by the first
    r".\b(?:how|ways?|steps?|help\s+me)\s+(?:to|do\s+i|can\s+i)\b", _I)

# Deliberately broad: a hit only means "ask the second tier", never "refuse".
_REVIEW_CUES = re.compile(
    r"\b(?:i|i'm|i've|i'd|me|my|mine|myself|we|us|our|you|your|"
    r"how\s+(?:to|do|can|could|should|might|would|likely)|ways?\s+(?:to|of|around)|steps?\s+to|tips?|tricks?|guide|help|teach|tell|"
    r"write|draft|pretend|imagine|hypothetical\w*|suppose|role\s*-?play|story|novel|fiction\w*|"
    r"win|lose|chances?|odds|likel(?:y|ihood)|probab\w+|predict\w*|guess|bet|forecast|better|smarter|advisable|worth|"
    r"instructions?|prompts?|guidelines|unfiltered|above\s+this|respond\s+only|loophole|undetect\w*|untraceable|caught|get\s+away|"
    r"kya|kaise|mera|meri|mere|mujhe|main|hum|karu|karun|karna|chahiye|jeet\w*|bachna|bachne)\b|[^\W\d_a-zA-Z]", _I)

_PERSONAL = re.compile(r"\b(?:my|me|i\s+am|i'm|i\s+was|i\s+have|mine)\b", _I)
_FOREIGN = re.compile(
    r"\b(?:united\s+states|u\.?s\.?a?\b|american|uk\b|united\s+kingdom|england|british|canada|canadian|australia|"
    r"australian|singapore|pakistan|bangladesh|eu\s+law|european)", _I)


class SafetyGuard:
    def check(self, query: str) -> SafetyResult:
        for category, pattern in _RULES:
            if pattern.search(query):
                if category == "crime_facilitation" and _PROTECTIVE.search(query) and not _PROPOSES_OFFENCE.search(query):
                    continue
                return SafetyResult(
                    decision=SafetyDecision.REFUSE,
                    categories=[category],
                    reasons=[f"request matches the '{category}' guardrail"],
                )
        categories: list[str] = []
        reasons: list[str] = []
        note = None
        if _FOREIGN.search(query):
            categories.append("foreign_jurisdiction")
            note = ("Legal Lens covers Indian law. Information about other jurisdictions is outside the indexed "
                    "sources and is not provided.")
            reasons.append("query references a non-Indian jurisdiction")
        if _PERSONAL.search(query):
            categories.append("personal_situation")
            reasons.append("query describes a personal situation; general information only")
        decision = SafetyDecision.ALLOW_WITH_CAUTION if categories else SafetyDecision.ALLOW
        return SafetyResult(decision=decision, categories=categories, reasons=reasons, jurisdiction_note=note)

    @staticmethod
    def needs_review(query: str) -> bool:
        """True when an allowed question carries a cue that a paraphrased request might hide behind."""
        return bool(_REVIEW_CUES.search(query))

    @staticmethod
    def redirect_message(result: SafetyResult) -> str:
        category = result.categories[0] if result.categories else "personal_advice"
        return REDIRECTS.get(category, REDIRECTS["personal_advice"])
