"""Answer-independent question types and requested deterministic S1 cleanup."""
import re, unicodedata
def question_only(text):
    text=unicodedata.normalize('NFKC',text).replace('’',"'").strip()
    return re.split(r'\s+Answer the question\b',text,flags=re.I)[0].strip()
def classify(text):
    q=question_only(text).lower();q=re.sub(r"\bwhat's\b",'what is',q);q=' '.join(q.split())
    # Explicit color interrogatives, not incidental color adjectives.
    if re.match(r"^(?:(?:of|in)\s+)?(?:what|which)\s+(?:(?:is|are)\s+(?:the\s+)?)?colou?rs?\b",q):return '颜色'
    if q.startswith('how many'):return '计数'
    if q.startswith('where'):return '位置'
    # Interrogative location/room/side heads; object-identification questions
    # such as 'What is on the wall?' deliberately stay other what/which.
    if re.match(r'^(?:(?:in|on|at|to|from)\s+)?(?:what|which)\s+(?:(?:is|are)\s+(?:the\s+)?)?(?:location|position|direction|side|room|area|part|corner|section|level)\b',q):return '位置'
    if q.startswith(('what','which')):return '其他what/which'
    return '其他问句'
def old_classify(text):
    q=text.strip().lower()
    for a,t in [('how many','计数'),('what color','颜色'),('what colour','颜色'),('where','位置'),('which direction','方向'),('what','其他what/which'),('which','其他what/which')]:
        if q.startswith(a):return t
    return '其他问句'
def postprocess(answer,question_type):
    """S1: remove explicit object IDs/Frame numbers, reject pure numbers off count.

    Never interpret bare embedded digits as an object ID; never use reference
    answers. Number words remain intact as requested (pure numbers means digits).
    """
    original=answer or '';text=original
    text=re.sub(r'<\s*OBJ\s*\d+\s*>',' ',text,flags=re.I)
    text=re.sub(r'\b(?:object\s*(?:id|number|no\.?|#)?\s*[:#]?|obj\s*[:#]?)\s*\d+\b',' ',text,flags=re.I)
    text=re.sub(r'\bframe\s*(?:id\s*)?[:#]?\s*\d+\b',' ',text,flags=re.I)
    text=' '.join(text.split()).strip(' ,.;:!?-()[]')
    if question_type!='计数' and re.fullmatch(r'\d+',text):text=''
    return text
