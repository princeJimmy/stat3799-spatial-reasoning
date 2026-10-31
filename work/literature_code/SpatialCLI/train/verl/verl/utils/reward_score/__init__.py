# Copyright 2024 Bytedance Ltd. and/or its affiliates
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
# from . import gsm8k, math, prime_math, prime_code

from verl.utils.import_utils import deprecated


def default_compute_score(
    data_source,
    solution_str,
    ground_truth,
    extra_info=None,
    sandbox_fusion_url=None,
    concurrent_semaphore=None,
    memory_limit_mb=None,
    **kwargs,
):
    """Compute the score for a given solution based on the data source.

    Args:
        data_source (str): The source dataset identifier which determines the scoring method.
        solution_str (str): The solution string to be evaluated.
        ground_truth (str): The ground truth answer for comparison.
        extra_info (dict, optional): Additional information that might be needed for scoring. Defaults to None.

    Returns:
        float: The computed score as a floating point number. If the result is a dictionary,
               it returns the dictionary instead.

    Raises:
        NotImplementedError: If the reward function is not implemented for the given data source.
    """
    if data_source == "openai/gsm8k":
        from . import gsm8k

        res = gsm8k.compute_score(solution_str, ground_truth)
    elif data_source in ["lighteval/MATH", "DigitalLearningGmbH/MATH-lighteval", "HuggingFaceH4/MATH-500", "VLN"]:
        from . import math_reward

        res = math_reward.compute_score(solution_str, ground_truth)
        # [Optional] Math-Verify Integration
        # For enhanced accuracy, consider utilizing Math-Verify (https://github.com/huggingface/Math-Verify).
        # Note: Math-Verify needs to be manually installed via pip: `pip install math-verify`.
        # To use it, override the `compute_score` function with the following implementation:

        # from . import math_verify
        # res = math_verify.compute_score(solution_str, ground_truth)
    elif data_source in ["math_dapo", "math", "math_dapo_reasoning"] or data_source.startswith("aime"):
        from . import math_dapo

        res = math_dapo.compute_score(solution_str, ground_truth)
    elif data_source in [
        "numina_aops_forum",
        "numina_synthetic_math",
        "numina_amc_aime",
        "numina_synthetic_amc",
        "numina_cn_k12",
        "numina_olympiads",
    ]:
        from . import prime_math

        res = prime_math.compute_score(solution_str, ground_truth)
    elif data_source in ["codecontests", "apps", "codeforces", "taco"]:
        # Use the passed sandbox_fusion_url if available
        if sandbox_fusion_url:
            from . import sandbox_fusion

            # Pass the URL directly, ground_truth likely contains test cases here
            res = sandbox_fusion.compute_score(
                sandbox_fusion_url, concurrent_semaphore, memory_limit_mb, solution_str, ground_truth, continuous=True
            )
        else:
            # If no sandbox URL is provided, fall back to prime_code or raise error
            from . import prime_code

            # Assuming prime_code doesn't need the URL
            res = prime_code.compute_score(solution_str, ground_truth, continuous=True)
    elif data_source in ["hiyouga/geometry3k"]:
        from . import geo3k

        res = geo3k.compute_score(solution_str, ground_truth)
    elif data_source in [
        "searchR1_nq",
        "searchR1_triviaqa",
        "searchR1_popqa",
        "searchR1_hotpotqa",
        "searchR1_2wikimultihopqa",
        "searchR1_musique",
        "searchR1_bamboogle",
    ]:
        from . import search_r1_like_qa_em

        res = search_r1_like_qa_em.compute_score(solution_str, ground_truth)
    elif data_source in [
        "Cambrian7M_VQA",
        "Vlaser_VQA",
        "VST500K_VQA",
    ]:
        from . import vqa_boxed

        res = vqa_boxed.compute_score(solution_str, ground_truth)
    elif data_source in [
        "Cambrian7M_MCQ",
        "Vlaser_MCQ",
        "VST500K_MCQ",
        "CV-Bench-3D",
        "CV-Bench-2D",
        "ERQA",
        "ERQA-like",
        "EmbSpatialBench",
        "EmbSpatial-SFT-MCQ",
        "MMSIBench_wo_circular",
        "MMSI-Bench-Motion-Cam",
        "MMSI-Bench-Motion-Cam-Agent",
        "MMSI-Bench-Pos-Cam-Cam",
        "MMSI-Bench-Pos-Cam-Cam-Agent",
        "3DSRBench",
        "ViewSpatialBench",
        "ViewSpatialBench-Camera-Object-Orientation",
        "ViewSpatialBench-Camera-Object-Orientation-Agent",
        "MindCube-Train-JSON",
        "MindCube-Train-JSON-Agent",
        "MindCube-Other-JSON",
        "MindCube-Other-JSON-Agent",
        "MindCubeBench-JSON",
        "MindCubeBench-JSON-Agent",
        "SenseNova-SI-8M_MCQ",
        "SpatialCLI-Bench",
        "SpatialCLI-Bench-Agent",
        "SpatialCLI-Train",
        "SpatialCLI-Train-Agent",
    ]:
        from . import mcq_answer

        res = mcq_answer.compute_score(solution_str, ground_truth)
    elif data_source in [
        "DA-2K-like",
        "DA-2K-like-Agent",
        "DA-2K",
        "DA-2K-Agent",
        "DA-2K-like-ref",
    ]:
        from . import da2k_like

        res = da2k_like.compute_score(solution_str, ground_truth, extra_info=extra_info)
    elif data_source in [
        "qwen_grounding_point_2d",
        "RefSpatial-Grounding-PointPrompt",
        "RefSpatial-Grounding-ExpandedSample",
        "RefSpatial-Grounding-2D-reasoning_template_qa",
        "RefSpatial-Grounding-3D-reasoning_template_qa",
        "RefSpatial-Grounding-3D-vacant_qa",
        "RefSpatial-Grounding-Simulator-metadata",
    ]:
        from . import qwen_grounding_point_2d

        res = qwen_grounding_point_2d.compute_score(solution_str, ground_truth)
    elif data_source in [
        "qwen_grounding_point_in_bbox_2d",
        "RefSpatial-Grounding-PointPrompt-BBox",
        "RefSpatial-Grounding-2D-reasoning_template_qa-BBox",
        "RefSpatial-Grounding-3D-reasoning_template_qa-BBox",
        "RefSpatial-Grounding-3D-vacant_qa-BBox",
        "RefSpatial-Grounding-Simulator-metadata-BBox",
    ]:
        from . import qwen_grounding_point_in_bbox_2d

        res = qwen_grounding_point_in_bbox_2d.compute_score(solution_str, ground_truth)
    elif data_source in [
        "qwen_grounding_point_in_mask_2d",
        "RefSpatial-Bench-Location",
        "RefSpatial-Bench-Placement",
        "RefSpatial-Bench-Unseen",
        "RefSpatial-Grounding-PointPrompt-SAM3-SingleMask",
        "RefSpatial-Grounding-2D-reasoning_template_qa-SAM3-SingleMask",
        "RefSpatial-Grounding-3D-reasoning_template_qa-SAM3-SingleMask",
        "RefSpatial-Grounding-3D-vacant_qa-SAM3-SingleMask",
        "RefSpatial-Grounding-Simulator-metadata-SAM3-SingleMask",
    ]:
        from . import qwen_grounding_point_in_mask_2d

        res = qwen_grounding_point_in_mask_2d.compute_score(solution_str, ground_truth)
    elif data_source == "qwen_grounding_bbox_2d":
        from . import qwen_grounding_bbox_2d

        res = qwen_grounding_bbox_2d.compute_score(solution_str, ground_truth)
    elif data_source == "ShareRobot-Aff":
        from . import share_robot_aff

        res = share_robot_aff.compute_score(solution_str, ground_truth)
    elif data_source == "ShareRobot-Traj":
        from . import share_robot_traj

        res = share_robot_traj.compute_score(solution_str, ground_truth)
    elif data_source in [
        "BOPASK-Trajectory",
        "BOPASK-Trajectory-Agent",
        "BOPASK-Object-Rearrangement",
        "BOPASK-Object-Rearrangement-Agent",
    ]:
        from . import bopask

        res = bopask.compute_score(solution_str, ground_truth)
    elif data_source == "RoboSpatial-Home-Compatibility":
        from . import yes_no_answer

        res = yes_no_answer.compute_score(solution_str, ground_truth)
    elif data_source in [
        "InternData-N1-Embodied-R1.5-VLN",
        "Nav-R2-OVON-Embodied-R1.5",
        "NaVILA-Embodied-R1.5-R2R",
        "NaVILA-Embodied-R1.5-RxR",
    ]:
        from . import vln_action_prefix

        res = vln_action_prefix.compute_score(solution_str, ground_truth, extra_info=extra_info)

    else:
        raise NotImplementedError(f"Reward function is not implemented for {data_source=}")

    if isinstance(res, dict):
        return res
    elif isinstance(res, int | float | bool):
        return float(res)
    else:
        return float(res[0])


@deprecated("verl.utils.reward_score.default_compute_score")
def _default_compute_score(
    data_source,
    solution_str,
    ground_truth,
    extra_info=None,
    sandbox_fusion_url=None,
    concurrent_semaphore=None,
    memory_limit_mb=None,
):
    """
    Legacy function API to be deprecated. Please use `default_compute_score` instead.
    """
    return default_compute_score(
        data_source, solution_str, ground_truth, extra_info, sandbox_fusion_url, concurrent_semaphore, memory_limit_mb
    )


def get_default_compute_score(reward_name: str | None):
    """Get the default compute_score function based on the reward manager type."""
    return default_compute_score


__all__ = ["default_compute_score"]
