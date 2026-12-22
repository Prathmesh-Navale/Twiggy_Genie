import re

# Hindi recognition can return Devanagari, including for English loanwords.
# Normalize the supported checkout vocabulary and leave catalog names intact.
VOICE_WORDS = {
    "हाँ": "haan", "हां": "haan", "कन्फर्म": "confirm", "कर": "kar", "दो": "do",
    "ऑर्डर": "order", "करो": "karo", "दिखाओ": "dikhao", "इसके": "iske",
    "इसको": "isko", "अंदर": "andar", "के": "ke", "स्पाइसी": "spicy",
    "वेज": "veg", "कुछ": "kuch", "मिनट": "minute", "में": "mein",
    "चाहिए": "chahiye", "नहीं": "nahi", "मूंगफली": "moongfali",
    "जैन": "jain", "रुपये": "rupees", "ऑप्शंस": "options",
}


def normalize_message(message: str) -> str:
    text = message.casefold().strip().rstrip(".!?।")
    return re.sub(r"[\u0900-\u0965\u0970-\u097f]+", lambda match: VOICE_WORDS.get(match[0], match[0]), text)
