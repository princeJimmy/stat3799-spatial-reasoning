# vsi_v3 试跑门槛停止

{
  "passed": false,
  "invalid": 2,
  "total": 40,
  "invalid_rate": 0.05,
  "invalid_cells": [
    {
      "cell_id": "pilot_T_0_scene0231_00_3695",
      "status": "ok",
      "parse_valid": false,
      "finish_reason": "length"
    },
    {
      "cell_id": "pilot_T_0_scene0658_00_3785",
      "status": "ok",
      "parse_valid": false,
      "finish_reason": "stop"
    }
  ],
  "projected_test_cny": 21.874776,
  "projected_total_cny": 28.33076,
  "threshold_cny": 27,
  "budget_cny": 30,
  "prior_and_pilot_exposure_cny": 6.455984000000001,
  "returned_models": [
    "qwen3.6-plus-2026-04-02"
  ],
  "conditions": {
    "M_N_32": {
      "n": 10,
      "mean_prompt_tokens": 6291.8,
      "mean_completion_tokens": 2.8
    },
    "U_N_32": {
      "n": 10,
      "mean_prompt_tokens": 6291.8,
      "mean_completion_tokens": 2.8
    },
    "R_G32": {
      "n": 10,
      "mean_prompt_tokens": 6291.8,
      "mean_completion_tokens": 2.8
    },
    "T_0": {
      "n": 10,
      "mean_prompt_tokens": 83.8,
      "mean_completion_tokens": 29.8
    }
  }
}

未启动正式测试，所有尝试和预留均保留。
