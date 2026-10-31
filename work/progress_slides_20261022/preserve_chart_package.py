"""Preserve the source chart and its existing embedded workbook after import/export."""
from pathlib import Path
import sys
from zipfile import ZipFile, ZIP_DEFLATED
import xml.etree.ElementTree as ET

source, candidate = map(Path, sys.argv[1:3])
parts = [
    'ppt/slides/charts/chart1.xml',
    'ppt/slides/charts/_rels/chart1.xml.rels',
    'ppt/embeddings/chart-data-snapshot-001.xlsx',
]
ns='http://schemas.openxmlformats.org/package/2006/content-types'
ET.register_namespace('', ns)
with ZipFile(source) as z:
    preserved={n:z.read(n) for n in parts}
    original_types=ET.fromstring(z.read('[Content_Types].xml'))
with ZipFile(candidate) as z:
    current={n:z.read(n) for n in z.namelist()}
types=ET.fromstring(current['[Content_Types].xml'])
for item in original_types:
    if item.get('Extension')=='xlsx' or item.get('PartName')=='/ppt/embeddings/chart-data-snapshot-001.xlsx':
        attr='Extension' if item.get('Extension') else 'PartName'
        if not any(x.get(attr)==item.get(attr) for x in types):
            types.append(item)
current['[Content_Types].xml']=ET.tostring(types,encoding='utf-8',xml_declaration=True)
current.update(preserved)
temp=candidate.with_suffix('.preserved.pptx')
with ZipFile(temp,'w',ZIP_DEFLATED) as z:
    for name, value in current.items():
        z.writestr(name,value)
temp.replace(candidate)
print('Preserved source chart XML, relationships and original embedded workbook.')
