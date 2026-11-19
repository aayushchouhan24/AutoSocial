"""Standalone TTS worker, run with the TTS virtualenv's Python (not the app's): loads the model once and voices
every line of a video. Reads a JSON job on stdin, writes WAVs, prints {"durations": [...]} on stdout.

Job: {"engine": "chatterbox-turbo" | "chatterbox" | "qwen",
      "ref": "voice reference wav (cloning)", "instruct": "voice description (qwen)",
      "exaggeration": 0.6, "lines": [{"text": "...", "out": "/path.wav"}]}
Kept free of app imports on purpose: the TTS libraries need their own Python and torch versions.
"""
import json
import sys


def main():
    job = json.loads(sys.stdin.read())
    eng, lines, durs = job["engine"], job["lines"], []
    import torch
    if eng == "qwen-clone":
        # the exact voice of an approved sample, the same on every line (VoiceDesign varies per line)
        import soundfile as sf
        from qwen_tts import Qwen3TTSModel
        m = Qwen3TTSModel.from_pretrained("Qwen/Qwen3-TTS-12Hz-1.7B-Base", device_map="cuda:0", dtype=torch.bfloat16)
        prompt = m.create_voice_clone_prompt(ref_audio=job["ref"], ref_text=job.get("ref_text") or "")
        for ln in lines:
            wavs, sr = m.generate_voice_clone(text=ln["text"], language="English", voice_clone_prompt=prompt)
            sf.write(ln["out"], wavs[0], sr)
            durs.append(len(wavs[0]) / sr)
    elif eng == "qwen":
        import soundfile as sf
        from qwen_tts import Qwen3TTSModel
        m = Qwen3TTSModel.from_pretrained(job.get("model") or "Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign",
                                          device_map="cuda:0", dtype=torch.bfloat16)
        for ln in lines:
            wavs, sr = m.generate_voice_design(text=ln["text"], instruct=job.get("instruct") or "", language="English")
            sf.write(ln["out"], wavs[0], sr)
            durs.append(len(wavs[0]) / sr)
    else:
        import torchaudio as ta
        if eng == "chatterbox-turbo":
            from chatterbox.tts_turbo import ChatterboxTurboTTS
            m = ChatterboxTurboTTS.from_pretrained(device="cuda")
            m.prepare_conditionals(job["ref"])
            for ln in lines:
                wav = m.generate(ln["text"])
                ta.save(ln["out"], wav, m.sr)
                durs.append(wav.shape[-1] / m.sr)
        else:
            from chatterbox.tts import ChatterboxTTS
            m = ChatterboxTTS.from_pretrained(device="cuda")
            if job.get("ref"):
                m.prepare_conditionals(job["ref"], exaggeration=float(job.get("exaggeration", 0.6)))
            for ln in lines:
                wav = m.generate(ln["text"].replace("[laugh]", "").replace("[chuckle]", ""),
                                 exaggeration=float(job.get("exaggeration", 0.6)),
                                 cfg_weight=float(job.get("cfg_weight", 0.35)))
                ta.save(ln["out"], wav, m.sr)
                durs.append(wav.shape[-1] / m.sr)
    print(json.dumps({"durations": durs}))


if __name__ == "__main__":
    main()
