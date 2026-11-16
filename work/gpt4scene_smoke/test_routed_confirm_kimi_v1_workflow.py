from pathlib import Path
from unittest.mock import patch
import pytest

import routed_confirm_kimi_v1_workflow as w


def test_stops_formal_generation_at_failed_development_gate():
    with patch.object(w,'wait_stage',return_value=False),patch.object(w.report,'stopped') as stopped, \
         patch.object(w,'tests'),patch.object(w,'publish'),patch.object(w,'artifacts',return_value=[]), \
         patch.object(w.cal,'calibrate') as fit,patch.object(w.confirm,'formal_plan') as freeze,patch.object(w.confirm,'analyze') as score:
        w.stages()
    stopped.assert_called_once_with('development')
    for action in (fit,freeze,score):action.assert_not_called()


def test_rejects_files_outside_the_experiment_before_staging(tmp_path,monkeypatch):
    allowed=tmp_path/'results'/'kimi'
    monkeypatch.setattr(w.r,'OUT',allowed)
    def git(*args):
        if args[:1]==('branch',):return b'main'
        if args[:1]==('remote',):return b'https://github.com/princeJimmy/stat3799-spatial-reasoning.git'
        raise AssertionError('staged unexpected files')
    monkeypatch.setattr(w,'git',git)
    with pytest.raises(ValueError,match='outside'):w.publish('test',[tmp_path/'unrelated.json'])
    with pytest.raises(ValueError,match='outside'):w.publish('test',[allowed/'local_data'/'.env'])
