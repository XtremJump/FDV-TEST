"""Graphes ComfyUI (format API). Chaque fonction renvoie (graphe, nœud de sortie)."""

WAN_NEGATIVE = ("色调艳丽，过曝，静态，细节模糊不清，字幕，风格，作品，画作，画面，静止，整体发灰，最差质量，低质量，JPEG压缩残留，丑陋的，残缺的，"
                "多余的手指，画得不好的手部，画得不好的脸部，畸形的，毁容的，形态畸形的肢体，手指融合，静止不动的画面，杂乱的背景，三条腿，背景人很多，倒着走")


def n(kind, **inputs):
    return {"class_type": kind, "inputs": inputs}


def z_image(prompt, w, h, seed):
    return {
        "unet": n("UNETLoader", unet_name="z_image_turbo_int8_convrot.safetensors", weight_dtype="default"),
        "clip": n("CLIPLoader", clip_name="qwen_3_4b_fp8_mixed.safetensors", type="lumina2", device="default"),
        "vae": n("VAELoader", vae_name="ae.safetensors"),
        "pos": n("CLIPTextEncode", text=prompt, clip=["clip", 0]),
        "neg": n("ConditioningZeroOut", conditioning=["pos", 0]),
        "shift": n("ModelSamplingAuraFlow", model=["unet", 0], shift=3.0),
        "latent": n("EmptySD3LatentImage", width=w, height=h, batch_size=1),
        "sampler": n("KSampler", model=["shift", 0], seed=seed, steps=8, cfg=1.0, sampler_name="res_multistep", scheduler="simple",
                     positive=["pos", 0], negative=["neg", 0], latent_image=["latent", 0], denoise=1.0),
        "decode": n("VAEDecode", samples=["sampler", 0], vae=["vae", 0]),
        "out": n("SaveImage", images=["decode", 0], filename_prefix="fdv/image"),
    }, "out"


def moss_image(prompt, w, h, seed):
    """MOSS-Image : 25 étapes avec guidage, plus lent que Z-Image Turbo."""
    return {
        "unet": n("UNETLoader", unet_name="moss_image_sft_int8_convrot.safetensors", weight_dtype="default"),
        "clip": n("CLIPLoader", clip_name="qwen3.5_9b_w4a8_gptq.safetensors", type="moss_image", device="default"),
        "vae": n("VAELoader", vae_name="flux2-vae.safetensors"),
        "pos": n("CLIPTextEncode", text=prompt, clip=["clip", 0]),
        "neg": n("CLIPTextEncode", text="", clip=["clip", 0]),
        "latent": n("EmptyFlux2LatentImage", width=w, height=h, batch_size=1),
        "sampler": n("KSampler", model=["unet", 0], seed=seed, steps=25, cfg=2.5, sampler_name="er_sde", scheduler="simple", positive=["pos", 0], negative=["neg", 0],
                     latent_image=["latent", 0], denoise=1.0),
        "decode": n("VAEDecode", samples=["sampler", 0], vae=["vae", 0]),
        "out": n("SaveImage", images=["decode", 0], filename_prefix="fdv/image"),
    }, "out"


