"""Make Hunyuan3D-2.0 Paint (non-turbo) load its unet from the .safetensors copy (the .bin isn't downloaded)."""
import shutil, sys
p = sys.argv[1]
s = open(p).read()
a = """        unet_ckpt = torch.load(unet_ckpt_path, map_location='cpu', weights_only=True)
        unet.load_state_dict(unet_ckpt, strict=True)"""
b = """        st_path = os.path.join(pretrained_model_name_or_path, 'diffusion_pytorch_model.safetensors')
        if os.path.exists(st_path):  # local patch: use the safetensors copy, no need for the .bin
            from safetensors.torch import load_file
            unet_ckpt = load_file(st_path)
        else:
            unet_ckpt = torch.load(unet_ckpt_path, map_location='cpu', weights_only=True)
        res = unet.load_state_dict(unet_ckpt, strict=False)
        print(f'unet load: {len(res.missing_keys)} missing, {len(res.unexpected_keys)} unexpected; missing sample: {res.missing_keys[:5]}', flush=True)"""
if b in s:
    print("already patched"); sys.exit()
assert s.count(a) == 1
shutil.copy(p, p + ".orig")
open(p, "w").write(s.replace(a, b))
print("patched")
