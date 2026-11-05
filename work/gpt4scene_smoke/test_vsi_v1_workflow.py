import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

import vsi_v1_workflow as w


class WorkflowTest(unittest.TestCase):
    def test_publication_excludes_datasets_credentials_locks_and_pid(self):
        with tempfile.TemporaryDirectory() as folder,patch.object(w,'OUT',Path(folder)):
            for name in ('local_data/questions.json','local_data/test_debiased.parquet','deps/file',
                         '.env','run.pid','.runner.lock','workflow_current.log','README.md',
                         '.gitignore','runtime/responses/cell.json'):
                path=Path(folder)/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_text('dummy')
            actual={str(p.relative_to(folder)) for p in w.result_files()}
            self.assertEqual(actual,{'.gitignore','README.md','runtime/responses/cell.json'})


if __name__=='__main__':
    unittest.main()