def klein(prompt, w, h, seed, refs=()):
    """FLUX.2 klein : avec des images de référence, garde le visage et la tenue des personnages."""
    g = {
        "unet": n("UNETLoader", unet_name="flux-2-klein-4b.safetensors", weight_dtype="default"),
        "clip": n("CLIPLoader", clip_name="qwen_3_4b_fp4_flux2.safetensors", type="flux2", device="default"),
        "vae": n("VAELoader", vae_name="flux2-vae.safetensors"),
        "pos": n("CLIPTextEncode", text=prompt, clip=["clip", 0]),
        "neg": n("ConditioningZeroOut", conditioning=["pos", 0]),
    }
    pos, neg = ["pos", 0], ["neg", 0]
    for i, r in enumerate(refs):
        g[f"img{i}"] = n("LoadImage", image=r)
        g[f"fit{i}"] = n("ImageScaleToTotalPixels", image=[f"img{i}", 0], upscale_method="lanczos", megapixels=1.0, resolution_steps=16)
        g[f"enc{i}"] = n("VAEEncode", pixels=[f"fit{i}", 0], vae=["vae", 0])
        g[f"rp{i}"] = n("ReferenceLatent", conditioning=pos, latent=[f"enc{i}", 0])
        g[f"rn{i}"] = n("ReferenceLatent", conditioning=neg, latent=[f"enc{i}", 0])
        pos, neg = [f"rp{i}", 0], [f"rn{i}", 0]
    g |= {
        "guider": n("CFGGuider", model=["unet", 0], positive=pos, negative=neg, cfg=1.0),
        "ksel": n("KSamplerSelect", sampler_name="euler"),
        "sched": n("Flux2Scheduler", steps=4, width=w, height=h),
        "noise": n("RandomNoise", noise_seed=seed),
        "latent": n("EmptyFlux2LatentImage", width=w, height=h, batch_size=1),
        "sampler": n("SamplerCustomAdvanced", noise=["noise", 0], guider=["guider", 0], sampler=["ksel", 0], sigmas=["sched", 0], latent_image=["latent", 0]),
        "decode": n("VAEDecode", samples=["sampler", 0], vae=["vae", 0]),
        "out": n("SaveImage", images=["decode", 0], filename_prefix="fdv/image"),
    }
    return g, "out"


def wan22_14b(prompt, w, h, seed, image, frames=81):
    """Wan 2.2 14B en Q4 : deux moitiés chargées l'une après l'autre, 4 étapes au total."""
    g = {
        "clip": n("CLIPLoader", clip_name="umt5_xxl_fp8_e4m3fn_scaled.safetensors", type="wan", device="default"),
        "vae": n("VAELoader", vae_name="wan_2.1_vae.safetensors"),
        "img": n("LoadImage", image=image),
        "pos": n("CLIPTextEncode", text=prompt, clip=["clip", 0]),
        "neg": n("CLIPTextEncode", text=WAN_NEGATIVE, clip=["clip", 0]),
        "i2v": n("WanImageToVideo", positive=["pos", 0], negative=["neg", 0], vae=["vae", 0], width=w, height=h, length=frames,
                 batch_size=1, start_image=["img", 0]),
    }
    for k, name, low in (("h", "HighNoise", "high"), ("l", "LowNoise", "low")):
        g[f"unet_{k}"] = n("UnetLoaderGGUF", unet_name=f"Wan2.2-I2V-A14B-{name}-Q4_K_M.gguf")
        g[f"lora_{k}"] = n("LoraLoaderModelOnly", model=[f"unet_{k}", 0], strength_model=1.0,
                           lora_name=f"wan2.2_i2v_lightx2v_4steps_lora_v1_{low}_noise.safetensors")
        g[f"ms_{k}"] = n("ModelSamplingSD3", model=[f"lora_{k}", 0], shift=5.0)
    common = dict(noise_seed=seed, steps=4, cfg=1.0, sampler_name="euler", scheduler="simple", positive=["i2v", 0], negative=["i2v", 1])
    g["ks_h"] = n("KSamplerAdvanced", model=["ms_h", 0], add_noise="enable", latent_image=["i2v", 2], start_at_step=0, end_at_step=2,
                  return_with_leftover_noise="enable", **common)
    g["ks_l"] = n("KSamplerAdvanced", model=["ms_l", 0], add_noise="disable", latent_image=["ks_h", 0], start_at_step=2, end_at_step=4,
                  return_with_leftover_noise="disable", **common)
    return _video_out(g, ["ks_l", 0], 16)


def wan22_5b(prompt, w, h, seed, image, frames=121):
    g = {
        "unet": n("UNETLoader", unet_name="wan2.2_ti2v_5B_fp16.safetensors", weight_dtype="default"),
        "clip": n("CLIPLoader", clip_name="umt5_xxl_fp8_e4m3fn_scaled.safetensors", type="wan", device="default"),
        "vae": n("VAELoader", vae_name="wan2.2_vae.safetensors"),
        "img": n("LoadImage", image=image),
        "pos": n("CLIPTextEncode", text=prompt, clip=["clip", 0]),
        "neg": n("CLIPTextEncode", text=WAN_NEGATIVE, clip=["clip", 0]),
        "i2v": n("Wan22ImageToVideoLatent", vae=["vae", 0], width=w, height=h, length=frames, batch_size=1, start_image=["img", 0]),
        "ms": n("ModelSamplingSD3", model=["unet", 0], shift=8.0),
        "ks": n("KSampler", model=["ms", 0], seed=seed, steps=20, cfg=5.0, sampler_name="uni_pc", scheduler="simple",
                positive=["pos", 0], negative=["neg", 0], latent_image=["i2v", 0], denoise=1.0),
    }
    return _video_out(g, ["ks", 0], 24)


