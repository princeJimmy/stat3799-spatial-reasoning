# 无编号原始帧检查

只读取作者数据包已有中央目录索引，未下载完整压缩包。

来源：`results/protocol_revision_v2/metadata_sources/images_2D_zip_members.json`、`images_3D_zip_members.json`；远端[GPT4Scene-All](https://huggingface.co/datasets/alexzyqi/GPT4Scene-All/tree/main)。

`images_2D.zip`共45248个文件，均在`images_2D/train/2D_image_mark_train_64imgs/`（36160）或`images_2D/val/2D_image_mark_val_64imgs/`（9088）中。即565个训练场景、142个验证场景，每场景64帧。

`images_3D.zip`共707个文件，均在`images_3D/train/3D_BEV_mark_train/`（565）或`images_3D/val/3D_BEV_mark_val/`（142）中，每场景1张带标记BEV。

在这两个已检查压缩包的全部文件名中，**未发现不带物体编号标记的原始帧目录/文件**。不能据此断言其他未检查数据源完全不存在原始帧。公开验证索引有143场景，压缩包覆盖142；本次抽取47个场景的33张所需图片均在目录中存在，没有因缺图替换题目。
