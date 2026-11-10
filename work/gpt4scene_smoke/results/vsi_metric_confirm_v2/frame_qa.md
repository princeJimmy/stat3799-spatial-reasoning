# 原视频均匀抽帧质控

固定版本scannet.zip按SHA256核对后，只解压目标40个完整扫描ID的视频；没有用同房间其他扫描替代。每段均用np.rint(np.linspace(0,N-1,32))，保留首尾及时间顺序。所有1280帧均成功解码；处理直接调用vsi_v2_frames.prepare_api_image：RGB、PIL NEAREST长边512、JPEG质量95。视频和图像哈希分别存于video_manifest.json、input_manifest.json；开发试跑的R_U32原样复用vsi_v2图像。

从40×32帧中random.Random(0)抽6帧，拼接图为frame_contact_sheet.jpg。目视复核人：Codex（助手），非盲，仅检查图像可读性，未查看参考答案。

1. scene0568_02/000908.jpg：儿童桌椅、窗帘正常可见。
2. scene0575_01/002854.jpg：会议桌、办公椅正常可见。
3. scene0046_01/001433.jpg：淋浴帘和浴室墙面正常可见。
4. scene0222_01/002428.jpg：桌面、支架和物品正常可见。
5. scene0664_02/000921.jpg：洗手台和包正常可见，存在原视频运动模糊。
6. scene0651_02/000082.jpg：厨房柜体和冰箱正常可见，存在原视频运动模糊。

六帧均无解码损坏、黑屏或新增编号，不因清晰度换帧；画面倾斜/运动模糊为原视频属性。质控通过。这项检查不证明全场景覆盖完整或Mask3D几何准确。
