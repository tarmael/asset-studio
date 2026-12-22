#!/usr/bin/env python
"""Audio generation helper, run by server.py in the Python environment of the chosen engine.

    audio.py <engine> <out.wav> --prompt ... [--seconds N] [--lyrics ...] [--voice ...] [--seed N] [--model DIR]

Engines:
  ace-step     music (ACE-Step 1.5): --prompt is the style caption, --lyrics optional ([Instrumental] if empty)
  stable-audio sound effects (Stable Audio 3 Small SFX): --prompt describes the sound
  kokoro       narration (Kokoro 82M): --prompt is the text, --voice a preset like af_heart
  chatterbox   character voice (Chatterbox): --prompt is the text, --voice an optional reference .wav to clone
Prints "@@{json}" stage lines and a final "peak VRAM" line like the other helpers.
"""
import argparse, json, os, shutil, sys, time

def progress(stage, **kw): print("@@" + json.dumps({"stage": stage, **kw}), flush=True)

ap = argparse.ArgumentParser()
ap.add_argument("engine", choices=["ace-step", "stable-audio", "kokoro", "chatterbox"])
ap.add_argument("output")
ap.add_argument("--prompt", required=True)
ap.add_argument("--seconds", type=float, default=0)
ap.add_argument("--lyrics", default="")
ap.add_argument("--voice", default="")
ap.add_argument("--seed", type=int, default=-1)
ap.add_argument("--steps", type=int, default=0)
ap.add_argument("--speed", type=float, default=1.0, help="kokoro: speaking speed")
ap.add_argument("--exaggeration", type=float, default=0.5, help="chatterbox: emotion")
ap.add_argument("--cfg-weight", type=float, default=0.5, help="chatterbox: pacing")
ap.add_argument("--temperature", type=float, default=0.8, help="chatterbox: variation")
ap.add_argument("--model", required=True, help="model folder")
ap.add_argument("--device", default="cuda")
a = ap.parse_args()

# models (and Stable Audio's Hugging Face cache) are read-only: code that transformers generates goes elsewhere
os.environ.setdefault("HF_MODULES_CACHE", "/data/cache/hf-modules")
import numpy as np, soundfile as sf, torch
if a.seed < 0: a.seed = int.from_bytes(os.urandom(4), "little") & 0x7FFFFFFF
torch.manual_seed(a.seed)
dev = a.device if (a.device != "cuda" or torch.cuda.is_available()) else "cpu"
t0 = time.time()

def save(wave, sr):
    wave = np.asarray(wave.detach().float().cpu() if torch.is_tensor(wave) else wave, dtype=np.float32)
    if wave.ndim == 2 and wave.shape[0] <= 2: wave = wave.T          # (channels, samples) -> (samples, channels)
    peak = float(np.abs(wave).max() or 1)
    if peak > 1: wave = wave / peak
    sf.write(a.output, wave, sr)
    print(f"saved {a.output}: {len(wave) / sr:.1f}s at {sr} Hz", flush=True)

if a.engine == "kokoro":
    progress("loading")
    from kokoro import KModel, KPipeline
    voice = a.voice or "af_heart"
    model = KModel(config=os.path.join(a.model, "config.json"),
                   model=os.path.join(a.model, "kokoro-v1_0.pth")).to(dev).eval()
    pipe = KPipeline(lang_code=voice[0], model=model, repo_id="hexgrad/Kokoro-82M")
    progress("speaking")
    parts = [r.audio for r in pipe(a.prompt, voice=os.path.join(a.model, "voices", voice + ".pt"), speed=a.speed)]
    save(torch.cat(parts), 24000)

elif a.engine == "chatterbox":
    progress("loading")
    from chatterbox.tts import ChatterboxTTS
    model = ChatterboxTTS.from_local(a.model, dev)
    progress("speaking")
    wav = model.generate(a.prompt, audio_prompt_path=a.voice or None, exaggeration=a.exaggeration,
                         cfg_weight=a.cfg_weight, temperature=a.temperature)
    save(wav[0], model.sr)

