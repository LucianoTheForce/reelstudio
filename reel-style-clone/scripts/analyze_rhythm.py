#!/usr/bin/env python3
"""
analyze_rhythm.py — Trilho de análise, CAMADA A (gramática editorial OBJETIVA).

Mede o ritmo de edição de um vídeo de referência com PySceneDetect. Isso NÃO é
descrição por IA: é medição por visão computacional. O resultado é número + timecode.

Extrai:
- lista de cortes (timecodes exatos)
- duração de cada plano (shot length)
- ASL (average shot length) — a métrica-mãe do ritmo
- mediana, mínimo, máximo e cortes por minuto
- classificação qualitativa do ritmo derivada do ASL

Saídas (em --out):
- rhythm.json        -> spec de ritmo legível por máquina (consumido por assemble_timeline.py)
- rhythm.edl         -> EDL CMX 3600 com as posições de corte (importa em qualquer NLE)
- rhythm_stats.csv   -> métricas frame-a-frame do PySceneDetect (tuning/análise)

Uso:
    python analyze_rhythm.py --input ref.mp4 --out ./saida
    python analyze_rhythm.py --input ref.mp4 --out ./saida --detector adaptive --threshold 3.0

Requer:  pip install "scenedetect[opencv]"  (testado com PySceneDetect 0.7+)
"""
import argparse
import csv
import json
import os
import statistics
from pathlib import Path

from scenedetect import open_video, SceneManager, StatsManager
from scenedetect.detectors import ContentDetector, AdaptiveDetector