def wan22_14b_hd(prompt, w, h, seed, image, frames=81):
    """Wan 2.2 14B sans accélérateur : 20 étapes avec guidage, en 720p. Réservé aux cartes de 24 Go et plus."""
    g, _ = wan22_14b(prompt, w, h, seed, image, frames)
    for k, name in (("h", "high"), ("l", "low")):
        del g[f"lora_{k}"]
        g[f"unet_{k}"] = n("UNETLoader", unet_name=f"wan2.2_i2v_{name}_noise_14B_fp8_scaled.safetensors", weight_dtype="default")
        g[f"ms_{k}"]["inputs"].update(model=[f"unet_{k}", 0], shift=8.0)
        g[f"ks_{k}"]["inputs"].update(steps=20, cfg=3.5)
    g["ks_h"]["inputs"]["end_at_step"] = g["ks_l"]["inputs"]["start_at_step"] = 10
    g["ks_l"]["inputs"]["end_at_step"] = 10000
    return g, "out"


def nettete(video, fps, relay=True, rife=True):
    """Affine un plan déjà calculé : images intermédiaires par RIFE, puis définition doublée par RelayVSR."""
    g = {"load": n("LoadVideo", file=video), "parts": n("GetVideoComponents", video=["load", 0])}
    img = ["parts", 0]
    if relay:   # avant RIFE : deux fois moins d'images à agrandir
        g |= {"unet": n("UNETLoader", unet_name="relayvsr_x2_lightx2v_int8_convrot.safetensors", weight_dtype="default"),
              "vsrvae": n("VAELoader", vae_name="relayvsr_flash_vae_x2_fp32.safetensors"),
              "cond": n("RelayVSRConditioning", model=["unet", 0], images=img),
              "ks": n("KSampler", model=["unet", 0], seed=42, steps=1, cfg=1.0, sampler_name="euler", scheduler="simple", positive=["cond", 0], negative=["cond", 0],
                      latent_image=["cond", 1], denoise=1.0),
              "up": n("VSRDecode", vae=["vsrvae", 0], samples=["ks", 0], images=img, detail=1.0)}
        img = ["up", 0]
    if rife:
        g |= {"rife": n("FrameInterpolationModelLoader", model_name="rife_v4.26.safetensors"),
              "inter": n("FrameInterpolate", interp_model=["rife", 0], images=img, multiplier=2)}
        img, fps = ["inter", 0], fps * 2
    return _save_video(g, img, fps)


def infinitetalk(prompt, w, h, seed, image, audio, frames=81, previous=None):
    """Fait parler le personnage d'une image d'après un enregistrement, à 25 images par seconde. previous : plan à prolonger."""
    g = {
        "unet": n("UnetLoaderGGUF", unet_name="wan2.1-i2v-14b-480p-Q4_K_S.gguf"),
        "lora": n("LoraLoaderModelOnly", model=["unet", 0], lora_name="lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors", strength_model=1.0),
        "patch": n("ModelPatchLoader", name="wan2.1_infiniteTalk_single_fp16.safetensors"),
        "clip": n("CLIPLoader", clip_name="umt5_xxl_fp8_e4m3fn_scaled.safetensors", type="wan", device="default"),
        "vae": n("VAELoader", vae_name="wan_2.1_vae.safetensors"),
        "img": n("LoadImage", image=image),
        "son": n("LoadAudio", audio=audio),
        "oreille": n("AudioEncoderLoader", audio_encoder_name="wav2vec2-chinese-base_fp16.safetensors"),
        "ecoute": n("AudioEncoderEncode", audio_encoder=["oreille", 0], audio=["son", 0]),
        "pos": n("CLIPTextEncode", text=prompt, clip=["clip", 0]),
        "neg": n("ConditioningZeroOut", conditioning=["pos", 0]),
        "talk": n("WanInfiniteTalkToVideo", mode="single_speaker", model=["lora", 0], model_patch=["patch", 0], positive=["pos", 0], negative=["neg", 0], vae=["vae", 0],
                  width=w, height=h, length=frames, audio_encoder_output_1=["ecoute", 0], motion_frame_count=9, audio_scale=1.0, start_image=["img", 0]),
        "ks": n("KSampler", model=["talk", 0], seed=seed, steps=6, cfg=1.0, sampler_name="euler", scheduler="normal", positive=["talk", 1], negative=["talk", 2],
                latent_image=["talk", 3], denoise=1.0),
        "decode": n("VAEDecode", samples=["ks", 0], vae=["vae", 0]),
    }
    if previous:
        g |= {"avant": n("LoadVideo", file=previous), "avant_img": n("GetVideoComponents", video=["avant", 0])}
        g["talk"]["inputs"]["previous_frames"] = ["avant_img", 0]
    return _save_video(g, ["decode", 0], 25)


