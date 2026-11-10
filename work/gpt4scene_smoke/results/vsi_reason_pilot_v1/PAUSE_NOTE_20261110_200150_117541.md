# vsi_reason_pilot_v1 停止记录

试跑费用或解析/截断门槛未通过；按计划停止，不继续剩余245题。

{
  "at": "2026-11-10T12:01:49.993570+00:00",
  "reason": "试跑费用或解析/截断门槛未通过；按计划停止，不继续剩余245题。",
  "counts": {
    "TH": {
      "ok": 20,
      "pending": 245
    },
    "THL": {
      "ok": 20,
      "pending": 245
    },
    "U32": {
      "ok": 20,
      "pending": 245
    },
    "U64": {
      "ok": 20,
      "pending": 245
    }
  },
  "budget": {
    "updated_at": "2026-11-10T12:01:36.501030+00:00",
    "budget_cny": 30,
    "reserved_cny": 8.495144,
    "budget_exposure_cny": 8.495144,
    "original_cumulative_reservation_cny": 48.785326,
    "known_settled_cny": 4.713176,
    "uncertain_reserve_cny": 3.781968,
    "uncertain_includes_inflight": true,
    "completed_uncertain_reserve_cny": 3.781968,
    "inflight_worst_case_cny": 0.0,
    "inflight_attempts": 0,
    "attempts_started": 92,
    "stop_reason": null,
    "prices": {
      "input_cny_per_million": 2,
      "output_cny_per_million": 12,
      "input_tier_max": 256000
    },
    "model": "qwen3.6-plus-2026-04-02",
    "cost_note": "completion_tokens already includes reasoning; no double billing"
  },
  "reference_values_read": false
}
