"""Catalogue des modèles et composants : adresses, tailles, licences. Un « pack » = ce qu'on coche dans l'interface."""
import json
from pathlib import Path

from . import config

HF = "https://huggingface.co/{}/resolve/main/{}"
GH = "https://github.com/k2-fsa/sherpa-onnx/releases/download/"


def _hf(repo, path, dest, size):
    return {"url": HF.format(repo, path), "dest": dest, "size": size}


def _tar(url, folder, size, proof):
    """Archive à décompresser dans folder ; proof est un fichier dont la présence prouve qu'elle est complète."""
    return {"url": url, "dest": folder, "size": size, "extract": True, "proof": proof}


_QWEN4B = _hf("Comfy-Org/z_image_turbo", "split_files/text_encoders/qwen_3_4b_fp8_mixed.safetensors",
              "text_encoders/qwen_3_4b_fp8_mixed.safetensors", 5631994051)
_UMT5 = _hf("Comfy-Org/Wan_2.2_ComfyUI_Repackaged", "split_files/text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors",
            "text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors", 6735906897)
_WANVAE = _hf("Comfy-Org/Wan_2.2_ComfyUI_Repackaged", "split_files/vae/wan_2.1_vae.safetensors", "vae/wan_2.1_vae.safetensors", 253815318)
_FLUXVAE = _hf("Comfy-Org/Flux-2-Klein-4B", "split_files/vae/flux2-vae.safetensors", "vae/flux2-vae.safetensors", 336211292)
_VOX = "openbmb/VoxCPM2"
_QT = "Qwen/Qwen3-TTS-12Hz-1.7B-"


def _qwen_tts(kind, folder, weights):
    files = [("config.json", 4494 if kind == "Base" else 4421), ("generation_config.json", 245), ("merges.txt", 1671839),
             ("model.safetensors", weights), ("preprocessor_config.json", 127), ("speech_tokenizer/config.json", 2336),
             ("speech_tokenizer/configuration.json", 76), ("speech_tokenizer/model.safetensors", 682293092),
             ("speech_tokenizer/preprocessor_config.json", 234), ("tokenizer_config.json", 7344), ("vocab.json", 2776833)]
    return [_hf(_QT + kind, f, f"voix/qwen3/{folder}/{f}", s) for f, s in files]


