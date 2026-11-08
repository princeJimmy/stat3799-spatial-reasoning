# vsi_v3 正式运行恢复记录

2026-11-08 17:10:03（Asia/Hong_Kong），已用nohup+caffeinate启动vsi_v3_resume36.py，主进程PID 22226。预算修订在开始前已推送main：c10ac4bb5b8a18841a6ee933d96da551e1578ec7。

已完成40格试跑不重发，正式集从0/2280开始；并发4，参数、输入、评分、有限重试及429降并发规则保持不变。每批50道题（最多200格）保存checkpoint并提交推送。输入和原代码继续经过原冻结检查，新预算入口另经AMENDMENT_FREEZE.json核验。

已知usage的整轮预计费用为¥22.271122，满足新的¥30试跑门槛。已知花费、未知预留及在途预留硬上限为¥36。控制台账单延迟更新，无法证明六次探测零扣费，¥6保守预留保留。修改前未运行正式集或查看评分。

日志：results/vsi_v3/workflow_amended_20261108_171003_678642.log；详细请求进度在test_amended_*.log，当前账本与checkpoint在local_data/experiment/runtime（每批结束后导出到runtime/）。旧试跑停止报告仍保留于README_PILOT_STOP.md；当前README在正式评分完成后由既有分析流程生成最终版。

恢复命令（仅在进程退出后执行；检测到已有PID会拒绝重复启动）：

```sh
results/gpt4o_v1/deps/venv/bin/python -B vsi_v3_resume36.py start
```

所有已完成或最终失败的格子自动跳过；若有unknown_dispatch，仍按原安全机制停止，不能自动重发。