def frames_to_smpte(frame: int, fps: float) -> str:
    """Converte número de frame para timecode SMPTE HH:MM:SS:FF (não-drop)."""
    fps_int = max(1, round(fps))
    total = int(frame)
    f = total % fps_int
    s = (total // fps_int) % 60
    m = (total // (fps_int * 60)) % 60
    h = total // (fps_int * 3600)
    return f"{h:02d}:{m:02d}:{s:02d}:{f:02d}"


def classify_rhythm(asl: float) -> str:
    """Rótulo qualitativo a partir do average shot length (em segundos)."""
    if asl < 1.0:
        return "frenetic"      # corte rápido, montagem nervosa (clipe/trailer)
    if asl < 2.5:
        return "dynamic"       # reels, ads, social punchy
    if asl < 5.0:
        return "measured"      # institucional/brand com respiro
    return "slow"              # contemplativo, planos longos


def detect_shots(input_path: str, detector: str, threshold: float, stats_csv: str):
    """Roda o PySceneDetect e devolve (scene_list, fps)."""
    video = open_video(input_path)
    stats_manager = StatsManager()
    scene_manager = SceneManager(stats_manager)

    if detector == "adaptive":
        scene_manager.add_detector(AdaptiveDetector(adaptive_threshold=threshold))
    else:
        scene_manager.add_detector(ContentDetector(threshold=threshold))

    # auto_downscale acelera bastante sem mudar quase nada nos limites de corte
    scene_manager.auto_downscale = True
    scene_manager.detect_scenes(video=video, show_progress=True)

    scene_list = scene_manager.get_scene_list()

    # salva o CSV de estatísticas — guarde-o, é ouro pra tuning/depuração
    try:
        stats_manager.save_to_csv(csv_file=stats_csv)
    except Exception as exc:  # noqa: BLE001
        print(f"[aviso] não consegui salvar o CSV de stats: {exc}")

    return scene_list, float(video.frame_rate)


def build_rhythm(input_path: str, scene_list, fps: float) -> dict:
    """Constrói o dicionário rhythm.json a partir da lista de cenas."""
    shots = []
    lengths = []
    for i, (start, end) in enumerate(scene_list):
        dur_s = end.get_seconds() - start.get_seconds()
        lengths.append(dur_s)
        shots.append({
            "index": i,
            "start_tc": start.get_timecode(),
            "end_tc": end.get_timecode(),
            "start_frame": start.get_frames(),
            "end_frame": end.get_frames(),
            "duration_seconds": round(dur_s, 3),
            "duration_frames": end.get_frames() - start.get_frames(),
        })

    total = scene_list[-1][1].get_seconds() if scene_list else 0.0
    asl = statistics.mean(lengths) if lengths else 0.0

    return {
        "source": os.path.basename(input_path),
        "fps": round(fps, 3),
        "duration_seconds": round(total, 3),
        "cut_count": len(shots),
        "shots": shots,
        "metrics": {
            "asl_seconds": round(asl, 3),
            "median_shot_seconds": round(statistics.median(lengths), 3) if lengths else 0.0,
            "min_shot_seconds": round(min(lengths), 3) if lengths else 0.0,
            "max_shot_seconds": round(max(lengths), 3) if lengths else 0.0,
            "cuts_per_minute": round((len(shots) / total) * 60, 2) if total else 0.0,
        },
        "rhythm_class": classify_rhythm(asl),
    }


def write_edl(rhythm: dict, edl_path: str) -> None:
    """
    Escreve um EDL CMX 3600 que codifica as POSIÇÕES DE CORTE (template de ritmo).
    As fontes são placeholders (reel AX); o que importa aqui é a cadência dos cortes.
    Importe no DaVinci/Premiere/FCP e conforme com seu próprio material.
    """
    fps = rhythm["fps"]
    lines = ["TITLE: RHYTHM_TEMPLATE", "FCM: NON-DROP FRAME", ""]
    record = 0
    for i, shot in enumerate(rhythm["shots"], start=1):
        dur = max(1, shot["duration_frames"])
        src_in = frames_to_smpte(0, fps)
        src_out = frames_to_smpte(dur, fps)
        rec_in = frames_to_smpte(record, fps)
        rec_out = frames_to_smpte(record + dur, fps)
        lines.append(
            f"{i:03d}  AX       V     C        {src_in} {src_out} {rec_in} {rec_out}"
        )
        record += dur
    Path(edl_path).write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(description="Extrai o ritmo de edição de um vídeo de referência.")
    ap.add_argument("--input", required=True, help="vídeo de referência (mp4/mov/...)")
    ap.add_argument("--out", default="./saida", help="pasta de saída")
    ap.add_argument("--detector", choices=["content", "adaptive"], default="adaptive",
                    help="content = cortes secos; adaptive = mais robusto a movimento de câmera")
    ap.add_argument("--threshold", type=float, default=3.0,
                    help="sensibilidade (adaptive ~3.0; content ~27.0)")
    args = ap.parse_args()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    scene_list, fps = detect_shots(
        args.input, args.detector, args.threshold, str(out / "rhythm_stats.csv")
    )
    if not scene_list:
        print("[erro] nenhum corte detectado — ajuste --threshold ou troque o --detector.")
        return

    rhythm = build_rhythm(args.input, scene_list, fps)
    (out / "rhythm.json").write_text(json.dumps(rhythm, indent=2, ensure_ascii=False), encoding="utf-8")
    write_edl(rhythm, str(out / "rhythm.edl"))

    m = rhythm["metrics"]
    print("\n── RITMO EXTRAÍDO ─────────────────────────────")
    print(f"  cortes:            {rhythm['cut_count']}")
    print(f"  duração:           {rhythm['duration_seconds']}s @ {rhythm['fps']}fps")
    print(f"  ASL:               {m['asl_seconds']}s (mediana {m['median_shot_seconds']}s)")
    print(f"  faixa de planos:   {m['min_shot_seconds']}s … {m['max_shot_seconds']}s")
    print(f"  cortes/min:        {m['cuts_per_minute']}")
    print(f"  classe de ritmo:   {rhythm['rhythm_class']}")
    print("───────────────────────────────────────────────")
    print(f"  → {out/'rhythm.json'}")
    print(f"  → {out/'rhythm.edl'}")
    print(f"  → {out/'rhythm_stats.csv'}")


if __name__ == "__main__":
    main()