def _video_out(g, samples, fps):
    g["decode"] = n("VAEDecode", samples=samples, vae=["vae", 0])
    return _save_video(g, ["decode", 0], fps)


def _save_video(g, images, fps):
    g["video"] = n("CreateVideo", images=images, fps=float(fps))
    g["out"] = n("SaveVideo", video=["video", 0], filename_prefix="fdv/plan", **{"format": "auto", "format.codec": "auto"})
    return g, "out"


def ace_step(tags, seconds, seed, bpm=90, key="D minor"):
    return {
        "unet": n("UNETLoader", unet_name="acestep_v1.5_turbo.safetensors", weight_dtype="default"),
        "clip": n("DualCLIPLoader", clip_name1="qwen_0.6b_ace15.safetensors", clip_name2="qwen_1.7b_ace15.safetensors", type="ace", device="default"),
        "vae": n("VAELoader", vae_name="ace_1.5_vae.safetensors"),
        "pos": n("TextEncodeAceStepAudio1.5", clip=["clip", 0], tags=tags, lyrics="[Instrumental]", seed=seed, bpm=bpm, duration=float(seconds),
                 timesignature="4", language="en", keyscale=key, generate_audio_codes=True, cfg_scale=2.0, temperature=0.85, top_p=0.9,
                 top_k=0, min_p=0.0),
        "neg": n("ConditioningZeroOut", conditioning=["pos", 0]),
        "latent": n("EmptyAceStep1.5LatentAudio", seconds=float(seconds), batch_size=1),
        "ms": n("ModelSamplingAuraFlow", model=["unet", 0], shift=3.0),
        "ks": n("KSampler", model=["ms", 0], seed=seed, steps=8, cfg=1.0, sampler_name="euler", scheduler="simple",
                positive=["pos", 0], negative=["neg", 0], latent_image=["latent", 0], denoise=1.0),
        # Décodage par morceaux : décoder tout le morceau d'un coup épuise la mémoire (constaté avec 16 Go sans carte graphique)
        "decode": n("VAEDecodeAudioTiled", samples=["ks", 0], vae=["vae", 0], tile_size=256, overlap=32),
        "out": n("SaveAudio", audio=["decode", 0], filename_prefix="fdv/musique"),
    }, "out"


def sfx(prompt, seconds, seed):
    return {
        "ckpt": n("CheckpointLoaderSimple", ckpt_name="stable_audio_3_small_sfx.safetensors"),
        "clip": n("CLIPLoader", clip_name="t5gemma_b_b_ul2.safetensors", type="stable_audio", device="default"),
        "pos": n("CLIPTextEncode", text=prompt, clip=["clip", 0]),
        "neg": n("CLIPTextEncode", text="", clip=["clip", 0]),
        "latent": n("EmptyLatentAudio", seconds=float(seconds), batch_size=1),
        "ks": n("KSampler", model=["ckpt", 0], seed=seed, steps=8, cfg=1.0, sampler_name="lcm", scheduler="simple",
                positive=["pos", 0], negative=["neg", 0], latent_image=["latent", 0], denoise=1.0),
        "decode": n("VAEDecodeAudio", samples=["ks", 0], vae=["ckpt", 2]),
        "out": n("SaveAudio", audio=["decode", 0], filename_prefix="fdv/bruitage"),
    }, "out"