elif a.engine == "stable-audio":
    progress("loading")
    from stable_audio_3 import StableAudioModel
    if os.path.isdir(a.model):
        # a plain folder with the Hugging Face repo's files (model.safetensors, model_config.json,
        # t5gemma-b-b-ul2/): load it directly, text encoder included, with no download or cache
        from stable_audio_3.loading_utils import load_diffusion_cond
        cfg = json.load(open(os.path.join(a.model, "model_config.json")))
        def local_t5(o):
            if isinstance(o, dict):
                if o.get("type") == "t5gemma": o.setdefault("config", {})["model_path"] = os.path.join(a.model, "t5gemma-b-b-ul2")
                for v in o.values(): local_t5(v)
            elif isinstance(o, list):
                for v in o: local_t5(v)
        local_t5(cfg)
        half = dev != "cpu"
        model = StableAudioModel(load_diffusion_cond(cfg, os.path.join(a.model, "model.safetensors"), device=dev, model_half=half),
                                 cfg, dev, half)
    else:
        model = StableAudioModel.from_pretrained(a.model, device=dev)
    progress("generating")
    kw = {"steps": a.steps} if a.steps else {}
    audio = model.generate(prompt=a.prompt, duration=a.seconds or 5, seed=a.seed, **kw)
    sr = getattr(model, "sample_rate", 44100)
    save(audio[0] if torch.is_tensor(audio) and audio.ndim == 3 else audio, sr)

elif a.engine == "ace-step":
    progress("loading")
    os.environ.setdefault("ACESTEP_ROCM_DTYPE", "float16")   # ROCm default is float32: too big for 8 GB cards
    import torch.distributed as dist
    if not dist.is_available():     # PyTorch built without distributed (gfx1012 build): its quantizer imports
        import types                # a few names that one-GPU inference never calls
        dist.group = types.SimpleNamespace(WORLD=None)
        dist.is_initialized = lambda: False
        dist.get_world_size = lambda *a, **k: 1
        dist.all_reduce = lambda *a, **k: None
        sys.modules["torch.distributed.nn"] = dist.nn = types.ModuleType("torch.distributed.nn")
    import plat
    from acestep.handler import AceStepHandler
    from acestep.inference import GenerationParams, GenerationConfig, generate_music
    # ACE-Step looks for <project_root>/checkpoints/<model> and writes code files into those folders, but the
    # models are read-only: mirror the folder tree in a writable cache, with links to every model file
    root = os.path.join(os.environ.get("AUDIO_CACHE", "/data/cache/ace"))
    src = os.path.abspath(a.model)
    for d, _, files in os.walk(src):
        dst = os.path.join(root, "checkpoints", os.path.relpath(d, src))
        os.makedirs(dst, exist_ok=True)
        for f in files:
            t = os.path.join(dst, f)
            if os.path.lexists(t): continue
            if f.endswith((".py", ".json", ".txt")): shutil.copy(os.path.join(d, f), t)   # small files ACE may rewrite
            else: plat.link(os.path.join(d, f), t)
    dit = AceStepHandler()
    msg, ok = dit.initialize_service(project_root=root, config_path="acestep-v15-turbo", device=dev,
                                     offload_to_cpu=True, offload_dit_to_cpu=True)
    if not ok: sys.exit(f"ACE-Step didn't load: {msg}")
    progress("composing")
    params = GenerationParams(caption=a.prompt, lyrics=a.lyrics.strip() or "[Instrumental]",
                              instrumental=not a.lyrics.strip(), duration=a.seconds or 30, seed=a.seed,
                              thinking=False, use_cot_caption=False, use_cot_lyrics=False,
                              **({"inference_steps": a.steps} if a.steps else {}))
    cfg = GenerationConfig(batch_size=1, audio_format="wav", use_random_seed=False, seeds=[a.seed])
    res = generate_music(dit, None, params, cfg, save_dir=os.path.dirname(os.path.abspath(a.output)))
    if not res.success: sys.exit(f"ACE-Step: {res.error}")
    os.replace(res.audios[0]["path"], a.output)
    print(f"saved {a.output}", flush=True)

peak = torch.cuda.max_memory_allocated() / 2**30 if torch.cuda.is_available() else 0
print(f"generated {a.output} in {time.time() - t0:.0f}s, seed {a.seed}, peak VRAM {peak:.2f} GiB", flush=True)
progress("done", seconds=round(time.time() - t0))
