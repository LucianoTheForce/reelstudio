#!/usr/bin/env python3
"""
assemble_timeline.py — JUNÇÃO: remonta os clipes gerados (Seedance) no RITMO extraído.

Lê o rhythm.json (camada A) + uma pasta de clipes gerados, conecta no DaVinci Resolve
via Scripting API e monta uma timeline onde cada SLOT de plano tem a duração do plano
correspondente do vídeo de referência. Resultado: a cadência de cortes do original,
mas com o seu material novo.

Pré-requisitos:
- DaVinci Resolve ABERTO (Studio recomendado p/ scripting externo headless).
- Preferences > System > General > "External scripting using" = Local.
- O script tenta configurar as variáveis de ambiente do Resolve nos caminhos padrão.

Uso:
    python assemble_timeline.py --rhythm ./saida/rhythm.json --clips ./clipes_seedance \\
        --timeline "Reel_Relancamento"

    # força um fps de timeline diferente do vídeo de referência:
    python assemble_timeline.py --rhythm ./saida/rhythm.json --clips ./clipes_seedance \\
        --timeline "Reel" --fps 30

Observações:
- Os clipes são usados em ordem alfabética. Nomeie-os 001_*, 002_* ... para casar
  com a ordem dos planos do roteiro.
- Se houver menos clipes que slots, os clipes são reciclados em loop.
- Se um clipe gerado for mais curto que o slot, ele é usado inteiro (o slot encolhe).
"""
import argparse
import glob
import json
import os
import sys
from pathlib import Path

VIDEO_EXT = (".mp4", ".mov", ".mxf", ".webm", ".m4v", ".avi")


def get_resolve():
    """Bootstrap do módulo de scripting do Resolve (multiplataforma)."""
    if sys.platform.startswith("darwin"):
        api = "/Library/Application Support/Blackmagic Design/DaVinci Resolve/Developer/Scripting"
        lib = "/Applications/DaVinci Resolve/DaVinci Resolve.app/Contents/Libraries/Fusion/fusionscript.so"
    elif sys.platform.startswith("win"):
        api = os.path.join(os.environ.get("PROGRAMDATA", ""),
                           "Blackmagic Design", "DaVinci Resolve", "Support", "Developer", "Scripting")
        lib = os.path.join(os.environ.get("PROGRAMFILES", ""),
                           "Blackmagic Design", "DaVinci Resolve", "fusionscript.dll")
    else:  # linux
        api = "/opt/resolve/Developer/Scripting"
        lib = "/opt/resolve/libs/Fusion/fusionscript.so"

    os.environ.setdefault("RESOLVE_SCRIPT_API", api)
    os.environ.setdefault("RESOLVE_SCRIPT_LIB", lib)
    sys.path.append(os.path.join(api, "Modules"))

    try:
        import DaVinciResolveScript as dvr  # type: ignore
    except ImportError as exc:
        raise SystemExit(
            "Não encontrei o módulo DaVinciResolveScript.\n"
            "Confira se o Resolve está instalado e se RESOLVE_SCRIPT_API/LIB apontam certo.\n"
            f"Detalhe: {exc}"
        )

    resolve = dvr.scriptapp("Resolve")
    if resolve is None:
        raise SystemExit("Resolve não está aberto OU 'External scripting using' não está em Local.")
    return resolve


def clip_frame_count(item, fallback: int) -> int:
    """Tenta descobrir quantos frames o clipe tem; usa fallback se não der."""
    try:
        frames = item.GetClipProperty("Frames")
        return int(frames) if frames else fallback
    except Exception:  # noqa: BLE001
        return fallback


def main():
    ap = argparse.ArgumentParser(description="Remonta clipes no ritmo extraído (DaVinci Resolve).")
    ap.add_argument("--rhythm", required=True, help="caminho do rhythm.json")
    ap.add_argument("--clips", required=True, help="pasta com os clipes gerados (Seedance)")
    ap.add_argument("--timeline", default="Ritmo_Reproduzido", help="nome da timeline a criar")
    ap.add_argument("--fps", type=float, default=None, help="fps da timeline (default = fps do rhythm.json)")
    args = ap.parse_args()

    rhythm = json.loads(Path(args.rhythm).read_text(encoding="utf-8"))
    shots = rhythm["shots"]
    fps = args.fps or rhythm["fps"]

    clip_paths = sorted(
        p for p in glob.glob(os.path.join(args.clips, "*"))
        if p.lower().endswith(VIDEO_EXT)
    )
    if not clip_paths:
        raise SystemExit(f"Nenhum clipe de vídeo encontrado em {args.clips}")

    print(f"[resolve] conectando … ({len(clip_paths)} clipes, {len(shots)} slots de ritmo)")
    resolve = get_resolve()
    pm = resolve.GetProjectManager()
    project = pm.GetCurrentProject()
    if project is None:
        raise SystemExit("Abra/crie um projeto no Resolve antes de rodar.")
    media_pool = project.GetMediaPool()

    items = media_pool.ImportMedia(clip_paths)
    if not items:
        raise SystemExit("Falha ao importar os clipes para o Media Pool.")

    # monta a lista de clipInfo posicionando cada clipe no slot correspondente
    clip_infos = []
    record = 0
    for i, shot in enumerate(shots):
        item = items[i % len(items)]  # recicla se faltar clipe
        slot_frames = max(1, round(shot["duration_seconds"] * fps))
        avail = clip_frame_count(item, slot_frames)
        use_frames = max(1, min(slot_frames, avail))
        clip_infos.append({
            "mediaPoolItem": item,
            "startFrame": 0,
            "endFrame": use_frames - 1,
            "recordFrame": record,
        })
        record += use_frames

    timeline = media_pool.CreateTimelineFromClips(args.timeline, clip_infos)
    if timeline is None:
        raise SystemExit("CreateTimelineFromClips retornou None — confira fps/clipes.")
    project.SetCurrentTimeline(timeline)

    print("\n── TIMELINE MONTADA ───────────────────────────")
    print(f"  nome:     {args.timeline}")
    print(f"  planos:   {len(clip_infos)} (ritmo de {rhythm['source']})")
    print(f"  fps:      {fps}")
    print(f"  duração:  ~{round(record / fps, 2)}s")
    print("───────────────────────────────────────────────")
    print("  Abra a aba Edit no Resolve — a timeline já está ativa.")


if __name__ == "__main__":
    main()
