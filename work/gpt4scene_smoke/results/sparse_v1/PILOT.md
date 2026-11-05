# sparse_v1 开发集试跑

GPT-4o 正式1000格外推费用为 $2.6790。

| 模型 | 条件 | 成功格数 | 平均输入 token | 500题估价 |
|---|---|---:|---:|---:|
| gpt4o | S5_4 | 5 | 1064.8 | 1.34000 |
| gpt4o | Q5_4 | 5 | 1064.8 | 1.33900 |
| qwen | S5_4 | 5 | 821.8 | 0.42290 |
| qwen | Q5_4 | 5 | 821.8 | 0.42290 |

以下为试跑实际返回的模型与指纹：
- gpt4o：model={'gpt-4o-2024-08-06': 10}；system_fingerprint={'fp_e85bcce457': 10}。
- qwen：model={'qwen3-vl-plus': 10}；system_fingerprint={'None': 10}。

费用门槛通过。
