from pathlib import Path
import json
import re

import pypdfium2 as pdfium
from pypdf import PdfReader

root = Path('/Users/wtf/Documents/ChatGPT/STAT3799 毕业设计')
pdf_path = root / 'output/pdf/STAT3799_Bilingual_Speaking_Script.pdf'
preview_dir = root / 'work/stat3799_speech/verified_previews'
preview_dir.mkdir(parents=True, exist_ok=True)
reader = PdfReader(pdf_path)
doc = pdfium.PdfDocument(str(pdf_path))
assert len(reader.pages) == 15, f'Unexpected page count: {len(reader.pages)}'
checks = []
for i, page in enumerate(reader.pages, 1):
    text = doc[i - 1].get_textpage().get_text_range()
    assert f'SLIDE {i}' in text, f'Slide marker missing on page {i}'
    assert 'ENGLISH' in text, f'English label missing on page {i}'
    assert '中文对照' in text, f'Chinese label missing on page {i}'
    assert len(re.findall(r'[\u4e00-\u9fff]', text)) > 130
    doc[i - 1].render(scale=1.5).to_pil().save(preview_dir / f'page-{i:02d}.png')
    checks.append({'page': i, 'characters': len(text), 'Chinese_characters': len(re.findall(r'[\u4e00-\u9fff]', text))})
print(json.dumps({'pages': len(reader.pages), 'checks': checks, 'preview_dir': str(preview_dir)}, ensure_ascii=False, indent=2))
