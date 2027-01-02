# Tested and confirmed configurations

What people have really run, by range of graphics cards. A row covers cards of the same generation and memory size, because they use the
same build and the same settings; **Confirmed on** names the exact card. Nothing goes in the first table on the strength of an estimate.

## Confirmed

| GPU range | VRAM | OS | Install | Confirmed on | What ran |
|---|---|---|---|---|---|
| AMD RX 5500 – 5700 (RDNA 1) | 8 GB | Linux | Container, `Dockerfile.rocm-dev`, `GFX=gfx1012` | RX 5500 XT, studio 0.1, December 2026 | See below |

| NVIDIA RTX 40, pictures and asset ripping only | 12 GB | Windows, 16 GB of RAM | `install.bat` | RTX 4070 SUPER, December 2026 | See below |

### AMD RX 5500 – 5700, 8 GB

GPU profile `8gb`, PyTorch 2.17 and ROCm 10.4 (AMD's development builds), Python 3.14.

| Job | Model and size | Time | Peak VRAM |
|---|---|---|---|
| Picture | FLUX.2 klein 4B, Q6_K, text encoder on the CPU | about 1 min | not recorded |
| Picture | Qwen-Image-2.1 Turbo, Q4_K_S, text encoder on the CPU | not recorded | not recorded |
| 3D shape | Hunyuan3D-2.1 | about 8 min at 10 steps, 25 min at 30 | not recorded |
| Texture | Hunyuan3D-2.0 Paint turbo | not recorded | 5 GB |
| Texture | Hunyuan3D-2.0 Paint full | not recorded | 6.3 GB |
| Texture | Hunyuan3D-2.1 Paint, 512 px views, 30 steps | about 40 min | 6.5 GB |
| Texture | Kandinsky3D-tex, 20 steps, card limited to 62 W | 66 min | 6.6 GB |

Known not to fit: Paint 2.1 with 768 px views runs out of memory on 8 GB.

### NVIDIA RTX 40, 12 GB, Windows

RTX 4070 SUPER, driver 621.47, 16 GB of ordinary memory, installed on a second drive. Reported by a user.

| Job | Model and size | Time | Peak VRAM |
|---|---|---|---|
| Picture, 1024×1024 | FLUX.2 klein 4B, the recommended size (which one is still to be confirmed) | 42 s for the first, then 39 s | not recorded |
| Asset ripping | Find assets, Exact, Clean up | worked, not timed | not recorded |

Not tried on this card yet: 3D shapes, texturing, audio, connecting an agent. The 3D settings for 12 GB are still estimates.

## Not confirmed yet

These should work, but nobody has reported a run. Settings for them are estimates. "Installs" means the install and the page were checked on a
computer without a usable graphics card, not that a model has run.

| GPU range | VRAM | OS | Install | State |
|---|---|---|---|---|
| NVIDIA RTX 30 / 40 / 50 | 8 – 24 GB | Linux | Container, `compose.nvidia.yaml` | not run |
| NVIDIA RTX 30 / 40 / 50 | 8 – 24 GB | Linux | `install.sh` | not run |
| NVIDIA RTX 30 / 40 / 50 | 8 – 24 GB | Windows 10 / 11 | `install.bat` | pictures and ripping run on 12 GB (above); 3D, audio and other sizes not run |
| AMD RX 7000 (RDNA 3) | 8 – 24 GB | Linux | Container, `GFX=gfx110X-all` | not run |
| AMD RX 7000 (RDNA 3) | 8 – 24 GB | Linux, Windows 10 / 11 | `install.sh`, `install.bat` | not run |
| AMD RX 9000 (RDNA 4) | 8 – 16 GB | Linux | Container, `GFX=gfx120X-all` | not run |
| AMD RX 9000 (RDNA 4) | 8 – 16 GB | Linux, Windows 10 / 11 | `install.sh`, `install.bat` | not run |
| AMD Strix Halo (Radeon 8050S / 8060S) | shared, 32 GB and up | Linux | Container, `GFX=gfx1151` | not run |
| AMD Strix Halo (Radeon 8050S / 8060S) | shared, 32 GB and up | Linux, Windows 10 / 11 | `install.sh`, `install.bat` | not run |
| AMD RX 6000 (RDNA 2) | 8 – 16 GB | Linux | Container, `Dockerfile.rocm-dev`, `GFX=gfx1030` and up | not run |
| AMD RX 5000 / 6000, Intel, others: pictures only | 6 GB and up | Linux | `install.sh` (Vulkan) | installs; no picture made yet |
| AMD RX 5000 / 6000, Intel, others: pictures only | 6 GB and up | Windows 10 / 11 | `install.bat` (Vulkan) | installs; no picture made yet |

## Adding yours

[Open an issue](https://github.com/tarmael/asset-studio/issues), or use **Tell us how it runs** on a model in Settings → Models and disk. Please give:

- the text from Settings → Updates → **Report**, which has most of this
- card and VRAM, operating system, container or `install` script, and the studio's version (Settings → Updates)
- the GPU profile, and any overrides (they are in each run's log under `GPU PROFILE`)
- for each job: model, size, steps, time, and the "peak VRAM" line from its log
- anything that ran out of memory or looked wrong

`python3 scripts/smoke-test.py` runs a picture, a 3D shape and two texture methods in one go, which is enough for a first row.

*Maintainers:* a row moves up when a report has a finished job in it. Then also set `verified` on that profile in `config/config.json` and add the card
size to the model's `tested` list in `scripts/models.json`, so that Settings says the same as this page.
