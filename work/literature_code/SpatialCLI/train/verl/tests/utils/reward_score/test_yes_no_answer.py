# Copyright 2026 Bytedance Ltd. and/or its affiliates
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

from verl.utils.reward_score import default_compute_score
from verl.utils.reward_score.yes_no_answer import compute_score, extract_answer


def test_extract_answer_matches_offline_last_yes_no_rule():
    assert extract_answer("It may look like no, but the final answer is yes.") == "yes"
    assert extract_answer("<think>yes or no?</think> No") == "no"
    assert extract_answer("unknown") is None


def test_yes_no_score_and_datasource_registration():
    assert compute_score("Yes", "Yes")["score"] == 1.0
    assert compute_score("No", "Yes")["score"] == 0.0
    result = default_compute_score("RoboSpatial-Home-Compatibility", "Answer: yes", "Yes")
    assert result["score"] == 1.0


def test_positive_gain_mcq_datasources_are_registered():
    for data_source in (
        "MMSI-Bench-Motion-Cam",
        "MMSI-Bench-Pos-Cam-Cam",
        "ViewSpatialBench-Camera-Object-Orientation",
        "SpatialCLI-Bench",
        "SpatialCLI-Bench-Agent",
        "SpatialCLI-Train",
        "SpatialCLI-Train-Agent",
    ):
        result = default_compute_score(data_source, '{"answer": "C"}', "C")
        assert result["score"] == 1.0
