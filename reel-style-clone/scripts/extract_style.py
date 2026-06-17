#!/usr/bin/env python3
"""
extract_style.py — Trilho de análise, CAMADA B (gramática semântica INTERPRETATIVA).

Usa o Gemini (que aceita vídeo nativo e raciocina sobre cinematografia) para assistir
o vídeo de referência e descrever o ESTILO em JSON estruturado, SEPARADO POR CAMADAS:

  movement     -> gramática de movimento de câmera (não o look, o MOVIMENTO)
  narrative    -> estrutura/lógica narrativa e de montagem
  rhythm_feel  -> percepção qualitativa do ritmo (complementa o rhythm.json objetivo)
  mood         -> atmosfera/emoção
  look         -> paleta (hex), luz, lente, grain, color grade
  seedance_style_capsule -> frase compacta pronta pra injetar nos prompts do Seedance

Saída (em --out):  style_guide.json

Requer:
    pip install google-genai
    export GEMINI_API_KEY=...

Uso:
    python extract_style.py --input ref.mp4 --out ./saida
    python extract_style.py --input ref.mp4 --out ./saida --model gemini-3.5-flash
"""
import argparse
import json
import os
import time
from pathlib import Path

from google import genai
from google.genai import types

# Modelo: ajuste para a string atual do Gemini que você tem acesso.
# gemini-3.5-flash confirmado funcionando nesta conta (jun/2026).
# Para descrição de cinematografia ainda mais rica, use --model gemini-3-pro-preview.
DEFAULT_MODEL = "gemini-3.5-flash"

# Prompt de extração. A mesma cópia está documentada em
# references/gemini_style_extraction_prompt.md — edite lá ou aqui.
PROMPT = """You are a senior cinematographer and film editor doing a forensic style breakdown
of a reference video so it can be reproduced by an AI video pipeline.

Watch the ENTIRE clip and analyze HOW it is made — not what it is "about". Pay special
attention to EDITING and MOTION, not just color. Return ONLY a JSON object (no prose,
no markdown) with EXACTLY this shape and keys:

{
  "movement": {
    "dominant_camera_movement": "the single most characteristic camera move (e.g. 'slow push-in', 'handheld follow', 'locked tripod', 'orbit', 'whip pan')",
    "camera_movements": ["list every distinct camera movement you observe"],
    "stabilization": "smooth/gimbal | handheld/organic | static | mixed",
    "movement_intensity": "subtle | moderate | aggressive",
    "movement_motivation": "what motivates the moves (follows subject, reveals space, builds tension, etc.)"
  },
  "narrative": {
    "structure": "how the piece is organized in time (e.g. 'build-up then payoff', 'montage of fragments', 'single continuous moment', 'before/after')",
    "shot_progression": "how shots connect in meaning (wide-to-detail, action-reaction, thematic juxtaposition, match cuts, etc.)",
    "editing_logic": "what drives the cuts (music beats, action, dialogue, rhythm, graphic match)",
    "energy_arc": "how energy evolves across the clip (e.g. 'calm -> escalating -> peak -> release')"
  },
  "rhythm_feel": {
    "perceived_pace": "frenetic | dynamic | measured | slow",
    "cut_motivation": "on-beat | on-action | on-emotion | continuous",
    "sync_to_music": "tightly synced to beat | loosely synced | independent | no music"
  },
  "mood": {
    "emotional_tone": ["adjectives: e.g. 'intimate', 'epic', 'tense', 'serene'"],
    "atmosphere": "one sentence describing the overall feeling"
  },
  "look": {
    "palette_hex": ["3-6 dominant colors as hex codes, e.g. '#1B7A7A'"],
    "lighting": "describe the lighting (high-key/low-key, hard/soft, sources, contrast)",
    "lens_feel": "wide/normal/tele, depth of field, distortion, focal feel",
    "grain_texture": "clean digital | film grain | heavy texture | etc.",
    "color_grade": "describe the grade (teal-orange, desaturated, warm, bleach bypass, etc.)"
  },
  "seedance_style_capsule": "ONE compact phrase (max ~30 words) ready to paste into a Seedance video prompt, capturing look + lens + grade + mood. Example style: 'soft daylight, neutral teal-and-off-white palette, shallow depth of field, gentle film grain, calm contemplative mood'."
}

Be concrete and use real cinematography vocabulary. If a field is not applicable, use an
empty string or empty list — but never omit a key."""


def upload_and_wait(client: genai.Client, path: str):
    """Sobe o vídeo pela Files API e espera ficar ACTIVE."""
    print(f"[gemini] enviando {path} ...")
    f = client.files.upload(file=path)
    # espera o processamento do vídeo terminar
    while str(getattr(f.state, "name", f.state)).upper() == "PROCESSING":
        time.sleep(2)
        f = client.files.get(name=f.name)
    state = str(getattr(f.state, "name", f.state)).upper()
    if state == "FAILED":
        raise RuntimeError("Gemini falhou ao processar o vídeo.")
    print("[gemini] vídeo pronto, analisando estilo ...")
    return f


def main():
    ap = argparse.ArgumentParser(description="Extrai o estilo (movimento/narrativa/mood/look) via Gemini.")
    ap.add_argument("--input", required=True, help="vídeo de referência")
    ap.add_argument("--out", default="./saida", help="pasta de saída")
    ap.add_argument("--model", default=DEFAULT_MODEL, help="modelo Gemini (verifique a string atual)")
    args = ap.parse_args()

    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise SystemExit("Defina GEMINI_API_KEY no ambiente.")

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    client = genai.Client(api_key=api_key)
    video = upload_and_wait(client, args.input)

    resp = client.models.generate_content(
        model=args.model,
        contents=[video, PROMPT],
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.4,
        ),
    )

    try:
        style = json.loads(resp.text)
    except json.JSONDecodeError:
        # fallback: salva o texto cru pra inspeção se o modelo escapar do JSON
        (out / "style_guide_raw.txt").write_text(resp.text, encoding="utf-8")
        raise SystemExit("Gemini não devolveu JSON válido — veja style_guide_raw.txt")

    (out / "style_guide.json").write_text(
        json.dumps(style, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    print("\n── ESTILO EXTRAÍDO ────────────────────────────")
    print(f"  movimento dominante: {style.get('movement', {}).get('dominant_camera_movement', '?')}")
    print(f"  narrativa:           {style.get('narrative', {}).get('structure', '?')}")
    print(f"  ritmo (percebido):   {style.get('rhythm_feel', {}).get('perceived_pace', '?')}")
    print(f"  cápsula Seedance:    {style.get('seedance_style_capsule', '?')}")
    print("───────────────────────────────────────────────")
    print(f"  → {out/'style_guide.json'}")


if __name__ == "__main__":
    main()
