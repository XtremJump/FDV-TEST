"""Processus vocal séparé (VoxCPM2 ou Qwen3-TTS).

Il tourne dans son propre environnement Python : ses dépendances ne gênent pas le logiciel, et l'arrêter
rend toute la mémoire de la carte graphique. Une demande JSON par ligne en entrée, une réponse par ligne en sortie.
Usage : python worker.py voxcpm2|qwen3 <dossier du modèle> [auto|cpu|cuda]
"""
import json
import os
import sys
import time

# Les bibliothèques écrivent parfois sur stdout : on garde le vrai canal pour nous et on détourne le reste.
_out = os.fdopen(os.dup(1), "w", encoding="utf-8", buffering=1)
os.dup2(2, 1)
sys.stdin.reconfigure(encoding="utf-8")


def reply(**kw):
    _out.write(json.dumps(kw, ensure_ascii=False) + "\n")
    _out.flush()


def main():
    engine, model_dir, device = sys.argv[1], sys.argv[2], (sys.argv + ["auto"])[3]
    import soundfile as sf
    import torch
    if device == "auto":
        device = "cuda" if torch.cuda.is_available() else "cpu"
    cuda = device.startswith("cuda")
    t0 = time.time()
    model, loaded = None, None

    def load(which):
        """Qwen3 utilise deux modèles (création, clonage) : un seul à la fois en mémoire."""
        nonlocal model, loaded
        if loaded == which:
            return
        model = None
        if cuda:
            torch.cuda.empty_cache()
        if engine == "voxcpm2":
            from voxcpm import VoxCPM
            # torch.compile (optimize) est peu fiable sous Windows et coûte une longue mise en route.
            model = VoxCPM(voxcpm_model_path=model_dir, zipenhancer_model_path=None, enable_denoiser=False,
                           optimize=False, device=device)
        else:
            from qwen_tts import Qwen3TTSModel
            model = Qwen3TTSModel.from_pretrained(os.path.join(model_dir, which), device_map=device,
                                                  dtype=torch.bfloat16 if cuda else torch.float32,
                                                  attn_implementation="sdpa")
        loaded = which

    def speak(r):
        style, ref, ref_text = r.get("style") or "", r.get("ref"), r.get("ref_text")
        seed = int(r.get("seed", 42))
        if engine == "voxcpm2":
            load("voxcpm2")
            kw = dict(cfg_value=float(r.get("cfg", 2.0)), inference_timesteps=int(r.get("steps", 10)), seed=seed)
            text = r["text"]
            if ref:
                kw["reference_wav_path"] = ref
                if ref_text and not style:   # fidélité maximale : le modèle ignore alors toute consigne de style
                    kw.update(prompt_wav_path=ref, prompt_text=ref_text)
            if style:
                text = f"({style}){text}"
            return model.generate(text=text, **kw), model.tts_model.sample_rate
        torch.manual_seed(seed)
        if ref:
            load("clone")
            w, sr = model.generate_voice_clone(text=r["text"], language="French", ref_audio=ref, ref_text=ref_text,
                                               x_vector_only_mode=not ref_text)
        else:
            load("creation")
            w, sr = model.generate_voice_design(text=r["text"], language="French", instruct=style)
        return w[0], sr

    try:
        load("voxcpm2" if engine == "voxcpm2" else "clone")
    except Exception as e:
        reply(ready=False, error=f"{type(e).__name__}: {e}")
        return
    reply(ready=True, device=torch.cuda.get_device_name(0) if cuda else "cpu", load_seconds=round(time.time() - t0, 1))

    for line in sys.stdin:
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if r.get("op") == "quit":
            break
        try:
            if cuda:
                torch.cuda.reset_peak_memory_stats()
            t = time.time()
            with torch.inference_mode():
                wav, sr = speak(r)
            spent, length = time.time() - t, len(wav) / sr
            sf.write(r["out"], wav, sr, subtype="PCM_24")
            reply(id=r["id"], ok=True, sr=sr, seconds=round(length, 3), took=round(spent, 3),
                  rtf=round(spent / max(length, .01), 3),
                  vram_mb=round(torch.cuda.max_memory_reserved() / 1048576) if cuda else None)
        except Exception as e:
            oom = "out of memory" in str(e).lower()
            if cuda:
                torch.cuda.empty_cache()
            reply(id=r["id"], ok=False, oom=oom, error=f"{type(e).__name__}: {e}"[:800])


if __name__ == "__main__":
    main()
