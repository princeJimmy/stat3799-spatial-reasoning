# Bundled third-party runtime sources

This directory contains the runtime portions required by the SpatialCLI tool servers. Model checkpoints are
kept separately under `models/specialist_model/`. Generated files, examples, training code, repository metadata,
and documentation assets that are not needed for inference are omitted.

| Directory | Upstream | Revision |
| --- | --- | --- |
| `GroundingDINO` | `IDEA-Research/GroundingDINO` | `856dde20aee659246248e20734ef9ba5214f5e44` |
| `Depth-Anything-3` | `ByteDance-Seed/Depth-Anything-3` | `41736238f5bced4debf3f2a12375d2466874866d` |
| `vggt` | `facebookresearch/vggt` | `a288dd0f14786c93483e45524328726ab7b1b4ce` |
| `sam3` | `facebookresearch/sam3` | local runtime snapshot |
| `Orient-Anything-V2` | `SpatialVision/Orient-Anything-V2` | local runtime snapshot |
| `LocateAnything` | LocateAnything model runtime adapter | local runtime snapshot |

Refer to the license file inside each directory before redistribution.
