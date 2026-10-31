# Tool servers

The release exposes four stable HTTP tools from four capability directories:

```text
locate/    LocateAnything + GroundingDINO fusion
segment/   SAM 3
depth/     Depth Anything 3 metric depth
pose/      VGGT camera pose + Orient Anything V2 object pose
```

| Tool | Endpoint |
| --- | --- |
| `query_locate` | `http://127.0.0.1:9028/v1/grounding/locate` |
| `query_segment` | `http://127.0.0.1:9079/v1/segment` |
| `query_depth` | `http://127.0.0.1:9059/v1/depth/metric-points` |
| `query_pose` | `http://127.0.0.1:9099/v1/pose` |

## GPU topology

The default is the smallest topology that keeps all specialist models resident without changing the locate
backend:

```bash
GPU_COUNT=2 GPUS=0,1 bash tool_servers/start_servers.sh
```

- GPU 0: one LocateAnything instance.
- GPU 1: GroundingDINO, SAM 3, Depth Anything 3, VGGT, and Orient Anything V2.
- The locate fusion process runs on CPU.

On the 96 GB cards used for development, the first GPU uses roughly 57–89 GB depending on LocateAnything's
allocator history; the second uses roughly 50 GB after all lazy pose backends have been exercised.

For more headroom and concurrent throughput, use four GPUs:

```bash
GPU_COUNT=4 GPUS=0,1,2,3 bash tool_servers/start_servers.sh
```

This places LocateAnything on GPU 0, GroundingDINO and SAM 3 on GPU 1, depth on GPU 2, and pose on GPU 3.
Individual assignments can be overridden with `LA_GPU`, `DINO_GPU`, `SEGMENT_GPU`, `DEPTH_GPU`, and
`POSE_GPU`.

Check or stop the services with:

```bash
bash tool_servers/status_servers.sh
bash tool_servers/stop_servers.sh
```

## Dependencies

The required runtime portions of GroundingDINO, SAM 3, Depth Anything 3, VGGT, Orient Anything V2, and the
LocateAnything adapter are already bundled under `tool_servers/third_party/`. Users do not need to clone those
repositories. Exact source revisions and licenses are listed in `tool_servers/third_party/README.md`.

Install the Python dependencies and compile GroundingDINO's local CUDA extension once:

```bash
python -m pip install -r requirements-tools.txt
python -m pip install --no-build-isolation -e tool_servers/third_party/GroundingDINO
```

`tmux`, a CUDA-enabled PyTorch installation, a CUDA toolkit compatible with that PyTorch build, and at least two
CUDA GPUs are also required. The prebuilt `_C` extension is intentionally not committed because it is specific to
the local Python, PyTorch, and CUDA versions.

### Expected model layout

The tool servers expect the following third-party checkpoints. They are separate from the bundled source code;
review each model's upstream terms before redistribution:

| Backend | Model source | Required repository path | License note |
| --- | --- | --- | --- |
| LocateAnything | `nvidia/LocateAnything-3B` | `models/specialist_model/locateanything/` | NVIDIA non-commercial model license |
| GroundingDINO | `ShilongLiu/GroundingDINO` (`groundingdino_swinb_cogcoor.pth`) | `models/specialist_model/GroundingDINO/weights/groundingdino_swinb_cogcoor.pth` | Verify checkpoint terms |
| GroundingDINO text encoder | `google-bert/bert-base-uncased` | `models/specialist_model/GroundingDINO/bert-base-uncased/` | Apache-2.0 |
| SAM 3 | `facebook/sam3` (`sam3.pt`) | `models/specialist_model/sam3/sam3.pt` | Gated; request access and accept Meta terms |
| Depth Anything 3 | `depth-anything/DA3NESTED-GIANT-LARGE-1.1` | `models/specialist_model/depth-anything-v3/DA3NESTED-GIANT-LARGE-1.1/` | CC BY-NC 4.0 |
| VGGT | `facebook/VGGT-1B` (`model.pt`) | `models/specialist_model/vggt/model.pt` | Original checkpoint is non-commercial |
| Orient Anything V2 | `Viglong/OriAnyV2_ckpt` (`demo_ckpts/rotmod_realrotaug_best.pt`) | `models/specialist_model/orientation_v2/rotmod_realrotaug_best.pt` | Check the upstream model terms |

The resulting layout is:

```text
models/specialist_model/
  GroundingDINO/
  depth-anything-v3/DA3NESTED-GIANT-LARGE-1.1/
  locateanything/
  orientation_v2/rotmod_realrotaug_best.pt
  sam3/sam3.pt
  vggt/model.pt
tool_servers/third_party/
  GroundingDINO/
  Depth-Anything-3/
  LocateAnything/
  Orient-Anything-V2/
  sam3/
  vggt/
```

The third-party source directories include their upstream licenses and provenance notes. Runtime logs and caches are
written below `tool_servers/logs/` and `outputs/cache/`; they are not release artifacts.
