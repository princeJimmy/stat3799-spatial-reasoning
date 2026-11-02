# Few-shot训练来源

本地最初无ScanQA训练标注。作者GPT4Scene-All提供493,594,060字节的多任务训练对话文件，前256KB确认混有ScanQA式QA及SQA3D式第一人称情境，单条未带任务来源字段，因此不靠问句猜其数据集归属。

改用[ScanQA官方数据准备页](https://github.com/ATR-DBI/ScanQA/blob/main/docs/dataset.md)指向的公开Drive中ScanQA_v1.0_train.json（5,388,753字节、25,563条）。下载URL、状态及原始文件在metadata/保存。未下载训练图片。候选池按新题型各20条、种子0，基准每类取固定顺序前2条；额外轮次只能改变前缀长度1或3，不用val示例。

训练场景与全部val场景不交叉，并额外排除与val问句规范化后相同的训练题。此为可见标注层面的检查；API预训练污染未知。候选答案保留官方首条参考，仅去末尾句点，不凭开发/测试结果改写。
