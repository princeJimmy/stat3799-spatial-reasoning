import subprocess
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

import vsi_v1_recovery as r


class RecoveryTest(unittest.TestCase):
    def test_failed_push_is_retained_without_force_or_model_call(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(r,'OUT',Path(tmp)),patch.object(r.w,'git') as git,patch.object(r.subprocess,'run') as run:
            git.side_effect=[b'new',b'old refs/heads/main']
            run.side_effect=[subprocess.CompletedProcess([],0),subprocess.CompletedProcess([],1,'','fatal error in commit_refs_rules')]
            self.assertFalse(r.push_checkpoint())
            events=list((Path(tmp)/'events').glob('*.json'))
            self.assertEqual(len(events),1)
            self.assertEqual(r.i.read(events[0])['returncode'],1)
            self.assertEqual(run.call_args.args[0][-3:],['push','origin','HEAD:main'])
            self.assertNotIn('--force',run.call_args.args[0])

    def test_remote_divergence_is_not_bypassed(self):
        with patch.object(r.w,'git') as git,patch.object(r.subprocess,'run') as run:
            git.side_effect=[b'new',b'other refs/heads/main']
            run.return_value=subprocess.CompletedProcess([],1)
            with self.assertRaises(ValueError):r.push_checkpoint()
            self.assertEqual(run.call_count,1)


if __name__=='__main__':unittest.main()
