import base64
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import gpt4o_vsi_v1_inputs as inputs


class WireContract(unittest.TestCase):
    def setUp(self):
        self.directory=TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        root=Path(self.directory.name)
        self.data=[b'\xff\xd8\xff'+bytes([i,255]) for i in range(32)]
        self.frames=[]
        for i,data in enumerate(self.data):
            path=root/f'{i}.jpg';path.write_bytes(data);self.frames.append(str(path))
        self.prompt='题目\nPlease answer the question using a single word or phrase.'
        self.cell={'cell_id':'dev_R_1','question_type':'room_size_estimation','prompt':self.prompt,
                   'prompt_sha256':inputs.digest(self.prompt.encode()),'images':self.frames,
                   'image_sha256':[inputs.digest(raw) for raw in self.data]}
        self.expected={p:self.reference(p) for p in ('original','numeric')}
        self.cell['body_sha256']={p:inputs.digest(raw) for p,raw in self.expected.items()}

    def reference(self,protocol):
        text=self.prompt+('\n'+inputs.SUFFIX if protocol=='numeric' else '')
        content=[dict(type='image_url',image_url={'url':'data:image/jpeg;base64,'+
                              base64.b64encode(raw).decode('ascii'),'detail':'high'}) for raw in self.data]
        content.append(dict(type='text',text=text))
        obj={'model':'gpt-4o-2024-08-06','temperature':0,'top_p':1,'max_tokens':256,'seed':0,
             'messages':[{'role':'user','content':content}]}
        return json.dumps(obj,ensure_ascii=False).encode()

    def test_exact_bytes_and_last_prompt(self):
        for protocol,expected in self.expected.items():
            self.assertEqual(expected,inputs.body_bytes(self.cell,protocol))

    def test_qwen_wire_receipt_uses_images_first_and_original_whitespace(self):
        old={'model':'qwen','temperature':0}
        qwen,_=inputs.jpeg_block(self.frames,self.cell['image_sha256'])
        obj=json.loads(self.expected['original'])
        for part in obj['messages'][0]['content'][:-1]:
            del part['image_url']['detail']
        expected=json.dumps(dict(old,messages=obj['messages']),ensure_ascii=False).encode()
        self.assertEqual(inputs.assemble(old,qwen,self.prompt),expected)

    def test_numeric_fallback_leaves_mc_verbatim(self):
        cell=dict(self.cell,question_type='route_planning')
        self.assertEqual(inputs.prompt_for(cell,'numeric'),self.prompt)

    def test_changed_file_or_order_is_detected_before_send(self):
        self.assertEqual(inputs.body_bytes(self.cell,'original'),self.expected['original'])
        with self.assertRaisesRegex(ValueError,'Frozen body changed'):
            inputs.body_bytes(dict(self.cell,images=list(reversed(self.frames)),
                                   image_sha256=list(reversed(self.cell['image_sha256']))),'original')
        Path(self.frames[0]).write_bytes(self.data[1])
        with self.assertRaisesRegex(ValueError,'Frozen image changed'):
            inputs.body_bytes(self.cell,'original')

    def test_changed_prompt_or_missing_frame_refused(self):
        with self.assertRaisesRegex(ValueError,'Frozen prompt changed'):
            inputs.body_bytes(dict(self.cell,prompt=self.prompt+' '),'numeric')
        with self.assertRaisesRegex(ValueError,'32 ordered frames'):
            inputs.body_bytes(dict(self.cell,images=self.frames[:-1]),'original')


if __name__=='__main__':
    unittest.main()
