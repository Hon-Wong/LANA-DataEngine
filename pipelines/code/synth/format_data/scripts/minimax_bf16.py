#!/usr/bin/env python3
"""MiniMax-M3.1-Flash -> BF16 for A100 (Claude 623cf627, 2026-11-28). vLLM 0.30 cannot load the official checkpoint on A100
(NVFP4 experts: expert-scale shape 192 vs 384). This dequantizes, per shard, with vLLM's own reference math:
  experts  w{1,2,3}.weight_packed (u8, two e2m1 per byte, low nibble first) x weight_scale (e4m3, one per 16, linear layout)
           x 1/weight_global_scale  -> w{1,2,3}.weight bf16   (vllm nvfp4_emulation_utils.dequantize_to_dtype, swizzle=False math)
  mxfp8    *.weight (e4m3) with *.weight_scale_inv (u8 e8m0, one per 32) -> bf16 (vllm mxfp8_utils.dequant_mxfp8_to_bf16)
Drops input_global_scale / weight_global_scale / scales; keeps every other tensor. --check runs one shard and prints magnitude
statistics for both global-scale conventions without writing anything.
Usage: minimax_bf16.py SRC DST --shards i/n | --check SHARD"""
import ctypes, json, os, sys
ctypes.CDLL("libc.so.6").prctl(41, 1, 0, 0, 0)
import torch
from safetensors import safe_open
from safetensors.torch import save_file

E2M1 = torch.tensor([0.0, 0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 6.0])


def fp4_to_f32(p):  # [m, k/2] u8 -> [m, k] f32, low nibble first (vLLM break_fp4_bytes)
    lo, hi = p & 0x0F, (p >> 4) & 0x0F
    c = torch.stack((lo, hi), dim=-1).reshape(p.shape[0], -1)
    v = E2M1.to(p.device)[(c & 0x07).long()]
    return torch.where((c & 0x08).bool(), -v, v)


def nvfp4(p, sf, gs, inv=True):
    w = fp4_to_f32(p)
    m, k = w.shape
    s = sf.view(torch.float8_e4m3fn).to(torch.float32)
    s = s * (1.0 / gs if inv else gs)
    return (w.view(m, k // 16, 16) * s.unsqueeze(-1)).view(m, k)


def mxfp8(x, s):
    xf = x.to(torch.float32)
    m, k = xf.shape
    return (xf.view(m, k // 32, 32) * torch.exp2(s.to(torch.float32) - 127.0).unsqueeze(-1)).view(m, k)


def convert(src_path, dst_path, dev, check=False):
    out, h = {}, safe_open(src_path, "pt", device="cpu")
    keys = list(h.keys()); ks = set(keys); done = set(); stats = {}
    for k in keys:
        if k in done:
            continue
        if k.endswith(".weight_packed"):
            b = k[: -len(".weight_packed")]
            p = h.get_tensor(k).to(dev); sf = h.get_tensor(b + ".weight_scale").to(dev)
            gs = h.get_tensor(b + ".weight_global_scale").to(torch.float32).to(dev)
            if check and not stats:
                for inv in (True, False):
                    w = nvfp4(p, sf, gs, inv)
                    stats["inv" if inv else "mul"] = dict(std=float(w.std()), absmax=float(w.abs().max()), gs=float(gs))
            out[b + ".weight"] = nvfp4(p, sf, gs, True).to(torch.bfloat16).cpu()
            done |= {k, b + ".weight_scale", b + ".weight_global_scale", b + ".input_global_scale"}
        elif k.endswith(".weight") and (k[:-len(".weight")] + ".weight_scale_inv") in ks and h.get_slice(k).get_dtype() == "F8_E4M3":
            b = k[: -len(".weight")]
            s = h.get_tensor(b + ".weight_scale_inv")
            x = h.get_tensor(k).to(dev)
            if s.dtype == torch.uint8:
                w = mxfp8(x, s.to(dev))
            else:
                raise SystemExit(f"unexpected scale dtype {k} {s.dtype}")
            if check and "mxfp8" not in stats:
                stats["mxfp8"] = dict(name=k, std=float(w.std()), absmax=float(w.abs().max()))
            out[k] = w.to(torch.bfloat16).cpu()
            done |= {k, b + ".weight_scale_inv"}
        elif k.endswith((".input_global_scale", ".weight_global_scale", ".weight_scale", ".weight_scale_inv")):
            continue  # consumed with their weights
        else:
            out[k] = h.get_tensor(k)
            if check and k.endswith("gate.weight") and "gate_bf16" not in stats:
                g = out[k].float(); stats["gate_bf16"] = dict(name=k, std=float(g.std()))
    if check:
        print(json.dumps(stats, indent=1)); return
    left = [k for k in keys if k not in done and k not in out and not k.endswith((".input_global_scale", ".weight_global_scale"))]
    assert not left, left[:5]
    save_file(out, dst_path, metadata={"format": "pt"})
    return len(out)


def main():
    src, dst = sys.argv[1], sys.argv[2]
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    if sys.argv[3] == "--check":
        convert(f"{src}/{sys.argv[4]}", None, dev, check=True); return
    i, n = [int(x) for x in sys.argv[4].split("/")]
    os.makedirs(dst, exist_ok=True)
    idx = json.load(open(f"{src}/model.safetensors.index.json"))
    files = sorted(set(idx["weight_map"].values()))
    for j, f in enumerate(files):
        if j % n != i or os.path.exists(f"{dst}/{f}"):
            continue
        cnt = convert(f"{src}/{f}", f"{dst}/{f}.tmp", dev)
        os.replace(f"{dst}/{f}.tmp", f"{dst}/{f}")
        print(f, cnt, flush=True)
    if i == 0:  # metadata: index with bf16 names, config without quantization
        wm = {}
        for k, f in idx["weight_map"].items():
            if k.endswith((".input_global_scale", ".weight_global_scale", ".weight_scale", ".weight_scale_inv")):
                continue
            wm[k.replace(".weight_packed", ".weight")] = f
        idx["weight_map"] = wm
        json.dump(idx, open(f"{dst}/model.safetensors.index.json", "w"), indent=2)
        cfg = json.load(open(f"{src}/config.json"))
        for c in (cfg, cfg.get("text_config", {})):
            c.pop("quantization_config", None)
            c["torch_dtype"] = "bfloat16"
        json.dump(cfg, open(f"{dst}/config.json", "w"), indent=2)
        for name in os.listdir(src):
            if not name.endswith(".safetensors") and name not in ("config.json", "model.safetensors.index.json") and not name.startswith(".") and not os.path.exists(f"{dst}/{name}"):
                os.symlink(f"{src}/{name}", f"{dst}/{name}")


if __name__ == "__main__":
    main()
