"""Isolated optional voice engines. JSON-lines over pipes, no application imports."""

import base64
import contextlib
import io
import json
import os
import re
import sys
import wave
from pathlib import Path


def wav(samples, rate):
    import numpy as np

    x = np.asarray(samples, dtype="float32").reshape(-1)
    if x.size == 0 or not np.isfinite(x).all():
        raise ValueError("Invalid audio")
    x *= 0.045 / max(1e-4, float(np.sqrt(np.mean(np.square(x)))))
    x *= min(1.0, 0.96 / max(1e-4, float(np.abs(x).max())))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setparams((1, 2, int(rate), 0, "NONE", ""))
        w.writeframes((x * 32767).astype("<i2").tobytes())
    return buf.getvalue()


class CPU:
    """Adapted from NeuroPet's GPL-3.0 source/package/tts/server.py."""

    def __init__(self, root, core):
        root = Path(root)
        os.environ.update(
            CPU_VOICE_DATA=str(root / "cpu_voice"),
            NEOTTS_ROOT=str(root / "neo-tts"),
            CUDA_VISIBLE_DEVICES="-1",
            OPENBLAS_NUM_THREADS="1",
        )
        sys.path.insert(0, core)
        import voice_core as c

        self.c = c
        c.text_rules()
        self.meaning = c.Meaning()
        self.voices = {}

    def prepare(self, name):
        if name not in ("neuro", "evil"):
            raise ValueError("Unknown voice")
        if name not in self.voices:
            self.voices[name] = self.c.Voice(name)
        return self.voices[name]

    def speak(self, q):
        import numpy as np

        c = self.c
        voice = self.prepare(q["who"])
        output = []
        for part in c.sentences(q["text"]):
            if not re.search("[A-Za-z0-9]", part):
                continue
            if part[-1] not in c.ENDS:
                part += "."
            phones, means = c.read(part, self.meaning)
            tokens = voice.say(phones, means)
            if len(tokens):
                output.append(voice.wave(tokens, phones).reshape(-1))
                output.append(np.zeros(int(voice.rate * 0.2), dtype="f4"))
        return wav(np.concatenate(output), voice.rate)


class GPU:
    def __init__(self, model):
        os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
        import torch
        from qwen_tts import Qwen3TTSModel

        if not Path(model).is_dir() or not torch.cuda.is_available():
            raise ValueError("No CUDA/model")
        self.model = Qwen3TTSModel.from_pretrained(
            model,
            device_map="cuda:0",
            dtype=torch.float16,
            attn_implementation="sdpa",
            local_files_only=True,
        )
        self.prompts = {}

    def speak(self, q):
        import numpy as np

        key = (q["who"], q["transcript"])
        if key not in self.prompts:
            with wave.open(io.BytesIO(base64.b64decode(q["reference"]))) as w:
                rate = w.getframerate()
                audio = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype("f4") / 32768
            self.prompts[key] = self.model.create_voice_clone_prompt(
                ref_audio=(audio, rate), ref_text=q["transcript"], x_vector_only_mode=False
            )
        samples, rate = self.model.generate_voice_clone(
            text=q["text"], language="English", voice_clone_prompt=self.prompts[key]
        )
        return wav(samples[0], rate)


def main():
    out = sys.stdout
    engine = None
    with contextlib.redirect_stdout(sys.stderr):
        for request in sys.stdin.buffer:
            try:
                q = json.loads(request)
                if engine is None:
                    engine = GPU(sys.argv[2]) if sys.argv[1] == "gpu" else CPU(sys.argv[2], sys.argv[3])
                if q.get("op") == "warm" and isinstance(engine, CPU):
                    engine.prepare(q["who"])
                    result = {"ready": q["who"]}
                else:
                    result = {"wav": base64.b64encode(engine.speak(q)).decode("ascii")}
            except Exception as exc:
                result = {"error": type(exc).__name__}
            out.write(json.dumps(result) + "\n")
            out.flush()


if __name__ == "__main__":
    main()
