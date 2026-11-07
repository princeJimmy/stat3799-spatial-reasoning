from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import vsi_v2_workflow as w


class WorkflowChecks(unittest.TestCase):
    def test_public_file_list_excludes_dataset_credentials_and_locks(self):
        with tempfile.TemporaryDirectory() as directory,patch.object(w,'OUT',Path(directory)):
            root=Path(directory)
            for name in ('local_data/videos/scene.mp4','local_data/questions.json','deps/module.py','run.pid','.runner.lock',
                         '.env','workflow_live.log','scores.json','test_checkpoint.log','.gitignore','runtime/attempts/cell.json'):
                path=root/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_text('fake')
            public={p.relative_to(root).as_posix() for p in w.result_files()}
            self.assertEqual(public,{'scores.json','test_checkpoint.log','.gitignore','runtime/attempts/cell.json'})

    def test_failed_pilot_gate_never_dispatches_test(self):
        with tempfile.TemporaryDirectory() as directory,patch.object(w,'OUT',Path(directory)):
            root=Path(directory);(root/'pilot_gate.json').write_text('{"passed":false}')
            with patch.object(w.r,'require_preregistered'),patch.object(w,'tests'),patch.object(w.i,'load_plan'),patch.object(w,'run_chunk') as run:
                self.assertEqual(w.main(),3);run.assert_not_called()


if __name__=='__main__':unittest.main()