PACKS = [
    {"id": "voxcpm2", "group": "Voix", "name": "VoxCPM2", "role": "Voix principale : narration 48 kHz, émotions, création et clonage de voix",
     "license": "Apache 2.0", "commercial": "oui", "essential": True, "vram": "environ 8 Go (chiffre de l'éditeur)",
     "note": "Usurpation d'identité interdite par l'éditeur ; le contenu généré doit être signalé comme tel.",
     "page": "https://huggingface.co/openbmb/VoxCPM2",
     "files": [_hf(_VOX, f, f"voix/voxcpm2/{f}", s) for f, s in [
         ("config.json", 4336), ("model.safetensors", 4580080592), ("audiovae.pth", 376951122), ("tokenizer.json", 3676772),
         ("tokenizer_config.json", 5059), ("special_tokens_map.json", 1632), ("tokenization_voxcpm2.py", 2895)]]},
    {"id": "voix_legeres", "group": "Voix", "name": "Kokoro + Piper UPMC", "role": "Voix de secours sur processeur, sans carte graphique",
     "license": "Apache 2.0 (Kokoro), CC BY-SA 4.0 (voix UPMC)", "commercial": "oui", "essential": True, "vram": "aucune",
     "note": "Citer « voix UPMC Pierre / Jessica (MaryTTS) » si tu les utilises. La lecture phonétique passe par eSpeak NG (GPL 3).",
     "page": "https://github.com/k2-fsa/sherpa-onnx",
     "files": [_tar(GH + "tts-models/kokoro-multi-lang-v1_0.tar.bz2", "voix/legeres", 349894751, "kokoro-multi-lang-v1_0/voices.bin"),
               _tar(GH + "tts-models/vits-piper-fr_FR-upmc-medium.tar.bz2", "voix/legeres", 80422639,
                    "vits-piper-fr_FR-upmc-medium/fr_FR-upmc-medium.onnx")]},
    {"id": "controle_voix", "group": "Voix", "name": "Whisper small + WeSpeaker", "role": "Relit chaque phrase pour repérer les erreurs de prononciation",
     "license": "MIT (Whisper), CC BY 4.0 (WeSpeaker)", "commercial": "oui", "essential": True, "vram": "aucune", "note": "",
     "page": "https://github.com/openai/whisper",
     "files": [_tar(GH + "asr-models/sherpa-onnx-whisper-small.tar.bz2", "voix/controle", 639387718, "sherpa-onnx-whisper-small/small-tokens.txt"),
               {"url": GH + "speaker-recongition-models/wespeaker_en_voxceleb_resnet34_LM.onnx",
                "dest": "voix/controle/wespeaker_en_voxceleb_resnet34_LM.onnx", "size": 26530589}]},
    {"id": "qwen3_tts", "group": "Voix", "name": "Qwen3-TTS 1.7B", "role": "Deuxième moteur vocal : reprend la même voix si VoxCPM2 échoue",
     "license": "Apache 2.0", "commercial": "oui", "essential": False, "vram": "6 à 8 Go (estimation de testeurs)", "note": "",
     "page": "https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-Base",
     "files": _qwen_tts("Base", "clone", 3857413744) + _qwen_tts("VoiceDesign", "creation", 3833402552)},

    {"id": "z_image", "group": "Images", "name": "Z-Image Turbo", "role": "Images photoréalistes à partir du texte",
     "license": "Apache 2.0", "commercial": "oui", "essential": True, "vram": "tient dans 12 Go en int8", "note": "",
     "page": "https://huggingface.co/Tongyi-MAI/Z-Image-Turbo",
     "files": [_hf("Comfy-Org/z_image_turbo", "split_files/diffusion_models/z_image_turbo_int8_convrot.safetensors",
                   "diffusion_models/z_image_turbo_int8_convrot.safetensors", 6201001296), _QWEN4B,
               _hf("Comfy-Org/z_image_turbo", "split_files/vae/ae.safetensors", "vae/ae.safetensors", 335304388)]},
    {"id": "klein", "group": "Images", "name": "FLUX.2 klein 4B", "role": "Garde le même personnage d'un plan à l'autre (image de référence)",
     "license": "Apache 2.0", "commercial": "oui", "essential": True, "vram": "tient dans 12 Go", "note": "",
     "page": "https://huggingface.co/black-forest-labs/FLUX.2-klein-4B",
     "files": [_hf("Comfy-Org/Flux-2-Klein-4B", "split_files/diffusion_models/flux-2-klein-4b.safetensors",
                   "diffusion_models/flux-2-klein-4b.safetensors", 7751105712),
               _hf("Comfy-Org/Flux-2-Klein-4B", "split_files/text_encoders/qwen_3_4b_fp4_flux2.safetensors",
                   "text_encoders/qwen_3_4b_fp4_flux2.safetensors", 3848213998),
               _FLUXVAE]},
    {"id": "moss_image", "group": "Images", "name": "MOSS-Image", "role": "Autre générateur d'images, en 25 étapes au lieu de 8", "license": "Apache 2.0", "commercial": "oui", "essential": False,
     "vram": "12 Go, à mesurer sur ta carte", "note": "Plus lent que Z-Image Turbo. À choisir si ses images te plaisent davantage.", "page": "https://huggingface.co/OpenMOSS-Team/MOSS-Image-SFT",
     "files": [_hf("Comfy-Org/MOSS-Image", "diffusion_models/moss_image_sft_int8_convrot.safetensors", "diffusion_models/moss_image_sft_int8_convrot.safetensors", 5413698958),
               _hf("Comfy-Org/MOSS-Image", "text_encoders/qwen3.5_9b_w4a8_gptq.safetensors", "text_encoders/qwen3.5_9b_w4a8_gptq.safetensors", 7343591088), _FLUXVAE]},

    {"id": "wan22_14b", "group": "Vidéo", "name": "Wan 2.2 14B (Q4, 4 étapes)", "role": "Anime les images : le plus réaliste qui tienne dans 12 Go",
     "license": "Apache 2.0", "commercial": "oui", "essential": True, "vram": "9,6 Go mesurés par un testeur sur RTX 3060",
     "note": "Environ 5 minutes de calcul par plan de 5 secondes en 832 × 480, d'après ce même test.",
     "page": "https://huggingface.co/QuantStack/Wan2.2-I2V-A14B-GGUF",
     "files": [_hf("QuantStack/Wan2.2-I2V-A14B-GGUF", f"{d}/Wan2.2-I2V-A14B-{d}-Q4_K_M.gguf",
                   f"diffusion_models/Wan2.2-I2V-A14B-{d}-Q4_K_M.gguf", 9651728896) for d in ("HighNoise", "LowNoise")]
     + [_hf("Comfy-Org/Wan_2.2_ComfyUI_Repackaged", f"split_files/loras/wan2.2_i2v_lightx2v_4steps_lora_v1_{d}_noise.safetensors",
            f"loras/wan2.2_i2v_lightx2v_4steps_lora_v1_{d}_noise.safetensors", 1226977424) for d in ("high", "low")]
     + [_UMT5, _WANVAE]},
    {"id": "wan22_5b", "group": "Vidéo", "name": "Wan 2.2 5B (720p)", "role": "Solution de repli : plus définie, mais trois fois plus lente",
     "license": "Apache 2.0", "commercial": "oui", "essential": False, "vram": "tient dans 12 Go", "page": "https://huggingface.co/Wan-AI/Wan2.2-TI2V-5B",
     "note": "Environ 16 minutes par plan de 5 secondes en 1280 × 704 sur RTX 3060 (même test).",
     "files": [_hf("Comfy-Org/Wan_2.2_ComfyUI_Repackaged", "split_files/diffusion_models/wan2.2_ti2v_5B_fp16.safetensors",
                   "diffusion_models/wan2.2_ti2v_5B_fp16.safetensors", 9999658848), _UMT5,
               _hf("Comfy-Org/Wan_2.2_ComfyUI_Repackaged", "split_files/vae/wan2.2_vae.safetensors", "vae/wan2.2_vae.safetensors", 1409400960)]},

    {"id": "wan22_14b_hd", "group": "Vidéo", "name": "Wan 2.2 14B complet (720p, 20 étapes)", "role": "Le même modèle sans accélérateur : mouvements plus riches et image plus fine",
     "license": "Apache 2.0", "commercial": "oui", "essential": False, "vram": "24 Go au minimum", "min_vram": 22, "page": "https://huggingface.co/Wan-AI/Wan2.2-I2V-A14B",
     "note": "Pour une carte louée ou une future carte : trop lourd pour 12 Go.",
     "files": [_hf("Comfy-Org/Wan_2.2_ComfyUI_Repackaged", f"split_files/diffusion_models/wan2.2_i2v_{d}_noise_14B_fp8_scaled.safetensors",
                   f"diffusion_models/wan2.2_i2v_{d}_noise_14B_fp8_scaled.safetensors", 14294742832) for d in ("high", "low")]
     + [_UMT5, _WANVAE]},
    {"id": "relayvsr", "group": "Finition", "name": "RelayVSR ×2", "role": "Double la définition des plans animés en gardant les détails stables", "license": "Apache 2.0", "commercial": "oui",
     "essential": True, "vram": "à mesurer sur ta carte", "note": "Sans lui, les plans sont agrandis par simple calcul.", "page": "https://huggingface.co/kopper/RelayVSR",
     "files": [_hf("Comfy-Org/RelayVSR", "diffusion_models/relayvsr_x2_lightx2v_int8_convrot.safetensors", "diffusion_models/relayvsr_x2_lightx2v_int8_convrot.safetensors", 5163295248),
               _hf("Comfy-Org/RelayVSR", "vae/relayvsr_flash_vae_x2_fp32.safetensors", "vae/relayvsr_flash_vae_x2_fp32.safetensors", 127759464)]},
    {"id": "rife", "group": "Finition", "name": "RIFE 4.26", "role": "Rend les mouvements plus fluides en créant les images intermédiaires", "license": "MIT", "commercial": "oui", "essential": True,
     "vram": "moins de 2 Go", "note": "", "page": "https://github.com/hzwer/Practical-RIFE",
     "files": [_hf("Comfy-Org/Frame-Interpolation", "frame_interpolation/rife_v4.26.safetensors", "frame_interpolation/rife_v4.26.safetensors", 22674688)]},
    {"id": "infinitetalk", "group": "Finition", "name": "InfiniteTalk (Wan 2.1)", "role": "Synchronise les lèvres d'un personnage avec sa voix", "license": "Apache 2.0", "commercial": "oui",
     "essential": False, "vram": "12 Go, à mesurer sur ta carte", "note": "Utile seulement pour les vidéos où un personnage parle à l'image.", "page": "https://huggingface.co/MeiGen-AI/InfiniteTalk",
     "files": [_hf("city96/Wan2.1-I2V-14B-480P-gguf", "wan2.1-i2v-14b-480p-Q4_K_S.gguf", "diffusion_models/wan2.1-i2v-14b-480p-Q4_K_S.gguf", 10437606784),
               _hf("Comfy-Org/Wan_2.1_ComfyUI_repackaged", "split_files/model_patches/wan2.1_infiniteTalk_single_fp16.safetensors", "model_patches/wan2.1_infiniteTalk_single_fp16.safetensors", 5125258232),
               _hf("Kijai/WanVideo_comfy", "Lightx2v/lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors", "loras/lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors", 738005744),
               _hf("Kijai/wav2vec2_safetensors", "wav2vec2-chinese-base_fp16.safetensors", "audio_encoders/wav2vec2-chinese-base_fp16.safetensors", 190115368), _UMT5, _WANVAE]},

    {"id": "ace_step", "group": "Son", "name": "ACE-Step 1.5 Turbo", "role": "Compose une musique originale",
     "license": "MIT", "commercial": "oui", "essential": True, "vram": "tient dans 12 Go", "note": "", "page": "https://huggingface.co/ACE-Step/Ace-Step1.5",
     "files": [_hf("Comfy-Org/ACE-Step-1.5", f"split_files/{p}", p, s) for p, s in [
         ("diffusion_models/acestep_v1.5_turbo.safetensors", 4787825604), ("text_encoders/qwen_0.6b_ace15.safetensors", 1191588248),
         ("text_encoders/qwen_1.7b_ace15.safetensors", 3708523360), ("vae/ace_1.5_vae.safetensors", 337431732)]]},
    {"id": "sfx", "group": "Son", "name": "Stable Audio 3 Small SFX", "role": "Crée les bruitages décrits dans le scénario",
     "license": "Stability AI Community", "commercial": "oui, sous 1 M$ de revenus annuels", "essential": True, "vram": "tient dans 12 Go",
     "note": "Sans ce modèle, le logiciel utilise ses ambiances synthétisées (vent, pluie, mer, feu…).",
     "page": "https://huggingface.co/stabilityai/stable-audio-3-small-sfx",
     "files": [_hf("Comfy-Org/stable-audio-3", "checkpoints/stable_audio_3_small_sfx.safetensors", "checkpoints/stable_audio_3_small_sfx.safetensors", 2270384940),
               _hf("Comfy-Org/stable-audio-3", "text_encoders/t5gemma_b_b_ul2.safetensors", "text_encoders/t5gemma_b_b_ul2.safetensors", 1187264003)]},

    {"id": "llm", "group": "Scénario", "name": "Gemma 4 12B", "role": "Comprend la demande et écrit le scénario", "license": "Apache 2.0",
     "commercial": "oui", "essential": True, "vram": "8 Go", "note": "Téléchargé et géré par Ollama.",
     "page": "https://ollama.com/library/gemma4", "ollama": "gemma4:12b", "files": [], "size": 8_000_000_000},
]
BY_ID = {p["id"]: p for p in PACKS}
# Une tâche, ses moteurs possibles. setting : le réglage qui retient le choix (vide = un seul moteur).
TASKS = [
    {"id": "scenario", "name": "Scénario et contrôle des images", "setting": "", "packs": ["llm"]},
    {"id": "image", "name": "Images", "setting": "image_engine", "packs": ["z_image", "moss_image", "klein"]},
    {"id": "personnages", "name": "Personnages constants", "setting": "", "packs": ["klein"]},
    {"id": "video", "name": "Plans animés", "setting": "video_engine", "packs": ["wan22_14b", "wan22_5b", "wan22_14b_hd"]},
    {"id": "nettete", "name": "Netteté des plans", "setting": "", "packs": ["relayvsr"]},
    {"id": "fluidite", "name": "Fluidité des mouvements", "setting": "", "packs": ["rife"]},
    {"id": "levres", "name": "Synchronisation des lèvres", "setting": "", "packs": ["infinitetalk"]},
    {"id": "voix", "name": "Voix", "setting": "voice_engine", "packs": ["voxcpm2", "qwen3_tts", "voix_legeres"]},
    {"id": "ecoute", "name": "Contrôle des voix", "setting": "", "packs": ["controle_voix"]},
    {"id": "musique", "name": "Musique", "setting": "", "packs": ["ace_step"]},
    {"id": "bruitages", "name": "Bruitages et ambiances", "setting": "", "packs": ["sfx"]},
]
VOICE_IDS = {"voxcpm2": "voxcpm2", "qwen3_tts": "qwen3", "voix_legeres": "legeres"}   # pack → moteur vocal


def file_path(f) -> Path:
    return config.models_dir() / f["dest"]


def file_done(f) -> bool:
    p = file_path(f)
    if f.get("extract"):
        return (p / f["proof"]).exists() and (p / (Path(f["url"]).name + ".ok")).exists()
    try:
        return p.stat().st_size == f["size"]
    except OSError:
        return False


def pack_installed(pid) -> bool:
    p = BY_ID[pid]
    if p.get("ollama"):
        from .engines import llm
        return llm.has_model(config.load()["llm_model"])
    return all(file_done(f) for f in p["files"])


def listing():
    out = []
    for p in PACKS:
        size = p.get("size") or sum(f["size"] for f in p["files"])
        left = sum(f["size"] for f in p["files"] if not file_done(f))
        out.append({k: v for k, v in p.items() if k != "files"} | {"size": size, "missing": left, "installed": pack_installed(p["id"])})
    return out
